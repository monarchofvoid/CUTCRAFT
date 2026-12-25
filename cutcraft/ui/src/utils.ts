/* Shared utilities for the editor UI */
import { useStore } from './store';
import { Player } from './player';

// shortcut: lazy, calling useStore() at module load runs before Pinia is installed (main.ts) and crashes the app
let _store: ReturnType<typeof useStore> | null = null;
export function getS() {
  if (!_store) _store = useStore();
  return _store;
}

export function op(tool: string, params: any) {
  return getS().applyOp(tool, params);
}

export function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

export function fmtT(ms: number, d = 1): string {
  ms = Math.max(0, ms);
  const s = Math.floor(ms / 1000);
  const dec = d > 0 ? `.${String(Math.floor((ms % 1000) / (1000 / 10 ** d))).padStart(d, '0')}` : '';
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}${dec}`;
}

export function fmtS(ms: number): string {
  return (ms / 1000).toFixed(2) + 's';
}

export function dbToLin(db: number): number {
  return Math.pow(10, db / 20);
}

export function esc(s: string): string {
  const map: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return String(s ?? '').replace(/[&<>"']/g, (c) => map[c] || c);
}

export function guard(fn: Function) {
  return async (...a: any[]) => {
    try {
      await fn(...a);
    } catch (e: any) {
      toast(e?.message || String(e), true);
    }
  };
}

export function raf(fn: Function) {
  let q = false;
  return (...a: any[]) => {
    if (q) return;
    q = true;
    requestAnimationFrame(() => { q = false; fn(...a); });
  };
}

export function drag(e: PointerEvent, onMove: (ev: PointerEvent) => void, onUp: (ev: PointerEvent) => void) {
  const mv = (ev: PointerEvent) => onMove(ev);
  const up = (ev: PointerEvent) => {
    window.removeEventListener('pointermove', mv);
    window.removeEventListener('pointerup', up);
    window.removeEventListener('pointercancel', up);
    document.body.classList.remove('dragging');
    tip(null);
    onUp(ev);
  };
  window.addEventListener('pointermove', mv);
  window.addEventListener('pointerup', up);
  window.addEventListener('pointercancel', up);
  document.body.classList.add('dragging');
}

export function tip(text: string | null, e?: PointerEvent) {
  const t = document.getElementById('dragTip');
  if (!t) return;
  if (!text) { t.style.display = 'none'; return; }
  t.textContent = text;
  t.style.display = 'block';
  t.style.left = `${(e?.clientX ?? 0) + 14}px`;
  t.style.top = `${(e?.clientY ?? 0) - 28}px`;
}

export function toast(msg: string, err = false) {
  const t = document.getElementById('toast');
  if (!t) return;
  t.textContent = msg;
  t.className = err ? 'err' : '';
  t.style.display = 'block';
  clearTimeout((t as any).timer);
  (t as any).timer = setTimeout(() => { t.style.display = 'none'; t.textContent = ''; }, err ? 7000 : 2400);
}

export function timeAtPointer(e: { clientX: number }): number {
  // Measure from the ruler lane itself so the responsive label gutter (60px on
  // phones, 98px otherwise) can never skew seeks — a hard-coded 98 was wrong <720px.
  const lane = document.querySelector('.track.ruler .lane');
  if (lane) return msOf(e.clientX - lane.getBoundingClientRect().left);
  const r = document.getElementById('tlInner')!.getBoundingClientRect();
  return msOf(e.clientX - r.left - 98);
}

export function snapMs(ms: number, exclude?: string): number {
  const store = getS();
  if (!store.snap) return ms;
  const p = store.pd?.plan;
  const pts = [0, Player.total, Player.t];
  tlPlaced.forEach((it) => pts.push(it.start, it.end));
  (p?.sounds || []).forEach((s: any) => { if (s.id !== exclude) pts.push(s.start_ms, s.start_ms + s.duration_ms); });
  (p?.overlays || []).forEach((o: any) => { if (o.id !== exclude) pts.push(o.start_ms, o.end_ms); });
  let best = ms, bd = msOf(9);
  for (const q of pts) { const d = Math.abs(q - ms); if (d < bd) { bd = d; best = q; } }
  return best;
}

// Global state for timeline
export let tlPlaced: any[] = [];
export function setTlPlaced(v: any[]) {
  tlPlaced = v;
}
const TL = { LABEL: 98, H: { ruler: 28, conf: 24, titles: 28, video: 78, dialog: 46, caps: 26, lane: 30 }, lanes: 1 };

export { TL };

export function xOf(ms: number): number {
  return (ms * getS().pps) / 1000;
}

export function msOf(px: number): number {
  return (px * 1000) / getS().pps;
}

/** Friendly stage pipeline for the job bar: backend stage string -> named steps with done/current state. */
export function jobStageSteps(kind: string, stage: string): { label: string; state: "done" | "on" | "todo" }[] {
  const has = (...names: string[]) => names.some((n) => (stage || "").toLowerCase().includes(n));
  let defs: { label: string; match: string[] }[] = [];
  if (kind === "analyze") {
    defs = [
      { label: "Intake", match: ["derive", "audio extraction", "starting"] },
      { label: "Transcript", match: ["asr", "transcrib", "audio", "silence"] },
      { label: "Scenes", match: ["scenes", "faces", "shots"] },
      { label: "Colour & speakers", match: ["colour", "diar", "langid", "vlm", "ocr", "active_speaker", "language", "speaker", "shot captions", "text spotting"] },
      { label: "Candidates", match: ["candidates", "sync"] },
    ];
  } else if (kind === "generate") {
    defs = [
      { label: "Candidates", match: ["candidates"] },
      { label: "Story", match: ["story"] },
      { label: "Assemble", match: ["assemble", "done"] },
    ];
  } else if (kind === "render") {
    defs = [
      { label: "Render", match: ["render", "encoding", "starting"] },
      { label: "QC", match: ["qc", "done"] },
    ];
  } else if (kind === "revise") {
    defs = [
      { label: "Edit", match: ["revise", "starting"] },
      { label: "QA", match: ["done"] },
    ];
  } else if (kind === "instruct") {
    defs = [{ label: "Intent", match: ["interpret", "starting", "done"] }];
  }
  if (!defs.length) return [];
  const idx = defs.findIndex((d) => has(...d.match));
  return defs.map((d, i) => ({
    label: d.label,
    state: idx === -1 ? "todo" : i < idx ? "done" : i === idx ? "on" : "todo",
  }));
}

/** Filmstrip tile times for a clip: one frame every `stepSec` of source (≥1s, capped ~40 tiles).
 * Tile i shows source time src_in + i*step — the endpoint buckets by whole seconds. */
export function frameTiles(clip: any): { stepSec: number; timesMs: number[] } {
  const srcIn = clip?.src_in_ms ?? 0;
  const srcOut = clip?.src_out_ms ?? srcIn;
  const durSec = Math.max(0, (srcOut - srcIn) / 1000);
  const stepSec = Math.max(1, Math.ceil(durSec / 40));
  const timesMs: number[] = [];
  for (let t = srcIn; t < srcOut; t += stepSec * 1000) timesMs.push(Math.round(t));
  return { stepSec, timesMs };
}

export function layoutPlan(p: any) {
  const out: any[] = [];
  let cursor = 0, prevLen = 0;
  (p?.clips || []).forEach((c: any, i: number) => {
    const len = clipLen(c);
    let ov = 0;
    if (i > 0 && c.transition_in.kind !== 'cut' && c.transition_in.duration_ms > 0) {
      ov = Math.max(0, Math.min(c.transition_in.duration_ms, Math.floor(Math.min(prevLen, len) / 2)));
    }
    const start = Math.max(0, cursor - ov);
    out.push({ clip: c, i, start, end: start + len, ov });
    cursor = start + len;
    prevLen = len;
  });
  return out;
}

export function clipLen(c: any): number {
  return Math.max(1, Math.round((c.src_out_ms - c.src_in_ms) / c.speed));
}

export function placedAt(placed: any[], t: number) {
  for (let i = placed.length - 1; i >= 0; i--) if (t >= placed[i].start) return placed[i];
  return placed[0];
}

export const tlToSrc = (it: any, t: number) => it.clip.src_in_ms + (t - it.start) * it.clip.speed;

// Group transcript words into caption groups on the timeline (shared by monitor captions and the captions lane).
export function captionGroupsFor(placed: any[], transcripts: any, maxWords = 4) {
  const out: any[] = [];
  for (const it of placed) {
    const words = transcripts?.[it.clip.asset_id]?.words || [];
    const inClip = words.filter((w: any) => w.end_ms > it.clip.src_in_ms && w.start_ms < it.clip.src_out_ms);
    let g: any[] = [];
    let gStart = 0;
    const flush = () => { if (g.length) out.push({ s: gStart, e: g[g.length - 1].e, words: g }); g = []; };
    for (const w of inClip) {
      const tlS = it.start + (Math.max(w.start_ms, it.clip.src_in_ms) - it.clip.src_in_ms) / it.clip.speed;
      const tlE = it.start + (Math.min(w.end_ms, it.clip.src_out_ms) - it.clip.src_in_ms) / it.clip.speed;
      if (g.length && (g.length >= maxWords || tlS - g[g.length - 1].e > 450)) flush();
      if (!g.length) gStart = tlS;
      g.push({ text: w.text, s: tlS, e: tlE, emphasis: !!w.emphasis });
    }
    flush();
  }
  return out;
}

// Map a source-file time (e.g. a transcript word start) to timeline time via the placed clip that contains it.
// Grease-pencil marks -> ScopeRef tags for POST /instruct (validated server-side).
export function marksToTags(marks: any[]): any[] {
  const out: any[] = [];
  for (const m of marks || []) {
    if (m.kind === 'time_range' && Number.isFinite(m.start_ms) && Number.isFinite(m.end_ms)) {
      out.push({ kind: 'time_range', start_ms: Math.round(m.start_ms), end_ms: Math.round(m.end_ms) });
    } else if (m.kind === 'clip' && m.clip_id) {
      out.push({ kind: 'clip', clip_ids: [m.clip_id] });
    } else if (m.kind === 'element' && m.element_id) {
      out.push({ kind: 'element', element_type: m.element_type, element_id: m.element_id });
    } else if (m.kind === 'track' && m.track) {
      out.push({ kind: 'track', track: m.track });
    }
  }
  return out;
}

export function wordTimelineMs(placed: any[], assetId: string, srcMs: number): number | null {
  const it = placed.find((x: any) => x.clip.asset_id === assetId && srcMs >= x.clip.src_in_ms && srcMs < x.clip.src_out_ms);
  return it ? it.start + (srcMs - it.clip.src_in_ms) / it.clip.speed : null;
}

export function wordTimelineRange(placed: any[], assetId: string, srcStart: number, srcEnd: number): { s: number; e: number } | null {
  const it = placed.find((x: any) => x.clip.asset_id === assetId && srcStart >= x.clip.src_in_ms && srcStart < x.clip.src_out_ms);
  if (!it) return null;
  return {
    s: it.start + (srcStart - it.clip.src_in_ms) / it.clip.speed,
    e: it.start + (Math.min(srcEnd, it.clip.src_out_ms) - it.clip.src_in_ms) / it.clip.speed,
  };
}
