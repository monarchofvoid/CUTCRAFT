"""Multicam: align angles by their audio, then decide which angle shows the speaker.

Sync is a cross-correlation of log-RMS envelopes (speech energy, not waveforms), so separate microphones still align.
A camera is "pointed at" a speaker when exactly one face track sits in that speaker's turns and not the other's - the
same geometric rule the Framer uses. Known limit: a wide two-shot shows both faces, so it is never picked for one
speaker; a camera whose audio shares no sound is not grouped (unrelated footage stays independent).
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from ..core.schemas import CameraSync, Diarisation, FaceTrack, MulticamGroup

HOP_MS = 50
MAX_SHIFT_MS = 120_000
MIN_CONFIDENCE = 0.6
MIN_OVERLAP_S = 2.0


def _load(wav: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(wav), "rb") as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, sr


def envelope(data: np.ndarray, sr: int, hop_ms: int = HOP_MS) -> np.ndarray:
    """Mean-removed log-RMS per hop: the shared speech energy that both microphones hear."""
    hop = max(1, int(sr * hop_ms / 1000))
    n = len(data) // hop
    if n < 4:
        return np.zeros(0, np.float32)
    rms = np.sqrt(np.mean(data[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    x = np.log(rms)
    return (x - x.mean()).astype(np.float32)


def align(ref: np.ndarray, cam: np.ndarray, hop_ms: int = HOP_MS, max_shift_ms: int = MAX_SHIFT_MS) -> tuple[int, float]:
    """(start_ms, confidence) with cam_ms = ref_ms + start_ms; confidence is the normalised correlation at that lag."""
    if ref.size == 0 or cam.size == 0:
        return 0, 0.0
    max_lag = min(int(max_shift_ms / hop_ms), ref.size + cam.size - 2)
    n = ref.size + cam.size
    size = 1 << (n - 1).bit_length()
    spec = np.fft.rfft(ref, size) * np.conj(np.fft.rfft(cam, size))
    x = np.fft.irfft(spec, size)  # x[k] = sum_i ref[i] * cam[i - k]
    lags = np.arange(-max_lag, max_lag + 1)
    L = int(lags[int(np.argmax(x[(-lags) % size]))])
    if L >= 0:
        a, b = ref[: max(0, ref.size - L)], cam[L:]
    else:
        a, b = ref[-L:], cam[: max(0, cam.size + L)]
    m = min(a.size, b.size)
    a, b = a[:m].astype(np.float64), b[:m].astype(np.float64)
    den = float(np.linalg.norm(a) * np.linalg.norm(b))
    if den <= 1e-9 or m * hop_ms < MIN_OVERLAP_S * 1000:
        return L * hop_ms, 0.0
    return L * hop_ms, max(0.0, min(1.0, float(np.dot(a, b) / den)))


def detect_multicam(project) -> list[MulticamGroup]:
    """Group footage whose audio aligns; each group's first camera is the reference clock."""
    footage = [a for a in project.footage() if a.audio_path]
    envs: dict[str, np.ndarray] = {}
    for a in footage:
        wav = project.resolve(a.audio_path)
        envs[a.asset_id] = envelope(*_load(wav)) if wav.exists() else np.zeros(0, np.float32)
    groups, taken = [], set()
    for ref in footage:
        if ref.asset_id in taken or envs[ref.asset_id].size == 0:
            continue
        cameras = [CameraSync(asset_id=ref.asset_id)]
        taken.add(ref.asset_id)
        for cam in footage:
            if cam.asset_id in taken or envs[cam.asset_id].size == 0:
                continue
            start_ms, confidence = align(envs[ref.asset_id], envs[cam.asset_id])
            if confidence >= MIN_CONFIDENCE:
                cameras.append(CameraSync(asset_id=cam.asset_id, start_ms=start_ms, sync_confidence=round(confidence, 3)))
                taken.add(cam.asset_id)
        if len(cameras) > 1:
            groups.append(MulticamGroup(group_id=f"mc_{ref.asset_id}", reference_asset_id=ref.asset_id, cameras=cameras))
    return groups


def active_speaker(d: Diarisation | None, start_ms: int, end_ms: int) -> str | None:
    """The speaker with the most measured turn time inside a master-clock range."""
    if d is None or not d.turns:
        return None
    weight: dict[str, int] = {}
    for t in d.turns:
        ms = min(t.end_ms, end_ms) - max(t.start_ms, start_ms)
        if ms > 0:
            weight[t.speaker] = weight.get(t.speaker, 0) + ms
    return max(weight, key=weight.get) if weight else None


def map_speakers(camera: Diarisation | None, start_ms: int, master: Diarisation | None) -> dict[str, str]:
    """A camera's local speaker labels -> the reference's labels, by turn overlap (each camera clusters on its own)."""
    if not camera or not master or not camera.turns or not master.turns:
        return {}
    total: dict[str, int] = {}
    for t in camera.turns:
        total[t.speaker] = total.get(t.speaker, 0) + max(0, t.end_ms - t.start_ms)
    out: dict[str, str] = {}
    for label, ms in total.items():
        overlap: dict[str, int] = {}
        for t in camera.turns:
            if t.speaker != label:
                continue
            a, b = t.start_ms + start_ms, t.end_ms + start_ms
            for m in master.turns:
                ov = min(b, m.end_ms) - max(a, m.start_ms)
                if ov > 0:
                    overlap[m.speaker] = overlap.get(m.speaker, 0) + ov
        if overlap:
            who, ov = max(overlap.items(), key=lambda kv: kv[1])
            if ov >= 0.5 * ms:
                out[label] = who
    return out


def _share(track: FaceTrack, spans: list[tuple[int, int]]) -> float:
    boxes = track.boxes
    if not boxes:
        return 1.0
    return sum(1 for b in boxes if any(a <= b.t_ms <= e for a, e in spans)) / len(boxes)


def camera_speaker(camera: Diarisation | None, tracks: list[FaceTrack], start_ms: int, master: Diarisation | None, rules: dict) -> str | None:
    """The master speaker this camera is pointed at, defined by exactly one face track covering their turns only."""
    mapping = map_speakers(camera, start_ms, master)
    if not mapping or camera is None or len(set(mapping.values())) < 2:
        return None
    found: list[str] = []
    for label, who in mapping.items():
        mine = [(t.start_ms, t.end_ms) for t in camera.turns if t.speaker == label]
        other = [(t.start_ms, t.end_ms) for t in camera.turns if t.speaker != label]
        hits = [t for t in tracks if _share(t, mine) >= rules["speaker_cover"] and _share(t, other) <= rules["speaker_exclude_cover"]]
        if len(hits) == 1:
            found.append(who)
    return found[0] if len(found) == 1 else None
