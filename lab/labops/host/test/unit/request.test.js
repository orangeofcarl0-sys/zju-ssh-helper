import assert from "node:assert/strict";
import test from "node:test";

import { normalizeRequest, requestIdFor, RequestError } from "../../src/request.js";

test("normalizeRequest keeps known fields and defaults", () => {
  const request = normalizeRequest({ command: "dir", cwd: "D:\\lab-data\\lzy" });
  assert.equal(request.user, "");
  assert.equal(request.source, "");
  assert.equal(request.intent, "review");
  assert.deepEqual(request.argv, []);
  assert.ok(request.id.startsWith("req-"));
});

test("execute intent is explicit and changes the request id", () => {
  const review = normalizeRequest({ command: "whoami.exe", argv: ["C:\\Windows\\System32\\whoami.exe"] });
  const execute = normalizeRequest({
    command: "whoami.exe",
    argv: ["C:\\Windows\\System32\\whoami.exe"],
    intent: "execute",
  });
  assert.equal(execute.intent, "execute");
  assert.notEqual(review.id, execute.id);
  assert.throws(() => normalizeRequest({ command: "dir", intent: "run" }), RequestError);
});

test("request id is stable for the same canonical request", () => {
  const a = requestIdFor({ command: "dir", cwd: "D:\\x", user: "lzy" });
  const b = requestIdFor({ cwd: "D:\\x", command: "dir", user: "lzy", argv: [] });
  assert.equal(a, b);
});

test("explicit id wins", () => {
  const request = normalizeRequest({ id: "req-1", command: "dir" });
  assert.equal(request.id, "req-1");
});

test("rejects missing command and non-string argv", () => {
  assert.throws(() => normalizeRequest({ command: "  " }), RequestError);
  assert.throws(() => normalizeRequest({ command: "dir", argv: [1] }), RequestError);
  assert.throws(() => normalizeRequest(null), RequestError);
});
