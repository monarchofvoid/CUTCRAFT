"use strict";
/* Queue & Agents (plan section 9). The whole panel is a pure function of the run's event log: the reducer below is a line-for-line
   mirror of cutcraft/events/reducer.py, so replaying the log (or reconnecting) always reproduces exactly what the server holds. */
const TERMINAL_RUN = ["completed", "failed", "cancelled"];
const ICON = { queued: "\u25CB", ready: "\u25D4", running: "\u25CF", gate_check: "\u25CF", retrying: "\u21BB", done: "\u2713", failed: "\u2715", skipped: "\u00BB", awaiting_approval: "\u23F8", cancelled: "\u2298" };
const STATUS_TEXT = { queued: "waiting", ready: "starting", running: "working", gate_check: "checking", retrying: "retrying", done: "done", failed: "failed", skipped: "skipped", awaiting_approval: "needs you", cancelled: "cancelled" };

const Q = {
  rid: null, view: null, es: null, open: new Set(), ops: [], timer: 0, announce: "", replaying: false, replayTimer: 0,
  active() { return !!this.view && !TERMINAL_RUN.includes(this.view.status); },
};

// ------------------------------------------------------------------ reducer (mirror of events/reducer.py)
function qEmptyView() { return { status: "planning", template: "", autonomy: "auto", order: [], tasks: {}, revision: null, verdict: null, notes: "", last_seq: 0, error: "" }; }
function qTask(v, tid) {
  return (v.tasks[tid] ||= { task_id: tid, agent: "", label: "", status: "queued", attempts: 0, progress: 0, message: "", cached: false, fallback: false, scope: "whole", gates: [], decisions: [], ops: [], handoffs: [], artifacts: [], warnings: [], proposal: null, reverted: false, error: "", mutates: false, resource: "" });
}
function qApply(v, e) {
  const t = e.type, d = e.data || {}, tid = e.task_id;
  v.last_seq = e.seq;
  if (t === "run.planned") {
    Object.assign(v, { template: d.template || "", autonomy: d.autonomy || "auto", notes: d.notes || "" });
    if (v.status === "planning") v.status = "running";
    v.order = d.tasks.map((x) => x.task_id);
    for (const x of d.tasks) Object.assign(qTask(v, x.task_id), { agent: x.agent, label: x.label || "", scope: x.scope || "whole", mutates: !!x.mutates, resource: x.resource || "", depends_on: x.depends_on || [] });
  } else if (t === "run.recovered") {
    for (const x of d.requeued || []) Object.assign(qTask(v, x), { status: "queued", message: "" });
  } else if (t === "run.status") {
    v.status = d.status;
  } else if (["run.completed", "run.failed", "run.cancelled"].includes(t)) {
    v.status = t.split(".")[1]; v.revision = d.revision ?? v.revision; v.verdict = d.verdict ?? v.verdict; v.error = d.error || "";
  } else if (tid) {
    const k = qTask(v, tid);
    if (t === "task.ready") k.status = "ready";
    else if (t === "task.started") { Object.assign(k, { status: "running", attempts: d.attempt ?? k.attempts + 1, progress: 0, message: "", error: "" }); k.gates = []; }
    else if (t === "task.progress") Object.assign(k, { progress: d.fraction ?? k.progress, message: d.message || "" });
    else if (t === "task.decision") k.decisions.push(d.note);
    else if (t === "gate.result") { k.gates = k.gates.filter((g) => g.gate !== d.gate).concat([{ gate: d.gate, status: d.status, severity: d.severity, measured: d.measured, threshold: d.threshold, detail: d.detail }]); }
    else if (t === "task.retrying") { k.status = "retrying"; k.message = d.reason || ""; k.fallback = d.strategy === "fallback" || k.fallback; }
    else if (t === "op.applied") { k.ops.push({ name: d.name, message: d.message, targets: d.targets, summary: d.summary }); v.revision = d.revision ?? v.revision; }
    else if (t === "op.proposed") k.proposal = { diff: d.diff || [], ops: d.ops || [] };
    else if (t === "awaiting_approval") k.status = "awaiting_approval";
    else if (t === "handoff.posted") k.handoffs.push({ to: d.to, note: d.note });
    else if (t === "artifact.created") k.artifacts.push(d.ref);
    else if (t === "task.reverted") { k.reverted = true; v.revision = d.revision ?? v.revision; }
    else if (["task.done", "task.failed", "task.skipped", "task.cancelled"].includes(t)) {
      k.status = t.split(".")[1];
      if (t === "task.done") k.progress = 1;
      Object.assign(k, { cached: !!d.cached, fallback: !!d.fallback || k.fallback, warnings: d.warnings || [], error: d.error || "" });
      k.proposal = null;
      if (d.attempts) k.attempts = d.attempts;
    }
  }
  return v;
}
const qReduce = (events) => events.reduce((v, e) => qApply(v, e), qEmptyView());

