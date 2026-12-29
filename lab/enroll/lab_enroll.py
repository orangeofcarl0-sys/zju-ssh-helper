#!/usr/bin/env python3
"""lab_enroll.py — 成员侧一次性邀请自助登记脚本（stdlib only，Python 3.9+）。

它做这些事：
1. 检查/生成本机 ~/.ssh/lab_ed25519 密钥对（只发送 .pub）；
2. 用管理员给的 TLS 证书指纹钉住登记服务身份，提交姓名/学号/设备名/公钥；
3. 服务端自动建账户、登记公钥、准备工作区后，下载并校验组内包 group-*.zip；
4. 解压到 lab-enroll-<用户名>/，写入已核实的工作站 known_hosts 条目，打印下一步。

用法见 --help 或 lab/enroll/README.md。脚本不含任何真实工作站地址或密钥。
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import hmac
import http.client
import io
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import urllib.parse
import zipfile
from pathlib import Path

__version__ = "0.1.0"
ALLOWED_KEY_TYPES = ("ssh-ed25519", "ssh-rsa")
_MAX_PACKAGE_BYTES = 64 * 1024 * 1024
_MAX_EXTRACT_BYTES = 256 * 1024 * 1024
_MAX_ZIP_ENTRIES = 2000


class ClientError(RuntimeError):
    pass


def normalize_tls_fingerprint(value: str) -> str:
    """Accept 'SHA256:<64 hex>' or 64 hex chars (with optional colons)."""
    text = str(value or "").strip()
    if text.lower().startswith("sha256:"):
        text = text[7:]
    text = text.replace(":", "").replace(" ", "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", text):
        raise ClientError("TLS 证书指纹格式应为 SHA256:<64 位十六进制>")
    return text


def compute_cert_fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def parse_server(url: str):
    parts = urllib.parse.urlsplit(str(url or "").strip())
    if parts.scheme.lower() != "https":
        raise ClientError("--server 必须是 https:// 地址")
    if not parts.hostname:
        raise ClientError("--server 缺少主机地址")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ClientError("--server 只填写 https://主机:端口")
    try:
        port = parts.port or 443
    except ValueError as exc:
        raise ClientError("--server 端口无效") from exc
    return parts.hostname, port


def _open_pinned(host: str, port: int, expected_fp: str, timeout: float = 20.0):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
    try:
        conn.connect()
    except OSError as exc:
        raise ClientError(f"无法连接登记服务 {host}:{port}：{exc}") from exc
    sock = conn.sock
    if sock is None:
        raise ClientError("TLS 连接未建立")
    try:
        der = sock.getpeercert(binary_form=True)
    except (ValueError, OSError) as exc:
        conn.close()
        raise ClientError("无法读取登记服务证书") from exc
    if not der:
        conn.close()
        raise ClientError("登记服务未提供 TLS 证书")
    actual = compute_cert_fingerprint(der)
    if not hmac.compare_digest(actual, expected_fp):
        conn.close()
        raise ClientError(
            f"TLS 证书指纹不匹配：期望 {expected_fp}，实际 {actual}；已中止，请联系管理员核对邀请"
        )
    return conn


def _request(conn, method: str, path: str, body=None):
    headers = {"Accept": "application/json"}
    body_bytes = None
    if body is not None:
        body_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    try:
        conn.request(method, path, body=body_bytes, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
    except (OSError, http.client.HTTPException) as exc:
        raise ClientError(f"登记服务请求失败：{exc}") from exc
    return resp.status, data


def _local_pubkey_line(pub_text: str):
    lines = [line.strip() for line in pub_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    lines = [line for line in lines if line]
    if len(lines) != 1:
        raise ClientError("公钥文件必须恰好包含一行")
    tokens = lines[0].split()
    if len(tokens) < 2 or tokens[0] not in ALLOWED_KEY_TYPES:
        raise ClientError("公钥文件不是 ssh-ed25519 / ssh-rsa 公钥")
    try:
        raw = base64.b64decode(tokens[1].encode("ascii"), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ClientError("公钥 base64 无效") from exc
    fp = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")
    return lines[0], fp


def ensure_keypair(key_path: Path, name: str, device: str, *, yes: bool = False) -> Path:
    key_path = Path(key_path).expanduser()
    pub_path = Path(str(key_path) + ".pub")
    if key_path.exists() and pub_path.exists():
        return pub_path
    if key_path.exists() or pub_path.exists():
        raise ClientError(
            f"密钥对不完整：{key_path} 与 {pub_path} 只存在其中一个，已暂停；请先确认或联系管理员"
        )
    if not yes:
        try:
            answer = input(f"未找到密钥 {key_path}，是否现在生成新的 ed25519 密钥对？[Y/n] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer not in ("", "y", "yes", "是"):
            raise ClientError("已取消（可先按手册生成 ~/.ssh/lab_ed25519，或让脚本生成）")
    ssh_keygen = shutil.which("ssh-keygen")
    if not ssh_keygen:
        raise ClientError("找不到 ssh-keygen；请安装 OpenSSH 客户端后重试")
    key_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(key_path.parent, 0o700)
    except OSError:
        pass
    comment = re.sub(r"[\s\x00-\x1f\x7f]+", "_", f"{name}@{device}")[:80]
    try:
        result = subprocess.run(
            [ssh_keygen, "-t", "ed25519", "-a", "100", "-f", str(key_path), "-N", "", "-C", comment],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as exc:
        raise ClientError(f"无法运行 ssh-keygen：{exc}") from exc
    if result.returncode != 0 or not pub_path.exists():
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise ClientError("ssh-keygen 生成密钥失败" + (f"：{detail[-1]}" if detail else ""))
    return pub_path


def _validate_zip_name(name: str) -> list:
    if not name or "\x00" in name or "\\" in name or ":" in name or name.startswith("/"):
        raise ClientError("安装包包含不安全路径")
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ClientError("安装包包含不安全路径")
    return parts


def safe_extract(zip_bytes: bytes, dest_dir: Path) -> None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ClientError("下载的安装包不是有效 ZIP") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > _MAX_ZIP_ENTRIES:
            raise ClientError("安装包文件数量异常")
        total = 0
        for info in infos:
            _validate_zip_name(info.filename)
            total += info.file_size
            if total > _MAX_EXTRACT_BYTES:
                raise ClientError("安装包解压后过大")
        root = dest_dir.resolve()
        for info in infos:
            parts = _validate_zip_name(info.filename)
            if not parts:
                continue
            target = root.joinpath(*parts).resolve()
            if target != root and not str(target).startswith(str(root) + os.sep):
                raise ClientError("安装包包含不安全路径")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def update_known_hosts(known_hosts_path: Path, host_known_hosts_line: str) -> str:
    """Pin the host key returned by the authenticated server.

    Returns 'added', 'present'; raises ClientError on conflict.
    """
    line = str(host_known_hosts_line or "").strip()
    tokens = line.split()
    if len(tokens) != 3:
        raise ClientError("服务端返回的 known_hosts 行格式无效")
    host_field, key_type, blob = tokens
    path = Path(known_hosts_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    text = ""
    if path.exists():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ClientError(f"无法读取 known_hosts：{exc}") from exc
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("@"):
            continue
        parts = stripped.split()
        if len(parts) < 3:
            continue
        names = parts[0].split(",")
        if host_field in names:
            if parts[1] == key_type and parts[2] == blob:
                return "present"
            raise ClientError(
                "known_hosts 中已存在不同的工作站主机公钥；已停止，请先找管理员核对后再连接"
            )
    with open(path, "a", encoding="utf-8") as handle:
        if text and not text.endswith("\n"):
            handle.write("\n")
        handle.write(line + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return "added"


def _prompt_required(label: str, value: str, arg_name: str) -> str:
    value = (value or "").strip()
    if value:
        return value
    try:
        value = input(f"{label}：").strip()
    except EOFError:
        value = ""
    if not value:
        raise ClientError(f"缺少{label}（用 {arg_name} 传入，或交互输入）")
    return value


def run_enroll(args, *, out=None, err=None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    try:
        expected_fp = normalize_tls_fingerprint(args.tls_fingerprint)
        host, port = parse_server(args.server)
        name = _prompt_required("姓名", args.name, "--name")
        student_id = _prompt_required("学号/工号", args.student_id, "--student-id")
        device = (args.device or socket.gethostname() or "unknown").strip()[:64]
        code = (args.code or "").strip()
        if not code:
            raise ClientError("缺少邀请码（--code）")

        key_path = Path(args.key).expanduser() if args.key else Path.home() / ".ssh" / "lab_ed25519"
        pub_path = ensure_keypair(key_path, name, device, yes=args.yes)
        try:
            pub_text = pub_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ClientError(f"无法读取公钥 {pub_path}：{exc}") from exc
        _pub_line, local_fp = _local_pubkey_line(pub_text)
        print(f"本机公钥：{pub_path}", file=out)
        print(f"公钥指纹：{local_fp}", file=out)

        conn = _open_pinned(host, port, expected_fp)
        try:
            status, raw = _request(
                conn,
                "POST",
                "/api/enroll",
                body={
                    "code": code,
                    "name": name,
                    "student_id": student_id,
                    "device": device,
                    "pubkey": pub_text,
                },
            )
        finally:
            conn.close()
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            data = {}
        if status != 200 or not isinstance(data, dict) or not data.get("ok"):
            message = data.get("error") if isinstance(data, dict) else None
            raise ClientError(message or f"登记失败（HTTP {status}）")

        package = data.get("package") or {}
        pkg_name = str(package.get("name") or "group.zip")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", pkg_name):
            raise ClientError("服务端返回的安装包文件名无效")
        download_path = str(package.get("download_path") or "")
        if not download_path.startswith("/api/package/"):
            raise ClientError("服务端返回的安装包地址无效")
        conn = _open_pinned(host, port, expected_fp)
        try:
            status2, zip_bytes = _request(conn, "GET", download_path)
        finally:
            conn.close()
        if status2 != 200:
            raise ClientError(f"下载组内安装包失败（HTTP {status2}）")
        if len(zip_bytes) > _MAX_PACKAGE_BYTES:
            raise ClientError("组内安装包过大")
        expected_sha = str(package.get("sha256") or "").lower()
        actual_sha = hashlib.sha256(zip_bytes).hexdigest()
        if not expected_sha or actual_sha != expected_sha:
            raise ClientError("组内安装包 SHA256 与登记服务返回的不一致，已中止")
        if package.get("size") is not None and int(package["size"]) != len(zip_bytes):
            raise ClientError("组内安装包大小与登记服务返回的不一致，已中止")

        user = str(data.get("user") or "")
        if not re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", user):
            raise ClientError("服务端返回的用户名无效")
        out_dir = Path(args.out).expanduser() if args.out else Path.cwd() / f"lab-enroll-{user}"
        if out_dir.exists() and any(out_dir.iterdir()) and not args.force:
            raise ClientError(f"输出目录非空：{out_dir}（加 --force 覆盖，或用 --out 指定新目录）")
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / pkg_name).write_bytes(zip_bytes)
        (out_dir / f"{pkg_name}.sha256").write_text(f"{actual_sha}  {pkg_name}\n", encoding="utf-8")
        safe_extract(zip_bytes, out_dir)

        known_hosts_note = "已跳过"
        if not args.no_known_hosts and data.get("host_known_hosts"):
            kh_path = (
                Path(args.known_hosts).expanduser()
                if args.known_hosts
                else Path.home() / ".ssh" / "known_hosts"
            )
            state = update_known_hosts(kh_path, str(data["host_known_hosts"]))
            known_hosts_note = f"{'已写入' if state == 'added' else '已存在'} {kh_path}"

        print("", file=out)
        print("登记成功", file=out)
        print(f"  用户名：{user}", file=out)
        print(
            f"  个人工作区：{data.get('workspace_windows')}（WSL：{data.get('workspace_linux')}）",
            file=out,
        )
        print(f"  公钥指纹：{data.get('fingerprint')}", file=out)
        print(f"  工作站主机指纹：{data.get('host_fingerprint')}", file=out)
        print(f"  known_hosts：{known_hosts_note}", file=out)
        print(f"  组内安装包：{pkg_name}（SHA256 {actual_sha}）", file=out)
        print(f"  已解压到：{out_dir}", file=out)
        print("", file=out)
        print("下一步：", file=out)
        if os.name == "nt":
            print(f"  cd \"{out_dir / 'lab-mcp'}\"", file=out)
            print(f"  .\\install.ps1 -User {user} -Test", file=out)
        else:
            print(f"  cd \"{out_dir / 'lab-mcp'}\"", file=out)
            print(f"  bash install.sh --user {user} --test", file=out)
        print("然后把生成的 mcp-config.json 合并进 Codex / Antigravity，重启客户端。", file=out)
        return 0
    except ClientError as exc:
        print(f"错误：{exc}", file=err)
        return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lab_enroll.py",
        description="课题组工作站一次性邀请自助登记（生成/确认密钥、自动开户、下载组内包）",
    )
    parser.add_argument("--version", action="version", version=f"lab-enroll-client {__version__}")
    parser.add_argument("--server", required=True, help="登记服务地址，如 https://<工作站>:8787")
    parser.add_argument("--tls-fingerprint", required=True, help="管理员提供的 TLS 证书指纹 SHA256:<hex>")
    parser.add_argument("--code", required=True, help="一次性邀请码")
    parser.add_argument("--name", default="", help="姓名")
    parser.add_argument("--student-id", default="", help="学号或工号")
    parser.add_argument("--device", default="", help="设备名（默认本机主机名）")
    parser.add_argument("--key", default="", help="密钥路径（默认 ~/.ssh/lab_ed25519）")
    parser.add_argument("--out", default="", help="输出目录（默认 ./lab-enroll-<用户名>）")
    parser.add_argument("--known-hosts", default="", help="known_hosts 路径（默认 ~/.ssh/known_hosts）")
    parser.add_argument("--no-known-hosts", action="store_true", help="不写入 known_hosts")
    parser.add_argument("--yes", action="store_true", help="缺少密钥时直接生成，不询问")
    parser.add_argument("--force", action="store_true", help="输出目录非空时允许覆盖")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_enroll(args)


if __name__ == "__main__":
    raise SystemExit(main())
