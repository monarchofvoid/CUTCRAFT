"use strict";
/* Boot, project loading, top bar, transport, job polling, keyboard. */
async function boot() {
  Player.init(); initTimeline(); Projects.init(); initChrome();
  [S.system, S.sfx] = await Promise.all([api("/api/system").catch(() => null), api("/api/sfx").catch(() => [])]);
  try { S.agents = await api("/api/agents"); } catch (e) { S.agents = null; S.agentsError = e.message; }
  S.projects = await api("/api/projects");
  let last = null; try { last = localStorage.getItem("cc_last"); } catch {}
  if (last && S.projects.some((p) => p.id === last)) await openProject(last);   // resume where you left off
  else { renderAll(); Projects.show(); }
  document.body.classList.remove("booting");
}
async function loadProject(fresh) {
  if (fresh) { S.wave = {}; S.sel = null; S.log = []; S.briefDraft = undefined; Player.t = 0; Queue.reset(); S.trAsset = null; S.trQuery = ""; S.trSel = null; }
  if (!S.pid) { S.project = S.analysis = S.pd = null; renderAll(); return; }
  [S.project, S.analysis, S.pd] = await Promise.all([api(`/api/projects/${S.pid}`), api(`/api/projects/${S.pid}/analysis`), api(`/api/projects/${S.pid}/plan`)]);
  if (S.sel && S.sel.type !== "bed" && S.sel.type !== "captions" && !selExists()) S.sel = null;
  renderAll();
  Queue.loadLatest().catch(() => {});
  const run = S.project.jobs.find((j) => j.status === "running" || j.status === "queued");
  if (run && !S.job) pollJob(run.id);
}
function selExists() {
  const p = plan(); if (!p || !S.sel) return false;
  return S.sel.type === "clip" ? p.clips.some((c) => c.id === S.sel.id) : S.sel.type === "sound" ? p.sounds.some((c) => c.id === S.sel.id) : S.sel.type === "overlay" ? p.overlays.some((c) => c.id === S.sel.id) : true;
}
function renderAll() { renderTop(); renderLeft(); renderInspector(); renderTimeline(); Player.load(); renderTransport(); }

