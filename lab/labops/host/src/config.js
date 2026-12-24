import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

export class ConfigError extends Error {}

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_REPO = path.resolve(HERE, "..", "..", "..", "..");

/** Expand %NAME% using the given environment; leave unknown names intact. */
export function expandEnv(value, env = process.env) {
  if (typeof value !== "string") {
    return value;
  }
  return value.replace(/%([^%]+)%/g, (match, name) => env[name] ?? match);
}

function parseInteger(raw, name, { min = 1, max = Number.MAX_SAFE_INTEGER } = {}) {
  const value = Number.parseInt(String(raw), 10);
  if (!Number.isInteger(value) || value < min || value > max) {
    throw new ConfigError(`${name} 必须是 ${min}..${max} 的整数，实际 ${JSON.stringify(raw)}`);
  }
  return value;
}

function resolvePath(raw, name, base = DEFAULT_REPO) {
  const expanded = expandEnv(raw);
  const resolved = path.isAbsolute(expanded) ? path.normalize(expanded) : path.resolve(base, expanded);
  if (/%[^%]+%/.test(resolved)) {
    throw new ConfigError(`${name} 含未展开的环境变量：${resolved}`);
  }
  return resolved;
}

/** Parse `provider/model-id`; the first slash separates them. */
export function parseModelRef(raw) {
  const value = String(raw ?? "").trim();
  const slash = value.indexOf("/");
  if (slash <= 0 || slash === value.length - 1) {
    throw new ConfigError("LABOPS_AGENT_MODEL 必须是 provider/model-id");
  }
  return { provider: value.slice(0, slash), modelId: value.slice(slash + 1) };
}

const UI_USER_RE = /^[A-Za-z0-9._-]{1,64}$/;

/** Parse optional `ui_users` ({member: token}); tokens are attribution, not roles. */
export function parseUiUsers(raw) {
  if (raw === undefined || raw === null || raw === "") {
    return {};
  }
  let data = raw;
  if (typeof raw === "string") {
    try {
      data = JSON.parse(raw);
    } catch (error) {
      throw new ConfigError(`LABOPS_UI_USERS 不是合法 JSON：${error.message}`);
    }
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new ConfigError("ui_users 必须是 {成员名: 令牌} 对象");
  }
  const users = {};
  for (const [name, rawToken] of Object.entries(data)) {
    if (!UI_USER_RE.test(name)) {
      throw new ConfigError(`ui_users 成员名非法：${JSON.stringify(name)}`);
    }
    const token = typeof rawToken === "string" ? rawToken.trim() : "";
    if (token.length < 32) {
      throw new ConfigError(`ui_users[${name}] 令牌至少 32 字符`);
    }
    users[name] = token;
  }
  const seen = new Map();
  for (const [name, token] of Object.entries(users)) {
    if (seen.has(token)) {
      throw new ConfigError(`ui_users 令牌重复：${seen.get(token)} / ${name}`);
    }
    seen.set(token, name);
  }
  return users;
}

export function defaultStateDir(env = process.env) {
  if (env.ProgramData) {
    return path.join(env.ProgramData, "lab", "labops");
  }
  return path.join(os.homedir(), ".local", "state", "labops");
}

function readConfigFile(file) {
  try {
    const text = fs.readFileSync(file, "utf8").replace(/^﻿/, "");
    const data = JSON.parse(text);
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      throw new Error("config.json 必须是 JSON 对象");
    }
    return data;
  } catch (error) {
    if (error.code === "ENOENT") {
      return {};
    }
    throw new ConfigError(`读取 ${file} 失败：${error.message}`);
  }
}

/**
 * Load station-side config. `config.json` in the state dir provides non-secret
 * defaults; environment variables always win. A Windows scheduled task cannot
 * set per-account variables, so the installer writes this file and restricts
 * its ACL to the service account + Administrators.
 */
