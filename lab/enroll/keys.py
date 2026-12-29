"""SSH public key parsing/validation and host key helpers."""
from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
import struct
from typing import Dict, Optional

ALLOWED_KEY_TYPES = ("ssh-ed25519", "ssh-rsa")
MAX_PUBKEY_LINE = 8192
MAX_BLOB_CHARS = 4096
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


class PubKeyError(ValueError):
    pass


def fingerprint_from_blob(blob_b64: str) -> str:
    """OpenSSH SHA256 fingerprint: base64(sha256(wire_blob)), padding removed."""
    try:
        raw = base64.b64decode(blob_b64.encode("ascii"), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise PubKeyError("公钥 base64 无效") from exc
    digest = hashlib.sha256(raw).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _check_wire_format(key_type: str, raw: bytes) -> None:
    if len(raw) < 4:
        raise PubKeyError("公钥数据过短")
    name_len = struct.unpack(">I", raw[:4])[0]
    if name_len > 64 or len(raw) < 4 + name_len:
        raise PubKeyError("公钥结构无效")
    try:
        declared = raw[4 : 4 + name_len].decode("ascii")
    except UnicodeDecodeError as exc:
        raise PubKeyError("公钥类型字段无效") from exc
    if declared != key_type:
        raise PubKeyError("公钥类型与内容不一致")
    rest = raw[4 + name_len :]
    if key_type == "ssh-ed25519":
        if len(rest) != 36:
            raise PubKeyError("ed25519 公钥长度无效")
        point_len = struct.unpack(">I", rest[:4])[0]
        if point_len != 32:
            raise PubKeyError("ed25519 公钥长度无效")
    else:  # ssh-rsa
        if len(rest) < 8:
            raise PubKeyError("RSA 公钥长度无效")


def _clean_comment(text: str, limit: int = 128) -> str:
    text = _CONTROL_RE.sub("", str(text or "")).strip()
    return text[:limit]


def parse_pubkey(text: str, *, fallback_comment: str = "") -> Dict[str, str]:
    """Validate one OpenSSH public key line (without options) and return metadata."""
    if not isinstance(text, str):
        raise PubKeyError("公钥必须是文本")
    if len(text) > MAX_PUBKEY_LINE:
        raise PubKeyError("公钥过长")
    lines = [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    lines = [line for line in lines if line]
    if len(lines) != 1:
        raise PubKeyError("公钥必须恰好一行（只提交 .pub 文件内容）")
    line = lines[0]
    if "PRIVATE KEY" in line.upper():
        raise PubKeyError("这是私钥，不是公钥；请只提交 .pub 文件")
    if _CONTROL_RE.search(line):
        raise PubKeyError("公钥包含控制字符")
    tokens = line.split()
    if len(tokens) < 2:
        raise PubKeyError("公钥格式无效")
    key_type = tokens[0]
    if key_type not in ALLOWED_KEY_TYPES:
        raise PubKeyError("公钥类型只支持 ssh-ed25519 或 ssh-rsa（不接受带选项的公钥行）")
    blob = tokens[1]
    if len(blob) > MAX_BLOB_CHARS:
        raise PubKeyError("公钥数据过长")
    try:
        raw = base64.b64decode(blob.encode("ascii"), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise PubKeyError("公钥 base64 无效") from exc
    _check_wire_format(key_type, raw)
    comment = _clean_comment(" ".join(tokens[2:]))
    if not comment:
        comment = _clean_comment(fallback_comment)
    fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")
    normalized = f"{key_type} {blob}" + (f" {comment}" if comment else "")
    return {
        "type": key_type,
        "blob": blob,
        "comment": comment,
        "fingerprint": fingerprint,
        "line": normalized,
    }


def extract_blob_from_authorized_line(line: str) -> Optional[str]:
    """Return the base64 key blob from an authorized_keys / known_hosts-style line."""
    text = (line or "").strip()
    if not text or text.startswith("#"):
        return None
    tokens = text.split()
    for idx in range(len(tokens) - 1):
        if tokens[idx] in ALLOWED_KEY_TYPES or tokens[idx].startswith("ecdsa-sha2-"):
            return tokens[idx + 1]
    return None


def parse_host_key(path: str) -> Dict[str, str]:
    """Read an sshd public host key file and return type/blob/fingerprint/line."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise PubKeyError(f"无法读取主机公钥 {path}: {exc}") from exc
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise PubKeyError(f"主机公钥为空：{path}")
    tokens = lines[0].split()
    if len(tokens) < 2:
        raise PubKeyError(f"主机公钥格式无效：{path}")
    blob = tokens[1]
    raw = base64.b64decode(blob.encode("ascii"), validate=True)
    fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")
    return {"type": tokens[0], "blob": blob, "fingerprint": fingerprint, "comment": " ".join(tokens[2:])}


def known_hosts_entry(host: str, port: int, key_type: str, blob: str) -> str:
    host_field = f"[{host}]:{port}" if int(port) != 22 else host
    return f"{host_field} {key_type} {blob}"


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
