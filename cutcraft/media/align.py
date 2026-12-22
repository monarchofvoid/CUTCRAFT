"""Tighten word edges against measured speech activity (energy VAD on a 5 ms grid).

Wave A transcriber upgrade (v0.5 plan section 4): ASR word timestamps drift into the pauses around speech. Each word
start/end is snapped to the nearest silence<->speech transition within MAX_SHIFT_MS. This is NOT acoustic phoneme
forced alignment: boundaries between contiguous words inside one speech run have no transition to snap to and stay
as transcribed; clicks shorter than MIN_REGION_MS and dips shorter than MIN_GAP_MS are ignored.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.schemas import Transcript, Word
from .audio_features import load_mono

HOP_MS = 5
MIN_REGION_MS = 25
MIN_GAP_MS = 20
MIN_RANGE_DB = 12.0
MAX_SHIFT_MS = 80
MIN_WORD_MS = 20
MAX_OVERLAP_MS = 40  # same tolerance as the transcriber's word_timing_sane gate
TRANSIENT_HOP_MS = 5
TRANSIENT_DIP_DB = 8.0  # energy dip (dB) below both neighbours to count as an inner boundary


def speech_regions(wav: Path) -> list[tuple[int, int]]:
    """Measured speech spans in ms (onsets/offsets on a 5 ms grid); [] when there is no usable dynamic range."""
    data, sr = load_mono(wav)
    hop = max(1, int(sr * HOP_MS / 1000))
    n = data.size // hop
    if n == 0:
        return []
    frames = data[: n * hop].reshape(n, hop)
    db = np.maximum(20 * np.log10(np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)), -80.0)
    floor, peak = float(np.percentile(db, 10)), float(np.percentile(db, 90))
    span = peak - floor
    if span < MIN_RANGE_DB:
        return []
    active = db >= floor + min(18.0, max(8.0, span * 0.35))
    runs: list[tuple[int, int]] = []
    start = None
    for i, on in enumerate(active):
        if on and start is None:
            start = i
        elif not on and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, n))
    min_on, min_gap = max(1, round(MIN_REGION_MS / HOP_MS)), max(1, round(MIN_GAP_MS / HOP_MS))
    merged: list[tuple[int, int]] = []
    for a, b in runs:
        if b - a < min_on:
            continue
        if merged and a - merged[-1][1] < min_gap:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return [(a * HOP_MS, b * HOP_MS) for a, b in merged]


def speech_transients(wav: Path) -> list[int]:
    """Energy-dip boundaries inside speech regions (inner word-boundary candidates, ms).

    Short, sharp energy dips inside a speech run usually mark word boundaries (plosives,
    closures, brief voice offsets). Returns the dip times; empty when no dips clear the
    threshold. Shortcut: dips closer than one hop are deduplicated; dip depth is relative
    to immediate neighbours, not absolute, so loud and quiet speech both work.
    """
    regions = speech_regions(wav)
    if not regions:
        return []
    data, sr = load_mono(wav)
    hop = max(1, int(sr * TRANSIENT_HOP_MS / 1000))
    n = data.size // hop
    if n < 3:
        return []
    frames = data[: n * hop].reshape(n, hop)
    db = np.maximum(20 * np.log10(np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)), -80.0)
    dips: set[int] = set()
    for a, b in regions:
        i0 = max(1, a // TRANSIENT_HOP_MS)
        i1 = min(n - 2, b // TRANSIENT_HOP_MS)
        for i in range(i0, i1):
            # local minimum that is at least TRANSIENT_DIP_DB below the louder neighbour
            if db[i] < db[i - 1] and db[i] < db[i + 1] and db[i] <= max(db[i - 1], db[i + 1]) - TRANSIENT_DIP_DB:
                dips.add(i * TRANSIENT_HOP_MS)
    return sorted(dips)


def _nearest(times: list[int], target: int, limit: int) -> int | None:
    best, best_d = None, limit + 1
    for t in times:
        d = abs(t - target)
        if d < best_d:
            best, best_d = t, d
    return best if best_d <= limit else None


def measure_edges(regions: list[tuple[int, int]], words: list[Word], *, window_ms: int = MAX_SHIFT_MS) -> dict:
    """Distance from each pause-adjacent word edge to the nearest measured transition, plus words wholly in silence."""
    onsets, offsets = [a for a, _ in regions], [b for _, b in regions]
    errors: list[int] = []
    silent = 0
    for w in words:
        if regions and not any(a < w.end_ms and b > w.start_ms for a, b in regions):
            silent += 1
        if onsets:
            d = min(abs(o - w.start_ms) for o in onsets)
            if d <= window_ms:
                errors.append(d)
        if offsets:
            d = min(abs(o - w.end_ms) for o in offsets)
            if d <= window_ms:
                errors.append(d)
    return {"measured": len(errors), "errors_ms": errors, "median_error_ms": round(float(np.median(errors)), 1) if errors else None,
            "max_error_ms": max(errors) if errors else None, "silent_words": silent}


def measure(wav: Path, words: list[Word]) -> dict:
    return measure_edges(speech_regions(wav), words)


def align_transcript(wav: Path, transcript: Transcript, *, max_shift_ms: int = MAX_SHIFT_MS, min_word_ms: int = MIN_WORD_MS) -> tuple[Transcript, dict]:
    """Return a copy of the transcript with word edges snapped where a measured transition is within the window."""
    words, regions = transcript.words, speech_regions(wav)
    base = {"provider": "energy-vad", "words": len(words), "regions": len(regions), "edges_snapped": 0, "words_shifted": 0,
            "median_shift_ms": 0.0, "max_shift_ms": 0, "median_edge_error_before_ms": None, "median_edge_error_after_ms": None,
            "silent_words_before": 0, "silent_words": 0}
    if transcript.is_placeholder or not words:
        return transcript, {**base, "provider": "none"}
    before = measure_edges(regions, words)
    base.update({"median_edge_error_before_ms": before["median_error_ms"], "silent_words_before": before["silent_words"]})
    if not regions:
        return transcript, base
    onsets, offsets = [a for a, _ in regions], [b for _, b in regions]
    transients = speech_transients(wav)
    new_words: list[Word] = []
    shifts: list[int] = []
    snapped = shifted = 0
    prev_end: int | None = None
    for w in words:
        # Pause-adjacent edge: snap to nearest region onset/offset.
        ns = _nearest(onsets, w.start_ms, max_shift_ms)
        if ns is None:
            # Interior edge: snap to nearest energy-dip transient inside the speech run.
            ns = _nearest(transients, w.start_ms, max_shift_ms)
        if ns is not None and (w.end_ms - ns < min_word_ms or (prev_end is not None and ns < prev_end - MAX_OVERLAP_MS)):
            ns = None
        start = ns if ns is not None else w.start_ms
        ne = _nearest(offsets, w.end_ms, max_shift_ms)
        if ne is None:
            ne = _nearest(transients, w.end_ms, max_shift_ms)
        if ne is not None and ne - start < min_word_ms:
            ne = None
        end = ne if ne is not None else w.end_ms
        if start != w.start_ms:
            snapped += 1
            shifts.append(abs(start - w.start_ms))
        if end != w.end_ms:
            snapped += 1
            shifts.append(abs(end - w.end_ms))
        if start != w.start_ms or end != w.end_ms:
            shifted += 1
            new_words.append(w.model_copy(update={"start_ms": start, "end_ms": end}))
        else:
            new_words.append(w)
        prev_end = end
    aligned = transcript.model_copy(update={"words": new_words})
    after = measure_edges(regions, new_words)
    base.update({"edges_snapped": snapped, "words_shifted": shifted,
                 "median_shift_ms": round(float(np.median(shifts)), 1) if shifts else 0.0,
                 "max_shift_ms": max(shifts) if shifts else 0,
                 "median_edge_error_after_ms": after["median_error_ms"], "silent_words": after["silent_words"]})
    return aligned, base
