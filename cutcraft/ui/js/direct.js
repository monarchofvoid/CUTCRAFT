"use strict";
(() => {
/* "Direct" tab (Phase 1): tell CUTCRAFT what you want in words, tag the part you mean, see what it assumed, what it will check,
   whether the result passed, and move between versions. Everything here talks to the Intent / QA / Versions API; nothing edits the plan directly. */
const D = { tags: [], pending: null, last: null, qa: null, versions: [], ledger: [], busy: false, followed: null };

const VERDICT = { passed: ["ok", "Passed"], passed_with_warnings: ["warn", "Passed with warnings"], failed: ["bad", "Failed"], needs_human: ["warn", "Needs your eyes"] };
const STATUS = { passed: "ok", failed: "bad", unverified: "warn" };

function tagLabel(t) {
  if (t.kind === "clip") return `clip ${t.clip_ids.length > 1 ? "x" + t.clip_ids.length : (t.clip_ids[0] || "").slice(-4)}`;
  if (t.kind === "frame_point") return `at ${fmtT(t.t_ms, 1)}`;
  if (t.kind === "time_range") return `${fmtT(t.start_ms, 1)}-${fmtT(t.end_ms, 1)}`;
  return t.kind;
}

const Direct = {
  async refresh() {
    if (!S.pid) return;
    try {
      const [it, vs] = await Promise.all([api(`/api/projects/${S.pid}/intent`), api(`/api/projects/${S.pid}/versions`)]);
      D.ledger = it.ledger || []; D.versions = vs;
    } catch { /* an old project without the new data simply shows empty sections */ }
    try { D.qa = await api(`/api/projects/${S.pid}/qa`); } catch { D.qa = null; }
    renderDirect();
  },
  tagSelected() {
    const c = selClip();
    if (!c) return toast("Select a clip on the timeline first", true);
    if (!D.tags.some((t) => t.kind === "clip" && t.clip_ids[0] === c.id)) D.tags.push({ kind: "clip", clip_ids: [c.id] });
    renderDirect();
  },
  tagPlayhead() { D.tags.push({ kind: "frame_point", t_ms: Math.round(Player.t) }); renderDirect(); },
  untag(i) { D.tags.splice(i, 1); renderDirect(); },
  async send(answers) {
    const box = $("dirText");
    const text = box ? box.value.trim() : "";
    if (!answers && !text) return toast("Say what you want first", true);
    D.busy = true; renderDirect();
    try {
      const body = { text, tags: D.tags, autonomy: S.autonomy || "auto" };
      if (answers && D.pending) { body.intent_id = D.pending.intent.intent_id; body.answers = answers; body.text = D.pending.intent.raw_text; }
      const r = await api(`/api/projects/${S.pid}/instruct`, { json: body });
      D.last = r; D.pending = r.status === "needs_answers" ? r : null;
      if (r.status === "started") { D.tags = []; D.draft = ""; if (box) box.value = ""; Queue.open(r.run_id); D.followed = r.run_id; }
      else if (r.status === "unsupported") toast("Nothing I can do for that yet (see below)", true);
    } catch (e) { toast(e.message, true); } finally { D.busy = false; renderDirect(); }
  },
  answer(qid, val) { Direct.send({ [qid]: val }); },
  async dropReq(id) { await api(`/api/projects/${S.pid}/ledger/${encodeURIComponent(id)}`, { method: "DELETE" }); await Direct.refresh(); },
  async compare(a, b) { D.cmp = await api(`/api/projects/${S.pid}/versions/compare?a=${a}&b=${b}`); renderDirect(); },
  async restore(rev) {
    if (!confirm(`Go back to version ${rev}? This is saved as a new version, so you can undo it.`)) return;
    await api(`/api/projects/${S.pid}/versions/${rev}/restore`, { method: "POST" });
    await reloadPlan(); await loadProject(); toast(`Restored version ${rev}`); await Direct.refresh();
  },
  /* After any run ends, follow an automatic repair run (the server starts it a moment later) and keep the QA / versions views current. */
  async afterRun() {
    await new Promise((r) => setTimeout(r, 1600));
    try {
      const runs = await api(`/api/projects/${S.pid}/runs`);
      const act = runs.find((r) => ["running", "queued", "planning", "awaiting_user", "paused"].includes(r.status));
      if (act && act.id !== D.followed && act.mode === "repair") {
        D.followed = act.id; toast(`Quality check found a problem - repairing (attempt ${act.cycle})`); Queue.open(act.id);
      }
    } catch { /* ignore */ }
    await Direct.refresh();
  },
};

function reqRow(r) {
  const cls = STATUS[r.status] || "warn";
  const mark = r.status === "passed" ? "Pass" : r.status === "failed" ? "Fail" : "Check";
  return `<li class="dq ${cls}"><span class="dqs">${mark}</span><div><b>${esc(r.text)}</b>${r.severity === "SHOULD" ? ' <i class="small muted">(nice to have)</i>' : ""}
    <div class="small muted">${esc([r.measured && "measured " + r.measured, r.expected && "expected " + r.expected, r.detail].filter(Boolean).join(" - "))}</div></div></li>`;
}

function percRow(c) {
  const cls = c.status === "passed" ? "ok" : c.status === "warning" ? "warn" : "";
  const mark = c.status === "passed" ? "Pass" : c.status === "warning" ? "Check" : "Eyes";
  return `<li class="dq ${cls}"><span class="dqs">${mark}</span><div><b>${esc(c.name.replace(/_/g, " "))}</b>
    <div class="small muted">${esc([c.measured, c.detail].filter(Boolean).join(" - "))}</div></div></li>`;
}

function renderDirect() {
  const root = $("directBody");
  if (!root || root.hidden) return;
  const placed = layoutPlan(plan());
  const has = placed.length > 0;
  const qa = D.qa, v = qa && VERDICT[qa.verdict];
  const q = D.pending;
  const last = D.last && D.last.status !== "needs_answers" ? D.last : null;
  const ledger = D.ledger.filter((r) => r.status === "active");
  root.innerHTML = `
  <section class="dsec"><h3>Tell CUTCRAFT what you want</h3>
    <textarea id="dirText" rows="3" maxlength="4000" placeholder="${has ? 'e.g. "make the captions bigger and yellow", "tighten the pauses", "quieter music", "stronger hook", "make it 20 seconds"' : 'e.g. "A punchy 30 second short for YouTube Shorts. Must mention pricing. No music."'}" aria-label="Instruction"></textarea>
    <div class="dtags">${D.tags.map((t, i) => `<span class="dtag">${esc(tagLabel(t))}<button data-untag="${i}" aria-label="Remove tag">&times;</button></span>`).join("") || '<span class="small muted">Optional: tag the part you mean</span>'}</div>
    <div class="chips"><button class="ghost sm" id="dTagClip" ${has ? "" : "disabled"}>Tag selected clip</button><button class="ghost sm" id="dTagHead" ${has ? "" : "disabled"}>Tag playhead</button>
      <button class="mark sm" id="dSend" ${D.busy ? "disabled" : ""}>${D.busy ? "Working…" : has ? "Apply change" : "Make my edit"}</button></div>
    ${q ? `<div class="dq-box" role="group" aria-label="Questions"><b>I need to know:</b>${q.questions.map((x) => `<div class="dask"><div>${esc(x.text)}</div>${x.options.length ? x.options.map((o) => `<button class="ghost sm" data-ans="${esc(x.id)}" data-val="${esc(o)}">${esc(o)}</button>`).join(" ") : '<div class="small muted">Rephrase your instruction above and send again.</div>'}</div>`).join("")}</div>` : ""}
    ${last ? `<div class="dnote"><b>${last.status === "started" ? "Started" : esc(last.status.replace(/_/g, " "))}.</b>
      ${(last.plan || []).length ? `<ul>${last.plan.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
      ${(last.assumptions || []).length ? `<div class="small"><b>I assumed:</b><ul>${last.assumptions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
      ${(last.unsupported || []).length ? `<div class="small warnbox"><b>Not available yet:</b><ul>${last.unsupported.map((u) => `<li>${esc(u.message)} (${esc(u.planned_for)})</li>`).join("")}</ul></div>` : ""}</div>` : ""}
  </section>

  <section class="dsec"><h3>Quality check ${v ? `<span class="dv ${v[0]}">${v[1]}</span>` : ""}</h3>
    ${qa ? `<div class="small">${esc(qa.summary)}</div>
      <ul class="dql">${qa.requirements.map(reqRow).join("")}</ul>
      ${(qa.perceptual || []).length ? `<details class="qd" open><summary>Picture check (${qa.perceptual.length})</summary><ul class="dql">${qa.perceptual.map(percRow).join("")}</ul></details>` : ""}
      ${qa.regression && qa.regression.status !== "skipped" ? `<div class="small ${qa.regression.status === "passed" ? "muted" : "warnbox"}"><b>Nothing else changed:</b> ${esc(qa.regression.status)} - ${esc(qa.regression.detail || [...qa.regression.structural, ...qa.regression.visual].join("; "))}</div>` : ""}`
      : '<div class="small muted">No quality check yet. It runs automatically after every edit.</div>'}
    ${ledger.length ? `<details class="qd"><summary>What I check (${ledger.length})</summary><ul class="dql">${ledger.map((r) => `<li class="dq"><div><b>${esc(r.text)}</b> <span class="small muted">${esc(r.severity)} - ${esc(r.source.replace("_", " "))}</span></div><button class="ghost sm" data-drop="${esc(r.id)}" title="Stop checking this">Drop</button></li>`).join("")}</ul></details>` : ""}
  </section>

  <section class="dsec"><h3>Versions</h3>
    ${D.versions.length ? `<ol class="dver">${[...D.versions].reverse().map((x, i, arr) => `<li class="${x.current ? "cur" : ""}"><div><b>v${x.rev}</b> ${esc(x.label)} <span class="small muted">${esc(x.actor)}${x.agent ? " / " + esc(x.agent) : ""} - ${(x.duration_ms / 1000).toFixed(1)}s, ${x.clips} clip${x.clips === 1 ? "" : "s"}${x.qa ? " - " + esc(x.qa.replace(/_/g, " ")) : ""}</span></div>
      <div class="chips">${x.current ? '<span class="small muted">current</span>' : `<button class="ghost sm" data-restore="${x.rev}">Restore</button>`}${i + 1 < arr.length ? `<button class="ghost sm" data-cmp="${arr[i + 1].rev},${x.rev}">What changed</button>` : ""}</div></li>`).join("")}</ol>` : '<div class="small muted">Versions appear as edits are made.</div>'}
    ${D.cmp ? `<div class="dnote"><b>v${D.cmp.a} to v${D.cmp.b}:</b> ${D.cmp.duration_ms.delta >= 0 ? "+" : ""}${(D.cmp.duration_ms.delta / 1000).toFixed(1)}s, ${D.cmp.clips.a} to ${D.cmp.clips.b} clips${D.cmp.captions_changed ? ", captions changed" : ""}${D.cmp.audio_changed ? ", audio changed" : ""}
      ${D.cmp.changes.length ? `<ul class="small">${D.cmp.changes.slice(0, 12).map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}</div>` : ""}
  </section>`;
  $("dSend").onclick = guard(() => Direct.send());
  $("dTagClip").onclick = () => Direct.tagSelected();
  $("dTagHead").onclick = () => Direct.tagPlayhead();
  root.querySelectorAll("[data-untag]").forEach((b) => (b.onclick = () => Direct.untag(+b.dataset.untag)));
  root.querySelectorAll("[data-ans]").forEach((b) => (b.onclick = () => Direct.answer(b.dataset.ans, b.dataset.val)));
  root.querySelectorAll("[data-drop]").forEach((b) => (b.onclick = guard(() => Direct.dropReq(b.dataset.drop))));
  root.querySelectorAll("[data-restore]").forEach((b) => (b.onclick = guard(() => Direct.restore(+b.dataset.restore))));
  root.querySelectorAll("[data-cmp]").forEach((b) => (b.onclick = guard(() => { const [a, c] = b.dataset.cmp.split(",").map(Number); return Direct.compare(a, c); })));
  const t = $("dirText"); if (t && D.draft) { t.value = D.draft; }
  if (t) t.addEventListener("input", () => (D.draft = t.value));
}

/* hooks: refresh when the plan changes (an edit landed) or a run ends; wrap Queue.finished once so repair runs are followed */
bus.on("plan", () => { if (!$("directBody")?.hidden) renderDirect(); });
bus.on("select", () => { if (!$("directBody")?.hidden) renderDirect(); });
(() => { const f = Queue.finished.bind(Queue); Queue.finished = async (e) => { await f(e); Direct.afterRun(); }; })();

window.Direct = Direct; window.renderDirect = renderDirect;
})();
