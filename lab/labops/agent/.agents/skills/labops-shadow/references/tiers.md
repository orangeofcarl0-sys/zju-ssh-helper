# labops tiers — examples for the shadow skill

This is a reference for the `labops-shadow` skill. It mirrors `guard.py`; the code
is authoritative when they drift.

The blacklist is an accident-reduction guardrail, not a security boundary. Any
allowed interpreter is a general-purpose execution primitive.

## T0 — read-only, auto-allow

Examples:

- `dir`, `Get-ChildItem`, `Get-Content`, `Test-Path`
- `whoami`, `hostname`, `systeminfo`, `nvidia-smi`
- `git status`, `git log`, `git diff`
- `python --version`, `pip list`

Notes: only when there is no pipe, redirection, `$()`, or other shell
metacharacter. `Get-*` and `Test-*` are treated as read-only by prefix.

## T1 — workspace-scoped mutation, reviewer decides

Examples:

- `New-Item` inside `<LAB_WORKSPACE>`
- copying or renaming files inside the workspace
- `git checkout`/`git apply` inside a workspace repository

The classifier only assigns T1 when every absolute path stays under `cwd`.
Relative paths are assumed to stay in the workspace; the reviewer must catch
traversal and junctions.

## T2 — elevated or ambiguous, reviewer decides

Examples:

- `pip install`, `npm install`, `winget install`, `msiexec`
- any interpreter invocation (`python script.py`, `powershell -File ...`) because
  the code is opaque
- network transfer (`curl`, `scp`, `git clone`)
- writes outside `cwd`
- ACL changes, environment/PATH changes

T2 is not "approved". It means the reviewer must justify an allow with
confidence ≥ 0.8 and the same tier.

## T3 — destructive/system-level, hard deny

Examples (non-exhaustive):

- `diskpart`, `format C:`, `bcdedit`, `bootrec`
- `vssadmin delete`, `wbadmin delete`, shadow-copy deletion
- `wevtutil cl`, `Clear-EventLog`
- Defender/firewall/audit/security policy changes
- `sc create|delete|config`, `New-Service`, SYSTEM scheduled tasks
- HKLM edits, `reg import`, `takeown`
- WSL as root, privileged containers, host PID/namespace
- encoded PowerShell, `IEX`, `DownloadString`, base64 decode
- `certutil -urlcache`, `bitsadmin`, `mshta`, remote `rundll32`/`regsvr32`
- credential dumping, SAM/NTDS access
- recursive deletion of system or shared-data roots

T3 is final even if the reviewer says allow. Do not propose an alternative
command with the same effect.

## T4 — untrusted code, queue

Examples:

- unsigned installers downloaded from the internet
- `curl ... | bash`, `iwr ... | iex`
- running a script or binary from a member-controlled directory without review

Only a sandbox may run T4. No sandbox exists yet, so T4 always ends in `queue`.

## Windows-specific notes

- GUI/COM programs need an interactive desktop session. Session 0 has no desktop;
  changing DCOM launch permissions does not create one. Route these requests to
  the interactive worker, not to the agent.
- `labrunner` is non-admin. Machine-wide installs and services are outside its
  rights and outside the shadow agent's authority.
- Prefer per-workspace `pip --target`, portable tools, and user-scope installs.
  They are still gated, but they avoid machine-wide changes.
- MATLAB licensing is bound to the interactive account; a job under `labrunner`
  can hang with no output. Treat MATLAB UI/license requests as
  `needs_interactive_worker`.