// ------------------------------------------------------------------ stream
const Queue = {
  async loadLatest() {
    if (!S.pid || !S.agents) return this.reset();
    const runs = await api(`/api/projects/${S.pid}/runs`).catch(() => []);
    if (!runs.length) return this.reset();
    if (Q.rid !== runs[0].id) this.open(runs[0].id);
  },
  reset() { this.close(); Q.rid = null; Q.view = null; renderQueue(); },
  close() { if (Q.es) { Q.es.close(); Q.es = null; } clearTimeout(Q.replayTimer); Q.replaying = false; },
  open(rid) {
    this.close();
    Q.rid = rid; Q.view = qEmptyView(); Q.open = new Set();
    Q.replaying = true; clearTimeout(Q.replayTimer); Q.replayTimer = setTimeout(() => (Q.replaying = false), 600);  // the first burst is the stored log, not live edits
    const es = new EventSource(`/api/runs/${rid}/events`);
    Q.es = es;
    es.onmessage = (m) => this.onEvent(JSON.parse(m.data));
    es.addEventListener("end", () => { es.close(); if (Q.es === es) Q.es = null; });
    renderQueue();
  },
  onEvent(e) {
    qApply(Q.view, e);
    const d = e.data || {};
    if (e.type === "task.started" || e.type === "task.done") Q.announce = `${agentRole(e.agent)} ${e.type === "task.done" ? "finished" : "started"}`;
    if (e.type === "task.failed") Q.announce = `${agentRole(e.agent)} failed`;
    if (e.type === "awaiting_approval") { Q.announce = `${agentRole(e.agent)} needs your approval`; showRightTab("queue"); }
    if (e.type === "run.status" && d.status === "awaiting_user") showRightTab("queue");
    if (e.type === "op.applied") { Q.ops.push({ ids: d.targets || [], agent: e.agent, silent: Q.replaying }); clearTimeout(Q.timer); Q.timer = setTimeout(() => Queue.afterOps(), 220); }
    if (e.type === "preview.updated") Queue.refreshRenders();
    if (["run.completed", "run.failed", "run.cancelled"].includes(e.type)) { Queue.finished(e); }
    renderQueueSoon();
  },
  async afterOps() {
    const batch = Q.ops.splice(0);
    try { S.pd = await api(`/api/projects/${S.pid}/plan`); } catch { return; }
    bus.emit("plan", { agent: true });
    const loud = batch.filter((b) => !b.silent);
    flashTargets([...new Set(loud.flatMap((b) => b.ids))], loud.length ? loud[loud.length - 1].agent : "");
  },
  async refreshRenders() { try { S.project = await api(`/api/projects/${S.pid}`); renderTop(); renderTransport(); } catch {} },
  async finished(e) {
    await loadProject();
    renderQueue();
    if (e.type === "run.completed") {
      const r = latest("preview");
      if (r && plan() && r.plan_revision === plan().revision) { Player.setView("rendered"); renderTransport(); }
      toast(`Edit ready${e.data?.verdict ? " - quality check: " + e.data.verdict.replace(/_/g, " ") : ""}`);
    } else if (e.type === "run.cancelled") toast("Run cancelled");
    else toast(e.data?.error || "Run failed", true);
  },
  async post(path) { await api(path, { method: "POST" }); },
};
const renderQueueSoon = raf(() => renderQueue());
const agentRole = (id) => (S.agents?.agents || []).find((a) => a.id === id)?.role || id || "";

