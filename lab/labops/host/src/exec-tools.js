import fs from "node:fs";
import path from "node:path";

import { defineTool } from "@earendil-works/pi-durable";

import { runGate } from "./gate.js";
import { callLabd } from "./labd.js";

const TERMINAL = new Set(["done", "failed", "timeout", "canceled", "lost", "oom"]);
const DENY_EXE = new Set([
  "cmd.exe",
  "powershell.exe",
  "pwsh.exe",
  "wscript.exe",
  "cscript.exe",
  "mshta.exe",
  "rundll32.exe",
  "regsvr32.exe",
  "certutil.exe",
  "bitsadmin.exe",
]);

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function gateCommand(argv) {
  const first = path.basename(String(argv[0] || "")).replace(/\.exe$/i, "").toLowerCase();
  return [first, ...argv.slice(1)].join(" ");
}

function capText(text, limit = 6000) {
  const value = String(text ?? "");
  return value.length > limit ? `${value.slice(0, limit)}…<truncated>` : value;
}

function toolError(message) {
  return { output: [{ type: "text", text: JSON.stringify({ error: String(message) }) }], isError: true };
}

/**
 * Execution tools: gate first, then submit a typed labd job and wait briefly.
 * The model never gets a raw shell; argv is passed unchanged to labd.
 */
