"use strict";
/* CUTCRAFT studio. Plain JS, no build step: the same files run on a PC and inside a Kaggle session. */
const S = { projects: [], pid: null, project: null, analysis: null, pd: null, sel: null, job: null, system: null, log: [], previewStale: false, busy: false };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const sec = (ms) => (ms / 1000).toFixed(1) + "s";
const tc = (ms) => { const s = Math.floor(ms / 1000); return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}.${String(Math.floor((ms % 1000) / 100))}`; };

function toast(msg, err) { const t = $("toast"); t.textContent = msg; t.className = err ? "err" : ""; t.style.display = "block"; clearTimeout(toast.h); toast.h = setTimeout(() => (t.style.display = "none"), err ? 6000 : 2600); }
async function api(path, opt = {}) {
  const o = { ...opt };
  if (o.json !== undefined) { o.method = o.method || "POST"; o.headers = { "Content-Type": "application/json" }; o.body = JSON.stringify(o.json); delete o.json; }
  const r = await fetch(path, o);
  if (!r.ok) { let m = r.statusText; try { const d = await r.json(); m = typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail); } catch {} throw new Error(m); }
  return r.headers.get("content-type")?.includes("json") ? r.json() : r;
}
const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, true); } };

// ------------------------------------------------------------------ loading
async function boot() {
  S.system = await api("/api/system").catch(() => null);
  await loadProjects();
  renderTop();
}
async function loadProjects() {
  S.projects = await api("/api/projects");
  if (!S.pid && S.projects.length) S.pid = S.projects[0].id;
  if (S.pid && !S.projects.find((p) => p.id === S.pid)) S.pid = S.projects[0]?.id || null;
  await loadProject();
}
async function loadProject() {
  if (!S.pid) { S.project = S.analysis = S.pd = null; return renderAll(); }
  [S.project, S.analysis, S.pd] = await Promise.all([api(`/api/projects/${S.pid}`), api(`/api/projects/${S.pid}/analysis`), api(`/api/projects/${S.pid}/plan`)]);
  if (S.sel && !S.pd.plan?.clips.find((c) => c.id === S.sel)) S.sel = null;
  renderAll();
  const run = S.project.jobs.find((j) => j.status === "running" || j.status === "queued");
  if (run && !S.job) pollJob(run.id);
}
function latestPreview() { return (S.project?.renders || []).find((r) => r.kind === "preview"); }
function latestFinal() { return (S.project?.renders || []).find((r) => r.kind === "final"); }
function plan() { return S.pd?.plan; }
function planMs() { let end = 0, prev = null; for (const c of plan()?.clips || []) { const len = Math.round((c.src_out_ms - c.src_in_ms) / c.speed); const ov = prev && c.transition_in.kind !== "cut" ? Math.min(c.transition_in.duration_ms, Math.floor(Math.min(prevLen(prev), len) / 2)) : 0; end = Math.max(0, end - ov) + len; prev = c; } return end; }
const prevLen = (c) => Math.round((c.src_out_ms - c.src_in_ms) / c.speed);

// ------------------------------------------------------------------ jobs
function pollJob(id) {
  S.job = { id, status: "queued", progress: 0, stage: "", message: "" };
  renderSrc(); renderBrief(); renderOut(); renderAi();
  const tick = async () => {
    try {
      const j = await api(`/api/jobs/${id}`);
      S.job = j;
      if (j.status === "done" || j.status === "failed" || j.status === "interrupted") {
        const kind = j.kind; S.job = null;
        if (j.status === "failed") toast(j.message, true);
        else if (kind === "revise") onRevised(j.result);
        else if (kind === "render") S.previewStale = false;
        await loadProject();
        return;
      }
      renderSrc(); renderBrief(); renderOut(); renderAi();
    } catch (e) { S.job = null; toast(e.message, true); return; }
    setTimeout(tick, 900);
  };
  tick();
}
function jobBar() { const j = S.job; if (!j) return ""; const pct = Math.round((j.progress || 0) * 100); return `<div class="small muted" style="margin-top:8px">${esc(j.stage || "queued")}${j.message ? " - " + esc(j.message) : ""}</div><div class="bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>`; }
const busy = () => !!S.job;

