import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import { failClosed, runGate, validateDecision } from "../../src/gate.js";

const cfg = { python: "python", repoDir: process.cwd(), gateTimeoutMs: 1000 };

function line(value) {
  return `${JSON.stringify(value)}\n`;
}

test("validateDecision normalizes a valid decision and forces shadow", () => {
  const decision = validateDecision({
    tier: "T2",
    decision: "queue",
    reasons: ["install"],
    source: "classifier",
    confidence: 1,
    shadow: true,
    executed: false,
  });
  assert.equal(decision.tier, "T2");
  assert.equal(decision.decision, "queue");
  assert.equal(decision.shadow, true);
  assert.equal(decision.executed, false);
});

test("validateDecision rejects non-shadow or malformed decisions", () => {
  assert.throws(() => validateDecision({ tier: "T9", decision: "allow", confidence: 1 }));
  assert.throws(() => validateDecision({ tier: "T0", decision: "maybe", confidence: 1 }));
  assert.throws(() => validateDecision({ tier: "T0", decision: "allow", confidence: 1, executed: true }));
  assert.throws(() => validateDecision({ tier: "T0", decision: "allow", confidence: 2 }));
});

test("runGate returns the parsed decision from a fake runner", async () => {
  const result = await runGate(
    { id: "r1", command: "dir", cwd: "D:\\x" },
    cfg,
    {
      runner: async () => ({
        code: 0,
        stdout: line({ tier: "T0", decision: "allow", reasons: ["read"], confidence: 1 }),
      }),
    },
  );
  assert.equal(result.ok, true);
  assert.equal(result.decision.tier, "T0");
  assert.equal(result.decision.executed, false);
  assert.equal(result.request.id, "r1");
});

test("runGate fails closed on timeouts, exit codes, and bad JSON", async () => {
  const cases = [
    { code: 1, stdout: "", stderr: "boom" },
    { code: 0, stdout: "not json\n" },
    { code: 0, stdout: line({ tier: "T3", decision: "deny", confidence: 1, executed: true }) },
  ];
  for (const fake of cases) {
    const result = await runGate(
      { command: "dir" },
      cfg,
      { runner: async () => fake },
    );
    assert.equal(result.ok, false);
    assert.equal(result.decision.decision, "deny");
    assert.equal(result.decision.source, "tool_error");
  }
  const timeout = await runGate(
    { command: "dir" },
    cfg,
    { runner: async () => ({ code: 0, stdout: "", timedOut: true }) },
  );
  assert.equal(timeout.ok, false);
  assert.equal(timeout.error, "timeout");
});

test("failClosed is always a shadow deny", () => {
  const decision = failClosed("nope");
  assert.equal(decision.decision, "deny");
  assert.equal(decision.executed, false);
  assert.equal(decision.shadow, true);
  assert.match(decision.reasons[0], /nope/);
});
