import fs from "node:fs";
import path from "node:path";

import { ConfigError } from "./config.js";

/** Read runtime.json; missing/corrupt is treated as empty by the caller. */
export function readRuntime(file) {
  try {
    const data = JSON.parse(fs.readFileSync(file, "utf8").replace(/^﻿/, ""));
    return data && typeof data === "object" && !Array.isArray(data) ? data : {};
  } catch (error) {
    if (error.code === "ENOENT") {
      return {};
    }
    throw new ConfigError(`读取 ${file} 失败：${error.message}`);
  }
}

/** Atomically merge a patch into runtime.json. The state dir ACL grants the service account M. */
export function writeRuntime(file, patch) {
  const current = readRuntime(file);
  const next = { ...current, ...patch };
  const temp = path.join(path.dirname(file), `.runtime.${process.pid}.tmp`);
  fs.writeFileSync(temp, `${JSON.stringify(next, null, 2)}\n`, { encoding: "utf8", mode: 0o600 });
  fs.renameSync(temp, file);
  return next;
}

/** Validate the first-run setup body without ever logging the key. */
export function validateSetup(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    throw new Error("body must be an object");
  }
  const baseUrl = String(body.provider_base_url || "").trim();
  const model = String(body.model || "").trim();
  const reviewerModel = String(body.reviewer_model || "").trim();
  const apiKey = String(body.api_key || "").trim();
  if (!/^https?:\/\//i.test(baseUrl)) {
    throw new Error("provider_base_url must start with http(s)://");
  }
  if (!/^[a-z0-9._-]+\/[A-Za-z0-9._:/-]+$/.test(model)) {
    throw new Error("model must be provider/model-id");
  }
  if (!reviewerModel || reviewerModel.length > 128) {
    throw new Error("reviewer_model is required");
  }
  if (apiKey.length < 8 || apiKey.length > 4096) {
    throw new Error("api_key must be 8..4096 characters");
  }
  return { baseUrl, model, reviewerModel, apiKey };
}