// ------------------------------------------------------------------ top bar
function renderTop() {
  const sel = $("projSel");
  sel.innerHTML = S.projects.map((p) => `<option value="${p.id}" ${p.id === S.pid ? "selected" : ""}>${esc(p.name)} (${p.assets})</option>`).join("") || `<option>No projects yet</option>`;
  const y = S.system;
  $("sys").innerHTML = y ? [
    `<span class="chip ${y.ffmpeg ? "ok" : "warn"}">${y.ffmpeg ? "FFmpeg ready" : "FFmpeg missing"}</span>`,
    `<span class="chip">${esc(y.runtime)}${y.gpu ? " / " + esc(y.gpu[0]) : " / CPU"}</span>`,
    `<span class="chip ${y.asr.startsWith("faster") ? "ok" : "warn"}" title="speech recognition">${y.asr.startsWith("faster") ? esc(y.asr) : "no speech model"}</span>`,
    `<span class="chip ${y.llm_is_mock ? "warn" : "ok"}" title="editor brain">${y.llm_is_mock ? "rule planner (no LLM)" : esc(y.llm)}</span>`,
  ].join("") : "";
}
$("projSel").onchange = guard(async (e) => { S.pid = e.target.value; S.sel = null; S.log = []; await loadProject(); });
$("newProj").onclick = guard(async () => { const name = prompt("Project name", "My first cut"); if (!name) return; const p = await api("/api/projects", { json: { name } }); S.pid = p.id; S.log = []; await loadProjects(); renderTop(); });

function renderAll() { renderTop(); renderSrc(); renderBrief(); renderMoments(); renderMonitor(); renderTimeline(); renderOut(); renderAi(); renderInsp(); }

