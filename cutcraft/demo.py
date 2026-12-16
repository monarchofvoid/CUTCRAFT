"""Synthetic sample footage + matching transcript so the full pipeline can be tried (and tested) with no real recording.
It is test-pattern video with tone bursts - NOT speech - and the transcript is a bundled sidecar, clearly labelled 'imported'."""
from __future__ import annotations

import json
from pathlib import Path

from .media.ffmpeg import ffmpeg

SENTENCES = [
    "Most founders make the same pricing mistake in their first year.",
    "They charge too little because they are afraid nobody will pay.",
    "Here is the truth: low prices attract the worst customers.",
    "I raised my prices by forty percent and lost almost nobody.",
    "Why does that work? Because price is a signal of quality.",
    "Start by talking to five customers about the problem you solve.",
    "Then anchor your price to the value, not to your costs.",
    "And never discount without getting something back in return.",
    "That one rule saved my business during the slowest quarter.",
    "So stop guessing and test a higher price this week.",
]


def make_sample(out_dir: Path, size: str = "1280x720", slot_s: int = 6, name: str = "sample_talk.mp4") -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    n = len(SENTENCES)
    total = n * slot_s
    path = out_dir / name
    ffmpeg(["-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30:duration={total}",
            "-f", "lavfi", "-i", f"sine=f=220:sample_rate=44100:duration={total}",
            "-af", f"volume='if(lt(mod(t,{slot_s}),4.6),0.5+0.2*sin(2*PI*3*t),0)':eval=frame",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)])
    words = []
    for i, sent in enumerate(SENTENCES):
        toks = sent.split()
        t0 = i * slot_s * 1000 + 300
        step = 4200 // len(toks)
        for k, w in enumerate(toks):
            words.append({"text": w, "start_ms": t0 + k * step, "end_ms": t0 + k * step + step - 40, "prob": 0.99})
    path.with_suffix(".transcript.json").write_text(json.dumps({"language": "en", "words": words}), encoding="utf-8")
    return path


def make_music(out_dir: Path, seconds: int = 20, name: str = "bed.m4a") -> Path:
    p = out_dir / name
    ffmpeg(["-y", "-f", "lavfi", "-i", f"sine=f=110:duration={seconds}", "-c:a", "aac", str(p)])
    return p
