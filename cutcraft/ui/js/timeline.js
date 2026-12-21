"use strict";
/* Multi-track timeline. Items are plain absolutely-positioned divs; one set of delegated pointer handlers does all the dragging.
   Every committed change is a server operation (through op()), so undo/redo and the AI see exactly what the human did. */
const TL = { LABEL: 98, H: { ruler: 28, conf: 24, titles: 28, video: 60, dialog: 46, caps: 26, lane: 30 }, lanes: 1 };
const xOf = (ms) => (ms * S.pps) / 1000;
const msOf = (px) => (px * 1000) / S.pps;
let tlPlaced = [];

function timeAtPointer(e) { const r = $("tlInner").getBoundingClientRect(); return msOf(e.clientX - r.left - TL.LABEL); }
function snapMs(ms, exclude) {
  if (!S.snap) return ms;
  const p = plan(), pts = [0, Player.total, Player.t];
  tlPlaced.forEach((it) => pts.push(it.start, it.end));
  (p?.sounds || []).forEach((s) => { if (s.id !== exclude) pts.push(s.start_ms, s.start_ms + s.duration_ms); });
  (p?.overlays || []).forEach((o) => { if (o.id !== exclude) pts.push(o.start_ms, o.end_ms); });
  let best = ms, bd = msOf(9);
  for (const q of pts) { const d = Math.abs(q - ms); if (d < bd) { bd = d; best = q; } }
  return best;
}
function clipText(c) {
  const t = S.analysis?.transcripts?.[c.asset_id];
  if (!t) return "";
  return t.words.filter((w) => { const m = (w.start_ms + w.end_ms) / 2; return m >= c.src_in_ms && m < c.src_out_ms; }).slice(0, 14).map((w) => w.text).join(" ");
}

