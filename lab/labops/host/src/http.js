import fsp from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { createAuth, parseCookies, serializeCookie, tokenMatches } from "./auth.js";
import { isLoopback, parseModelRef } from "./config.js";
import { writeRequest } from "./inbox.js";
import { callLabd } from "./labd.js";
import { redactCommand } from "./redact.js";
import { validateSetup, writeRuntime } from "./setup.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PUBLIC_DIR = path.resolve(HERE, "..", "public");
const STATIC = new Map([
  ["/", "index.html"],
  ["/index.html", "index.html"],
  ["/app.js", "app.js"],
  ["/style.css", "style.css"],
  ["/theme.js", "theme.js"],
  ["/favicon.svg", "favicon.svg"],
  ["/favicon.ico", "favicon.ico"],
  ["/login", "login.html"],
  ["/login.html", "login.html"],
  ["/login.js", "login.js"],
  ["/setup", "setup.html"],
  ["/setup.html", "setup.html"],
  ["/setup.js", "setup.js"],
]);
const PUBLIC_STATIC = new Set(["/login", "/login.html", "/login.js", "/setup", "/setup.html", "/setup.js", "/style.css", "/theme.js", "/favicon.svg", "/favicon.ico"]);
const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon",
};
const SECURITY_HEADERS = {
  "Content-Security-Policy":
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
};

function cap(text, limit = 4000) {
  const value = typeof text === "string" ? text : String(text ?? "");
  return value.length > limit ? `${value.slice(0, limit)}…<truncated>` : value;
}

function textFromContent(content) {
  if (typeof content === "string") {
    return content;
  }
  if (!Array.isArray(content)) {
    return "";
  }
  return content
    .map((block) => {
      if (!block || typeof block !== "object") {
        return "";
      }
      switch (block.type) {
        case "text":
          return block.text ?? "";
        case "toolCall":
          return `[tool] ${block.name} ${JSON.stringify(block.arguments ?? {})}`;
        case "image":
          return "[image]";
        case "thinking":
          return "";
        default:
          return "";
      }
    })
    .filter(Boolean)
    .join("\n");
}

export function mapEntry(entry) {
  return {
    id: entry.id,
    kind: entry.kind,
    head: entry.head ?? null,
    by_task_id: entry.byTaskId ?? null,
    messages: (entry.model ?? [])
      .filter((message) => message.role !== "system")
      .map((message) => ({
        role: message.role,
        text: cap(textFromContent(message.content)),
      })),
  };
}

export function mapDecision(row) {
  const detail = row.detail ?? {};
  const request = detail.request ?? {};
  const decision = detail.decision ?? {};
  return {
    seq: row.seq,
    ts: row.ts,
    request_id: row.request_id,
    user: request.user ?? "",
    command: redactCommand(request.command ?? row.target ?? ""),
    cwd: redactCommand(request.cwd ?? "", 300),
    tier: decision.tier ?? "",
    decision: decision.decision ?? row.decision,
    confidence: decision.confidence ?? 0,
    source: decision.source ?? "",
    reasons: decision.reasons ?? [],
    result: row.result,
    error: detail.error ?? null,
  };
}

function encodeCursor(cursor) {
  if (!cursor) {
    return null;
  }
  return Buffer.from(JSON.stringify(cursor), "utf8").toString("base64url");
}

function decodeCursor(raw) {
  if (!raw) {
    return undefined;
  }
  try {
    return JSON.parse(Buffer.from(String(raw), "base64url").toString("utf8"));
  } catch {
    return undefined;
  }
}

async function readJsonBody(req, limit = 64 * 1024) {
  const chunks = [];
  let total = 0;
  for await (const chunk of req) {
    total += chunk.length;
    if (total > limit) {
      throw new Error("body too large");
    }
    chunks.push(chunk);
  }
  const text = Buffer.concat(chunks).toString("utf8");
  if (!text.trim()) {
    return {};
  }
  return JSON.parse(text);
}

function sendJson(res, status, value, extraHeaders = {}) {
  const body = JSON.stringify(value);
  res.writeHead(status, {
    ...SECURITY_HEADERS,
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    ...extraHeaders,
  });
  res.end(body);
}

