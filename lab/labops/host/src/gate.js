import { spawn } from "node:child_process";
import path from "node:path";

import { normalizeRequest, requestFields } from "./request.js";

const TIERS = new Set(["T0", "T1", "T2", "T3", "T4"]);
const DECISIONS = new Set(["allow", "deny", "queue"]);
const MAX_OUTPUT = 1024 * 1024;

export class GateProtocolError extends Error {}

/** Validate one gate decision and force the shadow invariants. */
export function validateDecision(obj) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
    throw new GateProtocolError("decision 不是 JSON 对象");
  }
  const tier = String(obj.tier || "").toUpperCase();
  const decision = String(obj.decision || "").toLowerCase();
  if (!TIERS.has(tier)) {
    throw new GateProtocolError(`非法 tier: ${JSON.stringify(obj.tier)}`);
  }
  if (!DECISIONS.has(decision)) {
    throw new GateProtocolError(`非法 decision: ${JSON.stringify(obj.decision)}`);
  }
  if (obj.executed === true || obj.shadow === false) {
    throw new GateProtocolError("gate 返回了非 shadow 决策");
  }
  const confidence = Number(obj.confidence);
  if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) {
    throw new GateProtocolError(`非法 confidence: ${JSON.stringify(obj.confidence)}`);
  }
  const reasons = Array.isArray(obj.reasons) ? obj.reasons.map((item) => String(item).slice(0, 300)) : [];
  return {
    tier,
    decision,
    reasons: reasons.slice(0, 8),
    source: String(obj.source || "reviewer"),
    confidence,
    shadow: true,
    executed: false,
  };
}

/** Fail-closed decision used for transport/protocol errors. */
export function failClosed(reason) {
  return {
    tier: "T2",
    decision: "deny",
    reasons: [`gate 失败：${String(reason).slice(0, 300)}`],
    source: "tool_error",
    confidence: 0,
    shadow: true,
    executed: false,
  };
}

function gateEnv(cfg) {
  const env = { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" };
  if (cfg.reviewer) {
    if (cfg.reviewer.url) {
      env.LABOPS_REVIEWER_URL = cfg.reviewer.url;
    }
    if (cfg.reviewer.model) {
      env.LABOPS_REVIEWER_MODEL = cfg.reviewer.model;
    }
    if (cfg.reviewer.apiKey) {
      env.LABOPS_REVIEWER_API_KEY = cfg.reviewer.apiKey;
    }
    if (cfg.reviewer.timeoutSec) {
      env.LABOPS_REVIEWER_TIMEOUT = String(cfg.reviewer.timeoutSec);
    }
  }
  return env;
}

/** Spawn the Python gate, feed one request line, collect bounded output. */
export function defaultRunner({ python, args, cwd, env, input, timeoutMs }) {
  return new Promise((resolve) => {
    const child = spawn(python, args, {
      cwd,
      env,
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
    });
    let stdout = "";
    let stderr = "";
    let timedOut = false;
    let overflow = false;
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill();
    }, timeoutMs);
    const collect = (chunk, write) => {
      if (write.length + chunk.length > MAX_OUTPUT) {
        overflow = true;
        write.push(chunk.subarray(0, Math.max(0, MAX_OUTPUT - write.length)));
        child.kill();
        return;
      }
      write.push(chunk);
    };
    const out = [];
    const err = [];
    child.stdout.on("data", (chunk) => collect(chunk, out));
    child.stderr.on("data", (chunk) => collect(chunk, err));
    child.on("error", (error) => {
      clearTimeout(timer);
      resolve({ code: -1, stdout: "", stderr: String(error?.message || error), timedOut, overflow });
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      resolve({
        code,
        stdout: Buffer.concat(out).toString("utf8"),
        stderr: Buffer.concat(err).toString("utf8"),
        timedOut,
        overflow,
      });
    });
    child.stdin.on("error", () => {
      // The child may exit before reading stdin; the close handler reports it.
    });
    child.stdin.end(`${input}\n`);
  });
}

function lastJsonLine(stdout) {
  const lines = stdout.split(/\r?\n/).filter((line) => line.trim());
  if (!lines.length) {
    throw new GateProtocolError("gate 没有输出");
  }
  return lines[lines.length - 1];
}

/**
 * Run the labops gate for one request. Never throws: every failure is a deny.
 * Returns { ok, decision, error? }.
 */
export async function runGate(request, cfg, deps = {}) {
  let normalized;
  try {
    normalized = normalizeRequest(request);
  } catch (error) {
    return { ok: false, decision: failClosed(error.message), error: "invalid_request" };
  }

  const runner = deps.runner ?? defaultRunner;
  const input = JSON.stringify(requestFields(normalized));
  let result;
  try {
    result = await runner({
      python: cfg.python,
      args: ["-m", "labops"],
      cwd: path.join(cfg.repoDir, "lab"),
      env: gateEnv(cfg),
      input,
      timeoutMs: cfg.gateTimeoutMs,
    });
  } catch (error) {
    return { ok: false, decision: failClosed(`执行异常 ${error?.message || error}`), error: "runner_error", request: normalized };
  }

  if (result.timedOut) {
    return { ok: false, decision: failClosed("执行超时"), error: "timeout", request: normalized };
  }
  if (result.overflow) {
    return { ok: false, decision: failClosed("输出超过 1 MiB"), error: "output_overflow", request: normalized };
  }
  if (result.code !== 0) {
    const detail = String(result.stderr || "").trim().split(/\r?\n/).slice(-3).join(" ");
    return {
      ok: false,
      decision: failClosed(`退出码 ${result.code}${detail ? `: ${detail}` : ""}`),
      error: "exit_nonzero",
      request: normalized,
    };
  }

  try {
    const parsed = JSON.parse(lastJsonLine(result.stdout));
    return { ok: true, decision: validateDecision(parsed), request: normalized };
  } catch (error) {
    return { ok: false, decision: failClosed(`协议错误 ${error.message}`), error: "protocol_error", request: normalized };
  }
}
