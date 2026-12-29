"""Untrusted mail parsing helpers (stdlib only).

Mail bodies are formatted text, never instructions.  HTML is rendered to text
without loading remote resources; form parsing accepts only our documented
line-oriented fields.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Dict, List, Optional, Sequence, Tuple

from .config import (
    NAME_RE,
    STUDENT_ID_RE,
    USERNAME_RE,
    FaqEntry,
)

ONBOARDING_SUBJECT_RE = re.compile(
    r"^\[lab-enroll\]\s*(新账号(?:申请)?|新增设备(?:申请)?)\s*$", re.IGNORECASE
)
_SUBJECT_PREFIX_RE = re.compile(r"^\s*(?:re|fwd?|回复|转发)\s*[:：]\s*", re.IGNORECASE)
_QUOTE_SEPARATOR_RE = re.compile(
    r"^(?:-{2,}\s*(?:原始邮件|Original Message|转发邮件)\s*-*|在 .+ 写道[:：]|On .+ wrote:)$",
    re.IGNORECASE,
)
_QUOTE_HEADER_RE = re.compile(
    r"^(?:发件人|发送时间|收件人|主题|From|Sent|To|Subject)\s*[:：]", re.IGNORECASE
)
_FIELD_LINE_RE = re.compile(r"^([^:：]{1,16}?)\s*[:：]\s*(.*)$")
_FIELD_ALIASES = {
    "姓名": "name",
    "学号/工号": "student_id",
    "学号或工号": "student_id",
    "学号": "student_id",
    "用户名": "username",
    "期望用户名": "username",
    "设备名": "device",
    "设备": "device",
    "用途": "purpose",
}
_BLOCK_TAGS = {
    "br",
    "p",
    "div",
    "li",
    "tr",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "table",
    "section",
    "article",
    "header",
    "footer",
}
_SKIP_TAGS = {"script", "style", "head", "title", "template", "noscript"}


class ParseError(ValueError):
    def __init__(self, reason: str, message: str = ""):
        super().__init__(message or reason)
        self.reason = reason


class _HTMLTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._parts: List[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):  # noqa: D401 - stdlib hook
        name = tag.lower()
        if name in _SKIP_TAGS:
            self._skip_depth += 1
        elif name in _BLOCK_TAGS and self._skip_depth == 0:
            self._parts.append("\n")

    def handle_endtag(self, tag):
        name = tag.lower()
        if name in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif name in _BLOCK_TAGS and self._skip_depth == 0:
            self._parts.append("\n")

    def handle_data(self, data):
        if self._skip_depth == 0:
            self._parts.append(data)

    def get_text(self) -> str:
        return "".join(self._parts)


def html_to_text(raw: str) -> str:
    parser = _HTMLTextExtractor()
    try:
        parser.feed(str(raw or ""))
        parser.close()
    except Exception:
        # Malformed HTML must not crash the service or execute anything.
        return html.unescape(re.sub(r"<[^>]{0,512}>", "\n", str(raw or "")))
    return html.unescape(parser.get_text())


def _clean_text(text: str, max_chars: int) -> str:
    value = str(text or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in value.split("\n")]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars]
    return cleaned


def extract_text(message: Dict, max_chars: int = 20000) -> str:
    """Turn the Agent Mail body into bounded plain text (no remote fetch)."""
    body = message.get("body")
    if not isinstance(body, str):
        body = ""
    fmt = str(message.get("body_format") or "").upper()
    if "HTML" in fmt or re.search(r"<\s*(?:html|body|div|table)\b", body, re.IGNORECASE):
        text = html_to_text(body)
    else:
        text = body
    return _clean_text(text, max_chars)


def parse_subject_action(subject: str) -> Optional[str]:
    """Map our [lab-enroll] subject markers to an onboarding action."""
    value = str(subject or "").strip()
    for _ in range(3):
        stripped = _SUBJECT_PREFIX_RE.sub("", value, count=1)
        if stripped == value:
            break
        value = stripped.strip()
    match = ONBOARDING_SUBJECT_RE.match(value)
    if not match:
        return None
    marker = match.group(1)
    return "invite_new" if marker.startswith("新账号") else "invite_new_device"


def _strip_field_value(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and ((text[0] == "【" and text[-1] == "】") or (text[0] == "[" and text[-1] == "]")):
        text = text[1:-1].strip()
    return text


def parse_onboarding(text: str) -> Dict[str, str]:
    """Parse the documented line-oriented onboarding form.

    Raises ParseError(reason) for anything ambiguous or missing.
    """
    fields: Dict[str, str] = {}
    lines_seen = 0
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(">"):
            continue
        if _QUOTE_SEPARATOR_RE.match(line):
            break
        if fields and _QUOTE_HEADER_RE.match(line):
            break
        lines_seen += 1
        if lines_seen > 160:
            break
        match = _FIELD_LINE_RE.match(line)
        if not match:
            continue
        label = re.sub(r"\s+", "", match.group(1))
        field = _FIELD_ALIASES.get(label)
        if not field:
            continue
        value = _strip_field_value(match.group(2))
        if not value:
            continue
        if field in fields and fields[field] != value:
            raise ParseError(f"duplicate_{field}", f"字段 {label} 出现多个不同值")
        fields[field] = value

    for required in ("name", "student_id", "username", "device"):
        if required not in fields:
            raise ParseError(f"missing_{required}", f"缺少字段：{required}")

    name = fields["name"].strip()
    if not NAME_RE.match(name):
        raise ParseError("bad_name", "姓名格式无效")
    student_id = fields["student_id"].strip()
    if not STUDENT_ID_RE.match(student_id):
        raise ParseError("bad_student_id", "学号/工号格式无效")
    username = fields["username"].strip()
    if not USERNAME_RE.match(username):
        raise ParseError("bad_username", "用户名需为小写字母开头、2–32 位小写字母/数字/下划线/连字符")
    device = fields["device"].strip()
    if not NAME_RE.match(device):
        raise ParseError("bad_device", "设备名格式无效")
    purpose = fields.get("purpose", "").strip()
    if purpose and len(purpose) > 200:
        raise ParseError("bad_purpose", "用途过长")
    if purpose and re.search(r"[\x00-\x1f\x7f]", purpose):
        raise ParseError("bad_purpose", "用途含控制字符")
    return {
        "name": name,
        "student_id": student_id,
        "username": username,
        "device": device,
        "purpose": purpose,
    }


def normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def match_faq(entries: Sequence[FaqEntry], subject: str, text: str) -> List[FaqEntry]:
    """Return every enabled FAQ whose deterministic trigger matches."""
    haystack = normalize_for_match(f"{subject or ''}\n{text or ''}")
    matches: List[FaqEntry] = []
    for entry in entries:
        if not entry.enabled:
            continue
        if entry.all_of and not all(normalize_for_match(item) in haystack for item in entry.all_of):
            continue
        if entry.any_of and not any(normalize_for_match(item) in haystack for item in entry.any_of):
            continue
        if entry.none_of and any(normalize_for_match(item) in haystack for item in entry.none_of):
            continue
        matches.append(entry)
    return matches
