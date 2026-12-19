# CUTCRAFT v0.8 baseline (R0.5)

_Recorded 19 Dec 2026. Codebase `cutcraft 0.8.0` (commit after R0.4), schema 1.7 (v3 draft behind `CUTCRAFT_PLAN_V3=1`), Windows 11, Python 3.14.2, FFmpeg 9.1 (Gyan), CPU only._

This is the v0.8 reference point that v0.5 changes are measured against. It runs the 40-clip synthetic golden set (`golden/manifest.json`, R0.3) through the current offline rules planner and the real ingest → plan → render → metrics pipeline, using the metric suite in `cutcraft/eval/metrics.py` and the thresholds in the manifest.

Reproduce:

```bash
python -X utf8 -m cutcraft eval-golden --kind preview --out golden_report.json
python -X utf8 -m cutcraft eval-intent --out intent_suite_report.json
```

The JSON report is not checked in (it carries local workspace render paths and per-run project ids); the numbers below are copied from a clean full run. `.github/workflows/nightly.yml` now runs both suites as an artifact-producing nightly job, so the same metrics are tracked over time without a real LLM (`R2.10` wires the real-model run).

## Result

**40/40 clips passed, 0 failed, 0 errors; 626 checks passed / 0 failed / 6 skipped.** Coverage: all 8 scenarios (talking_head 10, podcast_two_person 5, screen_voice 4, vlog_broll 5, music_led 4, tutorial 5, noisy 4, hdr 3); English 19, Hindi 11, Hinglish 10; vertical 9:16 19, landscape 16:9 21. Renders were `kind=preview` (540×960 / 960×540), planner `mock:rules-v1` (zero LLM calls).

| Metric | v0.8 baseline | Target / threshold | Status |
|---|---|---|---|
| Mid-word cuts | 0 across 40 clips | 0 | met |
| Cut-boundary clicks | 0 across 40 clips | 0 | met |
| A/V start-sync error | 0 ms (all clips) | ≤ 40 ms | met |
| Loudness (integrated) | −14.1 to −13.9 LUFS (mean −13.93) | −14.0 ± 0.5 LUFS | met |
| True peak | −10.4 to −8.7 dBTP (max −8.7) | ≤ −1.0 dBTP | met |
| Caption min font at 1080 short edge | 84 px (38 caption-on clips) | ≥ 40 px | met |
| Caption max reading speed | 5.8–19.3 CPS (max 19.3) | ≤ 20 CPS | met |
| Caption contrast | 21.0:1 (all 38) | ≥ 4.5:1 | met |
| Caption safe-zone violations | 0 | 0 | met |
| Missing caption glyphs | 0 | 0 | met |
| Face-in-frame share | 1.0 on 36 clips with a face (safe share also 1.0) | ≥ 0.98 | met; 4 clips skipped (no face expected) |
| Undisguised jump cuts | 0 (0 jump-cut pairs) | 0 | met |
| Longest silence | 250–350 ms (max 350 ms) | ≤ 1800 ms | met |
| Render time (preview) | 0.4–1.4 s per clip (mean 0.71 s, 28.5 s total); RTF 0.051–0.198 (mean 0.087) | RTF ≤ 2.0 | met |
| LLM cost per clip | $0.00 | ≤ $0.50 | met for offline planner; real-provider cost unmeasured |
| LLM latency per call | 0 ms | ≤ 120 s | met for offline planner; real-provider latency unmeasured |
| Human tuning effort proxy | 1 AI revision / 0 human edits / 0 reverts / 0 restores / 0 human edits after AI per clip | trend down over time | baseline only (freshly generated projects, no real users) |
| Blind pairwise vs reference | **not measured — waived** | v0.5 beats v0.8 in ≥ 65% of blind judgements | blocked on human reference edits |

The 6 skipped checks are expected: 4 `face_in_frame` checks on screen_voice clips with no face expected and 2 `captions` checks on clips authored with captions off. Captions were enabled on 38/40 clips.

### Not measured / limits of this baseline

- **Blind pairwise comparison and human reference edits:** waived per R0.1 decision 6 (`golden/manifest.json` records `reference_edits.status = "none"`, `ratings.status = "waived"`). There is no editor panel and no human edit to compare against; the 65% win-rate target cannot be evaluated until human reference edits or blind ratings exist.
- **Human tuning effort:** the proxy measures only the generated project history (one deterministic AI plan per clip); it is not real user tuning.
- **LLM cost/latency:** the offline mock planner makes zero model calls. Real-model token cost/latency is wired for `--llm` (`R0.3`) and awaits the nightly pinned-model job (`R2.10`).
- **Media realism:** golden sources are FFmpeg `lavfi` patterns and synthesised tones/noise/music with authored transcripts and synthetic face tracks, so these numbers prove the pipeline, metrics and thresholds are wired — not real-footage ASR, face detection, loudness on real dialogue, or perceptual quality.
- **Render time is preview-scale** (half-size 540p), not final-quality full-resolution renders.
- **`pytest` / CI:** the full suite was verified locally; the GitHub workflows and the new nightly job have not yet run on GitHub from this machine.

## Intent-phrase baseline (R0.4, for reference)

Rules fallback: **587/685 phrases passed (85.69%), 98 failed, 0 errors** (English 560/612, Hinglish 25/35, Hindi 2/38). The 95% target belongs to the LLM-first intent engine in `R2.2`; the existing failure groups are recorded in `eval/intent_suite/README.md`.

## Reviewer calibration bar (for R2.8)

- **Bar:** the Reviewer may drive automatic repair (`auto-improve`) only after its scores correlate with independent blind human ratings on the Reviewer rubric at **quadratic weighted kappa ≥ 0.70**, from **≥ 3 raters** over **≥ 30 edits** (each edit rated blind to version). The bar is recorded as `CALIBRATION_BAR` and enforced by `cutcraft.brain.reviewer.calibration_cleared()`; below it the Reviewer stays advisory only.
- **Current status: `waived` / auto-improve OFF.** Per R0.1 decision 6 there are no human ratings or editor panel available, so no correlation can be computed and the bar is not met. `CALIBRATION_STATUS = "waived"` in `cutcraft/brain/reviewer.py`; the improve loop stays advisory until real ratings clear the bar.
- **Replacement path:** collect owner/internal or later beta ratings (3 blind raters × ≥ 30 edits) and append them to the golden manifest `ratings.items`; drop them into the correlation check for `R2.8`. If no ratings exist, auto-improve stays off and the Reviewer remains an advisory scorecard.

## Targets from plan §1 / §7 (for tracking)

| Plan target | v0.8 baseline now |
|---|---|
| Blind pairwise ≥ 65% for v0.5 edits | not measurable (waived, no human references) |
| Zero mid-word cuts; A/V sync error < 40 ms | met (0 cuts, 0 ms) |
| 500+ phrase instruction suite ≥ 95% | 85.69% with rules fallback (R0.4); LLM-first engine and 95% bar belong to R2.2 |
| Preview/export SSIM ≥ 0.95 on golden frames | tracked by the v3 migration parity tests (`R1.x`), not this baseline |
| Test suite/CI on every commit; nightly LLM evals pinned | suite runs locally (R0.4: 641 passed, 4 xfailed, 2 deselected; determinism 2 passed); CI + nightly offline golden/intent jobs wired, not yet run on GitHub; real-LLM nightlies belong to R2.10 |
| Human tuning effort trending down | proxy recorded at 0 human edits on fresh projects; real tracking starts with beta usage |
