// Contract spike: proves the 1.8.0 APIs used by the host actually work.
// Run: node test/spike.mjs
import assert from "node:assert/strict";
import {
  Harness,
  MemoryStorage,
  createRegistry,
  defineExtension,
  defineTool,
} from "@earendil-works/pi-durable";
import {
  createModels,
  fauxAssistantMessage,
  fauxProvider,
  fauxToolCall,
} from "@earendil-works/pi-ai";
import { BACKGROUND_CONTEXT } from "@earendil-works/chord/context";

const ctx = BACKGROUND_CONTEXT;
const faux = fauxProvider();
const models = createModels();
models.setProvider(faux.provider);

const calls = [];
const gate = defineTool({
  name: "labops_gate_stub",
  description: "Classify one proposed command (spike stub).",
  parameters: {
    type: "object",
    properties: {
      request_id: { type: "string" },
      command: { type: "string" },
      cwd: { type: "string" },
    },
    required: ["request_id", "command"],
    additionalProperties: false,
  },
  execute: async (args) => {
    calls.push(args);
    return {
      output: [
        {
          type: "text",
          text: JSON.stringify({ tier: "T0", decision: "allow", executed: false }),
        },
      ],
      details: { tier: "T0", decision: "allow", executed: false },
    };
  },
});

const registry = createRegistry();
registry.install(defineExtension({ name: "labops", tools: [gate] }));

faux.setResponses([
  fauxAssistantMessage([
    fauxToolCall("labops_gate_stub", {
      request_id: "spike-1",
      command: "dir",
      cwd: "D:\\lab-data\\spike",
    }),
  ], { stopReason: "toolUse" }),
  fauxAssistantMessage("spike complete"),
]);

const harness = await Harness.open(new MemoryStorage(), { models, registry }, ctx);
const root = await harness.root(ctx, {
  agent: {
    model: { provider: faux.provider.id, modelId: faux.getModel().id },
    instructions: "You are a spike. Call the gate tool once.",
    cwd: process.cwd(),
  },
});
harness.resume();

let frames = 0;
let lastView;
const observation = await harness.observeConversation(
  root.id,
  {
    advance(call) {
      if (call.kind === "value") {
        frames++;
        lastView = call.value;
      }
    },
    end() {},
  },
  ctx,
  { min: 2, max: 8 },
);

const submission = await root.submit({ type: "input", content: "gate dir" }, ctx);
const settled = await submission.wait(ctx);

assert.equal(calls.length, 1, "tool was not called exactly once");
assert.equal(calls[0].request_id, "spike-1");
assert.ok(frames > 0, "conversation observer saw no frames");
assert.ok(lastView.entries.length > 0, "view window is empty");
assert.equal(settled.status, "done", `submission status: ${settled.status}`);
const usage = await harness.usage(ctx);
assert.ok(usage && typeof usage === "object", "usage missing");

observation.detach();
await harness.close(ctx);
console.log(
  JSON.stringify({
    ok: true,
    tool_calls: calls.length,
    view_frames: frames,
    entries: lastView.entries.length,
    submission: settled.status,
    usage_keys: Object.keys(usage).slice(0, 8),
  }),
);