// ------------------------------------------------------------------ source
function renderSrc() {
  const el = $("srcPanel");
  if (!S.pid) { el.innerHTML = `<h2>Footage</h2><div class="empty">Create a project to start cutting.</div>`; return; }
  const as = S.project?.assets || [];
  const foot = as.filter((a) => a.role === "footage"), mus = as.filter((a) => a.role === "music");
  const analysed = Object.keys(S.analysis?.transcripts || {}).length > 0;
  const ph = Object.values(S.analysis?.transcripts || {}).some((t) => t.is_placeholder);
  el.innerHTML = `<h2>Footage <span class="small muted">${foot.length} clip${foot.length === 1 ? "" : "s"}</span></h2>
    ${foot.map((a) => `<div class="asset">${a.thumb_path ? `<img alt="" src="/media/${S.pid}/${a.thumb_path}">` : `<img alt="">`}<div class="n" title="${esc(a.original_filename)}">${esc(a.original_filename)}<div class="small muted">${sec(a.duration_ms)} / ${a.width}x${a.height}</div></div></div>`).join("") || `<div class="empty">No footage yet. Add one or more clips (MP4, MOV, MKV, WebM).</div>`}
    <div class="drop" id="drop"><input id="file" type="file" accept="video/*,.mkv,.mov" multiple hidden><button class="ghost sm" id="pick">Add video</button> <span class="small muted">or drop files here</span></div>
    ${mus.map((a) => `<div class="asset"><div class="n">${esc(a.original_filename)}<div class="small muted">music bed / ${sec(a.duration_ms)}</div></div></div>`).join("")}
    <div class="row" style="margin-top:8px"><input id="musicFile" type="file" accept="audio/*" hidden><button class="ghost sm" id="pickMusic">Add music</button>
    ${S.system?.runtime === "kaggle" || (S.system?.import_dirs || []).length ? `<button class="ghost sm" id="imp" title="Use a file already on this machine">Import by path</button>` : ""}</div>
    <div class="row" style="margin-top:10px"><button id="analyze" class="mark" ${foot.length && !busy() ? "" : "disabled"}>${analysed ? "Re-analyse" : "Analyse footage"}</button></div>
    ${S.job && ["analyze"].includes(S.job.kind) ? jobBar() : ""}
    ${ph ? `<p class="small" style="color:#8a6a00">No speech model is installed, so the transcript is a placeholder and moments are chosen from audio energy only. Install faster-whisper (or run on Kaggle) for story-aware edits.</p>` : ""}`;
  const dz = $("drop"), fi = $("file");
  if (!dz) return;
  $("pick").onclick = () => fi.click();
  fi.onchange = () => uploadFiles([...fi.files], "footage");
  dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("over"); };
  dz.ondragleave = () => dz.classList.remove("over");
  dz.ondrop = (e) => { e.preventDefault(); dz.classList.remove("over"); uploadFiles([...e.dataTransfer.files], "footage"); };
  $("pickMusic").onclick = () => $("musicFile").click();
  $("musicFile").onchange = (e) => uploadFiles([...e.target.files], "music");
  if ($("imp")) $("imp").onclick = guard(async () => { const path = prompt("Full path to a video on this machine (must be inside an allowed import folder)"); if (!path) return; await api(`/api/projects/${S.pid}/import`, { json: { path, role: "footage" } }); await loadProject(); });
  $("analyze").onclick = guard(async () => { const r = await api(`/api/projects/${S.pid}/analyze`, { method: "POST" }); pollJob(r.job); });
}
async function uploadFiles(files, role) {
  for (const f of files) {
    toast(`Uploading ${f.name}...`);
    const fd = new FormData(); fd.append("file", f);
    try { await api(`/api/projects/${S.pid}/assets?role=${role}`, { method: "POST", body: fd }); } catch (e) { toast(`${f.name}: ${e.message}`, true); }
  }
  await loadProject();
}

// ------------------------------------------------------------------ brief
function renderBrief() {
  const el = $("briefPanel");
  const ready = (S.analysis?.candidates || []).length > 0;
  const p = plan();
  el.innerHTML = `<h2>Story brief</h2>
    <label for="brief">What should this edit be?</label>
    <textarea id="brief" placeholder="e.g. A punchy 30-second short on why founders underprice. Open on the strongest line.">${esc(p?.brief?.text || "")}</textarea>
    <div class="grid2"><div><label for="dur">Length</label><select id="dur">${[15, 20, 30, 45, 60, 90].map((d) => `<option value="${d}" ${(p?.brief?.target_duration_s || 30) === d ? "selected" : ""}>${d} seconds</option>`).join("")}</select></div>
    <div><label for="asp">Shape</label><select id="asp">${[["9:16", "Vertical 9:16"], ["1:1", "Square 1:1"], ["16:9", "Landscape 16:9"]].map(([v, n]) => `<option value="${v}" ${(p?.brief?.aspect || "9:16") === v ? "selected" : ""}>${n}</option>`).join("")}</select></div></div>
    <div class="row" style="margin-top:10px"><button id="gen" class="mark" ${ready && !busy() ? "" : "disabled"}>${p ? "Re-plan from scratch" : "Generate first draft"}</button></div>
    ${!ready ? `<p class="small muted">Analyse your footage first. Nothing is guessed before the system has the transcript and timing.</p>` : ""}
    ${S.job && S.job.kind === "generate" ? jobBar() : ""}`;
  $("gen").onclick = guard(async () => {
    if (p && !confirm("Re-planning replaces the current timeline (you can undo it). Continue?")) return;
    const r = await api(`/api/projects/${S.pid}/generate`, { json: { brief: $("brief").value, target_duration_s: +$("dur").value, aspect: $("asp").value } });
    S.previewStale = true; pollJob(r.job);
  });
}