// ------------------------------------------------------------------ render
function renderTimeline() {
  const root = $("tlInner"), p = plan();
  if (!p || !p.clips.length) {
    root.style.width = "auto";
    root.innerHTML = `<div class="tl-empty"><b>${p ? "The timeline is empty" : "No edit yet"}</b><span>${S.project?.assets?.some((a) => a.role === "footage") ? "Analyse your footage, then generate a first draft on the Story tab - or drag a moment here." : "Add footage on the Media tab to begin."}</span></div>`;
    return;
  }
  tlPlaced = layoutPlan(p);
  const total = tlPlaced[tlPlaced.length - 1].end;
  const W = Math.max($("tlScroll").clientWidth - TL.LABEL - 12, xOf(total + 2500));
  const A = assetMap();

  // sound lanes: first lane = music bed, then greedy packing for placed sounds
  const laneEnd = [];
  const sounds = [...p.sounds].sort((a, b) => a.start_ms - b.start_ms).map((s) => {
    let l = laneEnd.findIndex((e) => e <= s.start_ms + 1);
    if (l < 0) { l = laneEnd.length; laneEnd.push(0); }
    laneEnd[l] = s.start_ms + s.duration_ms;
    return { s, l };
  });
  TL.lanes = Math.max(1, laneEnd.length);

  const step = [0.5, 1, 2, 5, 10, 15, 30, 60, 120].find((s) => xOf(s * 1000) >= 74) || 120;
  let ticks = "";
  for (let s = 0; s * 1000 <= total + 2500; s += step) ticks += `<i class="tick" style="left:${xOf(s * 1000)}px"><b>${fmtT(s * 1000, 0)}</b></i>`;
  const lowConf = S.analysis?.low_confidence ?? 0.5;
  const conf = TranscriptView.markers(tlPlaced, S.analysis?.transcripts, lowConf).map((m) => `<span class="confmark" data-cid="${esc(m.clip_id)}" data-t="${m.start_ms}" style="left:${xOf(m.start_ms)}px;width:${Math.max(2, xOf(Math.max(1, m.end_ms - m.start_ms)))}px" title="${esc(`Low confidence ${m.prob.toFixed(2)}: ${m.word}${m.speaker ? " (" + m.speaker + ")" : ""} - source ${fmtT(m.src_start_ms, 1)}`)}"></span>`).join("");
  const lk = new Set(); const NAME = { titles: "titles", video: "video", dialogue: "dialog", captions: "caps", music: "bed", sfx: "sfx" };
  for (const l of p.locks || []) { if (l.scope.kind === "whole") Object.values(NAME).forEach((n) => lk.add(n)); else if (l.scope.kind === "track") lk.add(NAME[l.scope.track]); }
  const row = (cls, label, h, content, extra = "") => `<div class="track ${cls}" style="height:${h}px" ${extra}><div class="tlabel">${label}${lk.has(cls) ? ` <span class="lk" title="Locked: agents cannot change this track">locked</span>` : ""}</div><div class="lane" style="width:${W}px" data-lane="${cls}">${content}</div></div>`;
  const sel = (type, id) => (S.sel && S.sel.type === type && S.sel.id === id ? "sel" : "");

  const video = tlPlaced.map((it) => {
    const c = it.clip;
    const prov = c.provenance;
    const provBadge = prov && prov.actor === "ai" ? `<span class="prov ai" title="AI: ${prov.agent || "agent"}${prov.rationale ? ": " + prov.rationale : ""}">${prov.agent ? prov.agent.slice(0, 3) : "AI"}</span>` : prov && prov.user_touched ? `<span class="prov user" title="Human edit">user</span>` : "";
    return `<div class="it clip r-${c.role} ${sel("clip", c.id)} ${c.locked ? "locked" : ""}" data-type="clip" data-id="${c.id}" style="left:${xOf(it.start)}px;width:${xOf(it.end - it.start)}px">
      <i class="edge l" data-side="l"></i><i class="edge r" data-side="r"></i>
      <span class="n">${it.i + 1} <em>${esc(c.role)}</em>${c.speed !== 1 ? ` <em>${c.speed}x</em>` : ""}${it.ov ? `<span class="trn">${esc(c.transition_in.kind)}</span>` : ""}${provBadge}<span class="tx">${esc(clipText(c))}</span></div>`;
  }).join("");
  const dlg = tlPlaced.map((it) => {
    const c = it.clip, a = A[c.asset_id];
    const prov = c.provenance;
    const provBadge = prov && prov.actor === "ai" ? `<span class="prov ai" title="AI: ${prov.agent || "agent"}${prov.rationale ? ": " + prov.rationale : ""}">${prov.agent ? prov.agent.slice(0, 3) : "AI"}</span>` : prov && prov.user_touched ? `<span class="prov user" title="Human edit">user</span>` : "";
    return `<div class="it dlg ${c.muted ? "muted" : ""} ${sel("clip", c.id)}" data-type="clip" data-id="${c.id}" style="left:${xOf(it.start)}px;width:${xOf(it.end - it.start)}px"><canvas data-aid="${c.asset_id}" data-in="${c.src_in_ms}" data-out="${c.src_out_ms}"></canvas>
      ${c.fx !== "none" ? `<span class="fxb">${esc(c.fx.replace("_", " "))}</span>` : ""}${c.muted ? `<span class="fxb">muted</span>` : ""}${a?.has_audio ? "" : `<span class="fxb">no audio</span>`}${provBadge}</div>`;
  }).join("");
  const caps = Player.groups.map((g) => `<div class="it cp ${sel("captions", "cap")}" data-type="captions" data-id="cap" style="left:${xOf(g.s)}px;width:${Math.max(6, xOf(g.e - g.s) - 2)}px" title="${esc(g.words.map((w) => w.text).join(" "))}">${esc(g.words.map((w) => w.text).join(" "))}</div>`).join("");
  const titles = p.overlays.map((o) => `<div class="it ov ${sel("overlay", o.id)}" data-type="overlay" data-id="${o.id}" style="left:${xOf(o.start_ms)}px;width:${xOf(o.end_ms - o.start_ms)}px"><i class="edge l" data-side="l"></i><i class="edge r" data-side="r"></i><span class="tx">${esc(o.text)}</span></div>`).join("");
  const A_ = A[p.audio.music_asset_id];
  const bed = A_ ? `<div class="it snd bed ${sel("bed", "bed")}" data-type="bed" data-id="bed" style="left:0;width:${xOf(total)}px"><canvas data-aid="${A_.asset_id}" data-in="0" data-out="${total}" data-loop="1"></canvas><span class="tx">${esc(A_.original_filename)}  ${p.audio.music_gain_db} dB${p.audio.ducking ? "  ducked" : ""}</span></div>` : `<div class="hint">Drop a music file here or pick one on the Sounds tab</div>`;
  const sndHtml = sounds.map(({ s, l }) => {
    const a = A[s.asset_id];
    return `<div class="it snd ${s.kind} ${s.muted ? "muted" : ""} ${sel("sound", s.id)}" data-type="sound" data-id="${s.id}" style="left:${xOf(s.start_ms)}px;width:${Math.max(18, xOf(s.duration_ms))}px;top:${l * TL.H.lane + 2}px;height:${TL.H.lane - 4}px">
      <i class="edge l" data-side="l"></i><i class="edge r" data-side="r"></i><canvas data-aid="${s.asset_id}" data-in="${s.src_in_ms}" data-out="${s.src_in_ms + s.duration_ms}"></canvas><span class="tx">${esc((a?.original_filename || "").replace(/^sfx_|\.wav$/g, ""))}</span></div>`;
  }).join("");

  root.style.width = `${W + TL.LABEL}px`;
  root.innerHTML =
    row("ruler", "", TL.H.ruler, ticks) +
    row("conf", "Confidence", TL.H.conf, conf) +
    row("titles", "Titles", TL.H.titles, titles) +
    row("video", "Video", TL.H.video, video) +
    row("dialog", "Dialogue", TL.H.dialog, dlg) +
    row("caps", "Captions", TL.H.caps, caps) +
    row("bed", "Music", TL.H.lane + 6, bed) +
    row("sfx", "Sounds", TL.H.lane * TL.lanes + 4, sndHtml) +
    `<div id="playhead"><i></i></div><div id="dropline"></div>`;
  placePlayhead();
  drawWaves();
  S.fitW = W;
}

