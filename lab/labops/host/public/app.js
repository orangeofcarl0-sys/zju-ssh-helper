const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const state = {
  status: null,
  overview: null,
  decisions: [],
  entries: [],
  tasks: {},
  jobs: [],
  snapshots: [],
  usage: null,
  csrf: "",
  user: "",
  jobFilter: "all",
  jobQuery: "",
  decisionFilter: "all",
  nextCursor: null,
  selectedJob: null,
  streamOpen: new Set(),
  entriesLoaded: false,
};

const els = {
  modeBadge: $("#mode-badge"),
  connection: $("#connection"),
  connectionText: $("#connection-text"),
  userChip: $("#user-chip"),
  modelChip: $("#model-chip"),
  reviewerChip: $("#reviewer-chip"),
  themeToggle: $("#theme-toggle"),
  logout: $("#logout"),
  kpiQueued: $("#kpi-queued"),
  kpiRunning: $("#kpi-running"),
  kpiDone: $("#kpi-done"),
  kpiDenied: $("#kpi-denied"),
  kpiSnapshots: $("#kpi-snapshots"),
  kpiDisk: $("#kpi-disk"),
  kpiDiskNote: $("#kpi-disk-note"),
  jobsBody: $("#jobs-body"),
  jobsEmpty: $("#jobs-empty"),
  jobsTable: $(".data-table"),
  jobSearch: $("#job-search"),
  jobFilters: $("#job-filters"),
  decisionFilters: $("#decision-filters"),
  decisionsList: $("#decisions-list"),
  decisionsEmpty: $("#decisions-empty"),
  transcript: $("#transcript"),
  transcriptEmpty: $("#transcript-empty"),
  earlier: $("#earlier"),
  stickTranscript: $("#stick-transcript"),
  snapshotsList: $("#snapshots-list"),
  snapshotsEmpty: $("#snapshots-empty"),
  tasksList: $("#tasks-list"),
  tasksEmpty: $("#tasks-empty"),
  footerAudit: $("#footer-audit"),
  footerUptime: $("#footer-uptime"),
  usage: $("#usage"),
  jobDialog: $("#job-dialog"),
  drawerState: $("#drawer-state"),
  drawerId: $("#drawer-id"),
  drawerBody: $("#drawer-body"),
  drawerClose: $("#drawer-close"),
  requestDialog: $("#request-dialog"),
  requestForm: $("#request-form"),
  requestPreview: $("#request-preview"),
  requestError: $("#request-error"),
  requestIntent: $("#request-intent"),
  requestUser: $("#request-user"),
  requestCwd: $("#request-cwd"),
  requestCommand: $("#request-command"),
  requestArgv: $("#request-argv"),
  requestTimeout: $("#request-timeout"),
  requestSubmit: $("#request-submit"),
  toasts: $("#toasts"),
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) {
    node.className = className;
  }
  if (text !== undefined) {
    node.textContent = text;
  }
  return node;
}

function icon(name, className = "icon") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", className);
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

