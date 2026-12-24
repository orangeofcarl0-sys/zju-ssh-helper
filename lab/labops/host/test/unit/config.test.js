import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import {
  ConfigError,
  defaultStateDir,
  expandEnv,
  loadConfig,
  parseModelRef,
  parseUiUsers,
} from "../../src/config.js";

function tempState() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "labops-config-"));
}

test("expandEnv expands known variables and keeps unknown ones", () => {
  assert.equal(expandEnv("%TEMP%\\labops", { TEMP: "C:\\Temp" }), "C:\\Temp\\labops");
  assert.equal(expandEnv("%NOPE%\\x", {}), "%NOPE%\\x");
});

test("parseModelRef splits on the first slash", () => {
  assert.deepEqual(parseModelRef("ollama/qwen3-coder"), { provider: "ollama", modelId: "qwen3-coder" });
  assert.deepEqual(parseModelRef("openrouter/meta/llama"), {
    provider: "openrouter",
    modelId: "meta/llama",
  });
  assert.throws(() => parseModelRef("missing-slash"), ConfigError);
});

test("loadConfig applies defaults and parses the model", () => {
  const state = tempState();
  const cfg = loadConfig({
    LABOPS_AGENT_MODEL: "lab/qwen2.5",
    LABOPS_STATE_DIR: state,
  });
  assert.equal(cfg.model.provider, "lab");
  assert.equal(cfg.model.modelId, "qwen2.5");
  assert.equal(cfg.uiBind, "127.0.0.1");
  assert.equal(cfg.uiPort, 8765);
  assert.equal(cfg.stateDir, state);
  assert.equal(cfg.gateTimeoutMs, 30000);
});

test("config.json supplies defaults but env wins", () => {
  const state = tempState();
  fs.writeFileSync(
    path.join(state, "config.json"),
    JSON.stringify({
      model: "file/model",
      ui_port: 9000,
      provider_base_url: "http://127.0.0.1:1234/v1",
      reviewer_url: "http://127.0.0.1:1234/v1",
      reviewer_model: "reviewer",
    }),
  );
  const fromFile = loadConfig({ LABOPS_STATE_DIR: state });
  assert.equal(fromFile.model.modelId, "model");
  assert.equal(fromFile.uiPort, 9000);
  assert.equal(fromFile.reviewer.configured, true);

  const fromEnv = loadConfig({
    LABOPS_STATE_DIR: state,
    LABOPS_AGENT_MODEL: "env/model",
    LABOPS_UI_PORT: "9100",
  });
  assert.equal(fromEnv.model.provider, "env");
  assert.equal(fromEnv.uiPort, 9100);
});

test("loadConfig rejects invalid ports", () => {
  const state = tempState();
  assert.throws(() => loadConfig({ LABOPS_STATE_DIR: state, LABOPS_UI_PORT: "70000" }), ConfigError);
  assert.throws(() => loadConfig({ LABOPS_STATE_DIR: state, LABOPS_UI_PORT: "nope" }), ConfigError);
});

test("defaultStateDir falls back to the home directory", () => {
  assert.equal(defaultStateDir({}), path.join(os.homedir(), ".local", "state", "labops"));
});

test("parseUiUsers validates names, token length, and duplicates", () => {
  const token = "lzy-token-0123456789-abcdefghijklmnop";
  assert.deepEqual(parseUiUsers({ lzy: token }), { lzy: token });
  assert.deepEqual(parseUiUsers(JSON.stringify({ lzy: token })), { lzy: token });
  assert.throws(() => parseUiUsers({ "bad name": token }), ConfigError);
  assert.throws(() => parseUiUsers({ lzy: "short" }), ConfigError);
  assert.throws(() => parseUiUsers({ a: token, b: token }), ConfigError);
});

test("loadConfig reads ui_users from config.json and env", () => {
  const state = tempState();
  const memberToken = "lzy-token-0123456789-abcdefghijklmnop";
  fs.writeFileSync(
    path.join(state, "config.json"),
    JSON.stringify({
      model: "file/model",
      ui_token: "admin-token-0123456789-abcdefghijklmnop",
      ui_user: "admin",
      ui_users: { lzy: memberToken },
    }),
  );
  const cfg = loadConfig({ LABOPS_STATE_DIR: state });
  assert.equal(cfg.uiUser, "admin");
  assert.equal(cfg.uiUsers.lzy, memberToken);

  const fromEnv = loadConfig({
    LABOPS_STATE_DIR: state,
    LABOPS_UI_USERS: JSON.stringify({ lzy: memberToken }),
    LABOPS_UI_TOKEN: "",
  });
  assert.equal(fromEnv.uiUsers.lzy, memberToken);
  assert.equal(fromEnv.uiToken, "");
});