function drawWaves() {
  document.querySelectorAll("#tlInner canvas[data-aid]").forEach((cv) => {
    const aid = cv.dataset.aid, w = S.wave[aid];
    const par = cv.parentElement, W = Math.max(2, Math.min(16000, Math.round(par.clientWidth))), H = Math.max(8, par.clientHeight);
    cv.width = W; cv.height = H;
    if (w === undefined) { loadWave(aid); return; }
    if (!w) return;
    const g = cv.getContext("2d"), pk = w.peaks, spp = w.step_ms;
    const sIn = +cv.dataset.in, sOut = +cv.dataset.out, loop = cv.dataset.loop === "1";
    const span = (sOut - sIn), dur = pk.length * spp;
    const cl = par.classList.contains("dlg"), clipId = par.dataset.id;
    const speed = cl ? (plan()?.clips.find((c) => c.id === clipId)?.speed || 1) : 1;
    g.fillStyle = par.classList.contains("snd") ? "rgba(255,255,255,.5)" : "rgba(210,232,220,.9)";
    for (let x = 0; x < W; x++) {
      let a = sIn + (x / W) * span, b = sIn + ((x + 1) / W) * span;
      if (loop && dur) { a %= dur; b = a + (span / W); }
      const i0 = Math.floor(a / spp), i1 = Math.max(i0, Math.floor(b / spp));
      let m = 0;
      for (let i = i0; i <= i1 && i < pk.length; i++) if (pk[i] > m) m = pk[i];
      const h = Math.max(1, (m / 255) * (H - 6));
      g.fillRect(x, (H - h) / 2, 1, h);
    }
  });
}
bus.on("wave", () => drawWaves());

function placePlayhead() {
  const ph = $("playhead"); if (!ph) return;
  ph.style.left = `${TL.LABEL + xOf(Player.t)}px`;
}
bus.on("time", () => {
  placePlayhead();
  const sc = $("tlScroll");
  if (Player.playing) {
    const x = TL.LABEL + xOf(Player.t);
    if (x > sc.scrollLeft + sc.clientWidth - 60 || x < sc.scrollLeft + TL.LABEL) sc.scrollLeft = Math.max(0, x - TL.LABEL - 80);
  }
  const tc = $("tcNow"); if (tc) tc.textContent = fmtT(Player.t, 2);
});
bus.on("select", () => {
  document.querySelectorAll("#tlInner .it").forEach((el) => {
    const t = el.dataset.type, id = el.dataset.id;
    el.classList.toggle("sel", !!S.sel && S.sel.type === t && S.sel.id === id);
  });
});