async function getJson(url) {
  const response = await fetch(url, { cache: "no-store" });
  if (response.status === 401) {
    window.location.replace("/login");
    throw new Error("authentication required");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `${response.status} ${response.statusText}`);
  }
  return data;
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date);
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${Math.round(seconds % 60)}s`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

function formatJobDuration(job) {
  const start = job.started_at ? new Date(job.started_at).getTime() : null;
  const end = job.ended_at ? new Date(job.ended_at).getTime() : null;
  if (start && end) return formatDuration((end - start) / 1000);
  return "—";
}

function formatBytes(value) {
  const bytes = Number(value) || 0;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

const STATE_LABELS = {
  done: "完成",
  failed: "失败",
  running: "运行中",
  queued: "排队",
  timeout: "超时",
  canceled: "已取消",
  lost: "丢失",
  oom: "内存不足",
};
const FAILED_STATES = new Set(["failed", "timeout", "lost", "oom"]);

function stateLabel(value) {
  return STATE_LABELS[value] || value || "未知";
}

function stateClass(value) {
  return FAILED_STATES.has(value) ? "state-failed" : `state-${value || "unknown"}`;
}

function toast(message, type = "info") {
  const node = el("div", `toast is-${type}`, message);
  els.toasts.append(node);
  window.setTimeout(() => node.remove(), 4200);
}

function renderConnection() {
  const open = state.streamOpen.size;
  els.connection.classList.remove("is-online", "is-offline", "is-pending");
  if (open === 3) {
    els.connection.classList.add("is-online");
    els.connectionText.textContent = "SSE 已连接";
  } else if (open > 0) {
    els.connection.classList.add("is-pending");
    els.connectionText.textContent = `SSE ${open}/3`;
  } else {
    els.connection.classList.add("is-offline");
    els.connectionText.textContent = "SSE 重连中";
  }
}

function renderUser() {
  els.userChip.textContent = state.user ? `@${state.user}` : "未登录";
  els.userChip.title = `当前登录身份：${state.user || "未知"}（仅用于归属/审计）`;
  if (els.requestUser && state.user) {
    els.requestUser.value = state.user;
  }
}

function renderStatus() {
  const data = state.status;
  if (!data) return;
  if (data.user && data.user !== state.user) {
    state.user = data.user;
    renderUser();
  }
  const controlled = data.mode === "controlled";
  els.modeBadge.textContent = controlled ? "CONTROLLED" : "SHADOW";
  els.modeBadge.classList.toggle("is-controlled", controlled);
  els.modeBadge.classList.toggle("is-shadow", !controlled);
  els.modelChip.textContent = data.model || "no model";
  els.modelChip.title = `operator：${data.model || "未配置"}`;
  els.reviewerChip.textContent = data.reviewer_configured ? "reviewer on" : "reviewer off";
  els.reviewerChip.classList.toggle("is-on", Boolean(data.reviewer_configured));
  els.reviewerChip.title = data.reviewer_configured
    ? "reviewer 已配置：T2 走第二意见（T1 自动放行）"
    : "reviewer 未配置：T2 默认拒绝（T1 自动放行）";
  els.footerUptime.textContent = `uptime ${formatDuration(data.uptime_sec)}`;
}

function renderKpis() {
  const overview = state.overview;
  const queued = overview ? overview.queue : state.jobs.filter((job) => job.state === "queued").length;
  const running = overview ? overview.running : state.jobs.filter((job) => job.state === "running").length;
  const done = state.jobs.filter((job) => job.state === "done").length;
  const denied = state.decisions.filter((row) => row.decision === "deny").length;
  els.kpiQueued.textContent = String(queued);
  els.kpiRunning.textContent = String(running);
  els.kpiDone.textContent = String(done);
  els.kpiDenied.textContent = String(denied);
  els.kpiSnapshots.textContent = String(state.snapshots.length);
  if (overview?.disk) {
    const disk = overview.disk;
    const free = Number(disk.free_gb);
    const percent = Number(disk.percent);
    els.kpiDisk.textContent = Number.isFinite(free) ? `${free.toFixed(1)} GB` : "–";
    els.kpiDiskNote.textContent = `${overview.stale ? "缓存 · " : ""}${Number.isFinite(percent) ? percent.toFixed(1) : "?"}% 已用 / ${disk.total_gb ?? "?"} GB`;
    els.kpiDisk.classList.toggle("is-danger", Number.isFinite(percent) && percent >= 95);
    els.kpiDisk.classList.toggle("is-warning", Number.isFinite(percent) && percent >= 90 && percent < 95);
  } else {
    els.kpiDisk.textContent = "–";
    els.kpiDiskNote.textContent = "labd 不可用";
    els.kpiDisk.classList.remove("is-danger", "is-warning");
  }
  $("#tab-count-jobs").textContent = String(state.jobs.length);
  $("#tab-count-decisions").textContent = String(state.decisions.length);
  $("#tab-count-snapshots").textContent = String(state.snapshots.length);
  $("#tab-count-tasks").textContent = String(Object.keys(state.tasks).length);
  const latest = state.decisions[0];
  els.footerAudit.textContent = latest ? `审计 #${latest.seq}` : "审计 –";
}

