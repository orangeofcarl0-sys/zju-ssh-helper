// Integration smoke: faux model -> real labops_gate tool -> audit -> HTTP API.
// Run: node test/integration/host-smoke.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  Harness,
  MemoryStorage,
  createRegistry,
  defineExtension,
} from "@earendil-works/pi-durable";
import {
  createModels,
  fauxAssistantMessage,
  fauxProvider,
  fauxToolCall,
} from "@earendil-works/pi-ai";
import { BACKGROUND_CONTEXT } from "@earendil-works/chord/context";

import { AuditLog } from "../../src/audit.js";
import { makeGateTool, submitRequest } from "../../src/harness.js";
import { createLabopsServer } from "../../src/http.js";
import { LiveState } from "../../src/live.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..", "..", "..", "..");
const stateDir = fs.mkdtempSync(path.join(os.tmpdir(), "labops-smoke-"));
fs.mkdirSync(path.join(stateDir, "audit"), { recursive: true });

const cfg = {
  repoDir: REPO,
  stateDir,
  python: "python",
  gateTimeoutMs: 30000,
  model: { provider: "faux", modelId: "faux-1" },
  uiBind: "127.0.0.1",
  uiToken: "smoke-token-0123456789-abcdefghijklmnopqrstuvwxyz",
  uiUser: "admin",
  uiUsers: { lzy: "member-token-0123456789-abcdefghijklmnopqrstuvwxyz" },
  sessionTtlSec: 3600,
  reviewerConfigured: false,
};

const audit = await AuditLog.open(path.join(stateDir, "audit", "decisions.jsonl"));
const gateTool = makeGateTool(cfg, audit);
const registry = createRegistry();
registry.install(defineExtension({ name: "labops", tools: [gateTool] }));

const faux = fauxProvider();
const models = createModels();
models.setProvider(faux.provider);
faux.setResponses([
  fauxAssistantMessage(
    [fauxToolCall("labops_gate", { id: "smoke-1", user: "smoke", command: "dir", cwd: stateDir })],
    { stopReason: "toolUse" },
  ),
  fauxAssistantMessage("smoke decision recorded"),
]);

const harness = await Harness.open(new MemoryStorage(), { models, registry }, BACKGROUND_CONTEXT);
harness.resume();
const root = await harness.root(BACKGROUND_CONTEXT, {
  agent: {
    model: { provider: "faux", modelId: "faux-1" },
    instructions: "Call labops_gate once.",
    cwd: stateDir,
  },
});

const live = new LiveState({ harness, root, context: BACKGROUND_CONTEXT, audit });
await live.start();
const server = createLabopsServer({
  cfg,
  harness,
  root,
  context: BACKGROUND_CONTEXT,
  live,
  audit,
  version: "smoke",
  startedAt: Date.now(),
  labdCall: async (method) => {
    if (method === "status") {
      return {
        queue: 2,
        running: 1,
        disk: { total_gb: 100, used_gb: 80, free_gb: 20, percent: 80 },
        workers: [{ id: "w1" }],
        capacity: { cpu_slots: 4 },
      };
    }
    if (method === "job.list") {
      return { jobs: [{ id: "job-1", kind: "python", state: "done", uid: 1000, origin: "labops-agent", request_id: "r1", cwd: "D:/lab-data/smoke" }] };
    }
    if (method === "job.logs") {
      return { lines: ["ok"] };
    }
    return {};
  },
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const base = `http://127.0.0.1:${server.address().port}`;

const anonymous = await fetch(`${base}/api/status`);
assert.equal(anonymous.status, 401);
const rootRedirect = await fetch(`${base}/`, { redirect: "manual" });
assert.equal(rootRedirect.status, 302);
assert.equal(await (await fetch(`${base}/login`)).status, 200);
const theme = await fetch(`${base}/theme.js`);
assert.equal(theme.status, 200);
assert.match(theme.headers.get("content-type") || "", /javascript/);
const favicon = await fetch(`${base}/favicon.ico`);
assert.equal(favicon.status, 200);
assert.match(favicon.headers.get("content-type") || "", /image\/x-icon/);

const wrong = await fetch(`${base}/api/login`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ token: "nope" }),
});
assert.equal(wrong.status, 401);

const login = await fetch(`${base}/api/login`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ token: cfg.uiToken }),
});
assert.equal(login.status, 200);
const loginBody = await login.json();
assert.ok(loginBody.csrf);
assert.equal(loginBody.user, "admin");
const cookie = login.headers.getSetCookie()[0].split(";")[0];
assert.match(cookie, /^labops_session=/);
const authHeaders = { Cookie: cookie };