// ------------------------------------------------------------------ drag machinery
function drag(e, onMove, onUp) {
  const mv = (ev) => onMove(ev), up = (ev) => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up); document.body.classList.remove("dragging"); tip(null); onUp(ev); };
  window.addEventListener("pointermove", mv); window.addEventListener("pointerup", up); window.addEventListener("pointercancel", up);
  document.body.classList.add("dragging");
}
function tip(text, e) {
  const t = $("dragTip");
  if (!text) { t.style.display = "none"; return; }
  t.textContent = text; t.style.display = "block"; t.style.left = `${e.clientX + 14}px`; t.style.top = `${e.clientY - 28}px`;
}

function startSeek(e) {
  const go = (ev) => { Player.seek(clamp(timeAtPointer(ev), 0, Player.total)); };
  if (Player.playing && S.view === "live") Player.pause();
  go(e);
  drag(e, go, () => {});
}

function startMoveClip(el, id, e) {
  const i = tlPlaced.findIndex((it) => it.clip.id === id), it0 = tlPlaced[i];
  const x0 = e.clientX; let moved = false, slot = i;
  const others = tlPlaced.filter((it) => it.i !== i);
  const twins = [...document.querySelectorAll(`#tlInner .it[data-type="clip"][data-id="${id}"]`)];
  const line = $("dropline");
  drag(e, (ev) => {
    const dx = ev.clientX - x0;
    if (!moved && Math.abs(dx) < 5) return;
    moved = true;
    twins.forEach((t) => { t.classList.add("lift"); t.style.transform = `translateX(${dx}px)`; });
    const center = xOf((it0.start + it0.end) / 2) + dx;
    slot = others.filter((o) => xOf((o.start + o.end) / 2) < center).length;
    const bx = slot === 0 ? 0 : xOf(others[slot - 1].end);
    line.style.display = "block"; line.style.left = `${TL.LABEL + bx}px`;
    tip(`move to position ${slot + 1}`, ev);
  }, async (ev) => {
    line.style.display = "none";
    twins.forEach((t) => { t.classList.remove("lift"); t.style.transform = ""; });
    if (!moved) { select({ type: "clip", id }); Player.seek(clamp(timeAtPointer(ev), 0, Player.total)); return; }
    if (slot !== i) await op("move_clip", { clip_id: id, to_index: slot }).catch(() => {});
  });
}

function startTrimClip(el, id, side, e) {
  const c = plan().clips.find((x) => x.id === id), it = tlPlaced.find((x) => x.clip.id === id), a = assetMap()[c.asset_id];
  const x0 = e.clientX; let nIn = c.src_in_ms, nOut = c.src_out_ms;
  select({ type: "clip", id });
  drag(e, (ev) => {
    const dsrc = msOf(ev.clientX - x0) * c.speed;
    if (side === "l") {
      nIn = clamp(Math.round(c.src_in_ms + dsrc), 0, c.src_out_ms - 300);
      el.style.left = `${xOf(it.start) + xOf((nIn - c.src_in_ms) / c.speed)}px`;
      el.style.width = `${xOf((c.src_out_ms - nIn) / c.speed)}px`;
    } else {
      nOut = clamp(Math.round(c.src_out_ms + dsrc), c.src_in_ms + 300, a.duration_ms);
      el.style.width = `${xOf((nOut - c.src_in_ms) / c.speed)}px`;
    }
    tip(side === "l" ? `in ${fmtS(nIn)}  (${nIn >= c.src_in_ms ? "+" : ""}${((nIn - c.src_in_ms) / 1000).toFixed(2)}s)` : `out ${fmtS(nOut)}  (${nOut >= c.src_out_ms ? "+" : ""}${((nOut - c.src_out_ms) / 1000).toFixed(2)}s)`, ev);
  }, async () => {
    if (side === "l" && nIn !== c.src_in_ms) await op("trim_clip", { clip_id: id, src_in_ms: nIn }).catch(() => {});
    else if (side === "r" && nOut !== c.src_out_ms) await op("trim_clip", { clip_id: id, src_out_ms: nOut }).catch(() => {});
    else renderTimeline();
  });
}

