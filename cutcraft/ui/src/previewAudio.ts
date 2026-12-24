/* Live-preview mixing for the music bed + timeline sounds via WebAudio (#17).
 * Clip dialogue comes from the <video> elements; this graph adds the bed/SFX
 * (served under assets/music/) synced to Player.t. Approximate by design —
 * no ducking or rendered transitions, same contract as the Live-preview note.
 * Only the editor calls this, and only in Live view (rendered audio is baked in).
 */

export interface PreviewSound {
  url: string;
  startMs: number;
  srcInMs: number;
  durationMs: number;
  gainDb: number;
  muted?: boolean;
  loop?: boolean;
}

export interface PreviewMix {
  musicUrl?: string | null;
  musicGainDb?: number;
  musicSrcInMs?: number;
  sounds: PreviewSound[];
}

let ctx: AudioContext | null = null;
let master: GainNode | null = null;
const buffers = new Map<string, Promise<AudioBuffer>>();
const active = new Set<AudioBufferSourceNode>();

const dbToGain = (db: number) => Math.pow(10, db / 20);

function ensureCtx(): AudioContext | null {
  if (ctx) return ctx;
  const AC = window.AudioContext || (window as any).webkitAudioContext;
  if (!AC) return null;
  ctx = new AC();
  master = ctx.createGain();
  master.gain.value = 1;
  master.connect(ctx.destination);
  return ctx;
}

/** Call from a user gesture (Play click/key) so the context may start. */
export function previewAudioUnlock() {
  const c = ensureCtx();
  if (c && c.state === 'suspended') void c.resume();
}

export function previewAudioSetVolume(v: number) {
  if (master && ctx) master.gain.setTargetAtTime(Math.max(0, Math.min(1, v)), ctx.currentTime, 0.03);
}

export function previewAudioStopAll() {
  generation += 1;
  for (const src of active) {
    try { src.stop(); } catch { /* already ended */ }
    try { src.disconnect(); } catch { /* noop */ }
  }
  active.clear();
}

function loadBuffer(url: string): Promise<AudioBuffer> {
  let p = buffers.get(url);
  if (!p) {
    p = (async () => {
      const res = await fetch(url);
      if (!res.ok) throw new Error(`preview audio ${res.status}`);
      const data = await res.arrayBuffer();
      const c = ensureCtx();
      if (!c) throw new Error('no AudioContext');
      return c.decodeAudioData(data);
    })();
    buffers.set(url, p);
    // Don't cache failures forever — a rebuilt asset should be retryable.
    p.catch(() => buffers.delete(url));
  }
  return p;
}

function startSource(buffer: AudioBuffer, when: number, offsetSec: number, durSec: number, gainDb: number, loop: boolean) {
  const c = ensureCtx();
  if (!c || !master || durSec <= 0) return;
  const src = c.createBufferSource();
  src.buffer = buffer;
  src.loop = loop;
  const g = c.createGain();
  g.gain.value = dbToGain(gainDb);
  src.connect(g).connect(master);
  const off = buffer.duration > 0 ? offsetSec % buffer.duration : offsetSec;
  src.start(when, off, loop ? undefined : durSec);
  src.stop(when + durSec + 0.05);
  active.add(src);
  src.onended = () => {
    active.delete(src);
    try { src.disconnect(); } catch { /* noop */ }
  };
}

let generation = 0;

/** (Re)schedule bed + sounds for playhead tMs. Caller decides when (play/seek/plan change). */
export function previewAudioSchedule(mix: PreviewMix, tMs: number, totalMs: number) {
  const c = ensureCtx();
  if (!c || totalMs <= 0) return;
  if (c.state === 'suspended') void c.resume();
  previewAudioStopAll();
  const gen = ++generation;
  const now = c.currentTime + 0.06;
  const remainingSec = Math.max(0, (totalMs - tMs) / 1000);

  if (mix.musicUrl) {
    const url = mix.musicUrl;
    const srcIn = mix.musicSrcInMs || 0;
    void loadBuffer(url).then((buf) => {
      if (gen !== generation) return; // superseded by a newer schedule (seek/pause)
      startSource(buf, now, (srcIn + tMs) / 1000, remainingSec, mix.musicGainDb ?? -18, true);
    }).catch(() => { /* missing/undecodable bed: preview stays dialogue-only */ });
  }

  for (const s of mix.sounds) {
    if (s.muted || !s.url) continue;
    const endMs = s.startMs + s.durationMs;
    if (endMs <= tMs) continue;
    const when = now + Math.max(0, (s.startMs - tMs) / 1000);
    const elapsedInItem = Math.max(0, tMs - s.startMs);
    const durSec = Math.min(s.durationMs - elapsedInItem, totalMs - tMs) / 1000;
    if (durSec <= 0) continue;
    void loadBuffer(s.url).then((buf) => {
      if (gen !== generation) return;
      startSource(buf, when, (s.srcInMs + elapsedInItem) / 1000, durSec, s.gainDb, !!s.loop);
    }).catch(() => { /* preview is approximate; silent SFX on failure */ });
  }
}
