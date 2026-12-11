import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import { AuditLog } from "../../src/audit.js";

function tempDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "labops-audit-"));
}

test("audit appends a verifiable hash chain", async () => {
  const dir = tempDir();
  const log = await AuditLog.open(path.join(dir, "decisions.jsonl"));
  await log.append({ action: "gate.decision", request_id: "r1", target: "dir", decision: "allow", result: "ok" });
  await log.append({ action: "gate.decision", request_id: "r2", target: "whoami", decision: "deny", result: "ok" });
  const rows = await log.tail(0, 10);
  assert.equal(rows.length, 2);
  assert.equal(rows[1].prev_hash, rows[0].hash);
  const verified = await log.verify();
  assert.deepEqual(verified, { ok: true, checked: 2, first_bad: null });
  assert.deepEqual((await log.tail(1, 10)).map((row) => row.request_id), ["r2"]);
});

test("audit reopens from the last row and continues the chain", async () => {
  const dir = tempDir();
  const file = path.join(dir, "decisions.jsonl");
  const first = await AuditLog.open(file);
  await first.append({ action: "gate.decision", request_id: "r1", target: "dir", decision: "allow" });
  const second = await AuditLog.open(file);
  await second.append({ action: "gate.decision", request_id: "r2", target: "dir", decision: "allow" });
  const rows = await second.tail(0, 10);
  assert.equal(rows.length, 2);
  assert.equal(rows[1].seq, 2);
  assert.equal((await second.verify()).ok, true);
});

test("verify reports a tampered row", async () => {
  const dir = tempDir();
  const file = path.join(dir, "decisions.jsonl");
  const log = await AuditLog.open(file);
  await log.append({ action: "gate.decision", request_id: "r1", target: "dir", decision: "allow" });
  await log.append({ action: "gate.decision", request_id: "r2", target: "dir", decision: "deny" });
  const lines = fs.readFileSync(file, "utf8").split(/\r?\n/).filter(Boolean);
  const row = JSON.parse(lines[0]);
  row.decision = "deny";
  lines[0] = JSON.stringify(row);
  fs.writeFileSync(file, `${lines.join("\n")}\n`);
  const verified = await log.verify();
  assert.equal(verified.ok, false);
  assert.equal(verified.first_bad, 1);
});
