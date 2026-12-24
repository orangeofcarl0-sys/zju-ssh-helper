import { createHash, randomBytes, timingSafeEqual } from "node:crypto";

/** Constant-time token comparison (hashing equalizes lengths). */
export function tokenMatches(expected, provided) {
  if (typeof expected !== "string" || expected.length === 0) {
    return false;
  }
  const a = createHash("sha256").update(expected, "utf8").digest();
  const b = createHash("sha256").update(String(provided ?? ""), "utf8").digest();
  return timingSafeEqual(a, b);
}

export function newSessionId() {
  return randomBytes(32).toString("base64url");
}

export function newCsrfToken() {
  return randomBytes(24).toString("base64url");
}

/** Parse a Cookie header into a plain object (last value wins). */
export function parseCookies(header) {
  const out = {};
  if (!header) {
    return out;
  }
  for (const part of String(header).split(";")) {
    const index = part.indexOf("=");
    if (index <= 0) {
      continue;
    }
    const name = part.slice(0, index).trim();
    const value = part.slice(index + 1).trim();
    if (!name) {
      continue;
    }
    try {
      out[name] = decodeURIComponent(value);
    } catch {
      out[name] = value;
    }
  }
  return out;
}

export function serializeCookie(name, value, options = {}) {
  const parts = [`${name}=${encodeURIComponent(value)}`];
  parts.push(`Path=${options.path || "/"}`);
  if (options.maxAgeSec !== undefined) {
    parts.push(`Max-Age=${Math.max(0, Math.floor(options.maxAgeSec))}`);
  }
  if (options.httpOnly !== false) {
    parts.push("HttpOnly");
  }
  parts.push(`SameSite=${options.sameSite || "Strict"}`);
  if (options.secure) {
    parts.push("Secure");
  }
  return parts.join("; ");
}

/** In-memory session store; sessions die with the host process. */
export class SessionStore {
  constructor({ ttlMs = 8 * 60 * 60 * 1000, maxSessions = 32, now = Date.now } = {}) {
    this.ttlMs = ttlMs;
    this.maxSessions = maxSessions;
    this.now = now;
    this.sessions = new Map();
  }

  create(user = "") {
    this.prune();
    if (this.sessions.size >= this.maxSessions) {
      const oldest = [...this.sessions.entries()].sort((a, b) => a[1].expiresAt - b[1].expiresAt)[0];
      if (oldest) {
        this.sessions.delete(oldest[0]);
      }
    }
    const id = newSessionId();
    const created = this.now();
    this.sessions.set(id, {
      createdAt: created,
      expiresAt: created + this.ttlMs,
      csrf: newCsrfToken(),
      user: String(user || ""),
    });
    return id;
  }

  get(id) {
    if (!id) {
      return null;
    }
    this.prune();
    const session = this.sessions.get(id);
    if (!session) {
      return null;
    }
    return session;
  }

  destroy(id) {
    if (id) {
      this.sessions.delete(id);
    }
  }

  prune() {
    const now = this.now();
    for (const [id, session] of this.sessions) {
      if (session.expiresAt <= now) {
        this.sessions.delete(id);
      }
    }
  }
}

/** Sliding-window login limiter keyed by client address. */
export class LoginLimiter {
  constructor({ limit = 5, windowMs = 60_000, now = Date.now } = {}) {
    this.limit = limit;
    this.windowMs = windowMs;
    this.now = now;
    this.entries = new Map();
  }

  allow(key) {
    const now = this.now();
    const entry = this.entries.get(key);
    if (!entry || entry.resetAt <= now) {
      this.entries.set(key, { count: 1, resetAt: now + this.windowMs });
      return true;
    }
    if (entry.count >= this.limit) {
      return false;
    }
    entry.count += 1;
    return true;
  }
}

/**
 * Build token -> member identities for the panel. `ui_token` is the legacy
 * single-token operator login (default name `ui_user`, "admin"); `ui_users`
 * maps additional member names to their own tokens. Identity is for attribution
 * only — every authenticated session has the same panel rights.
 */
export function createAuth(cfg, options = {}) {
  const identities = [];
  if (cfg.uiToken) {
    identities.push({ name: String(cfg.uiUser || "admin").trim() || "admin", token: String(cfg.uiToken) });
  }
  for (const [name, token] of Object.entries(cfg.uiUsers || {})) {
    if (token) {
      identities.push({ name, token: String(token) });
    }
  }
  return {
    token: cfg.uiToken || "",
    defaultUser: identities[0]?.name || String(cfg.uiUser || "admin").trim() || "admin",
    identities,
    findIdentity(provided) {
      let matched = null;
      for (const identity of identities) {
        if (tokenMatches(identity.token, provided)) {
          matched = identity;
        }
      }
      return matched;
    },
    sessions: new SessionStore({
      ttlMs: (cfg.sessionTtlSec || 8 * 3600) * 1000,
      maxSessions: options.maxSessions,
      now: options.now,
    }),
    limiter: new LoginLimiter({ now: options.now }),
  };
}
