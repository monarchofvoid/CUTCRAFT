"""Offline ASR stand-in. Lets the whole product run (and be tested) with no speech model installed.

1. If `<video>.transcript.json` sits next to the source (or in the project), those words are used (bring-your-own transcript).
2. Otherwise speech regions are taken from silence detection and given placeholder tokens; the transcript is flagged
   `is_placeholder=True` so the UI, planner and QC never pretend it is real recognition.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core.schemas import Span, Transcript, Word


class SidecarASR:
    name = "sidecar-or-placeholder"

    def transcribe(self, audio: Path, asset_id: str, language: str | None = None, *, silences: list[Span] | None = None, duration_ms: int = 0, sidecar_for: Path | None = None, vocabulary: list[str] | None = None) -> Transcript:
        # vocabulary is an ASR hotword hint; an imported sidecar and placeholder words are not changed by it
        for cand in filter(None, [sidecar_for.with_suffix(".transcript.json") if sidecar_for else None, audio.with_suffix(".transcript.json")]):
            if cand.exists():
                d = json.loads(cand.read_text(encoding="utf-8"))
                words = [Word.model_validate(w) for w in d["words"]]
                return Transcript(asset_id=asset_id, language=d.get("language", language or "und"), model="imported", words=words)
        # placeholder: one token per speech region (the gaps between detected silences)
        sil = sorted(silences or [], key=lambda s: s.start_ms)
        regions, cur = [], 0
        for s in sil:
            if s.start_ms - cur >= 250:
                regions.append((cur, s.start_ms))
            cur = max(cur, s.end_ms)
        if duration_ms - cur >= 250:
            regions.append((cur, duration_ms))
        words = [Word(text="...", start_ms=a, end_ms=b, prob=0.0) for a, b in regions]
        return Transcript(asset_id=asset_id, language="und", model="placeholder", is_placeholder=True, words=words)