export function makeExecTools(cfg, audit, deps = {}) {
  const call = deps.call ?? ((method, params) => callLabd(cfg, method, params));
  const gate = deps.gate ?? ((request) => runGate(request, cfg));
  let pythonBase = "";

  async function resolvePython() {
    if (pythonBase) {
      return pythonBase;
    }
    const status = await call("status", {});
    pythonBase = String(status.python_base || "");
    if (!pythonBase) {
      throw new Error("labd status 没有返回 python_base");
    }
    return pythonBase;
  }

  async function submitAndWait({ kind, argv, cwd, user, requestId, timeoutSec, snapshot, tier, decision }) {
    const params = {
      kind,
      argv,
      cwd,
      class: "interactive",
      timeout_sec: timeoutSec,
      resources: { cpu_slots: 1, mem_mb: 2048, gpu: 0 },
      origin: "labops-agent",
      request_id: requestId,
      requested_by: user,
    };
    if (snapshot) {
      params.snapshot_paths = [cwd];
      params.snapshot_auto_rollback = true;
      params.snapshot_max_bytes = cfg.snapshotMaxBytes;
    }
    const submitted = await call("submit", params);
    const jobId = String(submitted.job_id || "");
    let job = null;
    const deadline = Date.now() + 20_000;
    while (Date.now() < deadline) {
      const got = await call("job.get", { job_id: jobId });
      job = got.job;
      if (job && TERMINAL.has(job.state)) {
        break;
      }
      await sleep(1000);
    }
    let logs = "";
    try {
      const tail = await call("job.logs", { job_id: jobId, tail: 120 });
      logs = (tail.lines || []).join("\n");
    } catch {
      logs = "";
    }
    const row = await audit.append({
      action: "exec.submit",
      request_id: requestId,
      target: argv.join(" "),
      decision,
      result: job ? job.state : "submitted",
      detail: { job_id: jobId, kind, argv, cwd, tier, snapshot: Boolean(snapshot) },
    });
    return {
      job_id: jobId,
      state: job ? job.state : "queued",
      tier,
      decision,
      snapshot: Boolean(snapshot),
      logs: capText(logs),
      audit_seq: row.seq,
    };
  }

  async function gateAndSubmit(args, kind, snapshotForTier) {
    const argv = Array.isArray(args.argv) ? args.argv.map(String) : [];
    if (!argv.length) {
      return toolError("argv 不能为空");
    }
    const cwd = String(args.cwd || "");
    const user = String(args.user || "labops");
    const requestId = String(args.id || "");
    const gated = await gate({
      id: requestId,
      user,
      command: gateCommand(argv),
      cwd,
      shell: "none",
      source: "labops-agent",
      argv,
    });
    if (!gated.ok || gated.decision.decision !== "allow") {
      return {
        output: [{ type: "text", text: JSON.stringify({ submitted: false, decision: gated.decision }) }],
        details: { decision: gated.decision },
        isError: !gated.ok,
      };
    }
    const tier = gated.decision.tier;
    const snapshot = snapshotForTier(tier);
    try {
      const result = await submitAndWait({
        kind,
        argv,
        cwd,
        user,
        requestId: gated.request?.id || requestId,
        timeoutSec: Number(args.timeout_sec || 120),
        snapshot,
        tier,
        decision: gated.decision.decision,
      });
      return { output: [{ type: "text", text: capText(JSON.stringify(result)) }], details: result };
    } catch (error) {
      await audit.append({
        action: "exec.submit",
        request_id: gated.request?.id || requestId,
        target: argv.join(" "),
        decision: "allow",
        result: "error",
        detail: { kind, argv, cwd, error: String(error?.message || error) },
      });
      return toolError(error?.message || error);
    }
  }

  const submit = defineTool({
    name: "labops_submit",
    description:
      "Submit a typed Python job to labd after the labops gate. Use argv with 'python' as the first element; the host resolves the station interpreter.",
    parameters: {
      type: "object",
      properties: {
        argv: { type: "array", items: { type: "string" } },
        cwd: { type: "string" },
        user: { type: "string" },
        id: { type: "string" },
        timeout_sec: { type: "integer", minimum: 1, maximum: 3600 },
      },
      required: ["argv", "cwd"],
      additionalProperties: false,
    },
    execute: async (args) => {
      const argv = Array.isArray(args.argv) ? args.argv.map(String) : [];
      const first = path.basename(String(argv[0] || "")).replace(/\.exe$/i, "").toLowerCase();
      if (["python", "python3", "py"].includes(first)) {
        try {
          argv[0] = await resolvePython();
        } catch (error) {
          return toolError(error.message);
        }
      }
      return gateAndSubmit({ ...args, argv }, "python", (tier) => tier === "T2");
    },
  });

  const exec = defineTool({
    name: "labops_exec",
    description:
      "Run one allowlisted Windows argv as labrunner after the labops gate. T1/T2 jobs snapshot cwd and auto-rollback on failure. No shell.",
    parameters: {
      type: "object",
      properties: {
        argv: { type: "array", items: { type: "string" } },
        cwd: { type: "string" },
        user: { type: "string" },
        id: { type: "string" },
        timeout_sec: { type: "integer", minimum: 1, maximum: 3600 },
      },
      required: ["argv", "cwd"],
      additionalProperties: false,
    },
    execute: async (args) => {
      const argv = Array.isArray(args.argv) ? args.argv.map(String) : [];
      if (argv.length) {
        const base = path.basename(argv[0]).toLowerCase();
        if (!path.isAbsolute(argv[0])) {
          return toolError("argv[0] 必须是绝对路径");
        }
        if (DENY_EXE.has(base)) {
          return toolError(`禁止执行 ${base}`);
        }
      }
      return gateAndSubmit(args, "win_exec", (tier) => tier === "T1" || tier === "T2");
    },
  });

  const snapshots = defineTool({
    name: "labops_snapshot_list",
    description: "List recent labops job snapshots (read-only).",
    parameters: { type: "object", properties: {}, additionalProperties: false },
    execute: async () => {
      try {
        const dir = cfg.snapshotsDir;
        let entries = [];
        try {
          entries = fs.readdirSync(dir, { withFileTypes: true });
        } catch (error) {
          if (error.code !== "ENOENT") {
            throw error;
          }
        }
        const items = [];
        for (const entry of entries.filter((item) => item.isDirectory()).slice(0, 100)) {
          try {
            const text = fs.readFileSync(path.join(dir, entry.name, "manifest.json"), "utf8");
            const manifest = JSON.parse(text.replace(/^\uFEFF/, ""));
            items.push({
              job_id: manifest.job_id || entry.name,
              created: manifest.created,
              auto_rollback: Boolean(manifest.auto_rollback),
              paths: Array.isArray(manifest.paths) ? manifest.paths.length : 0,
            });
          } catch {
            // Ignore incomplete snapshots.
          }
        }
        items.sort((a, b) => String(b.created || "").localeCompare(String(a.created || "")));
        return { output: [{ type: "text", text: capText(JSON.stringify({ items: items.slice(0, 50) })) }] };
      } catch (error) {
        return toolError(error.message);
      }
    },
  });

  return [submit, exec, snapshots];
}