/* sounds and titles share one start/duration model, so one handler serves both */
function startMoveTimed(el, type, id, side, e) {
  const p = plan(), isS = type === "sound";
  const o = isS ? p.sounds.find((x) => x.id === id) : p.overlays.find((x) => x.id === id);
  const st0 = o.start_ms, du0 = isS ? o.duration_ms : o.end_ms - o.start_ms, in0 = isS ? o.src_in_ms : 0;
  const a = isS ? assetMap()[o.asset_id] : null;
  const x0 = e.clientX; let st = st0, du = du0, si = in0, moved = false;
  select({ type, id });
  drag(e, (ev) => {
    const d = msOf(ev.clientX - x0);
    if (!moved && Math.abs(ev.clientX - x0) < 4) return;
    moved = true;
    if (!side) {
      st = Math.max(0, Math.round(st0 + d));
      const sn = snapMs(st, id), sn2 = snapMs(st + du, id) - du;
      st = Math.abs(sn - st) <= Math.abs(sn2 - st) && sn !== st ? sn : sn2 !== st ? sn2 : st;
      st = Math.max(0, Math.round(st));
    } else if (side === "r") {
      let end = snapMs(st0 + du0 + d, id);
      du = Math.max(100, Math.round(end - st0));
      if (isS && !o.loop && a) du = Math.min(du, a.duration_ms - in0);
    } else {
      let ns = clamp(snapMs(st0 + d, id), 0, st0 + du0 - 100);
      if (isS && ns - st0 + in0 < 0) ns = st0 - in0;
      st = Math.round(ns); du = Math.round(st0 + du0 - st); si = Math.max(0, Math.round(in0 + (st - st0)));
    }
    el.style.left = `${xOf(st)}px`; el.style.width = `${Math.max(18, xOf(du))}px`;
    tip(`${fmtS(st)}  to  ${fmtS(st + du)}`, ev);
  }, async (ev) => {
    if (!moved) { Player.seek(clamp(timeAtPointer(ev), 0, Player.total)); return; }
    if (st === st0 && du === du0) return renderTimeline();
    if (isS) await op("update_sound", { sound_id: id, start_ms: st, duration_ms: du, src_in_ms: si }).catch(() => {});
    else await op("update_overlay", { overlay_id: id, start_ms: st, end_ms: st + du }).catch(() => {});
  });
}

async function ensureSfx(name) {
  const a = await api(`/api/projects/${S.pid}/sfx`, { json: { name } });
  if (!S.project.assets.find((x) => x.asset_id === a.asset_id)) S.project.assets.push(a);
  return a;
}

