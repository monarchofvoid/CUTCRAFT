"use strict";
/* Live preview: plays the EDL straight from the 720p proxies - no render wait.
   Two <video> elements alternate so the next clip is already seeked when a cut arrives.
   Approximate by design: transitions, voice effects, loudness and the blurred backdrop appear in the rendered preview only. */
const Player = {
  v: [null, null], a: 0, placed: [], idx: 0, t: 0, total: 0, playing: false, raf: 0,
  words: [], groups: [], audios: new Map(), rendered: null,

  init() {
    this.v = [$("vA"), $("vB")];
    this.rendered = $("vR");
    this.v.forEach((el) => { el.playsInline = true; el.preload = "auto"; });
    this.rendered.playsInline = true;
    this.rendered.addEventListener("timeupdate", () => { if (S.view === "rendered") { this.t = this.rendered.currentTime * 1000; bus.emit("time", this.t); } });
    this.rendered.addEventListener("play", () => { if (S.view === "rendered") { this.playing = true; bus.emit("transport"); } });
    this.rendered.addEventListener("pause", () => { if (S.view === "rendered") { this.playing = false; bus.emit("transport"); } });
    bus.on("plan", () => this.load());
  },

  load() {
    const p = plan();
    this.placed = layoutPlan(p);
    this.total = this.placed.length ? this.placed[this.placed.length - 1].end : 0;
    this.buildCaptions();
    const keep = this.playing;
    if (keep) this.pause();
    this.t = clamp(this.t, 0, Math.max(0, this.total - 1));
    this.stage();
    this.seek(this.t, true);
    bus.emit("transport");
  },

  // ------------------------------------------------------------ captions (same grouping rules as render/captions_ass.py)
  buildCaptions() {
    const p = plan(), tr = S.analysis?.transcripts || {};
    this.words = []; this.groups = [];
    if (!p) return;
    for (const it of this.placed) {
      const t = tr[it.clip.asset_id];
      if (!t || t.is_placeholder) continue;
      for (const w of t.words) {
        const mid = (w.start_ms + w.end_ms) / 2;
        if (mid < it.clip.src_in_ms || mid >= it.clip.src_out_ms) continue;
        const s = it.start + (Math.max(w.start_ms, it.clip.src_in_ms) - it.clip.src_in_ms) / it.clip.speed;
        const e = it.start + (Math.min(w.end_ms, it.clip.src_out_ms) - it.clip.src_in_ms) / it.clip.speed;
        if (e > s) this.words.push({ text: w.text, s, e, ci: it.i });
      }
    }
    const maxw = p.captions.max_words; let cur = [];
    const flush = () => { if (cur.length) this.groups.push({ words: cur, s: cur[0].s, e: cur[cur.length - 1].e + 120 }); cur = []; };
    for (const w of this.words) {
      if (cur.length) {
        const prev = cur[cur.length - 1];
        const chars = cur.reduce((a, x) => a + x.text.length + 1, 0) + w.text.length;
        if (cur.length >= maxw || w.s - prev.e > 700 || w.ci !== prev.ci || chars > 26 || /[.!?\u0964]$/.test(prev.text)) flush();
      }
      cur.push(w);
    }
    flush();
    this.groups.forEach((g, i) => { if (this.groups[i + 1]) g.e = Math.min(g.e, this.groups[i + 1].s); });
  },
  speakingAt(t) { return this.words.some((w) => t >= w.s && t < w.e + 150); },

  // ------------------------------------------------------------ stage geometry
  stage() {
    const p = plan(), st = $("stage");
    if (!st) return;
    const asp = p ? p.profile.width / p.profile.height : 9 / 16;
    st.style.aspectRatio = `${p?.profile.width || 9} / ${p?.profile.height || 16}`;
    st.classList.toggle("wide", asp > 1.2);
    $("stageEmpty").style.display = p && p.clips.length ? "none" : "flex";
  },

  // ------------------------------------------------------------ video elements
  prep(el, it, srcMs) {
    const a = assetMap()[it.clip.asset_id];
    if (!a) return;
    const url = `/media/${S.pid}/${a.proxy_path || ""}`;
    if (el.dataset.url !== url) { el.src = url; el.dataset.url = url; }
    el.dataset.clip = it.clip.id;
    el.playbackRate = it.clip.speed;
    el.defaultPlaybackRate = it.clip.speed;
    if (Math.abs(el.currentTime - srcMs / 1000) > 0.04) { try { el.currentTime = srcMs / 1000; } catch {} }
    el.volume = it.clip.muted ? 0 : clamp(dbToLin(it.clip.gain_db), 0, 1);
    const c = it.clip.crop;
    if (c.mode === "blur_fit") { el.style.objectFit = "contain"; el.style.transform = ""; el.style.objectPosition = "50% 50%"; }
    else { el.style.objectFit = "cover"; el.style.objectPosition = `${c.focus_x * 100}% ${c.focus_y * 100}%`; el.style.transformOrigin = `${c.focus_x * 100}% ${c.focus_y * 100}%`; el.style.transform = c.zoom > 1 ? `scale(${c.zoom})` : ""; }
  },
  show(i) { this.v.forEach((el, k) => el.classList.toggle("on", k === i)); },

  // ------------------------------------------------------------ transport
  seek(t, silent) {
    if (S.view === "rendered") { this.rendered.currentTime = t / 1000; this.t = t; bus.emit("time", t); return; }
    this.t = clamp(t, 0, Math.max(0, this.total));
    const it = placedAt(this.placed, this.t);
    if (it) {
      this.idx = it.i;
      const srcMs = tlToSrc(it, this.t);
      const other = this.v[1 - this.a];
      if (other.dataset.clip === it.clip.id && Math.abs(other.currentTime * 1000 - srcMs) < 80 && !this.playing) this.a = 1 - this.a;
      const el = this.v[this.a];
      this.prep(el, it, srcMs);
      this.show(this.a);
      if (this.playing) el.play().catch(() => {});
      else el.pause();
    }
    this.syncAudio();
    this.paint();
    if (!silent) bus.emit("time", this.t);
  },
  toggle() { this.playing ? this.pause() : this.play(); },
  play() {
    if (S.view === "rendered") { this.playing = true; this.rendered.play(); bus.emit("transport"); return; }
    if (!this.placed.length) return;
    if (this.t >= this.total - 30) this.t = 0;
    this.playing = true;
    this.seek(this.t, true);
    cancelAnimationFrame(this.raf);
    this.raf = requestAnimationFrame(() => this.tick());
    bus.emit("transport");
  },
  pause() {
    if (S.view === "rendered") { this.playing = false; this.rendered.pause(); bus.emit("transport"); return; }
    this.playing = false;
    cancelAnimationFrame(this.raf);
    this.v.forEach((el) => el.pause());
    this.syncAudio();
    bus.emit("transport");
  },
  tick() {
    if (!this.playing) return;
    const it = this.placed[this.idx];
    const el = this.v[this.a];
    if (!it) return this.pause();
    const srcMs = el.currentTime * 1000;
    this.t = it.start + (srcMs - it.clip.src_in_ms) / it.clip.speed;
    const next = this.placed[this.idx + 1];
    if (next && (srcMs > it.clip.src_out_ms - 900) && this.v[1 - this.a].dataset.clip !== next.clip.id) this.prep(this.v[1 - this.a], next, next.clip.src_in_ms);
    if ((next && (this.t >= next.start - 8 || srcMs >= it.clip.src_out_ms - 12)) || (!next && srcMs >= it.clip.src_out_ms - 12)) {
      if (!next) { this.t = this.total; this.pause(); this.paint(); bus.emit("time", this.t); return; }
      const nb = 1 - this.a, ne = this.v[nb];
      this.prep(ne, next, next.clip.src_in_ms);
      ne.play().catch(() => {});
      this.v[this.a].pause();
      this.a = nb; this.idx = next.i;
      this.show(nb);
      this.t = next.start;
    }
    this.syncAudio();
    this.paint();
    bus.emit("time", this.t);
    this.raf = requestAnimationFrame(() => this.tick());
  },

  // ------------------------------------------------------------ music + sound effects (HTMLAudio, approximate mix)
  audioEl(key, assetId) {
    let el = this.audios.get(key);
    const a = assetMap()[assetId];
    if (!a) return null;
    const url = `/media/${S.pid}/${a.relative_path}`;
    if (!el || el.dataset.url !== url) { el = new Audio(url); el.preload = "auto"; el.dataset.url = url; this.audios.set(key, el); }
    return el;
  },
  syncAudio() {
    const p = plan(); if (!p) return;
    const t = this.t, talk = this.speakingAt(t), live = new Set();
    const drive = (key, assetId, start, dur, srcIn, gainDb, fadeIn, fadeOut, duck, muted, loop) => {
      const el = this.audioEl(key, assetId); if (!el) return;
      live.add(key);
      const inside = t >= start && t < start + dur && !muted;
      if (!inside || !this.playing) { if (!el.paused) el.pause(); return; }
      const dur_ = isFinite(el.duration) && el.duration > 0 ? el.duration : 1e9;
      let pos = (srcIn + (t - start)) / 1000;
      if (loop) pos = pos % dur_; else if (pos > dur_) { if (!el.paused) el.pause(); return; }
      if (el.paused || Math.abs(el.currentTime - pos) > 0.35) { try { el.currentTime = pos; } catch {} }
      if (el.paused) el.play().catch(() => {});
      let g = dbToLin(gainDb);
      const into = t - start, outof = start + dur - t;
      if (fadeIn > 0 && into < fadeIn) g *= into / fadeIn;
      if (fadeOut > 0 && outof < fadeOut) g *= Math.max(0, outof / fadeOut);
      if (duck && talk) g *= 0.3;
      el.volume = clamp(g, 0, 1);
    };
    if (p.audio.music_asset_id) drive("bed", p.audio.music_asset_id, 0, this.total, 0, p.audio.music_gain_db, 0, p.audio.fade_out_ms, p.audio.ducking, false, true);
    p.sounds.forEach((s) => drive(s.id, s.asset_id, s.start_ms, s.duration_ms, s.src_in_ms, s.gain_db, s.fade_in_ms, s.fade_out_ms, s.ducking && s.kind === "music", s.muted, s.loop));
    for (const [k, el] of this.audios) if (!live.has(k)) { el.pause(); this.audios.delete(k); }
  },

  // ------------------------------------------------------------ captions + titles overlay
  paint() {
    const p = plan(); if (!p) return;
    const t = this.t, st = $("stage"), h = st.clientHeight || 1;
    const g = p.captions.enabled ? this.groups.find((x) => t >= x.s && t < x.e) : null;
    const cap = $("capLayer");
    if (!g) cap.innerHTML = "";
    else {
      const k = g.words.findIndex((w) => t >= w.s && t < w.e);
      const spans = g.words.map((w, j) => `<span class="${(p.captions.preset === "pop" || p.captions.preset === "boxed") && j === k ? "act" : ""}">${esc(w.text)}</span>`).join(" ");
      const key = `${p.captions.preset}|${p.captions.position}|${p.captions.size}|${p.captions.color}|${p.captions.highlight}|${h}`;
      if (cap.dataset.key !== key) {
        cap.dataset.key = key;
        cap.className = `cap cap-${p.captions.preset} pos-${p.captions.position} ${p.profile.height > p.profile.width ? "portrait" : ""}`;
        cap.style.fontSize = `${(p.captions.size / p.profile.height) * h * (p.captions.preset === "minimal" ? 0.78 : 1)}px`;
        cap.style.setProperty("--cc", p.captions.color); cap.style.setProperty("--ch", p.captions.highlight);
      }
      cap.innerHTML = spans;
    }
    const ov = p.overlays.filter((o) => t >= o.start_ms && t < o.end_ms);
    $("ovLayer").innerHTML = ov.map((o) => `<div class="ov ov-${o.kind} pos-${o.position}" style="font-size:${(p.captions.size * 1.1 / p.profile.height) * h}px">${esc(o.text)}</div>`).join("");
  },

  setView(v) {
    if (v === S.view) return;
    const was = this.playing; this.pause();
    S.view = v;
    const r = latest("preview");
    $("stage").classList.toggle("rend", v === "rendered");
    if (v === "rendered") { if (r) { this.rendered.src = `/media/${S.pid}/${r.path}?v=${r.render_id}`; this.rendered.currentTime = this.t / 1000; } }
    else this.seek(this.t);
    bus.emit("transport");
    if (was && v === "live") this.play();
  },
};
