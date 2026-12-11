import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import { makeExecTools } from "../../src/exec-tools.js";

function harness(gateDecision, terminal = "done") {
  const calls = [];
  const rows = [];
  const audit = { append: async (row) => (rows.push(row), { seq: rows.length }) };
  const call = async (method, params) => {
    calls.push({ method, params });
    if (method === "status") {
      return { python_base: "D:\\Python\\python.exe" };
    }
    if (method === "submit") {
      return { job_id: "job-1", state: "queued" };
    }
    if (method === "job.get") {
      return { job: { id: "job-1", state: terminal } };
    }
    if (method === "job.logs") {
      return { lines: ["out"] };
    }
    throw new Error(`unexpected ${method}`);
  };
  const gate = async (request) => ({
    ok: true,
    request: { ...request, id: request.id || "req-1" },
    decision: gateDecision,
  });
  const tools = makeExecTools(
    {
      snapshotMaxBytes: 1024 * 1024,
      snapshotsDir: path.join(os.tmpdir(), "labops-no-snapshots"),
    },
    audit,
    { call, gate },
  );
  return { tools, calls, rows };
}

test("labops_exec submits a win_exec job and snapshots T1", async () => {
  const { tools, calls, rows } = harness({ tier: "T1", decision: "allow" });
  const exec = tools.find((tool) => tool.name === "labops_exec");
  const result = await exec.execute(
    { argv: ["C:\\Windows\\System32\\whoami.exe"], cwd: "D:\\lab-data\\tester", user: "tester" },
    {},
    {},
  );
  const payload = JSON.parse(result.output[0].text);
  assert.equal(payload.state, "done");
  assert.equal(payload.snapshot, true);
  const submit = calls.find((item) => item.method === "submit");
  assert.equal(submit.params.kind, "win_exec");
  assert.deepEqual(submit.params.snapshot_paths, ["D:\\lab-data\\tester"]);
  assert.equal(submit.params.origin, "labops-agent");
  assert.equal(rows[0].action, "exec.submit");
});

test("T3 deny never submits and T0 does not snapshot", async () => {
  const denied = harness({ tier: "T3", decision: "deny" });
  const exec = denied.tools.find((tool) => tool.name === "labops_exec");
  const deniedResult = await exec.execute(
    { argv: ["C:\\Windows\\System32\\diskpart.exe"], cwd: "D:\\lab-data\\tester" },
    {},
    {},
  );
  assert.equal(deniedResult.isError, false);
  assert.equal(denied.calls.some((item) => item.method === "submit"), false);

  const t0 = harness({ tier: "T0", decision: "allow" });
  const t0Exec = t0.tools.find((tool) => tool.name === "labops_exec");
  await t0Exec.execute({ argv: ["C:\\Windows\\System32\\whoami.exe"], cwd: "D:\\lab-data\\tester" }, {}, {});
  const submit = t0.calls.find((item) => item.method === "submit");
  assert.equal(submit.params.snapshot_paths, undefined);
});

test("labops_submit resolves the python interpreter", async () => {
  const { tools, calls } = harness({ tier: "T2", decision: "allow" });
  const submitTool = tools.find((tool) => tool.name === "labops_submit");
  await submitTool.execute({ argv: ["python", "script.py"], cwd: "D:\\lab-data\\tester" }, {}, {});
  const submit = calls.find((item) => item.method === "submit");
  assert.equal(submit.params.kind, "python");
  assert.equal(submit.params.argv[0], "D:\\Python\\python.exe");
});

test("labops_snapshot_list reads manifests", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "labops-snap-"));
  fs.mkdirSync(path.join(dir, "job-1"));
  fs.writeFileSync(
    path.join(dir, "job-1", "manifest.json"),
    JSON.stringify({ job_id: "job-1", created: "2026-12-11T00:00:00Z", auto_rollback: true, paths: [{}] }),
  );
  const { tools } = harness({ tier: "T0", decision: "allow" });
  const list = tools.find((tool) => tool.name === "labops_snapshot_list");
  const original = list;
  // The tool closes over cfg.snapshotsDir; rebuild with the temp dir.
  const rebuilt = makeExecTools(
    { snapshotMaxBytes: 1024, snapshotsDir: dir },
    { append: async () => ({ seq: 1 }) },
    {
      call: async () => ({}),
      gate: async () => ({ ok: true, decision: { tier: "T0", decision: "allow" } }),
    },
  ).find((tool) => tool.name === "labops_snapshot_list");
  const result = await rebuilt.execute({}, {}, {});
  assert.match(result.output[0].text, /job-1/);
  assert.ok(original);
  fs.rmSync(dir, { recursive: true, force: true });
});
