import fs from "node:fs";
import path from "node:path";

import {
  Harness,
  createRegistry,
  defineExtension,
  defineTool,
} from "@earendil-works/pi-durable";
import { openNodeSqliteStorage } from "@earendil-works/pi-durable/storage/sqlite/node";
import { createModels } from "@earendil-works/pi-ai";
import { openaiProvider } from "@earendil-works/pi-ai/providers/openai";
import { opencodeGoProvider } from "@earendil-works/pi-ai/providers/opencode-go";
import { createProvider } from "@earendil-works/pi-ai/models";
import { openAICompletionsApi } from "@earendil-works/pi-ai/api/openai-completions.lazy";
import { BACKGROUND_CONTEXT } from "@earendil-works/chord/context";

import { ConfigError } from "./config.js";
import { makeExecTools } from "./exec-tools.js";
import { runGate } from "./gate.js";
import { callLabd } from "./labd.js";

const INSTRUCTION_FILES = [
  "SYSTEM.md",
  "AGENTS.md",
  ".agents/skills/labops-shadow/SKILL.md",
  ".agents/skills/labops-shadow/references/tiers.md",
];

/** Compose the conversation instructions from the versioned prompt assets. */
export function buildInstructions(agentDir) {
  const parts = INSTRUCTION_FILES.map((relative) => {
    const file = path.join(agentDir, relative);
    const text = fs.readFileSync(file, "utf8");
    return `<!-- ${relative} -->\n${text.trim()}`;
  });
  return [
    "# labops resident operator",
    "",
    "The skill and its tier reference are appended below; there are no file tools, so do not try to read them from disk.",
    "",
    parts.join("\n\n---\n\n"),
  ].join("\n");
}

/** Register/replace the configured provider on an existing Models catalog. */
export function applyModels(models, cfg) {
  if (!cfg.model) {
    throw new ConfigError("缺少 LABOPS_AGENT_MODEL（provider/model-id）");
  }
  const { provider, modelId } = cfg.model;
  const apiKey = cfg.providerApiKey || process.env.OPENAI_API_KEY || "";

  // OpenCode Go subscription endpoint. It requires a per-conversation
  // x-opencode-session header, so use pi-ai's built-in provider instead of a
  // hand-rolled OpenAI-compatible one. The Go catalog also carries the correct
  // thinking-level map and compat flags for deepseek-v4.1-flash.
  if (provider === "opencode-go" || String(cfg.providerBaseUrl || "").includes("/inference/go")) {
    process.env.OPENCODE_API_KEY = apiKey;
    models.setProvider(opencodeGoProvider());
    cfg.model = { provider: "opencode-go", modelId };
    return { modelRef: cfg.model };
  }

  if (provider === "openai") {
    if (cfg.providerBaseUrlExplicit) {
      if (apiKey) {
        process.env.OPENAI_API_KEY = apiKey;
      }
      const base = openaiProvider();
      const custom = { ...base, baseUrl: cfg.providerBaseUrl };
      models.setProvider(custom);
    } else {
      if (cfg.providerApiKey) {
        process.env.OPENAI_API_KEY = cfg.providerApiKey;
      }
      models.setProvider(openaiProvider());
    }
    return { modelRef: { provider, modelId } };
  }

  // OpenAI-compatible local endpoint (Ollama, vLLM, LM Studio, ...).
  if (!cfg.providerBaseUrl) {
    throw new ConfigError("本地 provider 需要 LABOPS_PROVIDER_BASE_URL");
  }
  // Always refresh: the setup page can replace the key at runtime.
  process.env.OPENAI_API_KEY = apiKey || "labops-local";
  const base = openaiProvider();
  const local = createProvider({
    id: provider,
    name: provider,
    baseUrl: cfg.providerBaseUrl,
    auth: base.auth,
    models: [
      {
        id: modelId,
        name: modelId,
        api: "openai-completions",
        provider,
        baseUrl: cfg.providerBaseUrl,
        input: ["text"],
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
        reasoning: false,
        contextWindow: cfg.contextWindow,
        maxTokens: cfg.maxTokens,
      },
    ],
    api: openAICompletionsApi(),
  });
  models.setProvider(local);
  return { modelRef: { provider, modelId } };
}

/** Build a fresh model catalog (tests/CLI). */
export function buildModels(cfg) {
  const models = createModels();
  const { modelRef } = applyModels(models, cfg);
  return { models, modelRef };
}

export function makeGateTool(cfg, audit) {
  return defineTool({
    name: "labops_gate",
    description:
      "Run the local labops gate on one proposed Windows command. " +
      "It returns tier/decision/reasons/confidence and never executes anything.",
    parameters: {
      type: "object",
      properties: {
        id: { type: "string", description: "request id" },
        user: { type: "string" },
        command: { type: "string", description: "exact command text" },
        cwd: { type: "string", description: "exact Windows working directory" },
        shell: { type: "string", description: "powershell | cmd | none" },
        source: { type: "string" },
        argv: { type: "array", items: { type: "string" } },
      },
      required: ["command"],
      additionalProperties: false,
    },
    execute: async (args) => {
      const request = {
        ...args,
        source: args.source || "labops-agent",
      };
      const result = await runGate(request, cfg);
      const normalized = result.request ?? request;
      const row = await audit.append({
        action: "gate.decision",
        request_id: normalized.id ?? "",
        target: normalized.command ?? args.command,
        decision: result.decision.decision,
        result: result.ok ? "ok" : "error",
        detail: {
          request: normalized,
          decision: result.decision,
          error: result.error ?? null,
        },
      });
      const decision = { ...result.decision, audit_seq: row.seq };
      return {
        output: [{ type: "text", text: JSON.stringify(decision) }],
        details: decision,
        isError: !result.ok,
      };
    },
  });
}

