"""Account/workspace/authorized_keys provisioning for lab-enroll.

Runs as root on the workstation (WSL). All external commands use argv lists
(no shell). The module is injectable so tests can exercise it without real
accounts or root.
"""
from __future__ import annotations

import ntpath
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, Optional, Tuple

try:  # POSIX only; Windows dev/tests always inject getpwnam.
    import pwd
except ImportError:  # pragma: no cover
    pwd = None  # type: ignore[assignment]

from .config import Config
from .keys import extract_blob_from_authorized_line

USER_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
AUTH_OPTIONS = "no-agent-forwarding,no-X11-forwarding"


class ProvisionError(RuntimeError):
    pass


@dataclass
class AccountInfo:
    user: str
    uid: int
    gid: int
    group: str
    home: str
    created: bool


def _default_runner(args, *, check=True, timeout=60, capture_output=True, text=True):
    return subprocess.run(
        args,
        check=False,
        stdout=subprocess.PIPE if capture_output else None,
        stderr=subprocess.PIPE if capture_output else None,
        text=text,
        timeout=timeout,
    )


class Provisioner:
    def __init__(
        self,
        cfg: Config,
        *,
        runner: Optional[Callable[..., Any]] = None,
        getpwnam: Optional[Callable[[str], Any]] = None,
        chown: Optional[Callable[[str, int, int], None]] = None,
        now: Optional[Callable[[], datetime]] = None,
    ):
        self.cfg = cfg
        self._runner = runner or _default_runner
        if getpwnam is None:
            if pwd is None:
                raise ProvisionError("当前平台没有 pwd 模块，无法解析系统账户")
            getpwnam = pwd.getpwnam
        self._getpwnam = getpwnam
        self._chown_fn = chown
        self._now = now or datetime.now

    # -- helpers -------------------------------------------------------------

    def _run(self, args, *, check: bool = True, timeout: int = 60):
        try:
            result = self._runner(args, check=check, timeout=timeout)
        except FileNotFoundError as exc:
            raise ProvisionError(f"系统命令不存在：{args[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise ProvisionError(f"系统命令超时：{args[0]}") from exc
        if check and getattr(result, "returncode", 1) != 0:
            detail = (getattr(result, "stderr", "") or "").strip().splitlines()
            tail = detail[-1] if detail else ""
            raise ProvisionError(f"系统命令失败：{args[0]}（exit {result.returncode}）{('：' + tail) if tail else ''}")
        return result

    def _chown(self, path: str, uid: int, gid: int) -> None:
        if self._chown_fn is not None:
            self._chown_fn(path, uid, gid)
            return
        chown_fn = getattr(os, "chown", None)
        if chown_fn is None:
            return
        try:
            chown_fn(path, uid, gid)
        except PermissionError:
            return
        except OSError:
            return

    def _chmod(self, path: str, mode: int) -> None:
        try:
            os.chmod(path, mode)
        except OSError:
            pass

    def _groups(self, user: str):
        result = self._run(["id", "-nG", user])
        return [part for part in str(result.stdout or "").split() if part]

    # -- validation ----------------------------------------------------------

    def validate_username(self, user: str) -> str:
        user = str(user or "").strip()
        if not USER_RE.match(user):
            raise ProvisionError(
                "用户名必须是小写字母开头、只含小写字母/数字/下划线/连字符的 2–32 位字符串"
            )
        if user.casefold() in {item.casefold() for item in self.cfg.reserved_users}:
            raise ProvisionError(f"用户名 {user} 是保留/服务名，不能用于自助开户")
        return user

    # -- provisioning steps --------------------------------------------------

    def _ensure_account(self, user: str) -> AccountInfo:
        try:
            entry = self._getpwnam(user)
        except KeyError:
            entry = None

        deny = {g.casefold() for g in self.cfg.deny_groups}
        if entry is not None:
            if int(entry.pw_uid) < 1000:
                raise ProvisionError("该账户是系统账户，不能用于成员开户")
            groups = self._groups(user)
            if deny.intersection(g.casefold() for g in groups):
                raise ProvisionError("该账户属于管理员权限组，需管理员人工处理")
            if self.cfg.member_group not in groups:
                self._run(["usermod", "-aG", self.cfg.member_group, user])
                groups = self._groups(user)
                if self.cfg.member_group not in groups:
                    raise ProvisionError(f"无法把账户加入 {self.cfg.member_group} 组")
            return AccountInfo(
                user=user,
                uid=int(entry.pw_uid),
                gid=int(entry.pw_gid),
                group=str(self.cfg.member_group),
                home=str(entry.pw_dir),
                created=False,
            )

        group_check = self._run(["getent", "group", self.cfg.member_group], check=False)
        if getattr(group_check, "returncode", 1) != 0:
            raise ProvisionError(f"成员组 {self.cfg.member_group} 不存在，需管理员先建组")
        self._run(["useradd", "-m", "-s", "/bin/bash", "-U", user])
        self._run(["usermod", "-aG", self.cfg.member_group, user])
        try:
            created_entry = self._getpwnam(user)
        except KeyError as exc:
            raise ProvisionError("账户创建后无法查询（请检查 /etc/passwd）") from exc
        groups = self._groups(user)
        if deny.intersection(g.casefold() for g in groups):
            raise ProvisionError("账户创建后属于管理员权限组，请管理员检查默认组配置")
        if self.cfg.member_group not in groups:
            raise ProvisionError(f"无法把账户加入 {self.cfg.member_group} 组")
        self._chmod(created_entry.pw_dir, 0o750)
        return AccountInfo(
            user=user,
            uid=int(created_entry.pw_uid),
            gid=int(created_entry.pw_gid),
            group=str(self.cfg.member_group),
            home=str(created_entry.pw_dir),
            created=True,
        )

    def _ensure_workspace(self, user: str) -> Tuple[str, str]:
        root = self.cfg.workspace_root_linux
        if not os.path.isdir(root):
            raise ProvisionError(f"工作区根目录不存在：{root}")
        chosen = None
        try:
            entries = list(os.scandir(root))
        except OSError as exc:
            raise ProvisionError(f"无法读取工作区根目录：{root}: {exc}") from exc
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False):
                continue
            if entry.name.casefold() != user.casefold():
                continue
            if chosen is None or entry.name == user:
                chosen = entry.name
        if chosen is None:
            chosen = user
            target = os.path.join(root, chosen)
            try:
                os.mkdir(target, 0o777)
            except FileExistsError:
                pass
            except OSError as exc:
                raise ProvisionError(f"无法创建工作区目录：{target}: {exc}") from exc
            try:
                os.chmod(target, 0o777)
            except OSError:
                pass
        target = os.path.join(root, chosen)
        if os.path.islink(target) or not os.path.isdir(target):
            raise ProvisionError(f"工作区路径不是普通目录：{target}")
        windows_path = ntpath.join(self.cfg.workspace_root_windows, chosen)
        return target, windows_path

    def _ensure_labctl(self, account: AccountInfo) -> None:
        relpath = (self.cfg.labctl_relpath or "").strip()
        if not relpath:
            return
        source = os.path.join(self.cfg.workspace_root_linux, relpath)
        if not os.path.isfile(source):
            return
        bin_dir = os.path.join(account.home, "bin")
        try:
            os.makedirs(bin_dir, mode=0o755, exist_ok=True)
            wrapper = os.path.join(bin_dir, "labctl")
            if not os.path.exists(wrapper):
                content = f'#!/usr/bin/env bash\nexec bash {shlex.quote(source)} "$@"\n'
                with open(wrapper, "w", encoding="utf-8") as handle:
                    handle.write(content)
                self._chmod(wrapper, 0o755)
            self._chown(bin_dir, account.uid, account.gid)
            self._chown(wrapper, account.uid, account.gid)
            bashrc = os.path.join(account.home, ".bashrc")
            if os.path.isfile(bashrc):
                with open(bashrc, encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
                if 'export PATH="$HOME/bin:$PATH"' not in text:
                    with open(bashrc, "a", encoding="utf-8") as handle:
                        handle.write('\n# labctl / 本地入口\nexport PATH="$HOME/bin:$PATH"\n')
                self._chown(bashrc, account.uid, account.gid)
        except OSError:
            # Convenience only; never fail enrollment because ~/bin/labctl failed.
            return

    def _check_other_users(self, user: str, blob: str) -> None:
        try:
            entries = list(os.scandir(self.cfg.home_root))
        except OSError:
            return
        for entry in entries:
            if entry.name == user:
                continue
            if not entry.is_dir(follow_symlinks=False):
                continue
            auth = os.path.join(self.cfg.home_root, entry.name, ".ssh", "authorized_keys")
            try:
                if os.path.islink(auth) or not os.path.isfile(auth):
                    continue
                with open(auth, encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
            except OSError:
                continue
            for line in text.splitlines():
                if extract_blob_from_authorized_line(line) == blob:
                    raise ProvisionError("该公钥已登记到其他成员账户；一人一钥，请为本人重新生成密钥")

    def _register_key(self, account: AccountInfo, pubkey: Dict[str, str]) -> bool:
        home = account.home
        ssh_dir = os.path.join(home, ".ssh")
        auth = os.path.join(ssh_dir, "authorized_keys")
        if os.path.islink(home):
            raise ProvisionError("家目录是符号链接，拒绝写入")
        if os.path.islink(ssh_dir):
            raise ProvisionError(".ssh 是符号链接，拒绝写入")
        if os.path.exists(ssh_dir) and not os.path.isdir(ssh_dir):
            raise ProvisionError(".ssh 不是目录，拒绝写入")
        os.makedirs(ssh_dir, mode=0o700, exist_ok=True)
        self._chown(ssh_dir, account.uid, account.gid)
        self._chmod(ssh_dir, 0o700)

        if os.path.islink(auth):
            raise ProvisionError("authorized_keys 是符号链接，拒绝写入")
        existing = ""
        exists = os.path.exists(auth)
        if exists:
            if not os.path.isfile(auth):
                raise ProvisionError("authorized_keys 不是普通文件，拒绝写入")
            with open(auth, encoding="utf-8", errors="replace") as handle:
                existing = handle.read()

        self._check_other_users(account.user, pubkey["blob"])

        present = any(
            extract_blob_from_authorized_line(line) == pubkey["blob"] for line in existing.splitlines()
        )
        if not present:
            if exists:
                stamp = self._now().strftime("%Y%m%d-%H%M%S")
                backup = f"{auth}.bak-{stamp}"
                shutil.copy2(auth, backup)
                self._chown(backup, account.uid, account.gid)
                self._chmod(backup, 0o600)
            new_line = f"{AUTH_OPTIONS} {pubkey['line']}\n"
            if existing and not existing.endswith("\n"):
                new_line = "\n" + new_line
            flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(auth, flags, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(new_line)
        self._chown(auth, account.uid, account.gid)
        self._chmod(auth, 0o600)
        return present

    # -- public entry --------------------------------------------------------

    def provision(self, invite: Dict[str, Any], pubkey: Dict[str, str]) -> Dict[str, Any]:
        user = self.validate_username(invite.get("user", ""))
        account = self._ensure_account(user)
        workspace_linux, workspace_windows = self._ensure_workspace(user)
        if account.created:
            self._ensure_labctl(account)
        already_present = self._register_key(account, pubkey)
        return {
            "user": account.user,
            "uid": account.uid,
            "gid": account.gid,
            "group": account.group,
            "home": account.home,
            "created_account": account.created,
            "workspace_linux": workspace_linux,
            "workspace_windows": workspace_windows,
            "key_already_present": already_present,
        }
