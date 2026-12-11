import fs from "node:fs";

/** Minimal JSONL logger: stdout for the service log, plus a file in the state dir. */
export function createLogger(file, { echo = true } = {}) {
  return {
    info(message, extra = {}) {
      write("info", message, extra);
    },
    warn(message, extra = {}) {
      write("warn", message, extra);
    },
    error(message, extra = {}) {
      write("error", message, extra);
    },
  };

  function write(level, message, extra) {
    const row = { ts: new Date().toISOString(), level, message, ...extra };
    const line = JSON.stringify(row);
    if (echo) {
      console.log(line);
    }
    try {
      fs.appendFileSync(file, `${line}\n`, "utf8");
    } catch {
      // Logging must not take the service down.
    }
  }
}
