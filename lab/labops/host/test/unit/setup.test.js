import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import { readRuntime, validateSetup, writeRuntime } from "../../src/setup.js";

test("validateSetup accepts the opencode shape", () => {
  const values = validateSetup({
    provider_base_url: "https://opencode.ai/inference/go/openai/v1",
    model: "opencode-go/deepseek-v4.1-flash",
    reviewer_model: "deepseek-v4.1-flash",
    api_key: "sk-test-12345678",
  });
  assert.equal(values.model, "opencode-go/deepseek-v4.1-flash");
});

test("validateSetup rejects missing key and bad model", () => {
  assert.throws(() =>
    validateSetup({
      provider_base_url: "https://opencode.ai/inference/go/openai/v1",
      model: "no-slash",
      reviewer_model: "m",
      api_key: "sk-test-12345678",
    }),
  );
  assert.throws(() =>
    validateSetup({
      provider_base_url: "https://opencode.ai/inference/go/openai/v1",
      model: "opencode/m",
      reviewer_model: "m",
      api_key: "",
    }),
  );
});

test("writeRuntime merges atomically", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "labops-runtime-"));
  const file = path.join(dir, "runtime.json");
  writeRuntime(file, { provider_api_key: "one", setup_consumed: true });
  writeRuntime(file, { provider_base_url: "https://x" });
  const data = readRuntime(file);
  assert.equal(data.provider_api_key, "one");
  assert.equal(data.provider_base_url, "https://x");
  assert.equal(data.setup_consumed, true);
  fs.rmSync(dir, { recursive: true, force: true });
});
