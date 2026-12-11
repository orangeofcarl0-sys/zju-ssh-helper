const PATTERNS = [
  // key=value forms (password, token, secret, api key)
  [/\b(password|passwd|pwd|token|secret|api[_-]?key)\b(\s*[=:]\s*)(["']?)[^\s"']+\3/gi, "$1$2$3<redacted>$3"],
  // Authorization headers
  [/\bBearer\s+[A-Za-z0-9._~+/-]+=*/gi, "Bearer <redacted>"],
  // Common key shapes
  [/\bsk-[A-Za-z0-9_-]{16,}\b/g, "<redacted-key>"],
  [/\bAKIA[0-9A-Z]{16}\b/g, "<redacted-key>"],
  [/\bgh[pousr]_[A-Za-z0-9]{20,}\b/g, "<redacted-key>"],
  // Private key blocks
  [/-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----/g, "<redacted-private-key>"],
];

/** Redact common secrets for display, and cap the result. */
export function redactCommand(text, maxLength = 2000) {
  let value = typeof text === "string" ? text : String(text ?? "");
  for (const [pattern, replacement] of PATTERNS) {
    value = value.replace(pattern, replacement);
  }
  if (value.length > maxLength) {
    value = `${value.slice(0, maxLength)}…<truncated>`;
  }
  return value;
}
