# REUSE_AUDIT

Method: shallow-cloned and read the source of the five permissively licensed references on 2026-11-28; the rest were **not** inspected hands-on (only the plan's descriptions). No third-party source code is copied into CUTCRAFT: ideas were re-implemented. Re-verify licences at the exact commit before any redistribution.

| Repo @ commit | Licence | Read | What CUTCRAFT took (re-implemented) | Where |
|---|---|---|---|---|
| AutoClip `5d0eac3` | MIT | pipeline/highlights, boundaries, captions, reframe/croppath | overlapping windows idea; sentence-snap -> duration clamp -> **silence-aligned cut blade**; ASS per-word highlight (one event per word); crop-path-as-ffmpeg-expression idea | `analysis/candidates.py`, `render/captions_ass.py` |
| TranscriptCut `83d87c8` | MIT | timeline/cuts, program.ts, plan.ts | three clocks (source / edited / program); AI picks text, **code computes timestamps** | `core/timebase.py`, `brain/planner.py` |
| MakeMyClip editor `e090b42` | MIT | timeline/ops.ts, captions.ts, shorts.ts, mcp | typed op vocabulary, undo, silence removal, caption grouping + platform safe zones (bottom 22%, sides 8%) | `core/ops.py`, `render/captions_ass.py` |
| Cutroom `00bcb33` | MIT | pipeline layout only | face/active-speaker framing **deferred** (see docs/STATUS.md) | - |
| HyperFrames `7ee29db` | Apache-2.0 | layout only | optional animated-graphics renderer **deferred**; FFmpeg/ASS used | - |
| WeftCut, OpenVids, Diffusion Studio | MIT / Apache / MPL | not cloned | shared human+AI op system, checkpoints, render QA - as described in the plan | `core/ops.py`, `qc/` |
| VideoHighlighter (AGPL), AgentShot (GPL), Kinewright (GPL) | copyleft | not cloned | **design ideas only** (explainable score breakdown, frame-anchored revisions); no code | `analysis/candidates.py` |

New in CUTCRAFT (not in any reference): the shared registry with **AI-lock** semantics; story selection that can only choose from measured candidates; snapshot-based undo/redo/checkpoints for both actors; hybrid Kaggle job contract with checksum + schema validation; blur-fit framing; one codebase for PC and Kaggle.

Licence watch-list: FFmpeg build flags (LGPL vs GPL), Whisper/Qwen/pyannote model weights, fonts, music. Ultralytics/YOLO deliberately not used (AGPL).
