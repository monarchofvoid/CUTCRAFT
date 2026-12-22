"""Breath/lip-smack candidates and laughter/emphasis spans from the 16 kHz mono audio.

Transients: frames (32 ms, 10 ms hop) above the local floor and noise-like (spectral flatness high) form runs;
<=90 ms runs are lip-smack candidates, 120-900 ms runs are breath candidates. Prosody: frames that are voiced
(periodicity >= 0.55 from autocorrelation, flatness low) are grouped into runs; one loud, high-pitched run is an
emphasis candidate, and >=3 short high-pitched voiced pulses separated by 50-350 ms gaps form a laughter candidate.
These cannot tell a breath from an unvoiced fricative, laughter from rhythmic syllables, or emphasis from a raised
voice at random; they are measured candidate lists, not ground truth.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .audio_features import load_mono

FRAME_MS = 32
HOP_MS = 10
MIN_BREATH_MS = 120
MAX_BREATH_MS = 900
MAX_LIP_SMACK_MS = 90
MIN_FLATNESS = 0.30
MIN_ABOVE_FLOOR_DB = 6.0
MIN_PERIODICITY = 0.55
MIN_LAUGHTER_MS, MAX_LAUGHTER_MS = 400, 4000
MIN_LAUGH_PULSE_MS, MAX_LAUGH_PULSE_MS = 60, 300
MIN_LAUGH_GAP_MS, MAX_LAUGH_GAP_MS = 50, 350
MIN_EMPHASIS_MS, MAX_EMPHASIS_MS = 150, 2500
MIN_PITCH_RATIO = 1.20  # candidate pitch vs the clip's median voiced pitch (raised voice, not the baseline voice)
EMPHASIS_DB = 6.0       # mean level vs the median voiced level
PROVIDER = "spectral_transient"
EVENT_TYPES = ("breath", "lip_smack", "laughter", "emphasis")


def empty_report(duration_ms: int = 0) -> dict:
    return {"provider": "none", "duration_ms": duration_ms, "events": [],
            "counts": {k: 0 for k in EVENT_TYPES}, "floor_db": -80.0, "loud_db": -80.0}


def _runs(mask: np.ndarray, bridge: int = 2) -> list[tuple[int, int]]:
    """Frame-index runs of True (inclusive ends), merging runs separated by at most `bridge` inactive frames."""
    raw: list[tuple[int, int]] = []
    i = 0
    while i < len(mask):
        if not mask[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(mask) and mask[j + 1]:
            j += 1
        raw.append((i, j))
        i = j + 1
    merged: list[tuple[int, int]] = []
    for a, b in raw:
        if merged and a - merged[-1][1] - 1 <= bridge:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return merged


def detect_events(wav: Path, duration_ms: int = 0) -> dict:
    data, sr = load_mono(wav)
    total_ms = int(duration_ms) if duration_ms > 0 else int(round(data.size * 1000 / sr))
    if data.size == 0 or total_ms <= 0:
        return empty_report(max(0, total_ms))
    frame, hop = max(1, int(sr * FRAME_MS / 1000)), max(1, int(sr * HOP_MS / 1000))
    if data.size < frame:
        data = np.pad(data, (0, frame - data.size))
    frames = np.lib.stride_tricks.sliding_window_view(data, frame)[::hop]
    db = np.maximum(20 * np.log10(np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)), -80.0)
    floor, loud = float(np.percentile(db, 10)), float(np.percentile(db, 95))
    active = np.zeros(len(frames), dtype=bool)
    flat = np.zeros(len(frames), dtype=float)
    periodicity = np.zeros(len(frames), dtype=float)
    pitch = np.zeros(len(frames), dtype=float)
    if loud - floor >= 6.0:
        win = np.hanning(frame).astype(np.float32)
        nfft = 1 << (2 * frame - 1).bit_length()
        lag_lo, lag_hi = max(1, int(sr / 400)), min(int(sr / 80), nfft - 1)
        for i in range(0, len(frames), 512):
            block = frames[i:i + 512]
            ps = np.abs(np.fft.rfft(block * win, axis=1))[:, 1:] ** 2 + 1e-12
            flat[i:i + len(block)] = np.exp(np.mean(np.log(ps), axis=1)) / np.mean(ps, axis=1)
            if lag_lo < lag_hi:
                ac = np.fft.irfft(np.abs(np.fft.rfft(block, n=nfft, axis=1)) ** 2, n=nfft, axis=1)
                seg = ac[:, lag_lo:lag_hi + 1]
                idx = np.argmax(seg, axis=1)
                periodicity[i:i + len(block)] = np.clip(seg[np.arange(len(block)), idx] / (ac[:, 0] + 1e-12), 0.0, 1.0)
                pitch[i:i + len(block)] = sr / (lag_lo + idx)
        active = (db >= floor + MIN_ABOVE_FLOOR_DB) & (flat >= MIN_FLATNESS)
    events: list[dict] = []
    i = 0
    while i < len(frames):
        if not active[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(frames) and (active[j + 1] or (j + 2 < len(frames) and active[j + 2])):
            j += 1 if active[j + 1] else 2
        start_ms, end_ms = i * HOP_MS, min(total_ms, j * HOP_MS + FRAME_MS)
        dur = end_ms - start_ms
        kind = "lip_smack" if dur <= MAX_LIP_SMACK_MS else "breath" if MIN_BREATH_MS <= dur <= MAX_BREATH_MS else None
        if kind:
            events.append({"type": kind, "start_ms": start_ms, "end_ms": end_ms, "duration_ms": dur,
                           "peak_db": round(float(db[i:j + 1].max()), 1),
                           "flatness": round(float(flat[i:j + 1].mean()), 3)})
        i = j + 1

    def _span(a: int, b: int) -> tuple[int, int]:
        return a * HOP_MS, min(total_ms, b * HOP_MS + FRAME_MS)

    def _prosody(kind: str, a: int, b: int, s: int, e: int) -> dict:
        med = float(np.median(pitch[a:b + 1][pitch[a:b + 1] > 0])) if np.any(pitch[a:b + 1] > 0) else 0.0
        return {"type": kind, "start_ms": s, "end_ms": e, "duration_ms": e - s,
                "peak_db": round(float(db[a:b + 1].max()), 1), "mean_db": round(float(db[a:b + 1].mean()), 1),
                "pitch_hz": round(med, 1), "flatness": round(float(flat[a:b + 1].mean()), 3)}

    voiced = (periodicity >= MIN_PERIODICITY) & (db >= floor + MIN_ABOVE_FLOOR_DB) & (flat < MIN_FLATNESS)
    prosody: list[dict] = []
    if int(voiced.sum()) >= 5:
        med_pitch = float(np.median(pitch[voiced]))
        med_db = float(np.median(db[voiced]))
        vruns = _runs(voiced)
        pulses = [(a, b) for a, b in vruns if MIN_LAUGH_PULSE_MS <= (b - a) * HOP_MS + FRAME_MS <= MAX_LAUGH_PULSE_MS]
        groups: list[list[tuple[int, int]]] = []
        for a, b in pulses:
            if groups:
                prev_end = groups[-1][-1][1] * HOP_MS + FRAME_MS
                if MIN_LAUGH_GAP_MS <= a * HOP_MS - prev_end <= MAX_LAUGH_GAP_MS:
                    groups[-1].append((a, b))
                    continue
            groups.append([(a, b)])
        laugh_spans: list[tuple[int, int]] = []
        for g in groups:
            if len(g) < 3:
                continue
            s, e = g[0][0] * HOP_MS, min(total_ms, g[-1][1] * HOP_MS + FRAME_MS)
            if not MIN_LAUGHTER_MS <= e - s <= MAX_LAUGHTER_MS:
                continue
            ev = _prosody("laughter", g[0][0], g[-1][1], s, e)
            if ev["pitch_hz"] >= MIN_PITCH_RATIO * med_pitch:
                prosody.append(ev)
                laugh_spans.append((s, e))
        for a, b in vruns:
            s, e = _span(a, b)
            if not MIN_EMPHASIS_MS <= e - s <= MAX_EMPHASIS_MS:
                continue
            if any(s < le and e > ls for ls, le in laugh_spans):
                continue
            ev = _prosody("emphasis", a, b, s, e)
            if ev["pitch_hz"] >= MIN_PITCH_RATIO * med_pitch and ev["mean_db"] >= med_db + EMPHASIS_DB:
                prosody.append(ev)
    transient_spans = [(ev["start_ms"], ev["end_ms"]) for ev in events]
    events += [ev for ev in prosody if not any(ev["start_ms"] < te and ev["end_ms"] > ts for ts, te in transient_spans)]
    events.sort(key=lambda ev: ev["start_ms"])
    counts = {k: sum(1 for e in events if e["type"] == k) for k in EVENT_TYPES}
    return {"provider": PROVIDER, "duration_ms": total_ms, "events": events, "counts": counts,
            "floor_db": round(floor, 1), "loud_db": round(loud, 1)}


def link_events_to_words(events: list[dict], words) -> list[dict]:
    """Attach each audio event to the word(s) it overlaps or immediately follows/precedes.

    An event is linked to a word when they overlap in time, or when the event starts within
    `LINK_MS` after a word ends (likely a breath after that word) or ends within `LINK_MS`
    before a word starts (likely a breath/lip-smack before that word). Returns a new list with
    a ``word`` field (the word text) and ``word_ids`` (word indices) added to each event.
    Shortcut: a breath longer than LINK_MS that spans a word boundary is linked to both
    surrounding words; unlinked events keep ``word: None``.
    """
    LINK_MS = 200
    out = []
    for ev in events:
        s, e = ev["start_ms"], ev["end_ms"]
        linked: list[int] = []
        for i, w in enumerate(words):
            ws, we = w.start_ms, w.end_ms
            # overlap, or event immediately adjacent to the word
            if s < we and e > ws:
                linked.append(i)
            elif abs(s - we) <= LINK_MS or abs(e - ws) <= LINK_MS:
                linked.append(i)
        out.append(dict(ev, word=words[linked[0]].text if linked else None,
                        word_ids=linked))
    return out
