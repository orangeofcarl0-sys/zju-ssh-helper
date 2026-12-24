import assert from "node:assert/strict";
import test from "node:test";

import {
  LoginLimiter,
  SessionStore,
  createAuth,
  parseCookies,
  serializeCookie,
  tokenMatches,
} from "../../src/auth.js";

test("tokenMatches is exact and rejects empty tokens", () => {
  assert.equal(tokenMatches("abc", "abc"), true);
  assert.equal(tokenMatches("abc", "abd"), false);
  assert.equal(tokenMatches("abc", ""), false);
  assert.equal(tokenMatches("", ""), false);
});

test("parseCookies decodes values", () => {
  assert.deepEqual(parseCookies("a=1; b=hello%20world"), { a: "1", b: "hello world" });
  assert.deepEqual(parseCookies(""), {});
});

test("serializeCookie sets HttpOnly and SameSite", () => {
  const cookie = serializeCookie("labops_session", "abc", { maxAgeSec: 60 });
  assert.match(cookie, /^labops_session=abc/);
  assert.match(cookie, /HttpOnly/);
  assert.match(cookie, /SameSite=Strict/);
  assert.match(cookie, /Max-Age=60/);
});

test("SessionStore creates, expires, and caps sessions", () => {
  let now = 1000;
  const store = new SessionStore({ ttlMs: 100, maxSessions: 2, now: () => now });
  const first = store.create();
  assert.ok(store.get(first));
  now = 1200;
  assert.equal(store.get(first), null);

  const a = store.create();
  const b = store.create();
  const c = store.create();
  assert.equal(store.get(a), null);
  assert.ok(store.get(b));
  assert.ok(store.get(c));
  store.destroy(c);
  assert.equal(store.get(c), null);
});

test("LoginLimiter blocks after the limit", () => {
  let now = 0;
  const limiter = new LoginLimiter({ limit: 2, windowMs: 1000, now: () => now });
  assert.equal(limiter.allow("ip"), true);
  assert.equal(limiter.allow("ip"), true);
  assert.equal(limiter.allow("ip"), false);
  now = 1001;
  assert.equal(limiter.allow("ip"), true);
});

test("createAuth maps legacy and member tokens to attribution identities", () => {
  const token = "a".repeat(32);
  const memberToken = "b".repeat(32);
  const auth = createAuth({
    uiToken: token,
    uiUser: "admin",
    uiUsers: { lzy: memberToken },
  });
  assert.equal(auth.findIdentity(token).name, "admin");
  assert.equal(auth.findIdentity(memberToken).name, "lzy");
  assert.equal(auth.findIdentity("wrong"), null);
  assert.equal(auth.defaultUser, "admin");

  const sessionId = auth.sessions.create("lzy");
  assert.equal(auth.sessions.get(sessionId).user, "lzy");
});