function renderUsage() {
  const usage = state.usage;
  if (!usage || typeof usage !== "object") {
    els.usage.textContent = "usage 不可用";
    return;
  }
  const parts = [];
  if (usage.totalTokens) parts.push(`tokens ${usage.totalTokens}`);
  if (usage.input) parts.push(`in ${usage.input}`);
  if (usage.output) parts.push(`out ${usage.output}`);
  if (usage.cacheRead) parts.push(`cache ${usage.cacheRead}`);
  if (typeof usage.cost === "number") parts.push(`$${usage.cost.toFixed(4)}`);
  els.usage.textContent = parts.length ? `usage ${parts.join(" · ")}` : "usage –";
}

function matchesJobFilter(job) {
  if (state.jobFilter === "all") return true;
  if (state.jobFilter === "failed") return FAILED_STATES.has(job.state);
  if (state.jobFilter === "queued") return job.state === "queued";
  return job.state === state.jobFilter;
}

function jobMatchesQuery(job) {
  const query = state.jobQuery.trim().toLowerCase();
  if (!query) return true;
  return [job.id, job.kind, job.origin, job.request_id, job.requested_by, job.cwd, job.state]
    .filter(Boolean)
    .some((value) => String(value).toLowerCase().includes(query));
}

function renderJobs() {
  const rows = state.jobs.filter((job) => matchesJobFilter(job) && jobMatchesQuery(job));
  els.jobsBody.replaceChildren();
  els.jobsTable.hidden = rows.length === 0;
  els.jobsEmpty.hidden = rows.length > 0;
  if (!rows.length) {
    els.jobsEmpty.querySelector(".empty-title").textContent = state.jobs.length
      ? "没有匹配的作业"
      : "还没有作业";
    els.jobsEmpty.querySelector(".empty-note").textContent = state.jobs.length
      ? "调整状态筛选或搜索关键字。"
      : "新建一条请求，agent 完成 gate 后会出现在这里。";
    return;
  }
  for (const job of rows) {
    const tr = document.createElement("tr");
    tr.tabIndex = 0;
    tr.setAttribute("aria-label", `打开作业 ${job.id}`);

    const stateCell = document.createElement("td");
    stateCell.append(el("span", `state-pill ${stateClass(job.state)}`, stateLabel(job.state)));
    tr.append(stateCell);

    const idCell = document.createElement("td");
    idCell.append(el("div", "job-id", `#${job.id}`));
    idCell.append(el("div", "job-sub", job.requested_by ? `by ${job.requested_by}` : job.origin || ""));
    tr.append(idCell);

    const kindCell = document.createElement("td");
    kindCell.className = "cell-mono";
    kindCell.textContent = job.kind || "—";
    tr.append(kindCell);

    const originCell = document.createElement("td");
    originCell.append(el("div", "cell-muted", job.origin || "—"));
    if (job.request_id) originCell.append(el("div", "job-sub mono", job.request_id));
    tr.append(originCell);

    const exitCell = document.createElement("td");
    exitCell.className = "cell-mono";
    exitCell.textContent = job.exit_code === null || job.exit_code === undefined ? "—" : String(job.exit_code);
    tr.append(exitCell);

    const snapshotCell = document.createElement("td");
    snapshotCell.append(
      el("span", `snapshot-chip${job.snapshot ? " has-snapshot" : ""}`, job.snapshot ? "已快照" : "—"),
    );
    tr.append(snapshotCell);

    const timeCell = document.createElement("td");
    timeCell.append(el("div", "cell-muted", formatDate(job.submitted_at)));
    timeCell.append(el("div", "job-sub", formatJobDuration(job)));
    tr.append(timeCell);

    tr.addEventListener("click", () => openJob(job));
    tr.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openJob(job);
      }
    });
    els.jobsBody.append(tr);
  }
}

