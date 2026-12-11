import { createHash } from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";

import { canonicalJson } from "./request.js";

export function sha256Hex(text) {
  return createHash("sha256").update(text, "utf8").digest("hex");
}

/**
 * Append-only decision audit with a sha256 hash chain.
 *
 * Row shape follows labd/audit.py: ts, action, target, decision, result, detail,
 * prev_hash, plus seq/request_id for the dashboard. One JSONL file, one writer.
 */
export class AuditLog {
  constructor(file, options = {}) {
    this.file = file;
    this.now = options.now ?? (() => new Date().toISOString());
    this.seq = 0;
    this.prevHash = "";
    this.listeners = new Set();
    this.chain = Promise.resolve();
  }

  static async open(file, options = {}) {
    const log = new AuditLog(file, options);
    await fsp.mkdir(path.dirname(file), { recursive: true });
    let text = "";
    try {
      text = await fsp.readFile(file, "utf8");
    } catch (error) {
      if (error.code !== "ENOENT") {
        throw error;
      }
    }
    const lines = text.split(/\r?\n/).filter((line) => line.trim());
    if (lines.length) {
      const last = JSON.parse(lines[lines.length - 1]);
      log.seq = Number(last.seq) || 0;
      log.prevHash = String(last.hash || "");
    }
    return log;
  }

  onAppend(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  append(event) {
    const run = async () => {
      const seq = this.seq + 1;
      const row = {
        seq,
        ts: this.now(),
        action: String(event.action || ""),
        request_id: String(event.request_id || ""),
        target: String(event.target || ""),
        decision: String(event.decision || ""),
        result: String(event.result || ""),
        detail: event.detail ?? null,
        prev_hash: this.prevHash,
      };
      row.hash = sha256Hex(canonicalJson(row));
      await fsp.appendFile(this.file, `${JSON.stringify(row)}\n`, "utf8");
      this.seq = seq;
      this.prevHash = row.hash;
      for (const listener of this.listeners) {
        try {
          listener(row);
        } catch {
          // A dashboard listener must never break auditing.
        }
      }
      return row;
    };
    const next = this.chain.then(run, run);
    this.chain = next.then(
      () => undefined,
      () => undefined,
    );
    return next;
  }

  async appendSync(event) {
    return this.append(event);
  }
  async verify() {
    await this.chain;
    let text;
    try {
      text = await fsp.readFile(this.file, "utf8");
    } catch (error) {
      if (error.code === "ENOENT") {
        return { ok: true, checked: 0, first_bad: null };
      }
      throw error;
    }
    const lines = text.split(/\r?\n/).filter((line) => line.trim());
    let prev = "";
    for (let index = 0; index < lines.length; index++) {
      let row;
      try {
        row = JSON.parse(lines[index]);
      } catch {
        return { ok: false, checked: index, first_bad: index + 1, error: "invalid json" };
      }
      const expected = row.hash;
      const body = { ...row };
      delete body.hash;
      if (body.prev_hash !== prev || sha256Hex(canonicalJson(body)) !== expected) {
        return { ok: false, checked: index, first_bad: row.seq ?? index + 1, error: "hash mismatch" };
      }
      prev = expected;
    }
    return { ok: true, checked: lines.length, first_bad: null };
  }

  async tail(afterSeq = 0, limit = 200) {
    await this.chain;
    let text;
    try {
      text = await fsp.readFile(this.file, "utf8");
    } catch (error) {
      if (error.code === "ENOENT") {
        return [];
      }
      throw error;
    }
    const rows = [];
    for (const line of text.split(/\r?\n/)) {
      if (!line.trim()) {
        continue;
      }
      try {
        const row = JSON.parse(line);
        if (Number(row.seq) > Number(afterSeq)) {
          rows.push(row);
        }
      } catch {
        // A torn last line is ignored by the dashboard; verify() reports it.
      }
    }
    return rows.slice(-Math.max(1, limit));
  }

  readAllSync() {
    try {
      return fs
        .readFileSync(this.file, "utf8")
        .split(/\r?\n/)
        .filter((line) => line.trim())
        .map((line) => JSON.parse(line));
    } catch (error) {
      if (error.code === "ENOENT") {
        return [];
      }
      throw error;
    }
  }
}