function sendText(res, status, text, contentType = "text/plain; charset=utf-8") {
  res.writeHead(status, {
    ...SECURITY_HEADERS,
    "Content-Type": contentType,
    "Cache-Control": "no-store",
  });
  res.end(text);
}

async function serveStatic(res, pathname, method) {
  const file = path.join(PUBLIC_DIR, STATIC.get(pathname));
  const body = await fsp.readFile(file);
  res.writeHead(200, {
    ...SECURITY_HEADERS,
    "Content-Type": MIME[path.extname(file)] || "application/octet-stream",
    "Cache-Control": "no-cache",
  });
  res.end(method === "HEAD" ? undefined : body);
}

export function mapJob(job) {
  return {
    id: job.id,
    kind: job.kind,
    state: job.state,
    uid: job.uid,
    origin: job.origin || "",
    request_id: job.request_id || "",
    requested_by: job.requested_by || "",
    cwd: redactCommand(job.cwd || "", 300),
    class: job.class,
    submitted_at: job.submitted_at,
    started_at: job.started_at,
    ended_at: job.ended_at,
    exit_code: job.exit_code,
    error: job.error || null,
    snapshot: job.snapshot || null,
  };
}

async function readSnapshots(cfg) {
  const dir = cfg.snapshotsDir;
  if (!dir) {
    return [];
  }
  let entries;
  try {
    entries = await fsp.readdir(dir, { withFileTypes: true });
  } catch (error) {
    if (error.code === "ENOENT") {
      return [];
    }
    throw error;
  }
  const items = [];
  for (const entry of entries.filter((item) => item.isDirectory()).slice(0, 200)) {
    try {
      const text = await fsp.readFile(path.join(dir, entry.name, "manifest.json"), "utf8");
      const manifest = JSON.parse(text.replace(/^\uFEFF/, ""));
      items.push({
        job_id: manifest.job_id || entry.name,
        cwd: manifest.cwd || "",
        created: manifest.created || "",
        auto_rollback: Boolean(manifest.auto_rollback),
        paths: Array.isArray(manifest.paths) ? manifest.paths : [],
      });
    } catch {
      // Ignore incomplete/foreign directories.
    }
  }
  items.sort((a, b) => String(b.created).localeCompare(String(a.created)));
  return items.slice(0, 100);
}

/**
 * Cached labd overview for the KPI strip. `status` goes through ssh, so a
 * dashboard refresh must not spawn one SSH process per browser tab per poll.
 */
export function createOverviewReader(labdCall, ttlMs = 5000) {
  let cache = { at: 0, value: null };
  return async function readOverview() {
    const now = Date.now();
    if (cache.value && now - cache.at < ttlMs) {
      return { ...cache.value, stale: false };
    }
    try {
      const data = await labdCall("status", {});
      const value = {
        queue: Number(data.queue) || 0,
        running: Number(data.running) || 0,
        disk: data.disk || null,
        workers: Array.isArray(data.workers) ? data.workers.length : 0,
        capacity: data.capacity || null,
        updated_at: new Date().toISOString(),
      };
      cache = { at: now, value };
      return { ...value, stale: false };
    } catch (error) {
      if (cache.value) {
        return { ...cache.value, stale: true, error: String(error?.message || error) };
      }
      throw error;
    }
  };
}

