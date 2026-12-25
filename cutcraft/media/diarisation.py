"""Diarisation stage (Phase 2): who spoke when, measured from the decoded audio.

Continuous speech runs (words merged across short gaps) are described by mean MFCCs and clustered with
average-linkage agglomeration. The speaker count is chosen by the largest jump in merge distance, so a
monologue stays one speaker instead of inventing a second one. numpy only, deterministic.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.schemas import Diarisation, SpeakerTurn, Transcript
from .audio_features import load_mono

WIN, HOP, NFFT = 400, 160, 512  # 25 ms / 10 ms / 32 ms - the beat detector's frame grid
N_MEL, N_CEPS = 26, 13
CHUNK_GAP_MS = 200  # words closer than this belong to the same speech run
TURN_GAP_MS = 700  # pauses longer than this start a new turn even for the same speaker
MAX_SPEAKERS = 4
MAX_CLUSTER_CHUNKS = 60  # cap the O(n^3) agglomeration; the rest join the nearest centroid
MIN_SHARE = 0.10  # a cluster smaller than this share folds into the nearest big one
SPLIT_RATIO = 10.0  # a merge-distance jump below this means one speaker (conservative: never invent a voice)
MIN_ABS_MERGE = 3.0  # ...and the merge itself must separate real voices, not microphone noise on one voice


def _mel_filterbank(sr: int) -> np.ndarray:
    freqs = np.fft.rfftfreq(NFFT, 1 / sr)
    mel = 2595 * np.log10(1 + freqs / 700)
    edges = np.linspace(2595 * np.log10(1 + 80 / 700), 2595 * np.log10(1 + min(7600, sr / 2) / 700), N_MEL + 2)
    fb = np.zeros((N_MEL, len(freqs)))
    for m in range(N_MEL):
        lo, mid, hi = edges[m], edges[m + 1], edges[m + 2]
        fb[m] = np.maximum(0, np.minimum((mel - lo) / (mid - lo), (hi - mel) / (hi - mid)))
    return fb


def _mfcc(x: np.ndarray, sr: int, fb: np.ndarray) -> np.ndarray:
    if x.size < WIN:
        x = np.pad(x, (0, WIN - x.size))
    frames = np.lib.stride_tricks.sliding_window_view(x, WIN)[::HOP] * np.hanning(WIN)
    spec = np.abs(np.fft.rfft(frames, NFFT)) ** 2
    logmel = np.log(spec @ fb.T + 1e-10)
    n = np.arange(N_MEL)
    dct = np.cos(np.pi / N_MEL * (n[None, :] + 0.5) * np.arange(N_CEPS)[:, None])
    return logmel @ dct.T  # frames x 13


def _chunk_words(words) -> tuple[list[tuple[int, int]], list[list[int]]]:
    """Merge words into continuous speech runs. Returns (spans, word indices per span)."""
    spans: list[tuple[int, int]] = []
    members: list[list[int]] = []
    for i, w in enumerate(words):
        if spans and w.start_ms - spans[-1][1] <= CHUNK_GAP_MS:
            spans[-1] = (spans[-1][0], max(spans[-1][1], w.end_ms))
            members[-1].append(i)
        else:
            spans.append((w.start_ms, w.end_ms))
            members.append([i])
    return spans, members


def _features(data: np.ndarray, sr: int, spans) -> np.ndarray:
    fb = _mel_filterbank(sr)
    rows = []
    for a, b in spans:
        c = _mfcc(data[max(0, a * sr // 1000): min(len(data), b * sr // 1000)], sr, fb)
        rows.append(c[:, 1:].mean(axis=0))  # drop c0 (level): the mic, not the voice
    return np.array(rows)


def _min_pair(dist: np.ndarray, groups: dict):
    keys = sorted(groups)
    best, pair = float("inf"), (keys[0], keys[1])
    for a in range(len(keys)):
        for b in range(a + 1, len(keys)):
            d = float(dist[np.ix_(groups[keys[a]], groups[keys[b]])].mean())
            if d < best:
                best, pair = d, (keys[a], keys[b])
    return best, pair


def _relabel(groups: dict, n: int) -> np.ndarray:
    out = np.zeros(n, int)
    for label, (_, members) in enumerate(sorted(groups.items(), key=lambda kv: min(kv[1]))):
        out[members] = label  # S1 speaks first
    return out


def _cluster(feat: np.ndarray) -> tuple[np.ndarray, float]:
    n = len(feat)
    if n < 2:
        return np.zeros(n, int), 0.0
    dist = np.linalg.norm(feat[:, None] - feat[None, :], axis=2)
    groups = {i: [i] for i in range(n)}
    merges: list[float] = []
    while len(groups) > 1:
        d, (i, j) = _min_pair(dist, groups)
        merges.append(d)
        groups[i] = sorted(groups.pop(i) + groups.pop(j))
    best_k, best_ratio = 1, SPLIT_RATIO
    if merges[-1] >= MIN_ABS_MERGE:
        for step in range(1, len(merges)):
            k = n - step
            if 2 <= k <= MAX_SPEAKERS and merges[step] >= MIN_ABS_MERGE:
                ratio = merges[step] / max(merges[step - 1], 1e-9)
                if ratio > best_ratio:
                    best_k, best_ratio = k, ratio
    groups = {i: [i] for i in range(n)}
    while len(groups) > best_k:
        _, (i, j) = _min_pair(dist, groups)
        groups[i] = sorted(groups.pop(i) + groups.pop(j))
    labels = _relabel(groups, n)
    # fold clusters too small to be a speaker into the nearest big one
    sizes = np.bincount(labels, minlength=best_k)
    big = [k for k in range(best_k) if sizes[k] / n >= MIN_SHARE] or [int(np.argmax(sizes))]
    if len(big) < best_k:
        cents = {k: feat[labels == k].mean(axis=0) for k in range(best_k)}
        fold = np.zeros(n, int)
        for k in range(best_k):
            target = k if k in big else big[int(np.argmin([np.linalg.norm(cents[k] - cents[b]) for b in big]))]
            fold[labels == k] = big.index(target)
        labels = _relabel({k: list(np.nonzero(fold == k)[0]) for k in sorted(set(fold))}, n)
    return labels, (best_ratio if best_k > 1 else 0.0)


def _turns(words, labels: list[str]) -> list[SpeakerTurn]:
    turns: list[SpeakerTurn] = []
    for w, spk in zip(words, labels):
        if turns and turns[-1].speaker == spk and w.start_ms - turns[-1].end_ms <= TURN_GAP_MS:
            turns[-1].end_ms = max(turns[-1].end_ms, w.end_ms)
        else:
            turns.append(SpeakerTurn(speaker=spk, start_ms=w.start_ms, end_ms=w.end_ms))
    return turns


def diarise(wav: Path, transcript: Transcript) -> Diarisation:
    words = sorted(transcript.words, key=lambda w: w.start_ms)
    if not words:
        return Diarisation(asset_id=transcript.asset_id, provider="none")
    data, sr = load_mono(Path(wav))
    if sr <= 0 or data.size < WIN:
        return Diarisation(asset_id=transcript.asset_id, provider="none")
    spans, members = _chunk_words(words)
    feat = _features(data, sr, spans)
    picked = np.linspace(0, len(spans) - 1, min(len(spans), MAX_CLUSTER_CHUNKS)).round().astype(int)
    picked = sorted(set(int(i) for i in picked))
    small, ratio = _cluster(feat[picked])
    if len(picked) < len(spans):  # cluster on a bounded sample, then let every run join the nearest centroid
        cents = [feat[picked][small == k].mean(axis=0) for k in range(small.max() + 1)]
        labels = np.argmin([[np.linalg.norm(f - c) for c in cents] for f in feat], axis=1)
    else:
        labels = small
    names = [f"S{int(k) + 1}" for k in range(int(labels.max()) + 1)]
    word_labels = [""] * len(words)
    for c, idxs in enumerate(members):
        for i in idxs:
            word_labels[i] = names[int(labels[c])]
    return Diarisation(asset_id=transcript.asset_id, provider="mfcc_agglomerative",
                       confidence=round(ratio / (1 + ratio), 3), speakers=names, turns=_turns(words, word_labels))


def _pyannote_turns(wav: Path, token: str) -> tuple[list[SpeakerTurn], list[str]] | None:
    """pyannote speaker-diarization turns, or None when unavailable (caller falls back).

    Optional extra (`pip install -e .[diarise]`) + a Hugging Face token with the
    model's terms accepted. Any failure (missing package, gated model, no token
    acceptance) returns None so analysis never breaks because of an optional dep.
    """
    try:
        from pyannote.audio import Pipeline
    except Exception:
        return None
    try:
        try:
            pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", token=token)
        except TypeError:  # older pyannote used use_auth_token=
            pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=token)
        try:
            import torch

            if torch.cuda.is_available():
                pipeline = pipeline.to(torch.device("cuda"))
        except Exception:
            pass  # CPU is fine for 16 kHz mono derivatives
        out = pipeline(str(wav))
        ann = getattr(out, "speaker_diarization", out)  # pyannote >=3.2 wraps the annotation
        raw: list[tuple[int, int, str]] = []
        names: list[str] = []
        for segment, _track, label in ann.itertracks(yield_label=True):
            if label not in names:
                names.append(label)
            raw.append((int(segment.start * 1000), int(segment.end * 1000), label))
        if not raw:
            return None
        rename = {label: f"S{i + 1}" for i, label in enumerate(names)}
        turns: list[SpeakerTurn] = []
        for start_ms, end_ms, label in sorted(raw):
            spk = rename[label]
            if turns and turns[-1].speaker == spk and start_ms <= turns[-1].end_ms:
                turns[-1].end_ms = max(turns[-1].end_ms, end_ms)
            else:
                turns.append(SpeakerTurn(speaker=spk, start_ms=start_ms, end_ms=end_ms))
        return turns, [f"S{i + 1}" for i in range(len(names))]
    except Exception:
        return None


def diarise_pyannote(wav: Path, transcript: Transcript, token: str) -> Diarisation | None:
    """pyannote diarisation mapped onto the shared Diarisation contract; None = fall back."""
    got = _pyannote_turns(Path(wav), token)
    if got is None:
        return None
    turns, speakers = got
    return Diarisation(asset_id=transcript.asset_id, provider="pyannote", speakers=speakers, turns=turns)


def label_words(transcript: Transcript, d: Diarisation) -> Transcript:
    """Copy of the transcript whose words carry the measured speaker label."""
    if not d.turns:
        return transcript
    turns = sorted(d.turns, key=lambda t: t.start_ms)
    words, j = [], 0
    for w in transcript.words:
        while j + 1 < len(turns) and turns[j].end_ms < w.start_ms:
            j += 1
        spk = turns[j].speaker if turns[j].start_ms <= (w.start_ms + w.end_ms) // 2 <= turns[j].end_ms else None
        words.append(w.model_copy(update={"speaker": spk}))
    return transcript.model_copy(update={"words": words})