/* live edit animation: elements an agent just changed pulse, with the agent's name beside them (respects reduced motion via CSS) */
function flashTargets(ids, agent) {
  if (!ids.length) return;
  const els = ids.flatMap((id) => [...document.querySelectorAll(`#tlInner .it[data-id="${id}"]`)]);
  els.forEach((el) => { el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 1700); });
  const first = els[0], inner = $("tlInner");
  if (first && inner) {
    const b = document.createElement("div");
    b.className = "agent-badge"; b.textContent = agentRole(agent);
    const r = first.getBoundingClientRect(), ir = inner.getBoundingClientRect();
    b.style.left = `${Math.max(TL.LABEL, r.left - ir.left)}px`; b.style.top = `${r.top - ir.top - 16}px`;
    inner.appendChild(b); setTimeout(() => b.remove(), 2000);
  }
}

// ------------------------------------------------------------------ panel
function renderQueue() {
  const el = $("queueBody"); if (!el) return;
  const v = Q.view;
  const act = Q.active();
  if (act !== Q.wasActive) { Q.wasActive = act; renderLeft(); renderTop(); }  // buttons that depend on "a run is active" must follow it immediately
  $("qdot").hidden = !Q.active();
  const team = S.agents ? teamHtml() : `<p class="small muted">The agent platform is not available${S.agentsError ? ": " + esc(S.agentsError) : ""}.</p>`;
  if (!v) {
    el.innerHTML = `<div class="empty">No run yet. On the Story tab, describe the edit and press <b>Generate first draft</b>. The agents appear here, one task at a time, with the checks each one must pass.</div>${team}`;
    return;
  }
  const total = v.order.length, done = v.order.filter((t) => ["done", "skipped"].includes(v.tasks[t].status)).length;
  const running = v.order.map((t) => v.tasks[t]).find((t) => ["running", "retrying", "gate_check"].includes(t.status));
  const pending = v.status === "awaiting_user" ? v.order.map((t) => v.tasks[t]).find((t) => ["awaiting_approval", "failed"].includes(t.status)) : null;
  const stateText = { planning: "Planning", running: "Working", qa: "Inspecting", awaiting_user: pending?.status === "awaiting_approval" ? "Waiting for your approval" : "Needs your decision", paused: "Paused", completed: "Finished", failed: "Failed", cancelled: "Cancelled" }[v.status] || v.status;
  const live = Q.active();
  const needActions = pending ? (pending.status === "awaiting_approval"
    ? `<button class="mark sm" data-ta="approve" data-tid="${pending.task_id}">Approve</button><button class="ghost sm" data-ta="reject" data-tid="${pending.task_id}">Reject</button>`
    : `<button class="mark sm" data-ta="retry" data-tid="${pending.task_id}">Retry</button><button class="ghost sm" data-ta="skip" data-tid="${pending.task_id}">Skip and continue</button>`) : "";
  el.innerHTML = `
    <div class="qrun st-${v.status}"><div class="qrow"><b>${esc(stateText)}</b><span class="muted small">${done}/${total} steps${v.verdict ? " - QA: " + esc(v.verdict.replace(/_/g, " ")) : ""}</span></div>
      <div class="bar"><i style="width:${Math.round(((done + (running ? running.progress : 0)) / Math.max(1, total)) * 100)}%"></i></div>
      <div class="small muted">${esc(v.template.replace(/_/g, " "))} - autonomy: ${esc(v.autonomy.replace(/_/g, " "))}${v.notes ? `<br>${esc(v.notes)}` : ""}</div>
      ${pending ? `<div class="qneed"><b>${esc(agentRole(pending.agent) || pending.label)} needs a decision</b><div class="small">${esc(pending.error || pending.message || "A check failed on this step.")}</div><div class="chips">${needActions}</div></div>` : ""}
      ${live ? `<div class="chips">${v.status === "paused" ? `<button class="ghost sm" data-q="resume">Resume</button>` : v.status === "awaiting_user" ? "" : `<button class="ghost sm" data-q="pause">Pause</button>`}<button class="ghost sm danger" data-q="cancel">Cancel run</button></div>` : ""}
      ${v.error ? `<p class="small warn">${esc(v.error)}</p>` : ""}</div>
    <div class="sr-only" aria-live="polite">${esc(Q.announce)}</div>
    <ol class="qlist">${v.order.map((tid, i) => taskRow(v.tasks[tid], i + 1)).join("")}</ol>${team}`;
  el.querySelectorAll("details.qd").forEach((d) => (d.ontoggle = () => (d.open ? Q.open.add(d.dataset.tid) : Q.open.delete(d.dataset.tid))));
  el.querySelectorAll("[data-q]").forEach((b) => (b.onclick = guard(async () => { await Queue.post(`/api/runs/${Q.rid}/${b.dataset.q}`); })));
  el.querySelectorAll("[data-ta]").forEach((b) => (b.onclick = guard(async () => {
    if (b.dataset.ta === "revert" && !confirm("Undo this agent's edits? (Only the latest change can be reverted.)")) return;
    await Queue.post(`/api/runs/${Q.rid}/tasks/${b.dataset.tid}/${b.dataset.ta}`);
    if (b.dataset.ta === "revert") { await reloadPlan(); toast("Reverted"); }
  })));
  el.querySelectorAll("[data-focus]").forEach((b) => (b.onclick = () => { const ids = b.dataset.focus.split(","); const it = tlPlaced.find((p) => ids.includes(p.clip.id)); if (it) { select({ type: "clip", id: it.clip.id }); Player.seek(it.start); } flashTargets(ids, ""); }));
}

