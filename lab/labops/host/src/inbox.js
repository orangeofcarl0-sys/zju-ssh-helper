import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";

import { canonicalJson, normalizeRequest } from "./request.js";

/** Parse and validate one request file. */
export function parseRequestText(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch (error) {
    throw new Error(`JSON 解析失败：${error.message}`);
  }
  return normalizeRequest(data);
}

async function readIfExists(file) {
  try {
    return await fsp.readFile(file, "utf8");
  } catch (error) {
    if (error.code === "ENOENT") {
      return null;
    }
    throw error;
  }
}

/** Write a request atomically into the inbox. Existing identical files are a no-op. */
export async function writeRequest(inboxDir, input) {
  const request = normalizeRequest(input);
  await fsp.mkdir(inboxDir, { recursive: true });
  const target = path.join(inboxDir, `${request.id}.json`);
  const body = `${JSON.stringify(request, null, 2)}\n`;
  const existing = await readIfExists(target);
  if (existing !== null) {
    let same = false;
    try {
      same = canonicalJson(JSON.parse(existing)) === canonicalJson(request);
    } catch {
      same = false;
    }
    if (same) {
      return { created: false, request, file: target };
    }
    throw new Error(`inbox 已存在不同内容的 ${request.id}.json`);
  }
  const temp = path.join(inboxDir, `.${request.id}.${process.pid}.tmp`);
  const handle = await fsp.open(temp, "w");
  try {
    await handle.writeFile(body, "utf8");
    await handle.sync();
  } finally {
    await handle.close();
  }
  await fsp.rename(temp, target);
  return { created: true, request, file: target };
}

/** List inbox request files, oldest name first. */
export async function listInbox(inboxDir) {
  let entries;
  try {
    entries = await fsp.readdir(inboxDir, { withFileTypes: true });
  } catch (error) {
    if (error.code === "ENOENT") {
      return [];
    }
    throw error;
  }
  return entries
    .filter((entry) => entry.isFile() && entry.name.endsWith(".json") && !entry.name.startsWith("."))
    .map((entry) => path.join(inboxDir, entry.name))
    .sort();
}

async function moveFile(source, targetDir) {
  await fsp.mkdir(targetDir, { recursive: true });
  const target = path.join(targetDir, path.basename(source));
  try {
    await fsp.rename(source, target);
  } catch (error) {
    if (error.code !== "EXDEV") {
      throw error;
    }
    await fsp.copyFile(source, target);
    await fsp.unlink(source);
  }
  return target;
}

/**
 * Poll the inbox and hand each valid request to `onRequest`.
 *
 * `onRequest(request)` must resolve once the submission is durable (not once the
 * model finishes). Success archives the file; validation failures move it to
 * `rejected/`; transient failures retry up to `maxAttempts`.
 */
export class InboxWatcher {
  constructor(options) {
    this.inboxDir = options.inboxDir;
    this.archiveDir = options.archiveDir;
    this.rejectedDir = options.rejectedDir;
    this.intervalMs = options.intervalMs ?? 1000;
    this.onRequest = options.onRequest;
    this.onError = options.onError ?? (() => {});
    this.maxAttempts = options.maxAttempts ?? 3;
    this.attempts = new Map();
    this.timer = null;
    this.running = false;
    this.stopped = false;
  }

  start() {
    if (this.timer) {
      return;
    }
    this.stopped = false;
    this.timer = setInterval(() => {
      void this.tick();
    }, this.intervalMs);
    this.timer.unref?.();
    void this.tick();
  }

  async stop() {
    this.stopped = true;
    if (this.timer) {
      clearInterval(this.timer);
      this.timer = null;
    }
    while (this.running) {
      await new Promise((resolve) => setTimeout(resolve, 25));
    }
  }

  async tick() {
    if (this.running || this.stopped) {
      return;
    }
    this.running = true;
    try {
      for (const file of await listInbox(this.inboxDir)) {
        if (this.stopped) {
          break;
        }
        await this.process(file);
      }
    } catch (error) {
      this.onError(error);
    } finally {
      this.running = false;
    }
  }

  async process(file) {
    let request;
    try {
      request = parseRequestText(await fsp.readFile(file, "utf8"));
    } catch (error) {
      await moveFile(file, this.rejectedDir).catch((moveError) => this.onError(moveError));
      this.onError(new Error(`${path.basename(file)} 校验失败：${error.message}`));
      return;
    }
    try {
      await this.onRequest(request);
      await moveFile(file, this.archiveDir);
      this.attempts.delete(file);
    } catch (error) {
      const count = (this.attempts.get(file) ?? 0) + 1;
      this.attempts.set(file, count);
      this.onError(new Error(`${path.basename(file)} 提交失败（第 ${count} 次）：${error.message}`));
      if (count >= this.maxAttempts) {
        await moveFile(file, this.rejectedDir).catch((moveError) => this.onError(moveError));
        this.attempts.delete(file);
      }
    }
  }
}

export function inboxExists(dir) {
  return fs.existsSync(dir);
}