function renderDrawer(job) {
  els.drawerState.className = `state-pill ${stateClass(job.state)}`;
  els.drawerState.textContent = stateLabel(job.state);
  els.drawerId.textContent = `#${job.id}`;
  els.drawerBody.replaceChildren();

  const meta = document.createElement("dl");
  meta.className = "meta-grid";
  const addMeta = (label, value) => {
    meta.append(el("dt", "", label));
    meta.append(el("dd", "", value === undefined || value === null || value === "" ? "—" : String(value)));
  };
  addMeta("类型", job.kind);
  addMeta("来源", job.origin);
  addMeta("请求 ID", job.request_id);
  addMeta("请求人", job.requested_by);
  addMeta("工作目录", job.cwd);
  addMeta("退出码", job.exit_code);
  addMeta("提交", formatDate(job.submitted_at));
  addMeta("开始", formatDate(job.started_at));
  addMeta("结束", formatDate(job.ended_at));
  addMeta("耗时", formatJobDuration(job));
  els.drawerBody.append(meta);

  if (job.error) {
    const errorSection = el("section");
    errorSection.append(el("div", "section-title", "错误"));
    errorSection.append(el("div", "error-box", job.error));
    els.drawerBody.append(errorSection);
  }

  if (job.snapshot) {
    const snapshotSection = el("section");
    snapshotSection.append(el("div", "section-title", "快照"));
    const box = el("div", "snapshot-detail");
    if (Array.isArray(job.snapshot)) {
      box.textContent = `${job.snapshot.length} 个路径`;
    } else if (job.snapshot.paths) {
      box.append(el("div", "", `auto rollback: ${job.snapshot.auto_rollback ? "on" : "off"}`));
      const list = document.createElement("ul");
      for (const path of job.snapshot.paths) {
        list.append(el("li", "mono", path));
      }
      box.append(list);
    } else {
      box.textContent = "已创建快照";
    }
    snapshotSection.append(box);
    els.drawerBody.append(snapshotSection);
  }

  const logSection = el("section");
  const logTitle = el("div", "section-title");
  logTitle.append(el("span", "", "日志尾部"));
  const logActions = el("div", "log-actions");
  const downloadLink = document.createElement("a");
  downloadLink.className = "ghost-button";
  downloadLink.textContent = "下载";
  downloadLink.href = `/api/jobs/${encodeURIComponent(job.id)}/logs?download=1`;
  downloadLink.setAttribute("download", `${job.id}.log`);
  logActions.append(downloadLink);
  const copyButton = el("button", "ghost-button", "复制");
  copyButton.type = "button";
  copyButton.append(icon("copy"));
  copyButton.addEventListener("click", async () => {
    const text = $("#drawer-logs")?.textContent || "";
    try {
      await navigator.clipboard.writeText(text);
      toast("日志已复制", "success");
    } catch {
      toast("复制失败，请手动选择", "error");
    }
  });
  logActions.append(copyButton);
  logTitle.append(logActions);
  logSection.append(logTitle);
  const logs = el("pre", "code-block log-block", "读取中…");
  logs.id = "drawer-logs";
  logSection.append(logs);
  const logNote = el("div", "log-note");
  logNote.id = "drawer-log-note";
  logNote.hidden = true;
  logSection.append(logNote);
  els.drawerBody.append(logSection);

  loadJobLogs(job.id);
}

async function loadJobLogs(jobId) {
  const logs = $("#drawer-logs");
  if (!logs) return;
  try {
    const data = await getJson(`/api/jobs/${encodeURIComponent(jobId)}/logs`);
    const text = Array.isArray(data.lines) ? data.lines.join("\n") : "";
    logs.textContent = text || "(无输出)";
    const note = $("#drawer-log-note");
    if (note) {
      note.hidden = !data.truncated;
      note.textContent = data.truncated ? "日志超过 512KB，仅显示尾部；下载同样只包含尾部。" : "";
    }
  } catch (error) {
    logs.textContent = `日志读取失败：${error.message}`;
    const note = $("#drawer-log-note");
    if (note) note.hidden = true;
  }
}

