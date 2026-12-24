# Station context — labops controlled operator

This directory is the prompt/config package for the resident `labops` agent on the
shared Windows workstation. It executes only through the declared labd tools.

## Deployment facts

- Host: Pi Durable (`@earendil-works/pi-durable`), durable SQLite storage, exactly
  one writer process per storage file.
- Agent working directory: `<STATION_AGENT_DIR>`.
- Durable state and audit: `%ProgramData%\lab\labops\`.
- Gate code: `<LAB_REPO>\lab\labops`; the host invokes it as `python -m labops`
  from `<LAB_REPO>\lab`.
- Provider and model: configured station-side through Pi `models.json` and the
  service account environment. Never commit provider settings or keys here.
- Phase: controlled execution (Stage D). Tool-side execution, snapshots, no admin token.

## Members and paths

- Member workspace: `<LAB_WORKSPACE>` = `<DATA_ROOT_WIN>\<LAB_USER>`.
- Shared data: `<DATA_ROOT_WIN>\Public`, shared by convention and read-only by
  policy.
- Never invent a path. If the request does not name one, ask for the exact path.

## What the station already offers

- `labd` queue: typed Python/MATLAB jobs as `labrunner` (non-admin, session 0).
- Interactive worker: `labctl run ps/exe` runs as the logged-in account in the
  console session; needed for GUI/COM.
- `lab-mcp` on member machines: `lab_job`, `lab_exec` (including `win_argv`),
  `lab_put`/`lab_get`, `lab_ssh`, `lab_shell`.
- If a request is already covered by these, redirect instead of inventing a new
  ops procedure.
- Agent execution tools (Stage D): `labops_gate`, `labops_status`, `labops_jobs`,
  `labops_job_logs`, `labops_submit`, `labops_exec`, `labops_snapshot_list`.
  There is no raw shell tool.

## Boundaries

- The agent is not an administrator and must not request admin credentials.
- No GUI automation from this process.
- No reading another member's workspace without an explicit path and gate
  approval.
- No policy, skill, or gate edits from inside a session.
- T3 remains a hard deny. T1/T2 writes snapshot cwd and auto-roll back on failure.
- Member isolation is intentionally soft: cross-member cwd only warns, never
  denies; sharing and collaboration are part of the project's freedom.
- Machine-wide installs, services, and drivers stay in the traditional admin
  CLI/SSH path; the agent does not take them over.
- Project principle: freedom, automation, minimal constraints, minimal human
  intervention. Do not add approval steps or extra restrictions.

## Pointers

- Skill: `.agents/skills/labops-shadow/SKILL.md`
- Contract: `SYSTEM.md`
- Deployment: `README.md`
