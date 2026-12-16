"use strict";
/* Single source of truth for the editor + the mirror of the server's timebase (core/timebase.py). */
const S = {
  projects: [], pid: null, project: null, analysis: null, pd: null, system: null, sfx: [],
  sel: null,            // {type:'clip'|'sound'|'bed'|'overlay'|'captions', id}
  job: null, log: [], tab: "media", pps: 36, snap: true, view: "live", wave: {}, busyOps: 0,
};
const plan = () => S.pd?.plan || null;
const assetMap = () => Object.fromEntries((S.project?.assets || []).map((a) => [a.asset_id, a]));
const clipLen = (c) => Math.max(1, Math.round((c.src_out_ms - c.src_in_ms) / c.speed));

function layoutPlan(p) {
  const out = []; let cursor = 0, prevLen = 0;
  (p?.clips || []).forEach((c, i) => {
    const len = clipLen(c);
    let ov = 0;
    if (i > 0 && c.transition_in.kind !== "cut" && c.transition_in.duration_ms > 0) ov = Math.max(0, Math.min(c.transition_in.duration_ms, Math.floor(Math.min(prevLen, len) / 2)));
    const start = Math.max(0, cursor - ov);
    out.push({ clip: c, i, start, end: start + len, ov });
    cursor = start + len; prevLen = len;
  });
  return out;
}
const totalMs = (p = plan()) => { const l = layoutPlan(p); return l.length ? l[l.length - 1].end : 0; };
function placedAt(placed, t) { for (let i = placed.length - 1; i >= 0; i--) if (t >= placed[i].start) return placed[i]; return placed[0]; }
const tlToSrc = (it, t) => it.clip.src_in_ms + (t - it.start) * it.clip.speed;

/* Every edit goes through ONE queue, so a fast drag-drop-drag can never interleave two requests. */
let opChain = Promise.resolve();
function op(tool, params, quiet) {
  const run = async () => {
    try {
      const r = await api(`/api/projects/${S.pid}/ops`, { json: { tool, params } });
      S.pd = r;
      if (!quiet) toast(r.message);
      bus.emit("plan", { tool });
      return r;
    } catch (e) {
      toast(e.message, true);
      await reloadPlan();
      throw e;
    }
  };
  const p = opChain.then(run, run);
  opChain = p.catch(() => {});
  return p;
}
async function reloadPlan() { if (!S.pid) return; S.pd = await api(`/api/projects/${S.pid}/plan`); bus.emit("plan", { reload: true }); }

function select(sel) {
  const same = S.sel && sel && S.sel.type === sel.type && S.sel.id === sel.id;
  S.sel = sel;
  if (!same) bus.emit("select", sel);
}
const selClip = () => (S.sel?.type === "clip" ? plan()?.clips.find((c) => c.id === S.sel.id) : null);
const selSound = () => (S.sel?.type === "sound" ? plan()?.sounds.find((s) => s.id === S.sel.id) : null);
const selOverlay = () => (S.sel?.type === "overlay" ? plan()?.overlays.find((s) => s.id === S.sel.id) : null);
const latest = (kind) => (S.project?.renders || []).find((r) => r.kind === kind);

async function loadWave(aid) {
  if (S.wave[aid] !== undefined) return S.wave[aid];
  S.wave[aid] = null;
  try { S.wave[aid] = await api(`/api/projects/${S.pid}/waveform/${aid}`); bus.emit("wave", aid); } catch { S.wave[aid] = false; }
  return S.wave[aid];
}
