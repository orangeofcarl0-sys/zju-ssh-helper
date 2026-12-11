import assert from "node:assert/strict";
import test from "node:test";

import { createOverviewReader, mapDecision, mapEntry } from "../../src/http.js";
import { redactCommand } from "../../src/redact.js";

test("redactCommand hides common secrets", () => {
  assert.equal(redactCommand("curl -H 'Authorization: Bearer abc.def'"), "curl -H 'Authorization: Bearer <redacted>'");
  assert.equal(redactCommand("tool --password=hunter2"), "tool --password=<redacted>");
  assert.equal(redactCommand("set TOKEN=abc123"), "set TOKEN=<redacted>");
  assert.equal(redactCommand("key sk-abcdefghijklmnopqrst"), "key <redacted-key>");
  assert.match(redactCommand("x".repeat(50), 10), /<truncated>/);
});

test("mapDecision exposes a redacted command only", () => {
  const row = {
    seq: 1,
    ts: "2026-12-08T00:00:00Z",
    action: "gate.decision",
    request_id: "req-1",
    target: "raw",
    decision: "deny",
    result: "ok",
    detail: {
      request: { user: "lzy", command: "login --password=hunter2", cwd: "D:\\lab-data\\lzy" },
      decision: { tier: "T3", decision: "deny", confidence: 1, reasons: ["hard deny"], source: "hard_deny" },
    },
  };
  const mapped = mapDecision(row);
  assert.equal(mapped.command, "login --password=<redacted>");
  assert.equal(mapped.tier, "T3");
  assert.equal(mapped.decision, "deny");
  assert.equal(mapped.request_id, "req-1");
});

test("mapEntry extracts text from model messages", () => {
  const mapped = mapEntry({
    id: 3,
    kind: "pi.assistant",
    model: [
      { role: "assistant", content: [{ type: "text", text: "hello" }] },
      { role: "assistant", content: [{ type: "toolCall", name: "labops_gate", arguments: { command: "dir" } }] },
    ],
  });
  assert.equal(mapped.id, 3);
  assert.equal(mapped.messages[0].text, "hello");
  assert.match(mapped.messages[1].text, /\[tool\] labops_gate/);
});

test("createOverviewReader caches labd status", async () => {
  let calls = 0;
  const readOverview = createOverviewReader(async () => {
    calls += 1;
    return {
      queue: 2,
      running: 1,
      disk: { total_gb: 100, free_gb: 20, percent: 80 },
      workers: [{ id: "w1" }],
      capacity: { cpu_slots: 4 },
    };
  }, 60_000);
  const first = await readOverview();
  const second = await readOverview();
  assert.equal(calls, 1);
  assert.equal(first.queue, 2);
  assert.equal(second.queue, 2);
  assert.equal(second.stale, false);
  assert.equal(second.workers, 1);
});

test("createOverviewReader serves stale cache when labd fails", async () => {
  let calls = 0;
  const readOverview = createOverviewReader(async () => {
    calls += 1;
    if (calls === 1) {
      return { queue: 3, running: 0, disk: { free_gb: 10, percent: 90, total_gb: 100 } };
    }
    throw new Error("ssh down");
  }, 0);
  await readOverview();
  const stale = await readOverview();
  assert.equal(stale.queue, 3);
  assert.equal(stale.stale, true);
  assert.match(stale.error, /ssh down/);
});
