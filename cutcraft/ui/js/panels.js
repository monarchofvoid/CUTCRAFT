"use strict";
/* Left tabs (Media / Transcript / Story / Sounds / Assistant) and the right-hand inspector. */
const FX_OPTS = [["none", "None"], ["clean_voice", "Clean voice - EQ + gentle compression"], ["podcast", "Podcast - warm and punchy"], ["radio", "Radio - narrow band"], ["warm", "Warm - softer top end"], ["denoise", "Denoise - reduce hiss and hum"]];
const TABS = [["media", "Media"], ["transcript", "Transcript"], ["story", "Story"], ["sounds", "Sounds"], ["ai", "Assistant"]];
const EXAMPLES = ["Tighten the pauses", "Make captions larger", "Lower the music", "Open with the strongest hook", "Add a title: Stop underpricing"];

const jobBar = (...kinds) => { const j = S.job; if (!j || (kinds.length && !kinds.includes(j.kind))) return ""; const pct = Math.round((j.progress || 0) * 100); return `<div class="small muted jobline">${esc(j.stage || "queued")}${j.message ? " - " + esc(j.message) : ""}</div><div class="bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>`; };
const busy = () => !!S.job || Q.active();

function renderLeft() {
  $("tabs").innerHTML = TABS.map(([k, n]) => `<button role="tab" aria-selected="${S.tab === k}" class="${S.tab === k ? "on" : ""}" data-tab="${k}">${n}</button>`).join("");
  $("tabs").querySelectorAll("button").forEach((b) => (b.onclick = () => { S.tab = b.dataset.tab; renderLeft(); }));
  const body = $("tabBody");
  if (!S.pid) { body.innerHTML = `<div class="empty">Create a project to start.</div>`; return; }
  ({ media: tabMedia, transcript: tabTranscript, story: tabStory, sounds: tabSounds, ai: tabAi })[S.tab](body);
}

// ------------------------------------------------------------------ Media
function tabMedia(el) {
  const as = S.project?.assets || [], foot = as.filter((a) => a.role === "footage");
  const analysed = Object.keys(S.analysis?.transcripts || {}).length > 0;
  const ph = Object.values(S.analysis?.transcripts || {}).some((t) => t.is_placeholder);
  el.innerHTML = `<h3>Footage <span class="muted small">${foot.length}</span></h3>
    ${foot.map((a) => `<div class="asset">${a.thumb_path ? `<img alt="" src="/media/${S.pid}/${a.thumb_path}">` : `<img alt="">`}<div class="n" title="${esc(a.original_filename)}">${esc(a.original_filename)}<div class="small muted">${fmtT(a.duration_ms, 0)} / ${a.width}x${a.height}${a.has_audio ? "" : " / no audio"}</div></div></div>`).join("") || `<div class="empty">Add one or more clips (MP4, MOV, MKV, WebM).</div>`}
    <div class="drop" id="drop"><input id="file" type="file" accept="video/*,.mkv,.mov" multiple hidden><button class="ghost sm" id="pick">Add video</button> <span class="small muted">or drop files here</span></div>
    ${(S.system?.import_dirs || []).length ? `<button class="ghost sm wide" id="imp">Import by path</button>` : ""}
    <button id="analyze" class="${analysed ? "ghost" : "mark"} wide" ${foot.length && !busy() ? "" : "disabled"}>${analysed ? "Analyse again" : "Analyse footage"}</button>
    ${jobBar("analyze")}
    ${ph ? `<p class="small warn">No speech model found: the transcript is a placeholder, so captions are off and moments are chosen from audio only.</p>` : ""}
    ${analysed ? `<p class="small muted">Analysed: ${Object.values(S.analysis.transcripts).reduce((a, t) => a + t.words.length, 0)} words, ${S.analysis.candidates.length} candidate moments.</p>` : ""}`;
  const fi = $("file"), dz = $("drop");
  $("pick").onclick = () => fi.click();
  fi.onchange = () => uploadFiles([...fi.files], "footage");
  dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("over"); };
  dz.ondragleave = () => dz.classList.remove("over");
  dz.ondrop = (e) => { e.preventDefault(); dz.classList.remove("over"); uploadFiles([...e.dataTransfer.files], "footage"); };
  if ($("imp")) $("imp").onclick = guard(async () => { const path = prompt("Full path to a video on this machine (inside an allowed import folder)"); if (!path) return; await api(`/api/projects/${S.pid}/import`, { json: { path, role: "footage" } }); await loadProject(); });
  $("analyze").onclick = guard(async () => { const r = await api(`/api/projects/${S.pid}/analyze`, { method: "POST" }); pollJob(r.job); });
}
async function uploadFiles(files, role) {
  for (const f of files) {
    toast(`Uploading ${f.name}…`);
    const fd = new FormData(); fd.append("file", f);
    try { await api(`/api/projects/${S.pid}/assets?role=${role}`, { method: "POST", body: fd }); } catch (e) { toast(`${f.name}: ${e.message}`, true); }
  }
  await loadProject();
}