export function loadConfig(env = process.env) {
  const baseStateDir = resolvePath(env.LABOPS_STATE_DIR || defaultStateDir(env), "LABOPS_STATE_DIR");
  const configPath = env.LABOPS_CONFIG
    ? resolvePath(env.LABOPS_CONFIG, "LABOPS_CONFIG")
    : path.join(baseStateDir, "config.json");
  const file = readConfigFile(configPath);
  const runtimePath = path.join(baseStateDir, "runtime.json");
  const runtime = readConfigFile(runtimePath);
  // Precedence: environment > setup page runtime.json > installer config.json.
  const get = (envKey, fileKey, fallback) => {
    if (env[envKey] !== undefined) {
      return env[envKey];
    }
    if (runtime[fileKey] !== undefined) {
      return runtime[fileKey];
    }
    if (file[fileKey] !== undefined) {
      return file[fileKey];
    }
    return fallback;
  };

  const repoDir = resolvePath(get("LABOPS_REPO", "repo", DEFAULT_REPO), "LABOPS_REPO");
  const agentDir = resolvePath(
    get("LABOPS_AGENT_DIR", "agent_dir", path.join(repoDir, "lab", "labops", "agent")),
    "LABOPS_AGENT_DIR",
  );
  const labDir = path.join(repoDir, "lab");

  const modelRaw = String(get("LABOPS_AGENT_MODEL", "model", "")).trim();
  const model = modelRaw ? parseModelRef(modelRaw) : null;
  const reviewerUrl = String(get("LABOPS_REVIEWER_URL", "reviewer_url", "")).trim();
  const reviewerModel = String(get("LABOPS_REVIEWER_MODEL", "reviewer_model", "")).trim();
  const uiToken = String(get("LABOPS_UI_TOKEN", "ui_token", "")).trim();
  const uiUser = String(get("LABOPS_UI_USER", "ui_user", "admin")).trim() || "admin";
  const uiUsers = parseUiUsers(get("LABOPS_UI_USERS", "ui_users", ""));
  if (uiToken && uiToken.length < 32) {
    throw new ConfigError("ui_token 至少 32 字符");
  }
  if (uiToken && uiUsers[uiUser]) {
    throw new ConfigError(`ui_users 不能使用默认身份名 ${uiUser}`);
  }
  if (uiToken && uiToken.length >= 32 && Object.values(uiUsers).includes(uiToken)) {
    throw new ConfigError("ui_users 令牌不能与 ui_token 重复");
  }

  return {
    configPath,
    runtimePath,
    setupToken: String(get("LABOPS_SETUP_TOKEN", "setup_token", "")).trim(),
    setupConsumed: Boolean(runtime.setup_consumed),
    repoDir,
    labDir,
    agentDir,
    stateDir: baseStateDir,
    python: String(get("LABOPS_GATE_PYTHON", "gate_python", "python")),
    gateTimeoutMs:
      parseInteger(get("LABOPS_GATE_TIMEOUT", "gate_timeout", "30"), "LABOPS_GATE_TIMEOUT", {
        min: 1,
        max: 3600,
      }) * 1000,
    inboxPollMs: parseInteger(get("LABOPS_INBOX_POLL_MS", "inbox_poll_ms", "1000"), "LABOPS_INBOX_POLL_MS", {
      min: 100,
      max: 60000,
    }),
    uiBind: String(get("LABOPS_UI_BIND", "ui_bind", "127.0.0.1")).trim() || "127.0.0.1",
    uiPort: parseInteger(get("LABOPS_UI_PORT", "ui_port", "8765"), "LABOPS_UI_PORT", { min: 1, max: 65535 }),
    uiToken,
    uiUser,
    uiUsers,
    sessionTtlSec: parseInteger(
      get("LABOPS_UI_SESSION_TTL", "session_ttl", "28800"),
      "LABOPS_UI_SESSION_TTL",
      { min: 60, max: 7 * 24 * 3600 },
    ),
    model,
    thinkingLevel: String(get("LABOPS_AGENT_THINKING", "thinking", "medium")).trim() || "medium",
    providerBaseUrl: String(
      get("LABOPS_PROVIDER_BASE_URL", "provider_base_url", "http://127.0.0.1:11434/v1"),
    ).trim(),
    providerBaseUrlExplicit:
      env.LABOPS_PROVIDER_BASE_URL !== undefined ||
      runtime.provider_base_url !== undefined ||
      file.provider_base_url !== undefined,
    providerApiKey: String(get("LABOPS_PROVIDER_API_KEY", "provider_api_key", "")).trim(),
    contextWindow: parseInteger(
      get("LABOPS_AGENT_CONTEXT_WINDOW", "context_window", "128000"),
      "LABOPS_AGENT_CONTEXT_WINDOW",
      { min: 1024 },
    ),
    maxTokens: parseInteger(get("LABOPS_AGENT_MAX_TOKENS", "max_tokens", "8192"), "LABOPS_AGENT_MAX_TOKENS", {
      min: 256,
    }),
    snapshotsDir: resolvePath(
      get("LABOPS_SNAPSHOTS_DIR", "snapshots_dir", path.join(env.ProgramData || path.dirname(baseStateDir), "lab", "snapshots")),
      "LABOPS_SNAPSHOTS_DIR",
    ),
    snapshotMaxBytes: parseInteger(
      get("LABOPS_SNAPSHOT_MAX_BYTES", "snapshot_max_bytes", String(1024 * 1024 * 1024)),
      "LABOPS_SNAPSHOT_MAX_BYTES",
      { min: 1024 * 1024, max: 5 * 1024 * 1024 * 1024 },
    ),
    labd: {
      host: String(get("LABOPS_LABD_HOST", "labd_host", "127.0.0.1")).trim(),
      port: parseInteger(get("LABOPS_LABD_PORT", "labd_port", "2222"), "LABOPS_LABD_PORT", {
        min: 1,
        max: 65535,
      }),
      user: String(get("LABOPS_LABD_USER", "labd_user", "labops")).trim(),
      keyPath: resolvePath(
        get("LABOPS_LABD_KEY", "labd_key", path.join(baseStateDir, "ssh", "labops_ed25519")),
        "LABOPS_LABD_KEY",
      ),
      knownHosts: resolvePath(
        get("LABOPS_LABD_KNOWN_HOSTS", "labd_known_hosts", path.join(baseStateDir, "ssh", "known_hosts")),
        "LABOPS_LABD_KNOWN_HOSTS",
      ),
      timeoutMs:
        parseInteger(get("LABOPS_LABD_TIMEOUT", "labd_timeout", "30"), "LABOPS_LABD_TIMEOUT", {
          min: 1,
          max: 600,
        }) * 1000,
      sshExe: String(
        get(
          "LABOPS_SSH",
          "ssh_exe",
          path.join(env.WINDIR || "C:\Windows", "System32", "OpenSSH", "ssh.exe"),
        ),
      ),
    },
    reviewer: {
      url: reviewerUrl,
      model: reviewerModel,
      apiKey: String(get("LABOPS_REVIEWER_API_KEY", "reviewer_api_key", "")).trim(),
      timeoutSec: parseInteger(
        get("LABOPS_REVIEWER_TIMEOUT", "reviewer_timeout", "20"),
        "LABOPS_REVIEWER_TIMEOUT",
        { min: 1, max: 600 },
      ),
      configured: Boolean(reviewerUrl && reviewerModel),
    },
    reviewerConfigured: Boolean(reviewerUrl && reviewerModel),
  };
}

export function ensureStateDirs(cfg) {
  const dirs = {
    stateDir: cfg.stateDir,
    inboxDir: path.join(cfg.stateDir, "inbox"),
    archiveDir: path.join(cfg.stateDir, "archive"),
    rejectedDir: path.join(cfg.stateDir, "rejected"),
    auditDir: path.join(cfg.stateDir, "audit"),
  };
  for (const dir of Object.values(dirs)) {
    fs.mkdirSync(dir, { recursive: true });
  }
  return dirs;
}

export function isLoopback(bind) {
  return bind === "127.0.0.1" || bind === "::1" || bind === "localhost";
}