function initTimeline() {
  const root = $("tlInner"), sc = $("tlScroll");
  root.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const cm = e.target.closest(".confmark");
    if (cm) { select({ type: "clip", id: cm.dataset.cid }); Player.seek(+cm.dataset.t); return; }
    const it = e.target.closest(".it"), edge = e.target.closest(".edge");
    const lab = e.target.closest(".tlabel");
    if (lab) { const tr = lab.parentElement; if (tr.classList.contains("caps")) select({ type: "captions", id: "cap" }); else if (tr.classList.contains("bed")) select({ type: "bed", id: "bed" }); else select(null); return; }
    if (e.target.closest(".ruler") || e.target.closest("#playhead")) { startSeek(e); return; }
    if (!it) { select(null); startSeek(e); return; }
    e.preventDefault();
    const type = it.dataset.type, id = it.dataset.id;
    if (type === "clip") {
      select({ type, id });
      if (it.classList.contains("dlg")) { Player.seek(clamp(timeAtPointer(e), 0, Player.total)); return; }
      edge ? startTrimClip(it, id, edge.dataset.side, e) : startMoveClip(it, id, e);
    } else if (type === "sound" || type === "overlay") startMoveTimed(it, type, id, edge ? edge.dataset.side : null, e);
    else { select({ type, id }); Player.seek(clamp(timeAtPointer(e), 0, Player.total)); }
  });
  root.addEventListener("dblclick", (e) => {
    const it = e.target.closest('.it[data-type="overlay"]');
    if (it) { const o = plan().overlays.find((x) => x.id === it.dataset.id); const t = prompt("Title text", o.text); if (t) op("update_overlay", { overlay_id: o.id, text: t }); }
  });
  // library drag & drop
  root.addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("text/cc")) { e.preventDefault(); const l = $("dropline"); l.style.display = "block"; l.style.left = `${TL.LABEL + xOf(Math.max(0, timeAtPointer(e)))}px`; } });
  root.addEventListener("dragleave", (e) => { if (!root.contains(e.relatedTarget)) $("dropline").style.display = "none"; });
  root.addEventListener("drop", guard(async (e) => {
    $("dropline").style.display = "none";
    const raw = e.dataTransfer.getData("text/cc"); if (!raw) return;
    e.preventDefault();
    const d = JSON.parse(raw), t = Math.max(0, Math.round(snapMs(timeAtPointer(e))));
    if (d.kind === "sfx") { const a = await ensureSfx(d.name); await op("add_sound", { asset_id: a.asset_id, start_ms: t }); }
    else if (d.kind === "asset") await op("add_sound", { asset_id: d.id, start_ms: t });
    else if (d.kind === "moment") {
      const c = S.analysis.candidates.find((x) => x.candidate_id === d.id);
      await op("add_clip", { asset_id: c.asset_id, src_in_ms: c.source_start_ms, src_out_ms: c.source_end_ms, index: tlPlaced.filter((it) => (it.start + it.end) / 2 < t).length });
    }
  }));
  // ctrl+wheel zoom anchored at the pointer
  sc.addEventListener("wheel", (e) => {
    if (!e.ctrlKey) return;
    e.preventDefault();
    const t = timeAtPointer(e), off = e.clientX - sc.getBoundingClientRect().left;
    setZoom(S.pps * (e.deltaY < 0 ? 1.15 : 1 / 1.15));
    sc.scrollLeft = TL.LABEL + xOf(t) - off;
  }, { passive: false });
  new ResizeObserver(raf(() => drawWaves())).observe(sc);
  bus.on("plan", renderTimeline);
}
function setZoom(pps) { S.pps = clamp(pps, 6, 260); const z = $("zoom"); if (z) z.value = S.pps; renderTimeline(); }
function fitZoom() { const sc = $("tlScroll"); const tot = Player.total || 1; setZoom(((sc.clientWidth - TL.LABEL - 40) * 1000) / (tot + 1500)); sc.scrollLeft = 0; }

// ------------------------------------------------------------------ commands (toolbar + keyboard)
const Cmd = {
  async split() {
    const it = placedAt(tlPlaced, Player.t); if (!it) return;
    const src = Math.round(tlToSrc(it, Player.t));
    await op("split_clip", { clip_id: it.clip.id, at_src_ms: src });
  },
  async duplicate() { const c = selClip(); if (c) await op("duplicate_clip", { clip_id: c.id }); },
  async remove() {
    const s = S.sel; if (!s) return;
    if (s.type === "clip") { select(null); await op("delete_clip", { clip_id: s.id }); }
    else if (s.type === "sound") { select(null); await op("remove_sound", { sound_id: s.id }); }
    else if (s.type === "overlay") { select(null); await op("remove_overlay", { overlay_id: s.id }); }
    else if (s.type === "bed") { select(null); await op("set_audio_mix", { clear_music: true }); }
  },
  async toggleMute() {
    const c = selClip(), s = selSound();
    if (c) await op("set_clip_audio", { clip_id: c.id, muted: !c.muted });
    else if (s) await op("update_sound", { sound_id: s.id, muted: !s.muted });
  },
  async addSoundAtPlayhead(name) { const a = await ensureSfx(name); await op("add_sound", { asset_id: a.asset_id, start_ms: Math.round(Player.t) }); },
};