// ------------------------------------------------------------------ Story
function tabStory(el) {
  const p = plan(), ready = (S.project?.assets || []).some((a) => a.role === "footage");  // a run includes its own analysis
  const used = new Set((p?.clips || []).map((c) => c.candidate_id));
  const cs = (S.analysis?.candidates || []).slice(0, 14);
  el.innerHTML = `<h3>Story brief</h3>
    <textarea id="brief" placeholder="e.g. A punchy 30-second short on why founders underprice. Open on the strongest line.">${esc(S.briefDraft ?? p?.brief?.text ?? "")}</textarea>
    <div class="grid2"><div><label for="dur">Length</label><select id="dur">${[15, 20, 30, 45, 60, 90].map((d) => `<option value="${d}" ${(p?.brief?.target_duration_s || 30) === d ? "selected" : ""}>${d} s</option>`).join("")}</select></div>
    <div><label for="asp">Shape</label><select id="asp">${[["9:16", "Vertical 9:16"], ["1:1", "Square 1:1"], ["16:9", "Landscape 16:9"]].map(([v, n]) => `<option value="${v}" ${(p?.brief?.aspect || "9:16") === v ? "selected" : ""}>${n}</option>`).join("")}</select></div></div>
    <label for="auto">How much should the agents ask you?</label><select id="auto"><option value="auto">Work automatically</option><option value="review_before">Ask before applying the story</option><option value="review_after">Apply, then let me review</option></select>
    <button id="gen" class="mark wide" ${ready && !busy() ? "" : "disabled"}>${p ? "Re-plan from scratch" : "Generate first draft"}</button>
    ${!ready ? `<p class="small muted">Add footage first (Media tab). The agents analyse it as part of the run.</p>` : ""}${jobBar("generate")}
    <h3 style="margin-top:16px">Best moments <span class="muted small">drag onto the timeline</span></h3>
    ${cs.map((c) => `<div class="cand" draggable="true" data-cid="${c.candidate_id}">
      <div class="row"><span class="mono small">${fmtT(c.source_start_ms, 0)}–${fmtT(c.source_end_ms, 0)}</span><span class="small muted">score ${(c.total * 100).toFixed(0)}</span><button class="ghost sm" data-add="${c.candidate_id}" ${p && !used.has(c.candidate_id) ? "" : "disabled"}>${used.has(c.candidate_id) ? "In edit" : "Add"}</button></div>
      <p>${esc(c.transcript_text.slice(0, 170))}${c.transcript_text.length > 170 ? "…" : ""}</p>
      <div class="sig">${["hook", "energy", "relevance", "standalone"].map((k) => `<span><em>${k}</em><b style="width:${Math.round((c.scores[k] || 0) * 100)}%"></b></span>`).join("")}</div>
      <div class="tags">${c.reason_codes.slice(0, 4).map((r) => `<em>${esc(r.replace(/_/g, " "))}</em>`).join("")}</div></div>`).join("") || `<div class="empty">Moments appear after analysis, each with the signals behind its rank.</div>`}`;
  $("brief").oninput = () => (S.briefDraft = $("brief").value);
  $("auto").value = S.autonomy || "auto"; $("auto").onchange = () => (S.autonomy = $("auto").value);
  $("gen").onclick = guard(async () => {
    if (p && !confirm("Re-planning replaces the current timeline (you can undo it). Continue?")) return;
    await startRun({ brief: $("brief").value, target_duration_s: +$("dur").value, aspect: $("asp").value, autonomy: $("auto").value });
  });
  el.querySelectorAll("[data-add]").forEach((b) => (b.onclick = guard(async () => { const c = S.analysis.candidates.find((x) => x.candidate_id === b.dataset.add); await op("add_clip", { asset_id: c.asset_id, src_in_ms: c.source_start_ms, src_out_ms: c.source_end_ms }); renderLeft(); })));
  el.querySelectorAll("[data-cid]").forEach((d) => (d.ondragstart = (e) => { e.dataTransfer.setData("text/cc", JSON.stringify({ kind: "moment", id: d.dataset.cid })); e.dataTransfer.effectAllowed = "copy"; }));
}

