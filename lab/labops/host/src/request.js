import { createHash } from "node:crypto";

export class RequestError extends Error {}

const FIELDS = ["id", "user", "command", "cwd", "shell", "source", "argv", "intent"];
const INTENTS = new Set(["review", "execute"]);

/** Validate and normalize one labops request (same rules as labops.guard.Request). */
export function normalizeRequest(input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    throw new RequestError("request 必须是 JSON 对象");
  }
  const command = input.command;
  if (typeof command !== "string" || !command.trim()) {
    throw new RequestError("request.command 必须是非空字符串");
  }
  const argv = input.argv ?? [];
  if (!Array.isArray(argv) || !argv.every((item) => typeof item === "string")) {
    throw new RequestError("request.argv 必须是字符串数组");
  }
  const intent = String(input.intent ?? "review");
  if (!INTENTS.has(intent)) {
    throw new RequestError("request.intent 必须是 review 或 execute");
  }
  const normalized = { command, argv, intent };
  for (const key of ["id", "user", "cwd", "shell", "source"]) {
    const value = input[key] ?? "";
    if (typeof value !== "string") {
      throw new RequestError(`request.${key} 必须是字符串`);
    }
    normalized[key] = value;
  }
  normalized.id = normalized.id || requestIdFor(normalized);
  return normalized;
}

/** Stable JSON: sorted keys, no whitespace. */
export function canonicalJson(value) {
  if (value === null || typeof value !== "object") {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return `[${value.map(canonicalJson).join(",")}]`;
  }
  const keys = Object.keys(value).filter((key) => value[key] !== undefined).sort();
  return `{${keys.map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`).join(",")}}`;
}

/** Deterministic request id: explicit id wins; otherwise a hash of the canonical request. */
export function requestIdFor(request) {
  if (typeof request.id === "string" && request.id.trim()) {
    return request.id.trim();
  }
  const canonical = canonicalJson({
    user: request.user ?? "",
    command: request.command,
    cwd: request.cwd ?? "",
    shell: request.shell ?? "",
    source: request.source ?? "",
    argv: request.argv ?? [],
    intent: request.intent ?? "review",
  });
  return `req-${createHash("sha256").update(canonical).digest("hex").slice(0, 32)}`;
}

export function requestFields(request) {
  const result = {};
  for (const key of FIELDS) {
    result[key] = request[key];
  }
  return result;
}