function openJob(job) {
  state.selectedJob = job;
  renderDrawer(job);
  if (!els.jobDialog.open) {
    els.jobDialog.showModal();
  }
}

async function openJobById(jobId) {
  let job = state.jobs.find((item) => item.id === jobId);
  if (!job) {
    try {
      const data = await getJson("/api/jobs?limit=500");
      state.jobs = data.jobs || [];
      renderJobs();
      job = state.jobs.find((item) => item.id === jobId);
    } catch {
      job = null;
    }
  }
  if (!job) {
    job = { id: jobId, state: "unknown", cwd: "" };
  }
  openJob(job);
}

function renderDecisions() {
  const rows = state.decisions.filter(
    (row) => state.decisionFilter === "all" || row.decision === state.decisionFilter,
  );
  els.decisionsList.replaceChildren();
  els.decisionsEmpty.hidden = rows.length > 0;
  if (!rows.length) {
    els.decisionsEmpty.querySelector(".empty-title").textContent = state.decisions.length
      ? "没有匹配的决策"
      : "还没有 gate 决策";
    return;
  }
  for (const row of rows) {
    const card = el("article", "decision-card");
    const tierCol = el("div", "decision-tier");
    tierCol.append(el("span", `tier tier-${row.tier || "?"}`, row.tier || "?"));
    const confidence = document.createElement("progress");
    confidence.className = `confidence confidence-${row.decision || "unknown"}`;
    confidence.max = 100;
    confidence.value = Math.round((Number(row.confidence) || 0) * 100);
    confidence.title = `confidence ${Math.round((Number(row.confidence) || 0) * 100)}%`;
    tierCol.append(confidence);
    card.append(tierCol);

    const main = el("div", "decision-main");
    const head = el("div", "decision-head");
    head.append(el("span", `decision-pill ${row.decision || ""}`, row.decision || "?"));
    head.append(el("span", "", `${Math.round((Number(row.confidence) || 0) * 100)}%`));
    head.append(el("span", "", `#${row.seq}`));
    head.append(el("span", "", formatDate(row.ts)));
    if (row.request_id) head.append(el("span", "mono", row.request_id));
    if (row.result && row.result !== "ok") head.append(el("span", "", row.result));
    main.append(head);

    if (row.command) {
      main.append(el("div", "decision-command", row.command));
    }
    if (Array.isArray(row.reasons) && row.reasons.length) {
      const list = el("ul", "reason-list");
      for (const reason of row.reasons) {
        list.append(el("li", "", reason));
      }
      main.append(list);
    }
    card.append(main);
    els.decisionsList.append(card);
  }
}

function isToolMessage(text) {
  return typeof text === "string" && text.startsWith("[tool]");
}

function messageNode(message) {
  const role = String(message.role || "unknown");
  const node = el("div", `msg msg-${role}`);
  node.append(el("div", "msg-role", role));
  const text = message.text || "(empty)";
  const body = el("pre", `msg-text${isToolMessage(text) ? " is-tool" : ""}`, text);
  node.append(body);
  return node;
}

function renderEntries() {
  const stick = els.stickTranscript.checked;
  const nearBottom =
    els.transcript.scrollHeight - els.transcript.scrollTop - els.transcript.clientHeight < 90;
  els.transcript.replaceChildren();
  els.transcriptEmpty.hidden = state.entries.length > 0;
  if (!state.entries.length) {
    return;
  }
  for (const entry of state.entries) {
    for (const message of entry.messages || []) {
      els.transcript.append(messageNode(message));
    }
  }
  if (stick && nearBottom) {
    els.transcript.scrollTop = els.transcript.scrollHeight;
  }
}