// ------------------------------------------------------------------ moments (explainable candidates)
function renderMoments() {
  const el = $("momentsPanel");
  const cs = (S.analysis?.candidates || []).slice(0, 12);
  const used = new Set((plan()?.clips || []).map((c) => c.candidate_id));
  el.innerHTML = `<h2>Best moments <span class="small muted">ranked by measured signals</span></h2>` + (cs.length ? cs.map((c) => `<div class="cand">
      <div class="row"><span class="mono small">${tc(c.source_start_ms)} - ${tc(c.source_end_ms)}</span><span class="small muted">score ${(c.total * 100).toFixed(0)}</span>
      <button class="ghost sm" data-add="${c.candidate_id}" ${plan() && !used.has(c.candidate_id) ? "" : "disabled"}>${used.has(c.candidate_id) ? "In edit" : "Add"}</button></div>
      <p>${esc(c.transcript_text.slice(0, 190))}${c.transcript_text.length > 190 ? "..." : ""}</p>
      <div class="sig">${["hook", "energy", "relevance", "standalone"].map((k) => `<span>${k}<b style="width:${Math.round((c.scores[k] || 0) * 36)}px"></b></span>`).join("")}</div>
      <div class="tags">${c.reason_codes.slice(0, 5).map((r) => `<em>${esc(r.replace(/_/g, " "))}</em>`).join("")}${c.warnings.map((w) => `<em style="background:#F3E6B8">${esc(w)}</em>`).join("")}</div></div>`).join("") : `<div class="empty">Moments appear here after analysis, each with the signals that earned its rank.</div>`);
  el.querySelectorAll("[data-add]").forEach((b) => (b.onclick = guard(async () => { const c = S.analysis.candidates.find((x) => x.candidate_id === b.dataset.add); await op("add_clip", { asset_id: c.asset_id, src_in_ms: c.source_start_ms, src_out_ms: c.source_end_ms }); })));
}

// ------------------------------------------------------------------ monitor
function renderMonitor() {
  const el = $("monitorPanel");
  const p = plan(), r = latestPreview();
  const cls = p?.brief?.aspect === "1:1" ? "s11" : p?.brief?.aspect === "16:9" ? "s169" : "";
  const stale = p && (!r || r.plan_revision !== p.revision);
  el.innerHTML = `<div class="screen ${cls}">${r ? `<video id="vid" controls playsinline src="/media/${S.pid}/${r.path}?v=${r.render_id}"></video>` : `<span class="small">${p ? "Render a preview to watch this cut" : "Preview appears here"}</span>`}</div>
    ${stale && p ? `<div class="stale">${r ? "Preview is out of date" : "No preview yet"} - render it to see your latest changes.</div>` : ""}`;
  const v = $("vid");
  if (v) v.ontimeupdate = () => { const ph = $("playhead"), tl = $("tl"); if (ph && tl && planMs()) ph.style.left = Math.min(100, (v.currentTime * 1000 / planMs()) * 100) + "%"; };
}

