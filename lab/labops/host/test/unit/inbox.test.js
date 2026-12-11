import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import { InboxWatcher, listInbox, writeRequest } from "../../src/inbox.js";

function tempDirs() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "labops-inbox-"));
  return {
    root,
    inbox: path.join(root, "inbox"),
    archive: path.join(root, "archive"),
    rejected: path.join(root, "rejected"),
  };
}

test("writeRequest writes one atomic file and is idempotent", async () => {
  const dirs = tempDirs();
  const first = await writeRequest(dirs.inbox, { command: "dir", cwd: "D:\\x", user: "lzy" });
  const second = await writeRequest(dirs.inbox, { command: "dir", cwd: "D:\\x", user: "lzy" });
  assert.equal(first.created, true);
  assert.equal(second.created, false);
  const files = await listInbox(dirs.inbox);
  assert.equal(files.length, 1);
  const stored = JSON.parse(fs.readFileSync(files[0], "utf8"));
  assert.equal(stored.command, "dir");
  assert.ok(stored.id.startsWith("req-"));
});

test("writeRequest rejects a conflicting body for the same id", async () => {
  const dirs = tempDirs();
  await writeRequest(dirs.inbox, { id: "req-1", command: "dir" });
  await assert.rejects(() => writeRequest(dirs.inbox, { id: "req-1", command: "whoami" }));
});

test("watcher archives successful requests and rejects invalid ones", async () => {
  const dirs = tempDirs();
  const seen = [];
  const errors = [];
  const watcher = new InboxWatcher({
    inboxDir: dirs.inbox,
    archiveDir: dirs.archive,
    rejectedDir: dirs.rejected,
    intervalMs: 10000,
    onRequest: async (request) => {
      seen.push(request.id);
    },
    onError: (error) => errors.push(error.message),
    maxAttempts: 1,
  });
  await writeRequest(dirs.inbox, { id: "req-good", command: "dir" });
  fs.writeFileSync(path.join(dirs.inbox, "bad.json"), "{not json", "utf8");
  await watcher.tick();
  assert.deepEqual(seen, ["req-good"]);
  assert.deepEqual(await listInbox(dirs.inbox), []);
  assert.equal(fs.readdirSync(dirs.archive).length, 1);
  assert.equal(fs.readdirSync(dirs.rejected).length, 1);
  assert.ok(errors.some((message) => message.includes("bad.json")));
});

test("watcher retries transient failures and eventually rejects", async () => {
  const dirs = tempDirs();
  let attempts = 0;
  const watcher = new InboxWatcher({
    inboxDir: dirs.inbox,
    archiveDir: dirs.archive,
    rejectedDir: dirs.rejected,
    intervalMs: 10000,
    onRequest: async () => {
      attempts += 1;
      throw new Error("harness busy");
    },
    onError: () => {},
    maxAttempts: 2,
  });
  await writeRequest(dirs.inbox, { id: "req-retry", command: "dir" });
  await watcher.tick();
  await watcher.tick();
  assert.equal(attempts, 2);
  assert.equal(fs.readdirSync(dirs.rejected).length, 1);
});