function taskRow(t, n) {
  const gateOk = t.gates.filter((g) => g.status === "passed").length, gateBad = t.gates.filter((g) => g.status === "failed").length;
  const badges = [t.cached ? `<span class="qb">cached</span>` : "", t.fallback ? `<span class="qb warnb">fallback</span>` : "", t.attempts > 1 ? `<span class="qb">attempt ${t.attempts}</span>` : "", t.reverted ? `<span class="qb warnb">reverted</span>` : "", t.mutates ? `<span class="qb">edits plan</span>` : ""].join("");
  const actions = [
    t.status === "awaiting_approval" ? `<button class="mark sm" data-ta="approve" data-tid="${t.task_id}">Approve</button><button class="ghost sm" data-ta="reject" data-tid="${t.task_id}">Reject</button>` : "",
    t.status === "failed" ? `<button class="mark sm" data-ta="retry" data-tid="${t.task_id}">Retry</button><button class="ghost sm" data-ta="skip" data-tid="${t.task_id}">Skip</button>` : "",
    ["queued", "ready"].includes(t.status) && Q.active() ? `<button class="ghost sm" data-ta="skip" data-tid="${t.task_id}">Skip</button>` : "",
    t.status === "done" && t.ops.length && !t.reverted ? `<button class="ghost sm" data-ta="revert" data-tid="${t.task_id}">Revert this agent's edits</button>` : "",
  ].join("");
  const body = [
    t.proposal ? `<div class="qprop"><b>Proposed changes</b><ul>${t.proposal.diff.map((d) => `<li>${esc(d)}</li>`).join("") || "<li>no visible change</li>"}</ul></div>` : "",
    t.decisions.length ? `<div class="qsec"><b>Why</b><ul>${t.decisions.map((d) => `<li>${esc(d)}</li>`).join("")}</ul></div>` : "",
    t.gates.length ? `<div class="qsec"><b>Checks</b><table class="gates">${t.gates.map((g) => `<tr class="g-${g.status}"><td>${g.status === "passed" ? "\u2713" : g.status === "failed" ? "\u2715" : "\u2013"} ${esc(g.gate.replace(/_/g, " "))}${g.severity === "SHOULD" ? ` <span class="muted">(advisory)</span>` : ""}</td><td class="mono">${esc(g.measured || g.detail || "")}${g.threshold ? ` <span class="muted">vs ${esc(g.threshold)}</span>` : ""}</td></tr>`).join("")}</table></div>` : "",
    t.ops.length ? `<div class="qsec"><b>Edits made</b><ul>${t.ops.map((o) => `<li>${o.targets && o.targets.length ? `<a href="#" data-focus="${esc(o.targets.join(","))}">${esc(o.message)}</a>` : esc(o.message)}${o.summary ? ` <span class="muted">${esc(o.summary)}</span>` : ""}</li>`).join("")}</ul></div>` : "",
    t.handoffs.length ? `<div class="qsec"><b>Notes passed on</b><ul>${t.handoffs.map((h) => `<li>to ${esc(agentRole(h.to))}: ${esc(h.note)}</li>`).join("")}</ul></div>` : "",
    t.warnings.length ? `<div class="qsec warn"><b>Heads up</b><ul>${t.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>` : "",
    t.artifacts.length ? `<div class="qsec"><b>Produced</b> <span class="mono small">${t.artifacts.map(esc).join(", ")}</span></div>` : "",
    t.error ? `<div class="qsec warn"><b>Problem</b><br>${esc(t.error)}</div>` : "",
  ].join("");
  const open = Q.open.has(t.task_id) || ["awaiting_approval", "failed"].includes(t.status);
  return `<li class="qtask st-${t.status}" data-tid="${t.task_id}">
    <div class="qhead"><span class="qn">${n}</span><b>${esc(agentRole(t.agent))}</b><span class="qchip c-${t.status}"><span aria-hidden="true">${ICON[t.status] || ""}</span> ${STATUS_TEXT[t.status] || t.status}</span>${badges}</div>
    <div class="small muted">${esc(t.label)}${t.scope && t.scope !== "whole" ? ` - ${esc(t.scope)}` : ""}${t.gates.length ? ` - checks ${gateOk}/${t.gates.length}${gateBad ? ` (${gateBad} failed)` : ""}` : ""}</div>
    ${["running", "retrying", "gate_check"].includes(t.status) ? `<div class="bar"><i style="width:${Math.round(t.progress * 100)}%"></i></div><div class="small">${esc(t.message)}</div>` : ""}
    ${actions ? `<div class="chips">${actions}</div>` : ""}
    ${body ? `<details class="qd" data-tid="${t.task_id}" ${open ? "open" : ""}><summary>Details</summary>${body}</details>` : ""}</li>`;
}