const status = await (await fetch(`${base}/api/status`, { headers: authHeaders })).json();
assert.equal(status.mode, "controlled");
assert.equal(status.executed, true);
assert.equal(status.user, "admin");

const memberLogin = await fetch(`${base}/api/login`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ token: cfg.uiUsers.lzy }),
});
assert.equal(memberLogin.status, 200);
const memberBody = await memberLogin.json();
assert.equal(memberBody.user, "lzy");
const memberCookie = memberLogin.headers.getSetCookie()[0].split(";")[0];
const memberSession = await (
  await fetch(`${base}/api/session`, { headers: { Cookie: memberCookie } })
).json();
assert.equal(memberSession.user, "lzy");

const html = await (await fetch(`${base}/`, { headers: authHeaders })).text();
assert.match(html, /labops/);
const post = await fetch(`${base}/api/steer`, { method: "POST", headers: authHeaders });
assert.equal(post.status, 405);

const overview = await (await fetch(`${base}/api/overview`, { headers: authHeaders })).json();
assert.equal(overview.overview.queue, 2);
assert.equal(overview.overview.disk.free_gb, 20);

const logsDownload = await fetch(`${base}/api/jobs/job-1/logs?download=1`, { headers: authHeaders });
assert.equal(logsDownload.status, 200);
assert.match(logsDownload.headers.get("content-type") || "", /text\/plain/);
assert.match(logsDownload.headers.get("content-disposition") || "", /job-1\.log/);
assert.equal(await logsDownload.text(), "ok\n");

const jobs = await (await fetch(`${base}/api/jobs`, { headers: authHeaders })).json();
assert.equal(jobs.jobs.length, 1);
assert.equal(jobs.jobs[0].origin, "labops-agent");

const noCsrf = await fetch(`${base}/api/requests`, {
  method: "POST",
  headers: { ...authHeaders, "Content-Type": "application/json" },
  body: JSON.stringify({ command: "dir", cwd: "D:/lab-data/smoke" }),
});
assert.equal(noCsrf.status, 403);
const submitted = await fetch(`${base}/api/requests`, {
  method: "POST",
  headers: { Cookie: memberCookie, "Content-Type": "application/json", "X-CSRF-Token": memberBody.csrf },
  body: JSON.stringify({ command: "dir", cwd: "D:/lab-data/smoke", user: "spoofed" }),
});
const submittedBody = await submitted.text();
assert.equal(submitted.status, 200, submittedBody);
assert.ok(JSON.parse(submittedBody).request_id);
assert.equal(JSON.parse(submittedBody).user, "lzy");
const inboxFiles = fs.readdirSync(path.join(stateDir, "inbox")).filter((name) => name.endsWith(".json"));
assert.equal(inboxFiles.length, 1);
const savedRequest = JSON.parse(fs.readFileSync(path.join(stateDir, "inbox", inboxFiles[0]), "utf8"));
assert.equal(savedRequest.user, "lzy");

const sse = await fetch(`${base}/api/stream/decisions`, { headers: authHeaders });
const reader = sse.body.getReader();
const firstFrame = await reader.read();
assert.match(new TextDecoder().decode(firstFrame.value), /event: update/);
await reader.cancel();

const submission = await submitRequest(root, BACKGROUND_CONTEXT, {
  id: "smoke-1",
  user: "smoke",
  command: "dir",
  cwd: stateDir,
});
await submission.wait(BACKGROUND_CONTEXT);

const decisions = await (await fetch(`${base}/api/decisions`, { headers: authHeaders })).json();
assert.equal(decisions.items.length, 1);
assert.equal(decisions.items[0].tier, "T0");
assert.equal(decisions.items[0].decision, "allow");
assert.equal(decisions.items[0].result, "ok");

const entries = await (await fetch(`${base}/api/entries?limit=20`, { headers: authHeaders })).json();
assert.ok(entries.items.length >= 2);
assert.ok((await audit.verify()).ok);
const usage = await (await fetch(`${base}/api/usage`, { headers: authHeaders })).json();
assert.equal(usage.ok, true);

await new Promise((resolve) => server.close(resolve));
await live.stop();
await harness.close(BACKGROUND_CONTEXT);
fs.rmSync(stateDir, { recursive: true, force: true });
console.log(
  JSON.stringify({
    ok: true,
    decisions: decisions.items.length,
    entries: entries.items.length,
    tool: "labops_gate",
    http: "ok",
  }),
);
