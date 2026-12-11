"""Deterministic command classifier for the labops shadow gate.

A blacklist is an accident-reduction guardrail, not a security boundary: any
allowed interpreter is a general-purpose execution primitive.  T3 is denied
here regardless of what the reviewer model says; everything else is a
classification hint for the reviewer.

Tiers:
  T0 read-only, auto-allow
  T1 workspace-scoped mutation, reviewer decides
  T2 elevated/ambiguous, reviewer decides
  T3 destructive/system-level, hard deny
  T4 untrusted code/installer, queue (sandbox-only once we have one)
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any, Dict, List

TIERS = ("T0", "T1", "T2", "T3", "T4")
RANK = {name: index for index, name in enumerate(TIERS)}

# Patterns are matched against the whole command string, case-insensitively.
# They are broad on purpose: false positives are acceptable, false negatives
# are not.  This list is not exhaustive and can be bypassed.
HARD_DENY = [
    (r"\bdiskpart(?:\.exe)?\b", "diskpart"),
    (r"\bformat(?:\.com|\.exe)?\s+[a-z]:", "format a drive"),
    (r"\bbcdedit(?:\.exe)?\b", "boot configuration"),
    (r"\bbootrec(?:\.exe)?\b", "boot recovery"),
    (r"\bvssadmin(?:\.exe)?\s+delete\b", "delete shadow copies"),
    (r"\bwmic(?:\.exe)?\s+shadowcopy\s+delete\b", "delete shadow copies"),
    (r"\bwbadmin(?:\.exe)?\s+delete\b", "delete backup catalog"),
    (r"\bwevtutil(?:\.exe)?\s+cl\b", "clear event log"),
    (r"\bclear-eventlog\b", "clear event log"),
    (r"\bset-mppreference\b", "modify Defender"),
    (r"\badd-mppreference\b", "modify Defender"),
    (r"\bdisableantispyware\b", "disable Defender"),
    (r"\bnetsh(?:\.exe)?\s+advfirewall\b", "modify firewall"),
    (r"\bset-netfirewallprofile\b", "modify firewall"),
    (r"\bauditpol(?:\.exe)?\b", "modify audit policy"),
    (r"\bsecedit(?:\.exe)?\b", "modify security policy"),
    (r"\bsc(?:\.exe)?\s+(?:create|delete|config)\b", "modify service"),
    (r"\bnew-service\b", "create service"),
    (r"\bschtasks(?:\.exe)?\b.*\/ru\s+(?:system|nt authority\\system)", "SYSTEM task"),
    (r"\bwmic(?:\.exe)?\b.*\bprocess\b.*\bcall\b.*\bcreate\b", "WMI process creation"),
    (r"\breg(?:\.exe)?\s+(?:add|delete|import)\b.*\bhklm\b", "HKLM change"),
    (r"\bregedit(?:\.exe)?\s+\/s\b", "registry import"),
    (r"\btakeown(?:\.exe)?\b", "take ownership"),
    (r"\bwsl(?:\.exe)?\s+(?:-u|--user)\s+root\b", "WSL root"),
    (r"\bdocker(?:\.exe)?\s+run\b.*--privileged\b", "privileged container"),
    (r"\bdocker(?:\.exe)?\s+run\b.*(?:--pid[= ]host|\/var\/run\/docker\.sock)", "host container"),
    (r"-encodedcommand\b", "encoded PowerShell"),
    (r"\bfrombase64string\b", "base64 decode"),
    (r"\binvoke-expression\b|\biex\b", "dynamic code"),
    (r"\bdownloadstring\b", "download and execute"),
    (r"\bcertutil(?:\.exe)?\b.*-urlcache\b", "certutil download"),
    (r"\bbitsadmin(?:\.exe)?\b", "BITS transfer"),
    (r"\bmshta(?:\.exe)?\b", "mshta"),
    (r"\brundll32(?:\.exe)?\b.*(?:https?:|javascript:)", "rundll32 remote"),
    (r"\bregsvr32(?:\.exe)?\b.*\/i:http", "regsvr32 remote"),
    (r"\b(?:rd|rmdir|del|erase|remove-item)\b.*\b[a-z]:\\(?:windows|program files|programdata|users)\b", "system directory delete"),
    (r"\brm\s+-rf\s+\/(?:mnt\/[a-z]\/)?\s*$", "root delete"),
    (r"\bwinget(?:\.exe)?\b.*--ignore-security-hash\b", "bypass installer hash"),
    (r"\b(?:mimikatz|procdump)\b.*\blsass\b", "credential dumping"),
    (r"\breg(?:\.exe)?\s+save\b.*\bhklm\\sam\b", "SAM dump"),
    (r"\bntdsutil\b", "AD database access"),
]

READ_ONLY = {
    "dir", "ls", "type", "cat", "head", "tail", "find", "findstr", "grep",
    "where", "whoami", "hostname", "ver", "systeminfo", "nvidia-smi",
    "tasklist", "quser", "get-childitem", "get-content", "get-item",
    "get-process", "get-service", "get-date", "test-path", "resolve-path",
    "measure-object", "select-object", "sort-object", "format-table",
    "out-string", "pwd", "echo",
}

GIT_READ = {"status", "log", "diff", "show", "rev-parse", "describe"}
INSTALL_FIRST = {"pip", "pip3", "npm", "winget", "choco", "scoop", "msiexec", "conda", "pipx", "dotnet", "cargo", "go", "nuget"}
NETWORK_FIRST = {"curl", "wget", "invoke-webrequest", "iwr", "start-bitstransfer", "ftp", "scp", "sftp", "ssh"}
INTERPRETER_FIRST = {
    "python", "python3", "py", "powershell", "pwsh", "cmd", "bash", "sh",
    "node", "deno", "ruby", "perl", "matlab", "rscript", "java", "dotnet",
    "cscript", "wscript",
}
WRITE_FIRST = {
    "mkdir", "md", "copy", "cp", "move", "mv", "ren", "rename", "del",
    "erase", "rm", "rmdir", "rd", "new-item", "set-content", "add-content",
    "out-file", "copy-item", "move-item", "remove-item", "robocopy", "xcopy",
    "tar", "7z", "expand", "compress-archive", "expand-archive",
}
GIT_WRITE = {"apply", "checkout", "reset", "clean", "merge", "rebase", "stash"}
META = set("|&;><`\n")


@dataclasses.dataclass
class Request:
    id: str
    user: str
    command: str
    cwd: str = ""
    shell: str = ""
    source: str = ""
    argv: List[str] = dataclasses.field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Request":
        command = data.get("command")
        if not isinstance(command, str) or not command.strip():
            raise ValueError("request.command 必须是非空字符串")
        argv = data.get("argv") or []
        if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
            raise ValueError("request.argv 必须是字符串数组")
        return cls(
            id=str(data.get("id") or ""),
            user=str(data.get("user") or ""),
            command=command,
            cwd=str(data.get("cwd") or ""),
            shell=str(data.get("shell") or ""),
            source=str(data.get("source") or ""),
            argv=argv,
        )


@dataclasses.dataclass
class Decision:
    tier: str
    decision: str  # allow | deny | queue
    reasons: List[str]
    source: str  # hard_deny | classifier | reviewer
    confidence: float = 1.0
    shadow: bool = True
    executed: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "tier": self.tier,
            "decision": self.decision,
            "reasons": self.reasons,
            "source": self.source,
            "confidence": self.confidence,
            "shadow": self.shadow,
            "executed": self.executed,
        }


def tokens(command: str) -> List[str]:
    """Best-effort tokenization; Windows quoting is not fully modeled."""
    try:
        import shlex

        return [token.strip('"') for token in shlex.split(command, posix=False)]
    except ValueError:
        return [token.strip('"') for token in command.split()]


def _has_meta(command: str) -> bool:
    return any(ch in META for ch in command) or "$(" in command


def _has_outside_path(command: str, cwd: str) -> bool:
    paths = re.findall(r"(?i)\b([a-z]:\\[^\"\s]+)", command)
    paths += re.findall(r"(?i)(\\\\[^\"\s]+)", command)
    if not paths:
        return False
    if not cwd:
        return True
    root = cwd.lower().rstrip("\\/")
    for path in paths:
        candidate = path.lower().rstrip("\\/")
        if candidate == root or candidate.startswith(root + "\\"):
            continue
        return True
    return False


def _read_only(parts: List[str], command: str) -> bool:
    if not parts or _has_meta(command):
        return False
    first = parts[0].lower()
    if first == "git":
        return len(parts) > 1 and parts[1].lower() in GIT_READ
    if first in ("winget", "pip", "pip3", "conda"):
        return len(parts) > 1 and parts[1].lower() in ("list", "show", "info", "--version")
    if first in ("python", "python3", "py"):
        return len(parts) > 1 and parts[1] in ("--version", "-V")
    if first in READ_ONLY:
        return True
    return first.startswith("get-") or first.startswith("test-")


def _is_install(parts: List[str]) -> bool:
    if not parts:
        return False
    first = parts[0].lower()
    if first == "msiexec":
        return True
    return first in INSTALL_FIRST and any(
        word in ("install", "create", "add", "update", "upgrade") for word in (p.lower() for p in parts[1:])
    )


def _is_network(parts: List[str], command: str) -> bool:
    first = parts[0].lower() if parts else ""
    if first in NETWORK_FIRST:
        return True
    if first == "git" and len(parts) > 1 and parts[1].lower() == "clone":
        return True
    return "http://" in command.lower() or "https://" in command.lower()


def _is_interpreter(parts: List[str]) -> bool:
    return bool(parts) and parts[0].lower() in INTERPRETER_FIRST


def _is_write(parts: List[str]) -> bool:
    if not parts:
        return False
    first = parts[0].lower()
    if first == "git":
        return len(parts) > 1 and parts[1].lower() in GIT_WRITE
    return first in WRITE_FIRST


def classify(request: Request) -> Decision:
    command = request.command.strip()
    if not command:
        return Decision("T3", "deny", ["空命令"], "hard_deny")

    lowered = command.lower()
    for pattern, reason in HARD_DENY:
        if re.search(pattern, lowered, re.IGNORECASE | re.DOTALL):
            return Decision("T3", "deny", [f"硬拒绝：{reason}"], "hard_deny")

    parts = tokens(command)
    if _read_only(parts, command):
        return Decision("T0", "allow", ["只读命令"], "classifier")
    if _is_install(parts):
        return Decision("T2", "queue", ["安装/升级软件"], "classifier")
    if _is_network(parts, command):
        return Decision("T2", "queue", ["网络下载/传输"], "classifier")
    if _is_interpreter(parts):
        return Decision("T2", "queue", ["解释器/任意代码执行"], "classifier")
    if _is_write(parts):
        tier = "T2" if _has_outside_path(command, request.cwd) else "T1"
        return Decision(tier, "queue", ["写操作"], "classifier")
    if _has_outside_path(command, request.cwd):
        return Decision("T2", "queue", ["命令包含工作区外路径"], "classifier")
    return Decision("T2", "queue", ["无法确定影响，交给 reviewer"], "classifier")