function capJson(value, limit = 8000) {
  const text = JSON.stringify(value);
  return text.length > limit ? `${text.slice(0, limit)}…<truncated>` : text;
}

/**
 * Read-only labd tools. They never execute anything; every method is on the
 * labops-bridge allowlist and errors are returned to the model.
 */
export function makeLabdTools(cfg, audit, call = (method, params) => callLabd(cfg, method, params)) {
  const invoke = async (method, params, requestId = "") => {
    try {
      const data = await call(method, params);
      const row = await audit.append({
        action: "labd.read",
        request_id: requestId,
        target: method,
        decision: "allow",
        result: "ok",
        detail: { method, params },
      });
      return {
        output: [{ type: "text", text: capJson(data) }],
        details: { method, audit_seq: row.seq },
      };
    } catch (error) {
      const row = await audit.append({
        action: "labd.read",
        request_id: requestId,
        target: method,
        decision: "deny",
        result: "error",
        detail: { method, params, error: String(error?.message || error) },
      });
      return {
        output: [{ type: "text", text: capJson({ error: String(error?.message || error) }) }],
        details: { method, audit_seq: row.seq },
        isError: true,
      };
    }
  };

  const status = defineTool({
    name: "labops_status",
    description: "Read labd status: queue, running jobs, workers, disk. Read-only.",
    parameters: { type: "object", properties: {}, additionalProperties: false },
    execute: async () => invoke("status", {}),
  });

  const jobs = defineTool({
    name: "labops_jobs",
    description: "List recent labd jobs (operator can see all). Read-only.",
    parameters: {
      type: "object",
      properties: {
        limit: { type: "integer", minimum: 1, maximum: 500 },
        state: { type: "string" },
        mine: { type: "boolean" },
      },
      additionalProperties: false,
    },
    execute: async (args) => {
      const params = { limit: args.limit ?? 50 };
      if (args.state) {
        params.state = args.state;
      }
      if (args.mine !== undefined) {
        params.mine = args.mine;
      }
      return invoke("job.list", params);
    },
  });

  const logs = defineTool({
    name: "labops_job_logs",
    description: "Read the tail of one labd job log. Read-only.",
    parameters: {
      type: "object",
      properties: {
        job_id: { type: "string" },
        tail: { type: "integer", minimum: 1, maximum: 2000 },
      },
      required: ["job_id"],
      additionalProperties: false,
    },
    execute: async (args) => invoke("job.logs", { job_id: args.job_id, tail: args.tail ?? 200 }, args.job_id),
  });

  return [status, jobs, logs];
}

/**
 * Open the durable harness, create the root conversation, and return the
 * handles the host needs. The caller owns closing the harness.
 */
export async function bootHarness({ cfg, dirs, audit }) {
  const { models, modelRef } = buildModels(cfg);
  const instructions = buildInstructions(cfg.agentDir);
  const gateTool = makeGateTool(cfg, audit);
  const labdTools = makeLabdTools(cfg, audit);
  const execTools = makeExecTools(cfg, audit);
  const registry = createRegistry();
  registry.install(defineExtension({ name: "labops", tools: [gateTool, ...labdTools, ...execTools] }));

  const storage = await openNodeSqliteStorage(path.join(dirs.stateDir, "agent.sqlite"));
  const harness = await Harness.open(storage, { models, registry }, BACKGROUND_CONTEXT);
  harness.resume();
  const root = await harness.root(BACKGROUND_CONTEXT, {
    agent: {
      model: modelRef,
      instructions,
      cwd: cfg.agentDir,
      thinkingLevel: cfg.thinkingLevel,
    },
  });
  // The root conversation may already exist from an earlier boot; keep the
  // versioned prompt assets and model selection authoritative.
  await root.configure(
    {
      model: modelRef,
      instructions,
      cwd: cfg.agentDir,
      thinkingLevel: cfg.thinkingLevel,
    },
    BACKGROUND_CONTEXT,
  );
  return { harness, root, storage, context: BACKGROUND_CONTEXT, modelRef, gateTool, models };
}

/** Submit one inbox request as a durable input. Resolves once the input is committed. */
export async function submitRequest(root, context, request) {
  const intent = request.intent === "execute" ? "execute" : "review";
  const content =
    intent === "execute"
      ? [
          "Handle this execution request as the labops operator.",
          "Use exactly request.argv and request.cwd; do not invent or rewrite argv.",
          "Call labops_exec (allowlisted Windows argv) or labops_submit (python) — the tool gates internally and only submits on allow.",
          "If argv is empty or the gate denies/queues, report the decision and stop.",
          "Report job_id, state, tier, snapshot, and a short log tail.",
          "Request:",
          JSON.stringify(request),
        ].join("\n")
      : [
          "Review this operation request as the labops operator.",
          "Call labops_gate for each concrete command, then report the tier/decision JSON; do not execute.",
          "Request:",
          JSON.stringify(request),
        ].join("\n");
  return root.submit({ type: "input", content, requestId: request.id }, context);
}
