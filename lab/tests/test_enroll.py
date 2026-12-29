"""Tests for lab/enroll (stdlib only; no real accounts or network needed)."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from enroll import lab_enroll
from enroll.admin import cert_fingerprint, create_invite, validate_invite_fields
from enroll.config import Config, ConfigError
from enroll.keys import (
    PubKeyError,
    extract_blob_from_authorized_line,
    known_hosts_entry,
    parse_host_key,
    parse_pubkey,
)
from enroll.provision import ProvisionError, Provisioner
from enroll.server import EnrollApp, RateLimiter, build_server, load_package, make_tls_context
from enroll.store import Audit, Store, StoreError, normalize_code


def have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def make_keypair(directory: Path, name: str = "lab_ed25519", comment: str = "tester@host") -> Path:
    path = directory / name
    directory.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ssh-keygen", "-t", "ed25519", "-a", "1", "-f", str(path), "-N", "", "-C", comment],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return path


def make_self_signed(directory: Path, host: str = "192.0.2.10"):
    directory.mkdir(parents=True, exist_ok=True)
    cert = directory / "cert.pem"
    key = directory / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "1",
            "-subj",
            "/CN=lab-enroll",
            "-addext",
            f"subjectAltName=IP:{host}",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return cert, key


class FakeSystem:
    """Minimal in-memory /etc/passwd + group backend for Provisioner tests."""

    def __init__(self, home_root: Path):
        self.home_root = home_root
        self.users = {}
        self.next_uid = 2000
        self.calls = []

    def add_user(self, name, uid, gid=None, groups=None):
        home = self.home_root / name
        home.mkdir(parents=True, exist_ok=True)
        self.users[name] = {
            "uid": uid,
            "gid": gid if gid is not None else uid,
            "home": str(home),
            "groups": list(groups or [name]),
        }

    def getpwnam(self, name):
        if name not in self.users:
            raise KeyError(name)
        item = self.users[name]
        return SimpleNamespace(pw_uid=item["uid"], pw_gid=item["gid"], pw_dir=item["home"], pw_name=name)

    def runner(self, args, *, check=True, timeout=60):
        self.calls.append(list(args))
        rc, out, err = 0, "", ""
        if args[:2] == ["id", "-nG"]:
            user = args[2]
            if user not in self.users:
                rc, err = 1, "no such user"
            else:
                out = " ".join(self.users[user]["groups"])
        elif args[:2] == ["getent", "group"]:
            if args[2] != "labmembers":
                rc = 2
        elif args[0] == "useradd":
            user = args[-1]
            uid = self.next_uid
            self.next_uid += 1
            self.add_user(user, uid)
        elif args[0] == "usermod":
            group, user = args[2], args[3]
            if user in self.users and group not in self.users[user]["groups"]:
                self.users[user]["groups"].append(group)
        else:
            rc, err = 1, f"unexpected command: {args}"
        return subprocess.CompletedProcess(args, rc, out, err)


def make_cfg(tmp: Path, **overrides) -> Config:
    data = {
        "bind": "127.0.0.1",
        "port": 8787,
        "state_dir": str(tmp / "state"),
        "package_path": str(tmp / "pkg" / "group-test.zip"),
        "workspace_root_linux": str(tmp / "work"),
        "workspace_root_windows": r"D:\lab-data",
        "home_root": str(tmp / "home"),
        "lab_host": "192.0.2.10",
        "ssh_port": 2222,
        "host_public_key_path": str(tmp / "ssh_host_ed25519_key.pub"),
        "tls_cert": str(tmp / "tls" / "cert.pem"),
        "tls_key": str(tmp / "tls" / "key.pem"),
        "invite_ttl_hours": 24,
        "max_failed_per_minute": 5,
        "labctl_relpath": "",
    }
    data.update(overrides)
    return Config.from_dict(data)


def make_package(path: Path) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("README.txt", "lab-mcp test package\n")
        zf.writestr("lab-mcp/install.ps1", "# test installer\n")
        zf.writestr("lab-mcp/install.sh", "#!/usr/bin/env bash\necho test\n")
        zf.writestr("group/config.local.json", '{"lab_host":"192.0.2.10"}\n')
    data = buf.getvalue()
    path.write_bytes(data)
    return data


@unittest.skipUnless(have("ssh-keygen"), "ssh-keygen not available")
class KeyTests(unittest.TestCase):
    def test_parse_matches_ssh_keygen(self):
        with tempfile.TemporaryDirectory() as td:
            pub = Path(str(make_keypair(Path(td))) + ".pub")
            text = pub.read_text(encoding="utf-8")
            info = parse_pubkey(text)
            self.assertEqual(info["type"], "ssh-ed25519")
            self.assertEqual(info["comment"], "tester@host")
            self.assertTrue(info["fingerprint"].startswith("SHA256:"))
            out = subprocess.run(["ssh-keygen", "-lf", str(pub)], capture_output=True, text=True, check=True).stdout
            self.assertIn(info["fingerprint"], out)

    def test_rejects_bad_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            pub = Path(str(make_keypair(Path(td))) + ".pub")
            line = pub.read_text(encoding="utf-8").strip()
            bad = [
                "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nabc\n-----END " + "OPENSSH PRIVATE KEY-----",
                line + "\n" + line,
                "no-port-forwarding " + line,
                "ssh-ed25519 !!!notbase64!!! comment",
                "ssh-unknown AAAA",
                "",
            ]
            for text in bad:
                with self.subTest(text=text[:30]):
                    with self.assertRaises(PubKeyError):
                        parse_pubkey(text)

    def test_extract_blob_from_authorized_line(self):
        blob = "AAAA" + "B" * 20
        self.assertEqual(extract_blob_from_authorized_line(f"no-agent-forwarding ssh-ed25519 {blob} x"), blob)
        self.assertIsNone(extract_blob_from_authorized_line("# comment"))
        self.assertIsNone(extract_blob_from_authorized_line(""))


class StoreTests(unittest.TestCase):
    def test_invite_lifecycle_and_token(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(os.path.join(td, "s.sqlite3"))
            inv = store.create_invite(user="u1", name="成员", student_id="S1", ttl_hours=1)
            self.assertEqual(len(normalize_code(inv["code"])), 16)
            self.assertEqual(store.invite_status(inv), "active")
            found = store.get_invite_by_code(inv["code"].lower().replace("-", " "))
            self.assertEqual(found["id"], inv["id"])
            self.assertIsNone(store.get_invite_by_code("SHORT"))
            self.assertTrue(store.consume_invite(inv["id"]))
            self.assertFalse(store.consume_invite(inv["id"]))
            self.assertEqual(store.invite_status(store.get_invite(inv["id"])), "used")
            token, _ = store.create_package_token(1, 5)
            self.assertIsNotNone(store.consume_package_token(token))
            self.assertIsNone(store.consume_package_token(token))
            self.assertIsNone(store.consume_package_token("short"))
            store.close()

    def test_revoke_and_expiry(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(os.path.join(td, "s.sqlite3"))
            inv1 = store.create_invite(user="u1", name="A", student_id="S1", ttl_hours=1)
            store.revoke_invite(code=inv1["code"])
            self.assertEqual(store.invite_status(store.get_invite(inv1["id"])), "revoked")
            inv2 = store.create_invite(user="u2", name="B", student_id="S2", ttl_hours=1)
            store.consume_invite(inv2["id"])
            with self.assertRaises(StoreError):
                store.revoke_invite(invite_id=inv2["id"])
            store.close()

    def test_audit_jsonl(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "audit.jsonl")
            audit = Audit(path)
            audit.write("enroll.denied", ip="127.0.0.1", reason="invite_invalid")
            lines = Path(path).read_text(encoding="utf-8").splitlines()
            self.assertEqual(json.loads(lines[0])["event"], "enroll.denied")
            self.assertNotIn("code", json.loads(lines[0]))


class ConfigTests(unittest.TestCase):
    def test_invalid_values_rejected(self):
        with self.assertRaises(ConfigError):
            Config.from_dict({"port": 0})
        with self.assertRaises(ConfigError):
            Config.from_dict({"port": "abc"})
        with self.assertRaises(ConfigError):
            Config.from_dict({"bind": ""})
        cfg = Config.from_dict({"port": 9443, "deny_groups": "sudo, wheel"})
        self.assertEqual(cfg.port, 9443)
        self.assertEqual(cfg.deny_groups, ["sudo", "wheel"])


@unittest.skipUnless(have("ssh-keygen"), "ssh-keygen not available")
class ProvisionTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.cfg = make_cfg(self.tmp)
        os.makedirs(self.cfg.workspace_root_linux, exist_ok=True)
        os.makedirs(self.cfg.home_root, exist_ok=True)
        self.system = FakeSystem(Path(self.cfg.home_root))
        self.pub_path = Path(str(make_keypair(self.tmp / "keys", "k1")) + ".pub")
        self.pub = parse_pubkey(self.pub_path.read_text(encoding="utf-8"))
        self.prov = Provisioner(
            self.cfg,
            runner=self.system.runner,
            getpwnam=self.system.getpwnam,
            chown=lambda path, uid, gid: None,
        )

    def tearDown(self):
        self.td.cleanup()

    def test_new_account_creates_account_workspace_and_key(self):
        invite = {"user": "newbie"}
        result = self.prov.provision(invite, self.pub)
        self.assertTrue(result["created_account"])
        self.assertEqual(result["user"], "newbie")
        self.assertIn("newbie", self.system.users)
        self.assertIn("labmembers", self.system.users["newbie"]["groups"])
        self.assertNotIn("sudo", self.system.users["newbie"]["groups"])
        self.assertTrue(os.path.isdir(result["workspace_linux"]))
        self.assertEqual(result["workspace_windows"], r"D:\lab-data\newbie")
        auth = Path(result["home"]) / ".ssh" / "authorized_keys"
        lines = auth.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("no-agent-forwarding,no-X11-forwarding ssh-ed25519 "))
        self.assertEqual(extract_blob_from_authorized_line(lines[0]), self.pub["blob"])
        self.assertFalse(result["key_already_present"])
        if os.name == "posix":
            import stat

            self.assertEqual(stat.S_IMODE(os.stat(auth).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(auth.parent).st_mode), 0o700)

    def test_existing_labmembers_account_and_casefold_workspace(self):
        self.system.add_user("lzy", 1004, groups=["lzy", "labmembers"])
        (Path(self.cfg.workspace_root_linux) / "LZY").mkdir()
        result = self.prov.provision({"user": "lzy"}, self.pub)
        self.assertFalse(result["created_account"])
        self.assertTrue(result["workspace_linux"].endswith("LZY"))
        self.assertEqual(result["workspace_windows"], r"D:\lab-data\LZY")
        self.assertFalse(any(call[0] == "useradd" for call in self.system.calls))

    def test_existing_sudo_group_denied(self):
        self.system.add_user("adm", 1005, groups=["adm", "labusers"])
        with self.assertRaises(ProvisionError) as ctx:
            self.prov.provision({"user": "adm"}, self.pub)
        self.assertIn("管理员权限组", str(ctx.exception))

    def test_reserved_and_bad_usernames_denied(self):
        for name in ("root", "labops", "BadName", "a", "x" * 40, "../evil"):
            with self.subTest(name=name):
                with self.assertRaises(ProvisionError):
                    self.prov.provision({"user": name}, self.pub)

    def test_existing_member_added_to_labmembers(self):
        self.system.add_user("old", 1006, groups=["old"])
        result = self.prov.provision({"user": "old"}, self.pub)
        self.assertIn("labmembers", self.system.users["old"]["groups"])
        self.assertFalse(result["created_account"])

    def test_duplicate_key_in_other_user_denied(self):
        self.system.add_user("other", 1007, groups=["other", "labmembers"])
        other_auth = Path(self.system.users["other"]["home"]) / ".ssh"
        other_auth.mkdir(parents=True)
        (other_auth / "authorized_keys").write_text(
            f"ssh-ed25519 {self.pub['blob']} stolen\n", encoding="utf-8"
        )
        with self.assertRaises(ProvisionError) as ctx:
            self.prov.provision({"user": "fresh"}, self.pub)
        self.assertIn("其他成员", str(ctx.exception))

    def test_idempotent_key_and_backup_existing(self):
        self.system.add_user("lzy", 1004, groups=["lzy", "labmembers"])
        home = Path(self.system.users["lzy"]["home"])
        (home / ".ssh").mkdir(mode=0o700)
        other = make_keypair(self.tmp / "keys", "k2")
        other_pub = parse_pubkey(Path(str(other) + ".pub").read_text(encoding="utf-8"))
        (home / ".ssh" / "authorized_keys").write_text(
            f"no-agent-forwarding,no-X11-forwarding {other_pub['line']}\n", encoding="utf-8"
        )
        result = self.prov.provision({"user": "lzy"}, self.pub)
        self.assertFalse(result["key_already_present"])
        auth = home / ".ssh" / "authorized_keys"
        text = auth.read_text(encoding="utf-8")
        self.assertEqual(len(text.splitlines()), 2)
        backups = list((home / ".ssh").glob("authorized_keys.bak-*"))
        self.assertEqual(len(backups), 1)
        # Re-running the same key must not append a duplicate or create another backup.
        result2 = self.prov.provision({"user": "lzy"}, self.pub)
        self.assertTrue(result2["key_already_present"])
        self.assertEqual(len(auth.read_text(encoding="utf-8").splitlines()), 2)
        self.assertEqual(len(list((home / ".ssh").glob("authorized_keys.bak-*"))), 1)

    def test_labctl_helper_created_for_new_account(self):
        tools = Path(self.cfg.workspace_root_linux) / "Public" / "Tools"
        tools.mkdir(parents=True)
        (tools / "labctl.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
        cfg = make_cfg(self.tmp, labctl_relpath="Public/Tools/labctl.sh")
        prov = Provisioner(cfg, runner=self.system.runner, getpwnam=self.system.getpwnam, chown=lambda *a: None)
        result = prov.provision({"user": "helper"}, self.pub)
        wrapper = Path(result["home"]) / "bin" / "labctl"
        self.assertTrue(wrapper.is_file())
        self.assertIn("labctl.sh", wrapper.read_text(encoding="utf-8"))


@unittest.skipUnless(have("ssh-keygen"), "ssh-keygen not available")
class AppTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.pkg = self.tmp / "pkg" / "group-test.zip"
        make_package(self.pkg)
        make_keypair(self.tmp, "ssh_host_ed25519_key", "root@host")
        self.cfg = make_cfg(self.tmp)
        os.makedirs(self.cfg.workspace_root_linux, exist_ok=True)
        os.makedirs(self.cfg.home_root, exist_ok=True)
        self.system = FakeSystem(Path(self.cfg.home_root))
        self.store = Store(self.cfg.db_path)
        self.prov = Provisioner(
            self.cfg, runner=self.system.runner, getpwnam=self.system.getpwnam, chown=lambda *a: None
        )
        self.app = EnrollApp(
            self.cfg,
            self.store,
            self.prov,
            package=load_package(self.cfg.package_path),
            audit=Audit(self.cfg.audit_path),
            limiter=RateLimiter(1000),
        )
        self.pub_path = Path(str(make_keypair(self.tmp / "userkeys", "lab_ed25519")) + ".pub")
        self.pub_text = self.pub_path.read_text(encoding="utf-8")
        self.pub = parse_pubkey(self.pub_text)

    def tearDown(self):
        self.store.close()
        self.td.cleanup()

    def payload(self, code, **overrides):
        data = {
            "code": code,
            "name": "测试成员",
            "student_id": "S001",
            "device": "TEST-PC",
            "pubkey": self.pub_text,
        }
        data.update(overrides)
        return data

    def test_success_response_and_one_time_package(self):
        inv = create_invite(self.cfg, self.store, name="测试成员", student_id="S001", user="testu")
        status, body = self.app.enroll(self.payload(inv["code"]), "127.0.0.1")
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"])
        self.assertEqual(body["user"], "testu")
        self.assertEqual(body["workspace_windows"], r"D:\lab-data\testu")
        self.assertEqual(body["host_fingerprint"], self.app.host_key["fingerprint"])
        self.assertTrue(body["host_known_hosts"].startswith("[192.0.2.10]:2222 ssh-ed25519 "))
        self.assertEqual(body["package"]["sha256"], load_package(self.pkg)["sha256"])
        # Invite cannot be used again.
        status2, body2 = self.app.enroll(self.payload(inv["code"]), "127.0.0.1")
        self.assertEqual(status2, 403)
        self.assertFalse(body2["ok"])
        # Package token works exactly once.
        token = body["package"]["download_path"].rsplit("/", 1)[-1]
        status3, data3 = self.app.take_package(token)
        self.assertEqual(status3, 200)
        self.assertEqual(hashlib.sha256(data3).hexdigest(), body["package"]["sha256"])
        status4, _ = self.app.take_package(token)
        self.assertEqual(status4, 404)

    def test_name_mismatch_wrong_code_and_bad_pubkey(self):
        inv = create_invite(self.cfg, self.store, name="测试成员", student_id="S001", user="u1")
        for payload, expected in [
            (self.payload(inv["code"], name="其他人"), 403),
            (self.payload(inv["code"], student_id="S999"), 403),
            (self.payload("AAAA-BBBB-CCCC-DDDD"), 403),
            (self.payload(inv["code"], pubkey="ssh-ed25519 not-valid"), 400),
            (self.payload(inv["code"], device=""), 400),
            (self.payload(inv["code"], name="x" * 100), 400),
        ]:
            with self.subTest(payload=payload):
                status, body = self.app.enroll(payload, "127.0.0.1")
                self.assertEqual(status, expected)
                self.assertFalse(body["ok"])
        # Failed attempts did not consume the invite.
        self.assertEqual(self.store.invite_status(self.store.get_invite(inv["id"])), "active")

    def test_duplicate_key_other_user_rejected_via_store(self):
        other = make_keypair(self.tmp / "other", "lab_ed25519")
        other_pub = Path(str(other) + ".pub").read_text(encoding="utf-8")
        inv1 = create_invite(self.cfg, self.store, name="甲", student_id="S1", user="userone")
        st1, _ = self.app.enroll(self.payload(inv1["code"], name="甲", student_id="S1", pubkey=other_pub), "127.0.0.1")
        self.assertEqual(st1, 200)
        inv2 = create_invite(self.cfg, self.store, name="乙", student_id="S2", user="usertwo")
        st2, body2 = self.app.enroll(
            self.payload(inv2["code"], name="乙", student_id="S2", pubkey=other_pub), "127.0.0.1"
        )
        self.assertEqual(st2, 409)
        self.assertIn("公钥", body2["error"])

    def test_rate_limit(self):
        limiter = RateLimiter(2, 60.0, clock=lambda: 100.0)
        app = EnrollApp(
            self.cfg,
            self.store,
            self.prov,
            package=load_package(self.cfg.package_path),
            audit=Audit(self.cfg.audit_path),
            limiter=limiter,
        )
        for _ in range(2):
            app.enroll(self.payload("NOPE-NOPE-NOPE-NOPE"), "1.2.3.4")
        status, _ = app.enroll(self.payload("NOPE-NOPE-NOPE-NOPE"), "1.2.3.4")
        self.assertEqual(status, 429)
        # Other IPs are unaffected.
        status2, _ = app.enroll(self.payload("NOPE-NOPE-NOPE-NOPE"), "5.6.7.8")
        self.assertEqual(status2, 403)


@unittest.skipUnless(have("ssh-keygen") and have("openssl"), "ssh-keygen/openssl not available")
class EndToEndTlsTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.pkg_bytes = make_package(self.tmp / "pkg" / "group-test.zip")
        make_keypair(self.tmp, "ssh_host_ed25519_key", "root@host")
        make_self_signed(self.tmp / "tls")
        self.cfg = make_cfg(self.tmp)
        os.makedirs(self.cfg.workspace_root_linux, exist_ok=True)
        os.makedirs(self.cfg.home_root, exist_ok=True)
        self.system = FakeSystem(Path(self.cfg.home_root))
        self.store = Store(self.cfg.db_path)
        self.prov = Provisioner(
            self.cfg, runner=self.system.runner, getpwnam=self.system.getpwnam, chown=lambda *a: None
        )
        self.app = EnrollApp(
            self.cfg,
            self.store,
            self.prov,
            package=load_package(self.cfg.package_path),
            audit=Audit(self.cfg.audit_path),
            limiter=RateLimiter(1000),
        )
        self.httpd = build_server(
            self.cfg, self.app, bind="127.0.0.1", port=0, ssl_context=make_tls_context(self.cfg)
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.tls_fp = cert_fingerprint(self.cfg.tls_cert)
        self.key = make_keypair(self.tmp / "userkeys", "lab_ed25519")
        self.inv = create_invite(self.cfg, self.store, name="测试成员", student_id="S001", user="testu")

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self.store.close()
        self.td.cleanup()

    def run_client(self, **overrides):
        out = io.StringIO()
        err = io.StringIO()
        argv = [
            "--server",
            f"https://127.0.0.1:{self.port}",
            "--tls-fingerprint",
            self.tls_fp,
            "--code",
            self.inv["code"],
            "--name",
            "测试成员",
            "--student-id",
            "S001",
            "--device",
            "TEST-PC",
            "--key",
            str(self.key),
            "--out",
            str(self.tmp / "out"),
            "--known-hosts",
            str(self.tmp / "known_hosts"),
            "--yes",
        ]
        args = lab_enroll.build_parser().parse_args(argv)
        for key, value in overrides.items():
            setattr(args, key, value)
        rc = lab_enroll.run_enroll(args, out=out, err=err)
        return rc, out.getvalue(), err.getvalue()

    def test_full_enrollment_flow(self):
        rc, out, err = self.run_client()
        self.assertEqual(rc, 0, err)
        self.assertIn("登记成功", out)
        out_dir = self.tmp / "out"
        self.assertTrue((out_dir / "group-test.zip").is_file())
        self.assertEqual((out_dir / "group-test.zip").read_bytes(), self.pkg_bytes)
        self.assertTrue((out_dir / "lab-mcp" / "install.ps1").is_file())
        kh = (self.tmp / "known_hosts").read_text(encoding="utf-8")
        self.assertIn("[192.0.2.10]:2222 ssh-ed25519 ", kh)
        auth = Path(self.system.users["testu"]["home"]) / ".ssh" / "authorized_keys"
        self.assertIn("ssh-ed25519 ", auth.read_text(encoding="utf-8"))
        self.assertEqual(self.store.invite_status(self.store.get_invite(self.inv["id"])), "used")
        # Second use is rejected.
        rc2, _, err2 = self.run_client(out=str(self.tmp / "out2"))
        self.assertEqual(rc2, 2)
        self.assertIn("邀请码", err2)

    def test_tls_pin_mismatch_aborts_before_submit(self):
        rc, _, err = self.run_client(tls_fingerprint="0" * 64)
        self.assertEqual(rc, 2)
        self.assertIn("TLS 证书指纹不匹配", err)
        self.assertEqual(self.store.invite_status(self.store.get_invite(self.inv["id"])), "active")
        self.assertNotIn("testu", self.system.users)

    def test_known_hosts_conflict_aborts(self):
        kh = self.tmp / "known_hosts"
        kh.write_text("[192.0.2.10]:2222 ssh-ed25519 AAAAexistingkey comment\n", encoding="utf-8")
        rc, _, err = self.run_client()
        self.assertEqual(rc, 2)
        self.assertIn("known_hosts", err)


@unittest.skipUnless(have("ssh-keygen"), "ssh-keygen not available")
class ClientHelperTests(unittest.TestCase):
    def test_normalize_pin(self):
        raw = "ab" * 32
        self.assertEqual(lab_enroll.normalize_tls_fingerprint(raw), raw)
        self.assertEqual(lab_enroll.normalize_tls_fingerprint("SHA256:" + raw), raw)
        self.assertEqual(lab_enroll.normalize_tls_fingerprint("SHA256:" + ":".join(raw[i : i + 2] for i in range(0, 64, 2))), raw)
        with self.assertRaises(lab_enroll.ClientError):
            lab_enroll.normalize_tls_fingerprint("short")

    def test_parse_server(self):
        self.assertEqual(lab_enroll.parse_server("https://192.0.2.10:8787"), ("192.0.2.10", 8787))
        self.assertEqual(lab_enroll.parse_server("https://example.test"), ("example.test", 443))
        for bad in ("http://192.0.2.10:8787", "https://192.0.2.10:8787/path", "ftp://x", ""):
            with self.subTest(bad=bad):
                with self.assertRaises(lab_enroll.ClientError):
                    lab_enroll.parse_server(bad)

    def test_update_known_hosts(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "known_hosts"
            line = "[192.0.2.10]:2222 ssh-ed25519 AAAAtestkey"
            self.assertEqual(lab_enroll.update_known_hosts(path, line), "added")
            self.assertEqual(lab_enroll.update_known_hosts(path, line), "present")
            with self.assertRaises(lab_enroll.ClientError):
                lab_enroll.update_known_hosts(path, "[192.0.2.10]:2222 ssh-ed25519 AAAAotherkey")

    def test_safe_extract_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("../evil.txt", "x")
            with self.assertRaises(lab_enroll.ClientError):
                lab_enroll.safe_extract(buf.getvalue(), Path(td) / "out")
            self.assertFalse((Path(td) / "evil.txt").exists())


class AdminValidationTests(unittest.TestCase):
    def test_validate_invite_fields(self):
        cfg = Config()
        ok = validate_invite_fields(cfg, name="成员", student_id="S001", user="lzy")
        self.assertEqual(ok["user"], "lzy")
        for user in ("root", "labops", "Bad", "a", ""):
            with self.subTest(user=user):
                with self.assertRaises(StoreError):
                    validate_invite_fields(cfg, name="成员", student_id="S001", user=user)
        with self.assertRaises(StoreError):
            validate_invite_fields(cfg, name="", student_id="S001", user="lzy")
        with self.assertRaises(StoreError):
            validate_invite_fields(cfg, name="成员", student_id="bad id", user="lzy")


if __name__ == "__main__":
    unittest.main()