function renderSnapshots() {
  els.snapshotsList.replaceChildren();
  els.snapshotsEmpty.hidden = state.snapshots.length > 0;
  for (const snapshot of state.snapshots) {
    const paths = Array.isArray(snapshot.paths) ? snapshot.paths : [];
    const bytes = paths.reduce((total, path) => total + (Number(path.bytes) || 0), 0);
    const card = el("article", "snapshot-card");
    const head = el("div", "snapshot-head");
    head.append(el("span", "snapshot-id", snapshot.job_id || "unknown"));
    head.append(
      el(
        "span",
        `snapshot-chip${snapshot.auto_rollback ? " has-snapshot" : ""}`,
        snapshot.auto_rollback ? "自动回滚" : "手动",
      ),
    );
    card.append(head);

    const meta = document.createElement("dl");
    meta.className = "snapshot-meta";
    const add = (label, value) => {
      meta.append(el("dt", "", label));
      meta.append(el("dd", "", value));
    };
    add("创建", formatDate(snapshot.created));
    add("路径", snapshot.cwd || "—");
    add("内容", `${paths.length} 项 · ${formatBytes(bytes)}`);
    card.append(meta);

    const actions = el("div", "snapshot-actions");
    const button = el("button", "ghost-button", "查看作业");
    button.type = "button";
    button.addEventListener("click", () => openJobById(snapshot.job_id));
    actions.append(button);
    card.append(actions);
    els.snapshotsList.append(card);
  }
}

function renderTasks() {
  const tasks = Object.entries(state.tasks || {});
  els.tasksList.replaceChildren();
  els.tasksEmpty.hidden = tasks.length > 0;
  for (const [id, node] of tasks) {
    const card = el("article", "task-card");
    card.append(el("div", "task-id", `#${id}`));
    const status = node.state?.status ?? node.status ?? "?";
    const phase = node.state?.phase ?? node.phase ?? "";
    card.append(el("div", "task-meta", `${status}${phase ? ` · ${phase}` : ""}`));
    const owner = node.ownerConversationId ?? node.owner?.conversationId;
    if (owner !== undefined) {
      card.append(el("div", "task-meta", `owner ${owner}`));
    }
    els.tasksList.append(card);
  }
}

function renderAll() {
  renderUser();
  renderStatus();
  renderKpis();
  renderUsage();
  renderJobs();
  renderDecisions();
  renderEntries();
  renderSnapshots();
  renderTasks();
}

async function refreshStatus() {
  state.status = await getJson("/api/status");
  renderStatus();
  renderKpis();
}

async function refreshOverview() {
  const data = await getJson("/api/overview");
  state.overview = data.overview;
  renderKpis();
}

async function refreshUsage() {
  const data = await getJson("/api/usage");
  state.usage = data.usage;
  renderUsage();
}

async function refreshJobs() {
  const data = await getJson("/api/jobs?limit=500");
  state.jobs = data.jobs || [];
  renderJobs();
  renderKpis();
}

async function refreshDecisions() {
  const data = await getJson("/api/decisions?limit=200");
  state.decisions = (data.items || []).slice().reverse();
  renderDecisions();
  renderKpis();
}

async function refreshSnapshots() {
  const data = await getJson("/api/snapshots");
  state.snapshots = data.items || [];
  renderSnapshots();
  renderKpis();
}

async function refreshTasks() {
  const data = await getJson("/api/tasks");
  state.tasks = data.tasks?.tasks || {};
  renderTasks();
  renderKpis();
}

async function refreshSession() {
  const data = await getJson("/api/session");
  state.csrf = data.csrf || "";
  state.user = data.user || "";
  renderUser();
}

async function refreshEntries(reset) {
  if (reset) {
    state.nextCursor = null;
  }
  const query = new URLSearchParams({ limit: "50" });
  if (!reset && state.nextCursor) {
    query.set("cursor", state.nextCursor);
  }
  const data = await getJson(`/api/entries?${query.toString()}`);
  const page = (data.items || []).slice().reverse();
  state.entries = reset ? page : [...page, ...state.entries];
  state.nextCursor = data.next || null;
  els.earlier.hidden = !state.nextCursor;
  state.entriesLoaded = true;
  renderEntries();
}