// ------------------------------------------------------------------ timeline
function renderTimeline() {
  const el = $("timelinePanel");
  const p = plan();
  if (!p) { el.innerHTML = `<h2>Timeline</h2><div class="empty">Your edit lands here as clips you can reorder, trim and lock.</div>`; return; }
  const total = Math.max(1, p.clips.reduce((a, c) => a + (c.src_out_ms - c.src_in_ms) / c.speed, 0));
  const texts = {};
  for (const c of p.clips) { const t = S.analysis?.transcripts?.[c.asset_id]; texts[c.id] = t ? t.words.filter((w) => (w.start_ms + w.end_ms) / 2 >= c.src_in_ms && (w.start_ms + w.end_ms) / 2 < c.src_out_ms).map((w) => w.text).join(" ") : ""; }
  el.innerHTML = `<h2>Timeline <span class="small muted mono">${tc(planMs())} / target ${p.brief.target_duration_s}s</span></h2>
    <div class="tl" id="tl">${p.clips.map((c, i) => `<div class="clip ${c.role} ${c.id === S.sel ? "sel" : ""} ${c.locked ? "locked" : ""}" draggable="true" tabindex="0" data-id="${c.id}" data-i="${i}" style="flex:${Math.max(1, ((c.src_out_ms - c.src_in_ms) / c.speed) / total * 100)} 1 0" title="${esc(c.reason)}">
      ${c.transition_in.kind !== "cut" ? `<span class="trn">${esc(c.transition_in.kind)}</span>` : ""}<span class="t">${sec((c.src_out_ms - c.src_in_ms) / c.speed)} ${c.role}</span><span class="w">${esc(texts[c.id])}</span><span class="w mono">src ${tc(c.src_in_ms)}-${tc(c.src_out_ms)}</span></div>`).join("")}<div class="playhead" id="playhead" style="left:0"></div></div>
    ${p.story?.length ? `<div class="small muted">${p.story.map((s) => esc(s)).join("<br>")}</div>` : ""}
    ${p.warnings?.length ? `<div class="small" style="color:#8a6a00;margin-top:6px">${p.warnings.map((w) => esc(w)).join("<br>")}</div>` : ""}`;
  let drag = null;
  el.querySelectorAll(".clip").forEach((n) => {
    n.onclick = () => { S.sel = n.dataset.id; renderTimeline(); renderInsp(); const v = $("vid"); if (v) { let t = 0; for (const c of p.clips) { if (c.id === n.dataset.id) break; t += (c.src_out_ms - c.src_in_ms) / c.speed; } v.currentTime = t / 1000; } };
    n.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); n.click(); } };
    n.ondragstart = (e) => { drag = n.dataset.id; e.dataTransfer.effectAllowed = "move"; };
    n.ondragover = (e) => { e.preventDefault(); n.classList.add("dragover"); };
    n.ondragleave = () => n.classList.remove("dragover");
    n.ondrop = guard(async (e) => { e.preventDefault(); n.classList.remove("dragover"); if (drag && drag !== n.dataset.id) await op("move_clip", { clip_id: drag, to_index: +n.dataset.i }); drag = null; });
  });
}

// ------------------------------------------------------------------ output
function renderOut() {
  const el = $("outPanel");
  const p = plan(), r = latestPreview(), f = latestFinal();
  const rep = (S.project?.jobs || []).find((j) => j.kind === "render" && j.status === "done" && j.result?.qc);
  const qc = rep?.result.qc;
  const range = S.range || (S.range = { from: "", to: "" });
  el.innerHTML = `<h2>Output</h2><div class="row">
    <button id="rPrev" class="ghost" ${p && !busy() ? "" : "disabled"}>Render preview</button>
    <button id="rFinal" class="mark" ${p && !busy() ? "" : "disabled"}>Render final MP4</button>
    ${f ? `<a href="/media/${S.pid}/${f.path}" download><button class="ghost" type="button">Download MP4</button></a>` : ""}
    <a href="/api/projects/${S.pid}/bundle"><button class="ghost" type="button" ${p ? "" : "disabled"}>Project bundle</button></a></div>
    <div class="row small">Preview range:
      <input id="rFrom" type="number" min="0" step="0.1" placeholder="0" value="${esc(range.from)}" style="width:70px"> s &ndash;
      <input id="rTo" type="number" min="0" step="0.1" placeholder="end" value="${esc(range.to)}" style="width:70px"> s
      <span class="muted">blank = whole timeline</span></div>
    ${S.job && S.job.kind === "render" ? jobBar() : ""}
    ${qc ? `<h3 style="margin-top:10px">Quality check: ${esc(qc.status.replace(/_/g, " "))}</h3><div class="qc">${qc.checks.map((c) => `<span><i class="dot ${c.status}"></i>${esc(c.name.replace(/_/g, " "))}</span><span class="muted">${esc(c.details)}</span>`).join("")}</div>${qc.suggested_repairs.map((x) => `<p class="small">${esc(x)}</p>`).join("")}` : ""}`;
  if (!$("rPrev")) return;
  $("rPrev").onclick = guard(async () => { const r2 = await api(`/api/projects/${S.pid}/render`, { json: { kind: "preview", ...rangeParams() } }); pollJob(r2.job); });
  $("rFinal").onclick = guard(async () => { const r2 = await api(`/api/projects/${S.pid}/render`, { json: { kind: "final" } }); pollJob(r2.job); });
}

