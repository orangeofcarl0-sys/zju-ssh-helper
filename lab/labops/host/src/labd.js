import { spawn } from "node:child_process";
import path from "node:path";

const METHODS = new Set(["status", "submit", "job.list", "job.get", "job.logs", "job.wait"]);
const MAX_OUTPUT = 1024 * 1024;

export class LabdError extends Error {}

export function sshPath(env = process.env) {
  const windir = env.WINDIR || "C:\\Windows";
  return path.join(windir, "System32", "OpenSSH", "ssh.exe");
}

/**
 * labd-client prints pretty-printed JSON (indent=2), so the last line is just
 * "}". Prefer the whole stdout; fall back to the first brace-delimited block in
 * case ssh printed a banner before the payload.
 */
export function parseLabdStdout(stdout) {
  const text = String(stdout || "").trim();
  if (!text) {
    throw new LabdError("labd 没有输出");
  }
  try {
    return JSON.parse(text);
  } catch {
    const start = text.indexOf("{");
    const end = text.lastIndexOf("}");
    if (start >= 0 && end > start) {
      return JSON.parse(text.slice(start, end + 1));
    }
    throw new LabdError("labd 返回无效 JSON");
  }
}

export function defaultRunner({ ssh, args, timeoutMs }) {
  return new Promise((resolve) => {
    const child = spawn(ssh, args, { windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
    let stdout = "";
    let stderr = "";
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill();
    }, timeoutMs);
    child.stdout.on("data", (chunk) => {
      if (stdout.length < MAX_OUTPUT) {
        stdout += chunk.toString("utf8");
      }
    });
    child.stderr.on("data", (chunk) => {
      if (stderr.length < MAX_OUTPUT) {
        stderr += chunk.toString("utf8");
      }
    });
    child.on("error", (error) => {
      clearTimeout(timer);
      resolve({ code: -1, stdout: "", stderr: String(error?.message || error), timedOut });
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      resolve({ code, stdout, stderr, timedOut });
    });
  });
}

/** Call one allowlisted labd method through the forced labops-bridge. */
export async function callLabd(cfg, method, params = {}, deps = {}) {
  if (!METHODS.has(method)) {
    throw new LabdError(`method not allowed: ${method}`);
  }
  if (!params || typeof params !== "object" || Array.isArray(params)) {
    throw new LabdError("params must be an object");
  }
  const runner = deps.runner ?? defaultRunner;
  const payload = Buffer.from(JSON.stringify(params), "utf8").toString("base64");
  const ssh = cfg.labd?.sshExe || sshPath();
  const args = [
    "-p",
    String(cfg.labd?.port ?? 2222),
    "-i",
    cfg.labd?.keyPath || "",
    "-o",
    "BatchMode=yes",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    `UserKnownHostsFile=${cfg.labd?.knownHosts || ""}`,
    "-o",
    "ConnectTimeout=8",
    "-o",
    "LogLevel=ERROR",
    `${cfg.labd?.user || "labops"}@${cfg.labd?.host || "127.0.0.1"}`,
    "labops-bridge",
    "--method",
    method,
    "--params-b64",
    payload,
  ];
  let result;
  try {
    result = await runner({ ssh, args, timeoutMs: cfg.labd?.timeoutMs ?? 30_000 });
  } catch (error) {
    throw new LabdError(`ssh 执行失败: ${error?.message || error}`);
  }
  if (result.timedOut) {
    throw new LabdError("labd 调用超时");
  }
  if (result.code !== 0) {
    const detail = String(result.stderr || "").trim().split(/\r?\n/).slice(-3).join(" ");
    throw new LabdError(`labd 调用失败（exit ${result.code}）${detail ? `: ${detail}` : ""}`);
  }
  try {
    const parsed = parseLabdStdout(result.stdout);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("not an object");
    }
    if (parsed.error) {
      throw new Error(String(parsed.error));
    }
    return parsed;
  } catch (error) {
    if (error instanceof LabdError) {
      throw error;
    }
    throw new LabdError(`labd 返回无效 JSON: ${error.message}`);
  }
}