function activateTab(name) {
  for (const tab of $$(".tab")) {
    const active = tab.dataset.tab === name;
    tab.classList.toggle("is-active", active);
    tab.setAttribute("aria-selected", String(active));
  }
  for (const panel of $$(".tab-panel")) {
    const active = panel.id === `panel-${name}`;
    panel.classList.toggle("is-active", active);
    panel.hidden = !active;
  }
  if (name === "jobs") {
    renderJobs();
  }
}

function updateRequestPreview() {
  const request = buildRequest({ validate: false });
  els.requestPreview.textContent = JSON.stringify(request, null, 2);
}

function buildRequest({ validate = true } = {}) {
  const argv = els.requestArgv.value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  let command = els.requestCommand.value.trim();
  if (!command && argv.length) {
    command = argv[0].split(/[\\/]/).pop() || argv[0];
  }
  const intent = els.requestIntent.value;
  const cwd = els.requestCwd.value.trim();
  const user = state.user || els.requestUser.value.trim();
  const timeout = Number.parseInt(els.requestTimeout.value, 10);
  if (validate) {
    if (!command) throw new Error("命令展示串不能为空");
    if (intent === "execute" && !argv.length) throw new Error("execute 请求需要至少一个 argv 参数");
    if (intent === "execute" && !cwd) throw new Error("execute 请求需要工作目录 cwd");
    if (els.requestTimeout.value && (!Number.isFinite(timeout) || timeout <= 0)) {
      throw new Error("超时必须是正整数秒");
    }
  }
  const request = { intent, command, argv };
  if (user) request.user = user;
  if (cwd) request.cwd = cwd;
  if (Number.isFinite(timeout) && timeout > 0) request.timeout_sec = timeout;
  return request;
}

function openRequestDialog() {
  els.requestError.textContent = "";
  try {
    els.requestCwd.value = localStorage.getItem("labops-last-cwd") || "";
  } catch {
    // localStorage can be unavailable; the form still works.
  }
  els.requestUser.value = state.user || "";
  updateRequestPreview();
  if (!els.requestDialog.open) {
    els.requestDialog.showModal();
  }
  els.requestCommand.focus();
}

function closeRequestDialog() {
  if (els.requestDialog.open) {
    els.requestDialog.close();
  }
}

async function submitRequest(event) {
  event.preventDefault();
  els.requestError.textContent = "";
  let request;
  try {
    request = buildRequest({ validate: true });
  } catch (error) {
    els.requestError.textContent = error.message;
    return;
  }
  els.requestSubmit.disabled = true;
  try {
    const response = await fetch("/api/requests", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": state.csrf },
      body: JSON.stringify(request),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.ok) {
      els.requestError.textContent = data.error || `提交失败（${response.status}）`;
      return;
    }
    try {
      localStorage.setItem("labops-last-cwd", request.cwd || "");
    } catch {
      // Ignore storage failures.
    }
    closeRequestDialog();
    toast(`已入队 ${data.request_id}`, "success");
    window.setTimeout(() => void refreshJobs().catch(() => {}), 1200);
  } catch (error) {
    els.requestError.textContent = `提交失败：${error.message}`;
  } finally {
    els.requestSubmit.disabled = false;
  }
}

function schedule(kind) {
  const action = {
    transcript: () => refreshEntries(true),
    tasks: () => refreshTasks(),
    decisions: () => refreshDecisions(),
  }[kind];
  action?.().catch((error) => {
    if (error.message !== "authentication required") {
      toast(`${kind} 刷新失败：${error.message}`, "error");
    }
  });
}

function connectStreams() {
  for (const kind of ["transcript", "tasks", "decisions"]) {
    const source = new EventSource(`/api/stream/${kind}`);
    source.addEventListener("open", () => {
      state.streamOpen.add(kind);
      renderConnection();
    });
    source.addEventListener("update", () => schedule(kind));
    source.addEventListener("error", () => {
      state.streamOpen.delete(kind);
      renderConnection();
    });
  }
}