// ------------------------------------------------------------------ Sounds
function tabSounds(el) {
  const p = plan(), as = S.project?.assets || [];
  const music = as.filter((a) => a.role === "music"), mine = as.filter((a) => a.role === "music" || (a.role === "sfx" && !a.original_filename.startsWith("sfx_")));
  el.innerHTML = `<h3>Music bed</h3>
    <select id="bed" ${p ? "" : "disabled"}><option value="">None</option>${music.map((m) => `<option value="${m.asset_id}" ${p?.audio.music_asset_id === m.asset_id ? "selected" : ""}>${esc(m.original_filename)}</option>`).join("")}</select>
    <div class="row" style="margin-top:6px"><input id="musicFile" type="file" accept="audio/*" hidden><button class="ghost sm" id="pickMusic">Add music file</button><input id="sfxFile" type="file" accept="audio/*" hidden><button class="ghost sm" id="pickSfx">Add your own sound</button></div>
    ${mine.length ? `<div class="small muted" style="margin-top:8px">Your audio - drag onto the timeline</div>${mine.map((a) => `<div class="snd-card" draggable="true" data-aid="${a.asset_id}"><span class="n">${esc(a.original_filename)}</span><span class="small muted">${fmtT(a.duration_ms, 0)}</span></div>`).join("")}` : ""}
    <h3 style="margin-top:16px">Sound effects <span class="muted small">drag onto the timeline</span></h3>
    <div class="sfx-grid">${S.sfx.map((s) => `<div class="sfxcard" draggable="true" data-sfx="${s.name}" title="${esc(s.description)}"><b>${esc(s.name)}</b><span class="small muted">${esc(s.description)}</span><div class="row"><button class="ghost sm" data-play="${s.name}" aria-label="Preview ${esc(s.name)}">Play</button><button class="ghost sm" data-addsfx="${s.name}" title="Add at the playhead" ${p ? "" : "disabled"}>Add</button></div></div>`).join("")}</div>
    <p class="small muted">Built-in sounds are generated by the app itself, so there is nothing to license.</p>`;
  $("bed").onchange = guard(async (e) => { await op("set_audio_mix", e.target.value ? { music_asset_id: e.target.value } : { clear_music: true }); });
  $("pickMusic").onclick = () => $("musicFile").click();
  $("musicFile").onchange = (e) => uploadFiles([...e.target.files], "music");
  $("pickSfx").onclick = () => $("sfxFile").click();
  $("sfxFile").onchange = (e) => uploadFiles([...e.target.files], "sfx");
  el.querySelectorAll("[data-sfx]").forEach((d) => (d.ondragstart = (e) => { e.dataTransfer.setData("text/cc", JSON.stringify({ kind: "sfx", name: d.dataset.sfx })); e.dataTransfer.effectAllowed = "copy"; }));
  el.querySelectorAll("[data-aid]").forEach((d) => (d.ondragstart = (e) => { e.dataTransfer.setData("text/cc", JSON.stringify({ kind: "asset", id: d.dataset.aid })); e.dataTransfer.effectAllowed = "copy"; }));
  el.querySelectorAll("[data-play]").forEach((b) => (b.onclick = guard(async () => { const a = await ensureSfx(b.dataset.play); const au = new Audio(`/media/${S.pid}/${a.relative_path}`); au.volume = 0.8; au.play().catch(() => {}); })));
  el.querySelectorAll("[data-addsfx]").forEach((b) => (b.onclick = guard(() => Cmd.addSoundAtPlayhead(b.dataset.addsfx))));
}