function rangeParams() {
  const from = parseFloat($("rFrom")?.value), to = parseFloat($("rTo")?.value);
  S.range = { from: $("rFrom")?.value || "", to: $("rTo")?.value || "" };
  if (!isFinite(from) && !isFinite(to)) return {};
  const out = { start_ms: Math.max(0, Math.round((isFinite(from) ? from : 0) * 1000)) };
  if (isFinite(to)) out.end_ms = Math.round(to * 1000);
  return out;
}

// ------------------------------------------------------------------ AI + history
const EXAMPLES = ["Tighten the pauses", "Make captions larger", "Lower the music", "Open with the strongest hook", "Add a title: Stop underpricing"];
function renderAi() {
  const el = $("aiPanel");
  const p = plan(), h = S.pd?.history;
  el.innerHTML = `<h2>AI editor <span class="row" style="flex:0"><button class="ghost sm" id="undo" ${h?.can_undo && !busy() ? "" : "disabled"}>Undo</button><button class="ghost sm" id="redo" ${h?.can_redo && !busy() ? "" : "disabled"}>Redo</button><button class="ghost sm" id="ckpt" ${p ? "" : "disabled"}>Checkpoint</button></span></h2>
    <div class="log" id="log">${S.log.map((m) => `<div class="msg ${m.k}">${esc(m.t)}</div>`).join("") || `<div class="small muted">Ask for changes in plain words. Every change is a normal edit you can undo, and locked clips are never touched.</div>`}</div>
    <textarea id="ask" placeholder="e.g. tighten the pauses and make captions larger" ${p ? "" : "disabled"}></textarea>
    <div class="tags" style="margin:6px 0">${EXAMPLES.map((x) => `<em><a href="#" data-ex="${esc(x)}" style="color:inherit">${esc(x)}</a></em>`).join("")}</div>
    <div class="row"><button class="ai" id="send" ${p && !busy() ? "" : "disabled"}>Apply to edit</button></div>
    ${S.job && S.job.kind === "revise" ? jobBar() : ""}
    ${h?.entries?.length ? `<div class="hist" style="margin-top:8px">${[...h.entries].reverse().slice(0, 8).map((e, i, a) => `<div class="${e.rev === h.entries[h.cursor].rev ? "cur" : ""}">${e.actor === "ai" ? "AI" : "You"}: ${esc(e.label)}</div>`).join("")}</div>` : ""}
    ${(S.pd?.checkpoints || []).length ? `<div class="small" style="margin-top:6px">${S.pd.checkpoints.map((c) => `<button class="ghost sm" data-ck="${c.id}">Restore: ${esc(c.label)}</button>`).join(" ")}</div>` : ""}`;
  const lg = $("log"); if (lg) lg.scrollTop = lg.scrollHeight;
  if (!$("send")) return;
  el.querySelectorAll("[data-ex]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); $("ask").value = a.dataset.ex; $("ask").focus(); }));
  $("send").onclick = guard(async () => { const t = $("ask").value.trim(); if (!t) return; S.log.push({ k: "me", t }); const r = await api(`/api/projects/${S.pid}/revise`, { json: { feedback: t } }); pollJob(r.job); });
  $("undo").onclick = guard(async () => { S.pd = await api(`/api/projects/${S.pid}/undo`, { method: "POST" }); S.previewStale = true; renderAll(); });
  $("redo").onclick = guard(async () => { S.pd = await api(`/api/projects/${S.pid}/redo`, { method: "POST" }); S.previewStale = true; renderAll(); });
  $("ckpt").onclick = guard(async () => { const l = prompt("Checkpoint name", "Before experiments"); if (!l) return; S.pd = await api(`/api/projects/${S.pid}/checkpoints`, { json: { label: l } }); renderAi(); });
  el.querySelectorAll("[data-ck]").forEach((b) => (b.onclick = guard(async () => { S.pd = await api(`/api/projects/${S.pid}/checkpoints/${b.dataset.ck}/restore`, { method: "POST" }); renderAll(); })));
}
function onRevised(res) {
  if (res.changed) S.log.push({ k: "ai", t: `${res.explanation}\n${res.applied.join("; ")}` });
  else S.log.push({ k: "err", t: res.explanation || "No change made." });
  (res.rejected || []).forEach((m) => S.log.push({ k: "err", t: "Rejected: " + m }));
}

// ------------------------------------------------------------------ inspector
async function op(tool, params) {
  const r = await api(`/api/projects/${S.pid}/ops`, { json: { tool, params } });
  S.pd = r; toast(r.message); renderAll();
}
function renderInsp() {
  const el = $("inspPanel");
  const p = plan();
  if (!p) { el.innerHTML = `<h2>Inspector</h2><div class="empty">Select a clip after your first draft to adjust framing, timing and sound.</div>`; return; }
  const c = p.clips.find((x) => x.id === S.sel);
  const cap = p.captions, au = p.audio;
  const music = (S.project?.assets || []).filter((a) => a.role === "music");
  const ASSET = c && S.project.assets.find((a) => a.asset_id === c.asset_id);
  el.innerHTML = `<h2>Inspector</h2>
    ${c ? `<h3>Clip ${p.clips.indexOf(c) + 1} <span class="muted small">${esc(c.role)}</span></h3>
    <div class="grid2"><div><label for="in">Source in (s)</label><input id="in" type="number" step="0.05" min="0" value="${(c.src_in_ms / 1000).toFixed(2)}"></div><div><label for="out">Source out (s)</label><input id="out" type="number" step="0.05" min="0" max="${ASSET ? ASSET.duration_ms / 1000 : ""}" value="${(c.src_out_ms / 1000).toFixed(2)}"></div></div>
    <p class="small muted">Cuts snap to word edges so no word is clipped.</p>
    <div class="grid2"><div><label for="frame">Framing</label><select id="frame"><option value="fill" ${c.crop.mode === "fill" ? "selected" : ""}>Fill frame (crop)</option><option value="blur_fit" ${c.crop.mode === "blur_fit" ? "selected" : ""}>Whole shot, blurred backdrop</option></select></div>
    <div><label for="trn">Transition in</label><select id="trn">${["cut", "fade", "dissolve", "wipeleft", "slideup"].map((k) => `<option ${c.transition_in.kind === k ? "selected" : ""}>${k}</option>`).join("")}</select></div></div>
    <label for="fx">Keep this point centred (horizontal ${Math.round(c.crop.focus_x * 100)}%)</label><input id="fx" type="range" min="0" max="1" step="0.01" value="${c.crop.focus_x}" ${c.crop.mode === "fill" ? "" : "disabled"}>
    <div class="grid2"><div><label for="zoom">Zoom ${c.crop.zoom.toFixed(2)}x</label><input id="zoom" type="range" min="1" max="2" step="0.05" value="${c.crop.zoom}" ${c.crop.mode === "fill" ? "" : "disabled"}></div><div><label for="spd">Speed ${c.speed.toFixed(2)}x</label><input id="spd" type="range" min="0.5" max="2" step="0.05" value="${c.speed}"></div></div>
    <div class="row" style="margin-top:8px"><button class="ghost sm" id="lock">${c.locked ? "Unlock clip" : "Lock clip from AI"}</button><button class="ghost sm" id="split">Split at middle</button><button class="ghost sm" id="del">Delete</button></div><hr style="border:0;border-top:1px solid var(--line);margin:12px 0">` : `<p class="small muted">Click a clip in the timeline to adjust it.</p>`}
    <h3>Captions</h3>
    <div class="grid2"><div><label for="cpre">Style</label><select id="cpre">${["pop", "clean", "boxed", "minimal"].map((k) => `<option ${cap.preset === k ? "selected" : ""}>${k}</option>`).join("")}</select></div>
    <div><label for="cpos">Position</label><select id="cpos">${["bottom", "center", "top"].map((k) => `<option ${cap.position === k ? "selected" : ""}>${k}</option>`).join("")}</select></div></div>
    <label for="csz">Size ${cap.size}px</label><input id="csz" type="range" min="40" max="140" step="2" value="${cap.size}">
    <div class="row"><label style="margin:6px 0"><input type="checkbox" id="con" ${cap.enabled ? "checked" : ""} style="width:auto"> Show captions</label></div>
    <h3 style="margin-top:10px">Sound</h3>
    <label for="mus">Music bed</label><select id="mus"><option value="">None</option>${music.map((m) => `<option value="${m.asset_id}" ${au.music_asset_id === m.asset_id ? "selected" : ""}>${esc(m.original_filename)}</option>`).join("")}</select>
    <label for="mg">Music level ${au.music_gain_db} dB</label><input id="mg" type="range" min="-40" max="0" step="1" value="${au.music_gain_db}">
    <label style="margin:6px 0"><input type="checkbox" id="duck" ${au.ducking ? "checked" : ""} style="width:auto"> Lower music under speech</label>`;
  const num = (id) => parseFloat($(id).value);
  const on = (id, ev, fn) => { const n = $(id); if (n) n[ev] = guard(fn); };
  if (c) {
    on("in", "onchange", () => op("trim_clip", { clip_id: c.id, src_in_ms: Math.round(num("in") * 1000) }));
    on("out", "onchange", () => op("trim_clip", { clip_id: c.id, src_out_ms: Math.round(num("out") * 1000) }));
    on("frame", "onchange", () => op("set_crop", { clip_id: c.id, mode: $("frame").value }));
    on("trn", "onchange", () => op("set_transition", { clip_id: c.id, kind: $("trn").value, duration_ms: 400 }));
    on("fx", "onchange", () => op("set_crop", { clip_id: c.id, focus_x: num("fx") }));
    on("zoom", "onchange", () => op("set_crop", { clip_id: c.id, zoom: num("zoom") }));
    on("spd", "onchange", () => op("set_speed", { clip_id: c.id, speed: num("spd") }));
    on("lock", "onclick", () => op("lock_clip", { clip_id: c.id, locked: !c.locked }));
    on("split", "onclick", () => op("split_clip", { clip_id: c.id, at_src_ms: Math.round((c.src_in_ms + c.src_out_ms) / 2) }));
    on("del", "onclick", async () => { if (confirm("Delete this clip from the timeline? (Undo brings it back.)")) { S.sel = null; await op("delete_clip", { clip_id: c.id }); } });
  }
  on("cpre", "onchange", () => op("set_caption_style", { preset: $("cpre").value }));
  on("cpos", "onchange", () => op("set_caption_style", { position: $("cpos").value }));
  on("csz", "onchange", () => op("set_caption_style", { size: Math.round(num("csz")) }));
  on("con", "onchange", () => op("set_caption_style", { enabled: $("con").checked }));
  on("mus", "onchange", () => op("set_audio_mix", $("mus").value ? { music_asset_id: $("mus").value } : { clear_music: true }));
  on("mg", "onchange", () => op("set_audio_mix", { music_gain_db: num("mg") }));
  on("duck", "onchange", () => op("set_audio_mix", { ducking: $("duck").checked }));
}

boot().catch((e) => toast(e.message, true));
