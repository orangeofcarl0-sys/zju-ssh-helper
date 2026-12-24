import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { BACKGROUND_CONTEXT } from "@earendil-works/chord/context";
import { openNodeSqliteStorage } from "@earendil-works/pi-durable/storage/sqlite/node";

import { AuditLog } from "./audit.js";
import { ensureStateDirs, isLoopback, loadConfig } from "./config.js";
import { runGate } from "./gate.js";
import { applyModels, bootHarness, submitRequest } from "./harness.js";
import { createLabopsServer } from "./http.js";
import { InboxWatcher } from "./inbox.js";
import { LiveState } from "./live.js";
import { createLogger } from "./log.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = JSON.parse(fs.readFileSync(path.resolve(HERE, "..", "package.json"), "utf8"));
const VERSION = PKG.version;

function usage() {
  return [
    "labops-host — station-side labops operator (Pi Durable)",
    "",
    "Usage: node src/main.js [--selftest|--verify-audit|--version|--help]",
    "",
    "Environment (see agent/agent.env.example):",
    "  LABOPS_STATE_DIR, LABOPS_REPO, LABOPS_AGENT_DIR, LABOPS_AGENT_MODEL,",
    "  LABOPS_PROVIDER_BASE_URL, LABOPS_PROVIDER_API_KEY, LABOPS_UI_PORT, ...",
  ].join("\n");
}

function bindEphemeral(host) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, host, () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

async function selftest() {
  const cfg = loadConfig();
  const dirs = ensureStateDirs(cfg);
  const gate = await runGate(
    {
      id: "selftest",
      user: "selftest",
      command: "dir",
      cwd: dirs.stateDir,
      source: "labops-selftest",
    },
    cfg,
  );
  if (!gate.ok || gate.decision.tier !== "T0" || gate.decision.decision !== "allow") {
    throw new Error(`gate selftest 失败：${JSON.stringify(gate.decision)}`);
  }
  if (gate.decision.executed !== false) {
    throw new Error("gate selftest 返回了非法决策");
  }

  const sqlitePath = path.join(dirs.stateDir, "selftest.sqlite");
  const storage = await openNodeSqliteStorage(sqlitePath);
  await storage.close(BACKGROUND_CONTEXT);
  for (const suffix of ["", "-wal", "-shm"]) {
    fs.rmSync(`${sqlitePath}${suffix}`, { force: true });
  }

  const port = await bindEphemeral(cfg.uiBind);
  console.log(
    JSON.stringify({
      ok: true,
      version: VERSION,
      repo: cfg.repoDir,
      state_dir: cfg.stateDir,
      model: cfg.model ? `${cfg.model.provider}/${cfg.model.modelId}` : null,
      gate: { tier: gate.decision.tier, decision: gate.decision.decision },
      sqlite: "ok",
      bind: `${cfg.uiBind}:${port}`,
      reviewer_configured: cfg.reviewerConfigured,
      loopback_only: isLoopback(cfg.uiBind),
    }),
  );
}

async function run() {
  const cfg = loadConfig();
  if (!cfg.model) {
    throw new Error("缺少 LABOPS_AGENT_MODEL（provider/model-id）；先看 agent/agent.env.example");
  }
  const identities = (cfg.uiToken ? 1 : 0) + Object.keys(cfg.uiUsers || {}).length;
  if (!identities) {
    throw new Error("缺少 UI 令牌（ui_token 或 ui_users，令牌至少 32 字符）；mirrored 后 loopback 对 WSL 成员可见，必须鉴权");
  }
  const dirs = ensureStateDirs(cfg);
  const logger = createLogger(path.join(dirs.stateDir, "host.log"));
  logger.info("starting", {
    version: VERSION,
    repo: cfg.repoDir,
    state_dir: cfg.stateDir,
    model: `${cfg.model.provider}/${cfg.model.modelId}`,
  });
  if (!isLoopback(cfg.uiBind)) {
    logger.warn("UI 绑定在非回环地址；面板应只绑定 127.0.0.1 + SSH 隧道", {
      bind: cfg.uiBind,
    });
  }

  const audit = await AuditLog.open(path.join(dirs.auditDir, "decisions.jsonl"));
  const { harness, root, context, models } = await bootHarness({ cfg, dirs, audit });
  const live = new LiveState({ harness, root, context, audit });
  await live.start();

  const server = createLabopsServer({
    cfg,
    harness,
    root,
    context,
    live,
    audit,
    version: VERSION,
    startedAt: Date.now(),
    onSetup: async (nextCfg) => {
      const { modelRef } = applyModels(models, nextCfg);
      await root.configure({ model: modelRef }, context);
      logger.info("provider configured", {
        model: `${modelRef.provider}/${modelRef.modelId}`,
      });
    },
  });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(cfg.uiPort, cfg.uiBind, resolve);
  });
  logger.info("listening", { url: `http://${cfg.uiBind}:${cfg.uiPort}` });

  const watcher = new InboxWatcher({
    inboxDir: dirs.inboxDir,
    archiveDir: dirs.archiveDir,
    rejectedDir: dirs.rejectedDir,
    intervalMs: cfg.inboxPollMs,
    onRequest: async (request) => {
      const submission = await submitRequest(root, context, request);
      logger.info("submitted", {
        request_id: request.id,
        user: request.user || "",
        submission_id: String(submission.id),
      });
    },
    onError: (error) => logger.error("inbox", { error: String(error?.message || error) }),
  });
  watcher.start();

  let closing = false;
  const shutdown = async (signal) => {
    if (closing) {
      return;
    }
    closing = true;
    logger.info("shutting down", { signal });
    const force = setTimeout(() => process.exit(1), 10000);
    force.unref?.();
    await watcher.stop().catch(() => {});
    await new Promise((resolve) => server.close(resolve));
    await live.stop().catch(() => {});
    await harness.close(context).catch(() => {});
    clearTimeout(force);
    process.exit(0);
  };
  process.on("SIGINT", () => void shutdown("SIGINT"));
  process.on("SIGTERM", () => void shutdown("SIGTERM"));
}

const arg = process.argv[2];
if (arg === "--version") {
  console.log(VERSION);
} else if (arg === "--help" || arg === "-h") {
  console.log(usage());
} else if (arg === "--selftest") {
  selftest().catch((error) => {
    console.error(JSON.stringify({ ok: false, error: String(error?.message || error) }));
    process.exit(1);
  });
} else if (arg === "--verify-audit") {
  const cfg = loadConfig();
  AuditLog.open(path.join(cfg.stateDir, "audit", "decisions.jsonl"))
    .then(async (audit) => {
      const result = await audit.verify();
      console.log(JSON.stringify(result));
      process.exit(result.ok ? 0 : 1);
    })
    .catch((error) => {
      console.error(JSON.stringify({ ok: false, error: String(error?.message || error) }));
      process.exit(1);
    });
} else {
  run().catch((error) => {
    console.error(
      JSON.stringify({
        ok: false,
        error: String(error?.message || error),
        stack: String(error?.stack || ""),
      }),
    );
    process.exit(1);
  });
}