// ------------------------------------------------------------------ Assistant
function tabAi(el) {
  const p = plan(), h = S.pd?.history;
  el.innerHTML = `<h3>Assistant</h3>
    <div class="log" id="log">${S.log.map((m) => `<div class="msg ${m.k}">${esc(m.t)}</div>`).join("") || `<div class="small muted">Ask for changes in plain words. Each change is a normal edit you can undo, and locked clips are never touched.</div>`}</div>
    <textarea id="ask" placeholder="e.g. tighten the pauses and make captions larger" ${p ? "" : "disabled"}></textarea>
    <div class="tags" style="margin:6px 0">${EXAMPLES.map((x) => `<em><a href="#" data-ex="${esc(x)}">${esc(x)}</a></em>`).join("")}</div>
    <button class="ai wide" id="send" ${p && !busy() ? "" : "disabled"}>Apply to edit</button>${jobBar("revise")}
    <h3 style="margin-top:16px">History <button class="ghost sm" id="ckpt" ${p ? "" : "disabled"}>Save checkpoint</button></h3>
    <div class="hist">${(h?.entries || []).slice().reverse().slice(0, 14).map((e) => `<div class="${e.rev === h.entries[h.cursor].rev ? "cur" : ""}">${e.agent ? esc(agentRole(e.agent)) : e.actor === "ai" ? "AI" : "You"}: ${esc(e.label)}</div>`).join("") || `<div class="small muted">Nothing yet.</div>`}</div>
    ${(S.pd?.checkpoints || []).map((c) => `<button class="ghost sm" style="margin:4px 4px 0 0" data-ck="${c.id}">Restore: ${esc(c.label)}</button>`).join("")}`;
  const lg = $("log"); if (lg) lg.scrollTop = lg.scrollHeight;
  if (!$("send")) return;
  el.querySelectorAll("[data-ex]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); $("ask").value = a.dataset.ex; $("ask").focus(); }));
  $("send").onclick = guard(async () => { const t = $("ask").value.trim(); if (!t) return; S.log.push({ k: "me", t }); const r = await api(`/api/projects/${S.pid}/revise`, { json: { feedback: t } }); pollJob(r.job); });
  $("ckpt").onclick = guard(async () => { const l = prompt("Checkpoint name", "Before experiments"); if (!l) return; S.pd = await api(`/api/projects/${S.pid}/checkpoints`, { json: { label: l } }); renderLeft(); });
  el.querySelectorAll("[data-ck]").forEach((b) => (b.onclick = guard(async () => { S.pd = await api(`/api/projects/${S.pid}/checkpoints/${b.dataset.ck}/restore`, { method: "POST" }); bus.emit("plan", {}); })));
}
function onRevised(res) {
  if (res.changed) S.log.push({ k: "ai", t: `${res.explanation}\n${res.applied.join("; ")}` });
  else S.log.push({ k: "err", t: res.explanation || "No change made." });
  (res.rejected || []).forEach((m) => S.log.push({ k: "err", t: "Rejected: " + m }));
}

// ------------------------------------------------------------------ Inspector
function renderInspector() {
  const el = $("inspBody"), p = plan();
  if (!p) { el.innerHTML = `<div class="empty">The inspector shows the settings of whatever you select on the timeline.</div>`; return; }
  const s = S.sel, A = assetMap();
  let html = "", map = {};
  const c = selClip(), snd = selSound(), ov = selOverlay();
  if (c) {
    const n = p.clips.indexOf(c) + 1, a = A[c.asset_id], cr = c.crop;
    html = `<h3>Clip ${n} <span class="muted small">${esc(c.role)} ${c.locked ? "- locked" : ""}</span></h3>
      <details open><summary>Timing</summary><div class="grid2">${fNum("in", "In (s)", (c.src_in_ms / 1000).toFixed(2))}${fNum("out", "Out (s)", (c.src_out_ms / 1000).toFixed(2), 0.05, 0, a ? a.duration_ms / 1000 : "")}</div>
        <p class="small muted">Cuts snap to word edges. Drag the clip edges on the timeline for quick trims.</p>
        ${fSlider("speed", "Speed", 0.5, 2, 0.05, c.speed, "x")}<div class="chips">${[0.75, 1, 1.25, 1.5, 2].map((v) => `<button class="ghost sm" data-act="spd${v}">${v}x</button>`).join("")}</div></details>
      <details open><summary>Framing</summary>${fSel("mode", "Fit", [["fill", "Fill the frame (crop)"], ["blur_fit", "Whole shot on blurred backdrop"]], cr.mode)}
        ${fSlider("fx", "Keep this point centred - horizontal", 0, 1, 0.01, cr.focus_x, "", cr.mode !== "fill")}${fSlider("fy", "Vertical", 0, 1, 0.01, cr.focus_y, "", cr.mode !== "fill")}${fSlider("zoom", "Zoom", 1, 2.5, 0.05, cr.zoom, "x", cr.mode !== "fill")}
        <div class="chips"><button class="ghost sm" data-act="fl">Left</button><button class="ghost sm" data-act="fc">Centre</button><button class="ghost sm" data-act="fr">Right</button></div></details>
      <details><summary>Transition in</summary>${fSel("trn", "Style", ["cut", "fade", "dissolve", "wipeleft", "slideup"], c.transition_in.kind)}${fSlider("trnd", "Duration", 100, 1500, 50, c.transition_in.duration_ms || 400, " ms", c.transition_in.kind === "cut")}<p class="small muted">Transitions show in the rendered preview.</p></details>
      <details open><summary>Audio</summary>${fSlider("gain", "Volume", -30, 12, 0.5, c.gain_db, " dB")}${fSel("fxv", "Voice effect", FX_OPTS, c.fx)}
        ${fSlider("fi", "Fade in", 0, 3000, 50, c.fade_in_ms, " ms")}${fSlider("fo", "Fade out", 0, 3000, 50, c.fade_out_ms, " ms")}${fChk("mute", "Mute this clip", c.muted)}
        <p class="small muted">Voice effects are heard in the rendered preview and the final file.</p></details>
      <div class="chips" style="margin-top:10px"><button class="ghost sm" data-act="split">Split at playhead</button><button class="ghost sm" data-act="dup">Duplicate</button><button class="ghost sm" data-act="lock">${c.locked ? "Unlock from AI" : "Lock from AI"}</button><button class="ghost sm danger" data-act="del">Delete</button></div>`;
    const set = (k, v) => op("trim_clip", { clip_id: c.id, [k]: Math.round(v * 1000) });
    map = {
      in: (v) => set("src_in_ms", v), out: (v) => set("src_out_ms", v),
      speed: (v) => op("set_speed", { clip_id: c.id, speed: v }),
      mode: (v) => op("set_crop", { clip_id: c.id, mode: v }), fx: (v) => op("set_crop", { clip_id: c.id, focus_x: v }), fy: (v) => op("set_crop", { clip_id: c.id, focus_y: v }), zoom: (v) => op("set_crop", { clip_id: c.id, zoom: v }),
      trn: (v) => op("set_transition", { clip_id: c.id, kind: v, duration_ms: v === "cut" ? 0 : c.transition_in.duration_ms || 400 }), trnd: (v) => op("set_transition", { clip_id: c.id, kind: c.transition_in.kind, duration_ms: v }),
      gain: (v) => op("set_clip_audio", { clip_id: c.id, gain_db: v }), fxv: (v) => op("set_clip_audio", { clip_id: c.id, fx: v }),
      fi: (v) => op("set_clip_audio", { clip_id: c.id, fade_in_ms: v }), fo: (v) => op("set_clip_audio", { clip_id: c.id, fade_out_ms: v }), mute: (v) => op("set_clip_audio", { clip_id: c.id, muted: v }),
      split: () => Cmd.split(), dup: () => Cmd.duplicate(), lock: () => op("lock_clip", { clip_id: c.id, locked: !c.locked }),
      del: () => { if (confirm("Delete this clip? (Undo brings it back.)")) return Cmd.remove(); },
      fl: () => op("set_crop", { clip_id: c.id, focus_x: 0.2 }), fc: () => op("set_crop", { clip_id: c.id, focus_x: 0.5 }), fr: () => op("set_crop", { clip_id: c.id, focus_x: 0.8 }),
    };
    [0.75, 1, 1.25, 1.5, 2].forEach((v) => (map["spd" + v] = () => op("set_speed", { clip_id: c.id, speed: v })));
  } else if (snd) {
    const a = A[snd.asset_id];
    html = `<h3>${snd.kind === "music" ? "Music" : "Sound effect"} <span class="muted small">${esc((a?.original_filename || "").replace(/^sfx_|\.wav$/g, ""))}</span></h3>
      <div class="grid2">${fNum("start", "Starts at (s)", (snd.start_ms / 1000).toFixed(2))}${fNum("dur", "Length (s)", (snd.duration_ms / 1000).toFixed(2), 0.05, 0.1)}</div>
      ${fNum("tin", "Trim start inside the file (s)", (snd.src_in_ms / 1000).toFixed(2))}
      ${fSlider("gain", "Volume", -48, 12, 0.5, snd.gain_db, " dB")}${fSlider("fi", "Fade in", 0, 5000, 50, snd.fade_in_ms, " ms")}${fSlider("fo", "Fade out", 0, 5000, 50, snd.fade_out_ms, " ms")}
      ${snd.kind === "music" ? fChk("duck", "Lower under speech", snd.ducking) : ""}${fChk("loop", "Loop to fill the length", snd.loop)}${fChk("mute", "Mute", snd.muted)}
      <div class="chips" style="margin-top:10px"><button class="ghost sm" data-act="atp">Move to playhead</button><button class="ghost sm danger" data-act="del">Delete</button></div>`;
    const u = (o) => op("update_sound", { sound_id: snd.id, ...o });
    map = { start: (v) => u({ start_ms: Math.round(v * 1000) }), dur: (v) => u({ duration_ms: Math.round(v * 1000) }), tin: (v) => u({ src_in_ms: Math.round(v * 1000) }), gain: (v) => u({ gain_db: v }), fi: (v) => u({ fade_in_ms: v }), fo: (v) => u({ fade_out_ms: v }), duck: (v) => u({ ducking: v }), loop: (v) => u({ loop: v }), mute: (v) => u({ muted: v }), atp: () => u({ start_ms: Math.round(Player.t) }), del: () => Cmd.remove() };
  } else if (ov) {
    html = `<h3>Title</h3>${fText("text", "Text", ov.text)}${fSel("kind", "Style", [["title", "Title"], ["lower_third", "Lower third"]], ov.kind)}${fSel("pos", "Position", ["top", "center", "bottom"], ov.position)}
      <div class="grid2">${fNum("start", "Starts at (s)", (ov.start_ms / 1000).toFixed(2))}${fNum("dur", "Length (s)", ((ov.end_ms - ov.start_ms) / 1000).toFixed(2), 0.1, 0.5)}</div><p class="small muted">Double-click a title on the timeline to rename it.</p>
      <div class="chips" style="margin-top:10px"><button class="ghost sm danger" data-act="del">Delete</button></div>`;
    const u = (o) => op("update_overlay", { overlay_id: ov.id, ...o });
    map = { text: (v) => v && u({ text: v }), kind: (v) => u({ kind: v }), pos: (v) => u({ position: v }), start: (v) => u({ start_ms: Math.round(v * 1000), end_ms: Math.round(v * 1000) + (ov.end_ms - ov.start_ms) }), dur: (v) => u({ end_ms: ov.start_ms + Math.round(v * 1000) }), del: () => Cmd.remove() };
  } else if (s?.type === "bed") {
    const music = (S.project.assets || []).filter((a) => a.role === "music"), au = p.audio;
    html = `<h3>Music bed</h3>${fSel("asset", "Track", [["", "None"], ...music.map((m) => [m.asset_id, m.original_filename])], au.music_asset_id || "")}${fSlider("gain", "Volume", -48, 0, 1, au.music_gain_db, " dB")}${fChk("duck", "Lower under speech", au.ducking)}${fSlider("fo", "Fade out at the end", 0, 5000, 100, au.fade_out_ms, " ms")}`;
    map = { asset: (v) => op("set_audio_mix", v ? { music_asset_id: v } : { clear_music: true }), gain: (v) => op("set_audio_mix", { music_gain_db: v }), duck: (v) => op("set_audio_mix", { ducking: v }), fo: (v) => op("set_audio_mix", { fade_out_ms: v }) };
  } else if (s?.type === "captions") {
    const cp = p.captions;
    html = `<h3>Captions</h3>${fChk("on", "Show captions", cp.enabled)}${fSel("preset", "Style", [["pop", "Pop - active word highlighted"], ["clean", "Clean"], ["boxed", "Boxed"], ["minimal", "Minimal"]], cp.preset)}${fSel("pos", "Position", ["bottom", "center", "top"], cp.position)}
      ${fSlider("size", "Size", 40, 140, 2, cp.size, " px")}${fSlider("words", "Words per caption", 1, 8, 1, cp.max_words)}
      <div class="grid2"><div><label for="f_col">Text colour</label><input type="color" id="f_col" data-k="col" value="${cp.color.toLowerCase()}"></div><div><label for="f_hi">Highlight</label><input type="color" id="f_hi" data-k="hi" value="${cp.highlight.toLowerCase()}"></div></div>`;
    map = { on: (v) => op("set_caption_style", { enabled: v }), preset: (v) => op("set_caption_style", { preset: v }), pos: (v) => op("set_caption_style", { position: v }), size: (v) => op("set_caption_style", { size: Math.round(v) }), words: (v) => op("set_caption_style", { max_words: Math.round(v) }), col: (v) => op("set_caption_style", { color: v.toUpperCase() }), hi: (v) => op("set_caption_style", { highlight: v.toUpperCase() }) };
  } else {
    const au = p.audio;
    html = `<h3>Project <span class="muted small">${p.profile.width}x${p.profile.height} @ ${p.profile.fps} fps</span></h3>
      <p class="small">${p.clips.length} clip${p.clips.length === 1 ? "" : "s"}, ${fmtT(totalMs(p), 1)} long, target ${p.brief.target_duration_s} s.</p>
      <details open><summary>Master audio</summary>${fSlider("dg", "Dialogue level", -24, 12, 0.5, au.dialogue_gain_db, " dB")}${fSel("lufs", "Loudness target", [[-14, "-14 LUFS (Shorts / Reels / TikTok)"], [-16, "-16 LUFS (podcast)"], [-23, "-23 LUFS (broadcast)"]], au.loudness_lufs)}</details>
      <details open><summary>Quick actions</summary><div class="chips"><button class="ghost sm" data-act="tight">Remove dead air</button><button class="ghost sm" data-act="title">Add title</button><button class="ghost sm" data-act="caps">Caption settings</button></div></details>
      <details open><summary>Lock for AI</summary><p class="small muted">Agents may not change anything inside a lock. You always can.</p>
        ${(p.locks || []).map((l) => `<div class="lockrow"><span>${esc(l.scope.kind === "track" ? l.scope.track + " track" : l.scope.kind === "whole" ? "the whole project" : l.scope.kind === "time_range" ? "time " + (l.scope.start_ms / 1000).toFixed(1) + "-" + (l.scope.end_ms / 1000).toFixed(1) + "s" : l.scope.kind)}</span><button class="ghost sm" data-act="unlock" data-lid="${l.id}">Unlock</button></div>`).join("")}
        <div class="row" style="margin-top:6px"><select id="f_locksel" data-k="locksel"><option value="track:captions">Captions track</option><option value="track:music">Music track</option><option value="track:sfx">Sound effects</option><option value="track:titles">Titles</option><option value="track:dialogue">Dialogue audio</option><option value="track:video">Video track</option><option value="range">Time range…</option><option value="whole">Whole project</option></select><button class="ghost sm" data-act="lockadd">Lock</button></div></details>
      <details><summary>Shortcuts</summary><div class="keys small"><b>Space</b> play/pause <b>S</b> split at playhead <b>Del</b> delete <b>Ctrl+Z / Ctrl+Y</b> undo/redo <b>Ctrl+D</b> duplicate <b>M</b> mute <b>Left/Right</b> step 1 frame (Shift = 1 s) <b>Home/End</b> jump <b>+ / -</b> zoom <b>Ctrl+wheel</b> zoom at pointer</div></details>`;
    map = { dg: (v) => op("set_audio_mix", { dialogue_gain_db: v }), lufs: (v) => op("set_audio_mix", { loudness_lufs: +v }), tight: () => op("tighten_silences", {}), title: () => { const t = prompt("Title text", "Your title"); if (t) return op("add_overlay", { text: t, start_ms: Math.round(Player.t), duration_ms: 2500 }); }, caps: () => select({ type: "captions", id: "cap" }), locksel: () => {},
      lockadd: async () => {
        const v = $("f_locksel").value; let scope;
        if (v === "whole") scope = { kind: "whole" };
        else if (v === "range") { const a = parseFloat(prompt("Lock from (seconds)", "0")), b = parseFloat(prompt("Lock until (seconds)", "5")); if (!(b > a)) return toast("The end must be after the start", true); scope = { kind: "time_range", start_ms: Math.round(a * 1000), end_ms: Math.round(b * 1000) }; }
        else scope = { kind: "track", track: v.split(":")[1] };
        S.pd = await api(`/api/projects/${S.pid}/locks`, { json: { scope } }); bus.emit("plan", {}); toast("Locked for AI");
      },
      unlock: async (b) => { S.pd = await api(`/api/projects/${S.pid}/locks/${b.dataset.lid}`, { method: "DELETE" }); bus.emit("plan", {}); toast("Unlocked"); } };
  }
  el.innerHTML = html;
  bindInsp(el, map);
}