export function createLabopsServer({
  cfg,
  harness,
  root,
  context,
  live,
  audit,
  version,
  startedAt,
  auth = createAuth(cfg),
  labdCall = (method, params) => callLabd(cfg, method, params),
  onSetup = async () => {},
}) {
  const readOverview = createOverviewReader(labdCall);
  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url || "/", `http://${req.headers.host || "127.0.0.1"}`);
      const cookies = parseCookies(req.headers.cookie);
      const sessionId = cookies.labops_session;
      const session = auth.sessions.get(sessionId);
      req.session = session;
      req.sessionId = sessionId;

      if (req.method === "GET" && url.pathname === "/api/setup/status") {
        handleSetupStatus(url, res);
        return;
      }
      if (req.method === "POST" && url.pathname === "/api/setup") {
        await handleSetup(req, res);
        return;
      }
      if (req.method === "POST" && url.pathname === "/api/login") {
        await handleLogin(req, res);
        return;
      }
      if (req.method === "POST" && url.pathname === "/api/logout") {
        handleLogout(req, res, sessionId);
        return;
      }

      if (STATIC.has(url.pathname) && PUBLIC_STATIC.has(url.pathname)) {
        if (req.method !== "GET" && req.method !== "HEAD") {
          sendJson(res, 405, { ok: false, error: "method not allowed" });
          return;
        }
        await serveStatic(res, url.pathname, req.method);
        return;
      }

      if (!session) {
        if (url.pathname.startsWith("/api/")) {
          sendJson(res, 401, { ok: false, error: "authentication required" });
        } else if (url.pathname === "/" || url.pathname === "/index.html") {
          res.writeHead(302, { Location: "/login", ...SECURITY_HEADERS });
          res.end();
        } else {
          sendJson(res, 401, { ok: false, error: "authentication required" });
        }
        return;
      }

      if (req.method === "POST" && url.pathname === "/api/requests") {
        await handleRequestSubmit(req, res);
        return;
      }
      if (req.method !== "GET" && req.method !== "HEAD") {
        sendJson(res, 405, { ok: false, error: "read-only: method not allowed" });
        return;
      }

      if (await route(url, req, res)) {
        return;
      }
      sendJson(res, 404, { ok: false, error: "not found" });
    } catch (error) {
      sendJson(res, 500, { ok: false, error: String(error?.message || error) });
    }
  });

  function setupTokenValid(provided) {
    return Boolean(cfg.setupToken) && !cfg.setupConsumed && tokenMatches(cfg.setupToken, provided);
  }

  function handleSetupStatus(url, res) {
    const provided = url.searchParams.get("token") || "";
    if (!setupTokenValid(provided)) {
      sendJson(res, 403, { ok: false, error: "setup token invalid or already used" });
      return;
    }
    sendJson(res, 200, {
      ok: true,
      model: cfg.model ? `${cfg.model.provider}/${cfg.model.modelId}` : "",
      provider_base_url: cfg.providerBaseUrl,
      reviewer_model: cfg.reviewer?.model || "",
    });
  }

  async function handleSetup(req, res) {
    let body;
    try {
      body = await readJsonBody(req, 16 * 1024);
    } catch {
      sendJson(res, 400, { ok: false, error: "invalid body" });
      return;
    }
    if (!setupTokenValid(body.token)) {
      sendJson(res, 403, { ok: false, error: "setup token invalid or already used" });
      return;
    }
    let values;
    try {
      values = validateSetup(body);
      const model = parseModelRef(values.model);
      writeRuntime(cfg.runtimePath, {
        provider_base_url: values.baseUrl,
        model: values.model,
        provider_api_key: values.apiKey,
        reviewer_url: values.baseUrl,
        reviewer_model: values.reviewerModel,
        reviewer_api_key: values.apiKey,
        setup_consumed: true,
        setup_at: new Date().toISOString(),
      });
      cfg.model = model;
      cfg.providerBaseUrl = values.baseUrl;
      cfg.providerBaseUrlExplicit = true;
      cfg.providerApiKey = values.apiKey;
      cfg.reviewer = {
        url: values.baseUrl,
        model: values.reviewerModel,
        apiKey: values.apiKey,
        timeoutSec: cfg.reviewer?.timeoutSec || 20,
        configured: true,
      };
      cfg.reviewerConfigured = true;
      cfg.setupConsumed = true;
    } catch (error) {
      sendJson(res, 400, { ok: false, error: String(error?.message || error) });
      return;
    }
    try {
      await onSetup(cfg);
    } catch (error) {
      sendJson(res, 500, { ok: false, error: `saved but reload failed: ${error.message}` });
      return;
    }
    const id = auth.sessions.create(auth.defaultUser);
    const session = auth.sessions.get(id);
    const cookie = serializeCookie("labops_session", id, {
      maxAgeSec: cfg.sessionTtlSec,
      httpOnly: true,
      sameSite: "Strict",
    });
    sendJson(
      res,
      200,
      { ok: true, model: `${cfg.model.provider}/${cfg.model.modelId}`, csrf: session.csrf, user: session.user },
      { "Set-Cookie": cookie },
    );
  }

  async function handleRequestSubmit(req, res) {
    const provided = req.headers["x-csrf-token"];
    if (!req.session || provided !== req.session.csrf) {
      sendJson(res, 403, { ok: false, error: "invalid csrf token" });
      return;
    }
    try {
      const body = await readJsonBody(req, 64 * 1024);
      // Attribution comes from the authenticated session, never the form body.
      const member = String(req.session.user || "").trim();
      if (!member) {
        sendJson(res, 401, { ok: false, error: "session has no member identity" });
        return;
      }
      const result = await writeRequest(path.join(cfg.stateDir, "inbox"), { ...body, user: member });
      try {
        await audit.append({
          action: "request.submit",
          request_id: result.request.id,
          target: redactCommand(result.request.command || ""),
          decision: "queued",
          result: result.created ? "created" : "duplicate",
          detail: {
            user: result.request.user,
            intent: result.request.intent,
            cwd: redactCommand(result.request.cwd || "", 300),
            source: "panel",
          },
        });
      } catch {
        // The request is already durable in the inbox; audit failure must not hide it.
      }
      sendJson(res, 200, {
        ok: true,
        created: result.created,
        request_id: result.request.id,
        user: result.request.user,
      });
    } catch (error) {
      sendJson(res, 400, { ok: false, error: String(error?.message || error) });
    }
  }

  async function handleLogin(req, res) {
    const key = req.socket.remoteAddress || "unknown";
    if (!auth.limiter.allow(key)) {
      sendJson(res, 429, { ok: false, error: "too many attempts" });
      return;
    }
    let token = "";
    try {
      const body = await readJsonBody(req, 4096);
      token = typeof body.token === "string" ? body.token : "";
    } catch {
      sendJson(res, 400, { ok: false, error: "invalid body" });
      return;
    }
    const identity = auth.findIdentity(token);
    if (!identity) {
      sendJson(res, 401, { ok: false, error: "invalid token" });
      return;
    }
    const id = auth.sessions.create(identity.name);
    const session = auth.sessions.get(id);
    const cookie = serializeCookie("labops_session", id, {
      maxAgeSec: cfg.sessionTtlSec,
      httpOnly: true,
      sameSite: "Strict",
    });
    sendJson(res, 200, { ok: true, csrf: session.csrf, user: identity.name }, { "Set-Cookie": cookie });
  }

  function handleLogout(req, res, sessionId) {
    if (sessionId) {
      auth.sessions.destroy(sessionId);
    }
    const cookie = serializeCookie("labops_session", "", { maxAgeSec: 0 });
    sendJson(res, 200, { ok: true }, { "Set-Cookie": cookie });
  }

  async function route(url, req, res) {
    const pathname = url.pathname;
    if (STATIC.has(pathname)) {
      await serveStatic(res, pathname, req.method);
      return true;
    }
    if (pathname === "/api/session") {
      sendJson(res, 200, {
        ok: true,
        authenticated: true,
        user: req.session.user || "",
        csrf: req.session.csrf,
        expires_at: new Date(req.session.expiresAt).toISOString(),
      });
      return true;
    }
    if (pathname === "/api/status") {
      sendJson(res, 200, {
        ok: true,
        version,
        mode: "controlled",
        executed: true,
        execution_enabled: true,
        user: req.session.user || "",
        uptime_sec: Math.round((Date.now() - startedAt) / 1000),
        conversation_id: String(root.id),
        model: `${cfg.model?.provider ?? ""}/${cfg.model?.modelId ?? ""}`,
        bind: cfg.uiBind,
        loopback_only: isLoopback(cfg.uiBind),
        reviewer_configured: cfg.reviewerConfigured,
        decisions: live.decisions.length,
        tasks: Object.keys(live.tasks?.tasks ?? {}).length,
      });
      return true;
    }
    if (pathname === "/api/overview") {
      try {
        sendJson(res, 200, { ok: true, overview: await readOverview() });
      } catch (error) {
        sendJson(res, 502, { ok: false, error: String(error?.message || error) });
      }
      return true;
    }
    if (pathname === "/api/entries") {
      const limit = Math.max(1, Math.min(200, Number.parseInt(url.searchParams.get("limit") || "50", 10) || 50));
      const cursor = decodeCursor(url.searchParams.get("cursor"));
      const page = await root.entries({ order: "descending" }, limit, cursor, context);
      sendJson(res, 200, {
        ok: true,
        items: page.items.map(mapEntry),
        next: encodeCursor(page.next),
      });
      return true;
    }
    if (pathname === "/api/tasks") {
      sendJson(res, 200, { ok: true, tasks: live.tasks ?? { tasks: {} }, rev: live.rev.tasks });
      return true;
    }
    if (pathname === "/api/decisions") {
      const after = Number.parseInt(url.searchParams.get("after") || "0", 10) || 0;
      const limit = Math.max(1, Math.min(500, Number.parseInt(url.searchParams.get("limit") || "200", 10) || 200));
      const rows = await audit.tail(after, limit);
      const items = rows.filter((row) => row.action === "gate.decision").map(mapDecision);
      sendJson(res, 200, { ok: true, items, rev: live.rev.decisions });
      return true;
    }
    if (pathname === "/api/usage") {
      const usage = await harness.usage(context);
      sendJson(res, 200, { ok: true, usage });
      return true;
    }
    if (pathname === "/api/jobs") {
      const limit = Math.max(1, Math.min(500, Number.parseInt(url.searchParams.get("limit") || "50", 10) || 50));
      const params = { limit };
      const state = url.searchParams.get("state");
      if (state) {
        params.state = state;
      }
      try {
        const data = await labdCall("job.list", params);
        sendJson(res, 200, { ok: true, jobs: (data.jobs || []).map(mapJob) });
      } catch (error) {
        sendJson(res, 502, { ok: false, error: String(error?.message || error) });
      }
      return true;
    }
    const jobLogs = /^\/api\/jobs\/([^/]+)\/logs$/.exec(pathname);
    if (jobLogs) {
      const jobId = decodeURIComponent(jobLogs[1]);
      const download = url.searchParams.get("download") === "1";
      const requestedTail = Number.parseInt(url.searchParams.get("tail") || "", 10);
      const tail = Math.max(
        1,
        Math.min(100000, Number.isFinite(requestedTail) && requestedTail > 0 ? requestedTail : download ? 100000 : 200),
      );
      try {
        const data = await labdCall("job.logs", { job_id: jobId, tail });
        const lines = data.lines || [];
        if (download) {
          const name = /^[A-Za-z0-9._-]{1,80}$/.test(jobId) ? jobId : "job";
          const body = `${lines.join("\n")}\n`;
          res.writeHead(200, {
            ...SECURITY_HEADERS,
            "Content-Type": "text/plain; charset=utf-8",
            "Content-Disposition": `attachment; filename="${name}.log"`,
            "Cache-Control": "no-store",
          });
          res.end(body);
          return true;
        }
        sendJson(res, 200, {
          ok: true,
          job_id: jobId,
          lines,
          truncated: Boolean(data.truncated),
        });
      } catch (error) {
        sendJson(res, 502, { ok: false, error: String(error?.message || error) });
      }
      return true;
    }
    if (pathname === "/api/snapshots") {
      sendJson(res, 200, { ok: true, items: await readSnapshots(cfg) });
      return true;
    }
    const stream = /^\/api\/stream\/(transcript|tasks|decisions)$/.exec(pathname);
    if (stream) {
      const kind = stream[1];
      res.writeHead(200, {
        ...SECURITY_HEADERS,
        "Content-Type": "text/event-stream; charset=utf-8",
        "Cache-Control": "no-cache, no-transform",
        Connection: "keep-alive",
        "X-Accel-Buffering": "no",
      });
      res.write(": connected\n\n");
      const sendRev = (rev) => {
        res.write(`event: update\ndata: ${JSON.stringify({ kind, rev })}\n\n`);
      };
      sendRev(live.rev[kind]);
      const unsubscribe = live.subscribe(kind, sendRev);
      const heartbeat = setInterval(() => res.write(": ping\n\n"), 15000);
      heartbeat.unref?.();
      const cleanup = () => {
        clearInterval(heartbeat);
        unsubscribe();
      };
      req.on("close", cleanup);
      return true;
    }
    return false;
  }

  return server;
}
