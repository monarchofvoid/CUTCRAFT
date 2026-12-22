/* Shared utilities for the editor UI */
import { useStore } from './store';

export const S = useStore();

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
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

export function guard(fn: Function) {
  return async (...a: any[]) => {
    try {
      await fn(...a);
    } catch (e) {
      toast(e.message, true);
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
  if (!text) { t.style.display = 'none'; return; }
  t.textContent = text;
  t.style.display = 'block';
  t.style.left = `${e?.clientX + 14}px`;
  t.style.top = `${e?.clientY - 28}px`;
}

export function toast(msg: string, err = false) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.className = err ? 'err' : '';
  t.style.display = 'block';
  clearTimeout((t as any).timer);
  (t as any).timer = setTimeout(() => (t.style.display = 'none'), err ? 7000 : 2400);
}

export function timeAtPointer(e: PointerEvent): number {
  const r = document.getElementById('tlInner')!.getBoundingClientRect();
  return msOf(e.clientX - r.left - 98);
}

export function snapMs(ms: number, exclude?: string): number {
  if (!S.snap) return ms;
  const p = S.pd?.plan;
  const pts = [0, Player.total, Player.t];
  tlPlaced.forEach((it) => pts.push(it.start, it.end));
  (p?.sounds || []).forEach((s: any) => { if (s.id !== exclude) pts.push(s.start_ms, s.start_ms + s.duration_ms); });
  (p?.overlays || []).forEach((o: any) => { if (o.id !== exclude) pts.push(o.start_ms, o.end_ms); });
  let best = ms, bd = msOf(9);
  for (const q of pts) { const d = Math.abs(q - ms); if (d < bd) { bd = d; best = q; } }
  return best;
}

// Global state for timeline
let tlPlaced: any[] = [];
const TL = { LABEL: 98, H: { ruler: 28, conf: 24, titles: 28, video: 60, dialog: 46, caps: 26, lane: 30 }, lanes: 1 };

export { tlPlaced, TL };

export function xOf(ms: number): number {
  return (ms * S.pps) / 1000;
}

export function msOf(px: number): number {
  return (px * 1000) / S.pps;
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

const tlToSrc = (it: any, t: number) => it.clip.src_in_ms + (t - it.start) * it.clip.speed;

window.TL = TL;
window.xOf = xOf;
window.msOf = msOf;
window.tlPlaced = tlPlaced;
window.layoutPlan = layoutPlan;
window.clipLen = clipLen;
window.placedAt = placedAt;
window.tlToSrc = tlToSrc;

// Import Player - will be set by main
export let Player: any = null;
window.Player = Player;

// Import Player from player module
import { Player as P } from './player';
Player = P;
window.Player = P;
