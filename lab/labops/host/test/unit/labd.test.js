import assert from "node:assert/strict";
import test from "node:test";

import { LabdError, callLabd } from "../../src/labd.js";
import { makeLabdTools } from "../../src/harness.js";

const cfg = {
  labd: {
    host: "127.0.0.1",
    port: 2222,
    user: "labops",
    keyPath: "C:\\keys\\labops",
    knownHosts: "C:\\keys\\known_hosts",
    timeoutMs: 1000,
    sshExe: "C:\\Windows\\System32\\OpenSSH\\ssh.exe",
  },
};

test("callLabd builds a forced-bridge ssh call and parses JSON", async () => {
  let captured;
  const data = await callLabd(
    cfg,
    "status",
    {},
    {
      runner: async (request) => {
        captured = request;
        return { code: 0, stdout: '{"queue":0,"running":0}\n', stderr: "", timedOut: false };
      },
    },
  );
  assert.deepEqual(data, { queue: 0, running: 0 });
  assert.ok(captured.args.includes("labops-bridge"));
  assert.ok(captured.args.includes("--method"));
  assert.ok(captured.args.includes("status"));
  const b64 = captured.args[captured.args.indexOf("--params-b64") + 1];
  assert.deepEqual(JSON.parse(Buffer.from(b64, "base64").toString("utf8")), {});
});

test("callLabd parses labd-client pretty-printed JSON", async () => {
  const data = await callLabd(
    cfg,
    "job.list",
    { limit: 1 },
    {
      runner: async () => ({
        code: 0,
        stdout: '{\n  "jobs": [],\n  "total": 0\n}\n',
        stderr: "",
        timedOut: false,
      }),
    },
  );
  assert.deepEqual(data, { jobs: [], total: 0 });
});

test("callLabd rejects unknown methods and failed calls", async () => {
  await assert.rejects(() => callLabd(cfg, "job.cancel", {}, { runner: async () => ({}) }), LabdError);
  await assert.rejects(
    () =>
      callLabd(cfg, "status", {}, { runner: async () => ({ code: 1, stdout: "", stderr: "denied", timedOut: false }) }),
    /exit 1/,
  );
  await assert.rejects(
    () =>
      callLabd(cfg, "status", {}, { runner: async () => ({ code: 0, stdout: '{"error":"nope"}\n', timedOut: false }) }),
    /nope/,
  );
});

test("read-only tools return data and audit each call", async () => {
  const rows = [];
  const audit = { append: async (row) => (rows.push(row), { seq: rows.length }) };
  const tools = makeLabdTools(cfg, audit, async (method, params) => ({ method, params, ok: true }));
  const status = tools.find((tool) => tool.name === "labops_status");
  const jobs = tools.find((tool) => tool.name === "labops_jobs");
  const logs = tools.find((tool) => tool.name === "labops_job_logs");

  const statusResult = await status.execute({}, {}, {});
  assert.match(statusResult.output[0].text, /"ok":true/);
  const jobsResult = await jobs.execute({ limit: 5, state: "running" }, {}, {});
  assert.match(jobsResult.output[0].text, /"limit":5/);
  const logsResult = await logs.execute({ job_id: "j1", tail: 10 }, {}, {});
  assert.match(logsResult.output[0].text, /"job_id":"j1"/);
  assert.equal(rows.length, 3);
  assert.equal(rows[2].action, "labd.read");
  assert.equal(rows[2].request_id, "j1");
});

test("tool failures are returned as tool errors and audited", async () => {
  const rows = [];
  const audit = { append: async (row) => (rows.push(row), { seq: rows.length }) };
  const tools = makeLabdTools(cfg, audit, async () => {
    throw new Error("ssh down");
  });
  const status = tools.find((tool) => tool.name === "labops_status");
  const result = await status.execute({}, {}, {});
  assert.equal(result.isError, true);
  assert.match(result.output[0].text, /ssh down/);
  assert.equal(rows[0].decision, "deny");
});