function teamHtml() {
  const ag = S.agents.agents || [];
  return `<details class="qteam"><summary>Team (${ag.length} agents)</summary><ul class="qagents">${ag.map((a) => `<li><b>${esc(a.role)}</b> <span class="qchip c-${a.status === "available" ? "done" : a.status === "degraded" ? "retrying" : "failed"}">${esc(a.status)}</span><div class="small muted">${esc(a.detail || (a.mutates_plan ? "edits the plan: " + a.ops.join(", ") : "read-only"))}</div></li>`).join("")}</ul></details>`;
}

// ------------------------------------------------------------------ right-hand tabs
function showRightTab(which) {
  S.rtab = which;
  $("inspBody").hidden = which !== "inspector"; $("queueBody").hidden = which !== "queue"; if ($("directBody")) $("directBody").hidden = which !== "direct";
  document.querySelectorAll("#rtabs button").forEach((b) => { b.classList.toggle("on", b.dataset.rt === which); b.setAttribute("aria-selected", b.dataset.rt === which); });
  if (which === "queue") renderQueue();
  if (which === "direct" && typeof Direct !== "undefined") { renderDirect(); Direct.refresh(); }
}
async function startRun({ brief, target_duration_s, aspect, autonomy }) {
  const r = await api(`/api/projects/${S.pid}/runs`, { json: { brief, target_duration_s, aspect, autonomy } });
  Queue.open(r.run_id);
  showRightTab("queue");
}