function toggleTheme() {
  const current = document.documentElement.dataset.theme === "light" ? "light" : "dark";
  const next = current === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  document.documentElement.dataset.themeSource = "manual";
  try {
    localStorage.setItem("labops-theme", next);
  } catch {
    // Non-persistent theme is still usable.
  }
}

async function logout() {
  try {
    await fetch("/api/logout", { method: "POST" });
  } finally {
    window.location.replace("/login");
  }
}

// Events

for (const tab of $$(".tab")) {
  tab.addEventListener("click", () => activateTab(tab.dataset.tab));
}

els.jobFilters.addEventListener("click", (event) => {
  const button = event.target.closest("[data-state]");
  if (!button) return;
  state.jobFilter = button.dataset.state;
  for (const item of $$(".filter", els.jobFilters)) {
    item.classList.toggle("is-active", item === button);
  }
  renderJobs();
});

els.decisionFilters.addEventListener("click", (event) => {
  const button = event.target.closest("[data-decision]");
  if (!button) return;
  state.decisionFilter = button.dataset.decision;
  for (const item of $$(".filter", els.decisionFilters)) {
    item.classList.toggle("is-active", item === button);
  }
  renderDecisions();
});

els.jobSearch.addEventListener("input", () => {
  state.jobQuery = els.jobSearch.value;
  renderJobs();
});

$("#jobs-refresh").addEventListener("click", () => {
  refreshJobs().catch((error) => toast(`作业刷新失败：${error.message}`, "error"));
});

$("#tasks-refresh").addEventListener("click", () => {
  refreshTasks().catch((error) => toast(`任务刷新失败：${error.message}`, "error"));
});

$("#new-request").addEventListener("click", openRequestDialog);
$("#request-close").addEventListener("click", closeRequestDialog);
$("#request-cancel").addEventListener("click", closeRequestDialog);
els.requestForm.addEventListener("submit", submitRequest);
for (const input of [
  els.requestIntent,
  els.requestUser,
  els.requestCwd,
  els.requestCommand,
  els.requestArgv,
  els.requestTimeout,
]) {
  input.addEventListener("input", updateRequestPreview);
  input.addEventListener("change", updateRequestPreview);
}

els.themeToggle.addEventListener("click", toggleTheme);
els.logout.addEventListener("click", logout);

els.drawerClose.addEventListener("click", () => els.jobDialog.close());
els.jobDialog.addEventListener("click", (event) => {
  if (event.target === els.jobDialog) {
    els.jobDialog.close();
  }
});
els.requestDialog.addEventListener("click", (event) => {
  if (event.target === els.requestDialog) {
    closeRequestDialog();
  }
});

els.earlier.addEventListener("click", () => {
  refreshEntries(false).catch((error) => toast(`加载更早失败：${error.message}`, "error"));
});

window.addEventListener("keydown", (event) => {
  const target = event.target;
  const typing =
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement;
  if (event.key === "/" && !typing && !event.metaKey && !event.ctrlKey && !event.altKey) {
    event.preventDefault();
    activateTab("jobs");
    els.jobSearch.focus();
  }
});

// Boot

async function boot() {
  renderConnection();
  await Promise.allSettled([
    refreshSession(),
    refreshStatus(),
    refreshOverview(),
    refreshUsage(),
    refreshJobs(),
    refreshDecisions(),
    refreshEntries(true),
    refreshSnapshots(),
    refreshTasks(),
  ]);
  renderAll();
  connectStreams();
  window.setInterval(() => {
    void refreshJobs().catch(() => {});
    void refreshOverview().catch(() => {});
  }, 10000);
  window.setInterval(() => {
    void refreshStatus().catch(() => {});
    void refreshUsage().catch(() => {});
    void refreshDecisions().catch(() => {});
    void refreshSnapshots().catch(() => {});
    void refreshTasks().catch(() => {});
  }, 30000);
}

boot().catch((error) => {
  if (error.message !== "authentication required") {
    toast(`初始化失败：${error.message}`, "error");
  }
});