// ------------------------------------------------------------------ top bar
function renderTop() {
  const y = S.system, h = S.pd?.history, p = plan();
  $("projName").textContent = S.project?.name || "No project open"; $("projName").disabled = !S.project;
  const ent = h?.entries?.[h.cursor];
  $("saved").textContent = ent ? `All changes saved ${new Date(ent.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : S.project ? "Saved automatically" : "";
  const asrName = y?.asr.startsWith("faster-whisper:") ? "whisper " + y.asr.split(":")[1] : null;
  const brain = y && !y.llm_is_mock ? y.llm.split(":").slice(1).join(":") || y.llm : null;
  $("sys").innerHTML = y ? [
    `<span class="chip ${y.ffmpeg ? "ok" : "warn"}" title="${esc(y.ffmpeg || "FFmpeg not found")}">${y.ffmpeg ? "FFmpeg" : "FFmpeg missing"}</span>`,
    `<span class="chip" title="runs ${esc(y.runtime)}${y.gpu ? " on " + esc(y.gpu[0]) : " on the CPU"}">${esc(y.runtime)} / ${y.gpu ? esc(y.gpu[0]) : "CPU"}</span>`,
    `<span class="chip ${asrName ? "ok" : "warn"}" title="speech recognition: ${esc(y.asr)}">${asrName ? esc(asrName) : "no speech model"}</span>`,
    `<span class="chip ${y.llm_is_mock ? "warn" : "ok"}" title="editor brain: ${esc(y.llm)}">${y.llm_is_mock ? "rule planner" : esc(brain)}</span>`,
  ].join("") : "";
  $("undo").disabled = !(h?.can_undo) || busy(); $("redo").disabled = !(h?.can_redo) || busy();
  $("rPrev").disabled = !p || busy(); $("rFinal").disabled = !p || busy();
  const f = latest("final"), dl = $("dl");
  dl.hidden = !f; if (f) dl.href = `/media/${S.pid}/${f.path}`;
  const tj = $("topjob"), j = S.job;
  tj.hidden = !j || !["render"].includes(j.kind) && !["analyze", "generate", "revise"].includes(j.kind);
  if (j) { $("topjobTxt").textContent = `${j.kind}: ${j.stage || "queued"}`; $("topjobBar").style.width = Math.round((j.progress || 0) * 100) + "%"; }
}
function renderTransport() {
  $("tcTotal").textContent = fmtT(Player.total, 2);
  const pl = $("tPlay"); pl.textContent = Player.playing ? "Pause" : "Play"; pl.setAttribute("aria-label", Player.playing ? "Pause" : "Play");
  $("vLive").classList.toggle("on", S.view === "live"); $("vRend").classList.toggle("on", S.view === "rendered");
  const r = latest("preview"), p = plan();
  $("vRend").disabled = !r;
  const stale = p && r && r.plan_revision !== p.revision;
  $("viewNote").textContent = S.view === "live" ? "Instant, approximate: no transitions, voice effects or blurred backdrop." : !r ? "" : stale ? "Out of date - render the preview again to see your latest changes." : "Exact render (same engine as the final file).";
  $("viewNote").classList.toggle("warn", S.view === "rendered" && !!stale);
}

// ------------------------------------------------------------------ jobs
function pollJob(id) {
  S.job = { id, status: "queued", progress: 0, stage: "", message: "" };
  renderTop(); renderLeft();
  const tick = async () => {
    try {
      const j = await api(`/api/jobs/${id}`);
      S.job = j;
      if (["done", "failed", "interrupted"].includes(j.status)) {
        const kind = j.kind; S.job = null;
        if (j.status !== "done") toast(j.message || "Job stopped", true);
        else if (kind === "revise") onRevised(j.result);
        await loadProject();
        if (j.status === "done" && kind === "render") {
          const q = j.result?.qc; const kindR = j.result?.render?.kind;
          if (kindR === "preview") { Player.setView("rendered"); renderTransport(); }
          toast(`${kindR === "final" ? "Final file ready" : "Preview ready"} - quality check: ${(q?.status || "").replace(/_/g, " ")}`);
        }
        return;
      }
      renderTop(); if (S.tab !== "sounds") renderLeft();
    } catch (e) { S.job = null; toast(e.message, true); return; }
    setTimeout(tick, 800);
  };
  tick();
}
const startRender = (kind) => guard(async () => { const r = await api(`/api/projects/${S.pid}/render`, { json: { kind } }); pollJob(r.job); });

// ------------------------------------------------------------------ chrome wiring
function initChrome() {
  $("undo").onclick = guard(async () => { Player.pause(); S.pd = await api(`/api/projects/${S.pid}/undo`, { method: "POST" }); bus.emit("plan", { undo: true }); });
  $("redo").onclick = guard(async () => { Player.pause(); S.pd = await api(`/api/projects/${S.pid}/redo`, { method: "POST" }); bus.emit("plan", { redo: true }); });
  $("rPrev").onclick = startRender("preview"); $("rFinal").onclick = startRender("final");
  $("vLive").onclick = () => { Player.setView("live"); renderTransport(); };
  $("vRend").onclick = () => { Player.setView("rendered"); renderTransport(); };
  $("tPlay").onclick = () => Player.toggle();
  $("stage").onclick = () => { if (plan()) Player.toggle(); };
  $("tStart").onclick = () => Player.seek(0); $("tEnd").onclick = () => Player.seek(Player.total);
  $("tBack").onclick = () => Player.seek(Player.t - 1000 / (plan()?.profile.fps || 30)); $("tFwd").onclick = () => Player.seek(Player.t + 1000 / (plan()?.profile.fps || 30));
  $("bSplit").onclick = guard(() => Cmd.split()); $("bDup").onclick = guard(() => Cmd.duplicate()); $("bMute").onclick = guard(() => Cmd.toggleMute()); $("bDel").onclick = guard(() => Cmd.remove());
  $("snap").onchange = (e) => (S.snap = e.target.checked);
  $("zoom").oninput = (e) => setZoom(+e.target.value); $("zIn").onclick = () => setZoom(S.pps * 1.25); $("zOut").onclick = () => setZoom(S.pps / 1.25); $("zFit").onclick = fitZoom;
  bus.on("plan", () => { renderTop(); renderInspector(); renderTransport(); if (["story", "ai", "sounds", "transcript"].includes(S.tab)) renderLeft(); });
  bus.on("select", () => { renderInspector(); updateToolbar(); });
  bus.on("transport", renderTransport);
  bus.on("plan", updateToolbar);
  document.querySelectorAll("#rtabs button").forEach((b) => (b.onclick = () => showRightTab(b.dataset.rt)));
  initSplitter(); initKeys(); updateToolbar();
}
function updateToolbar() {
  const s = S.sel, p = plan();
  $("bSplit").disabled = !p?.clips.length; $("bDup").disabled = s?.type !== "clip";
  $("bMute").disabled = !(s?.type === "clip" || s?.type === "sound"); $("bDel").disabled = !s || s.type === "captions";
}
function initSplitter() {
  const sp = $("splitter");
  try { const v = localStorage.getItem("cc_tlh"); if (v) document.documentElement.style.setProperty("--tlh", v + "px"); } catch {}
  sp.addEventListener("pointerdown", (e) => {
    const y0 = e.clientY, h0 = $("timeline").getBoundingClientRect().height;
    drag(e, (ev) => { const h = clamp(h0 - (ev.clientY - y0), 190, window.innerHeight * 0.7); document.documentElement.style.setProperty("--tlh", h + "px"); }, () => { try { localStorage.setItem("cc_tlh", Math.round($("timeline").getBoundingClientRect().height)); } catch {} renderTimeline(); });
  });
}
function initKeys() {
  window.addEventListener("keydown", (e) => {
    const t = e.target, typing = ["TEXTAREA", "SELECT"].includes(t.tagName) || (t.tagName === "INPUT" && !["range", "checkbox"].includes(t.type));
    if (typing || Projects.isOpen() || $("dlg").open) return;
    const k = e.key.toLowerCase(), ctrl = e.ctrlKey || e.metaKey;
    const run = (f) => { e.preventDefault(); guard(f)(); };
    if (k === " ") run(() => Player.toggle());
    else if (ctrl && k === "z" && !e.shiftKey) run(() => $("undo").click());
    else if (ctrl && (k === "y" || (k === "z" && e.shiftKey))) run(() => $("redo").click());
    else if (ctrl && k === "d") run(() => Cmd.duplicate());
    else if (k === "s" && !ctrl) run(() => Cmd.split());
    else if (k === "m" && !ctrl) run(() => Cmd.toggleMute());
    else if (k === "delete" || k === "backspace") run(() => Cmd.remove());
    else if (k === "arrowleft") run(() => Player.seek(Player.t - (e.shiftKey ? 1000 : 1000 / (plan()?.profile.fps || 30))));
    else if (k === "arrowright") run(() => Player.seek(Player.t + (e.shiftKey ? 1000 : 1000 / (plan()?.profile.fps || 30))));
    else if (k === "home") run(() => Player.seek(0));
    else if (k === "end") run(() => Player.seek(Player.total));
    else if (k === "=" || k === "+") run(() => setZoom(S.pps * 1.25));
    else if (k === "-") run(() => setZoom(S.pps / 1.25));
    else if (k === "escape") run(() => select(null));
  });
}
boot().catch((e) => { document.body.classList.remove("booting"); toast(e.message, true); });
