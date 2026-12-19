# Golden set (R0.3)

`manifest.json` is the R0.3 golden fixture: **40 reproducible synthetic clips** covering talking head, two-person podcast, screen + voice, vlog + b-roll, music-led, tutorial, noisy and HDR sources, in English, Hindi and Hinglish, vertical (`9:16`) and landscape (`16:9`), short and longer durations.

No binary media is checked in. Each clip carries a deterministic generator spec (`source`); `cutcraft.eval.golden.materialize_clip` renders it on demand from FFmpeg `lavfi` test patterns, synthesised speech-like tone bursts / noise / music and authored CUTCRAFT transcript lines. Transcripts and synthetic face tracks are written into the analysis folder by the runner so metrics such as mid-word cuts and face-in-frame are measurable without a real face detector.

## Rights

- Licence: **CC0-1.0** (`rights.id = cc0-synthetic-v1`, `rights.cleared = true`).
- No third-party footage, audio, images or fonts are included or downloaded.
- All transcript lines and briefs were authored for this evaluation and dedicated under CC0-1.0.
- FFmpeg is only the generator binary; its own licence is covered in `THIRD_PARTY_NOTICES.md`.

## Ratings and reference edits

Human ratings (3 raters per edit) and human reference edits are **waived** for v0.5 R0.3 per `docs/V0.5_DECISIONS.md` decision 6 (no editor panel). `ratings.status = "waived"` and `reference_edits.status = "none"` record that honestly; items can be appended later without changing clip specs.

## Run

```bash
cutcraft eval-golden --kind preview --out golden/report.json
cutcraft eval-golden --ids g01_talking_head_en_vertical --out golden/report.json
```

The command generates the selected clips, builds a deterministic project with the offline planner, renders, evaluates every metric in `cutcraft/eval/metrics.py`, prints a readable summary and writes the machine-readable JSON report. Default is `preview` (fast); use `--kind final` for full-resolution renders. `--llm` uses the configured OpenAI-compatible provider and records its token/cost/latency calls; default is the offline mock planner (zero LLM cost).

Thresholds live in `manifest.json` (`thresholds` and per-clip `expected`). R0.5 records the v0.8 baseline against these same thresholds.
