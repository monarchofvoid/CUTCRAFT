# Decisions — CutCraft v1.0 upgrade (planv1.0.md)

Owner answers recorded 2026-12-25 via questions, plus decisions derived from them.
The plan's Stage A gate ("no code until approved") is satisfied by the owner's
instruction to proceed phase-by-phase in this session; Stage A outputs still come
first (`docs/ANALYSIS.md`, `docs/PROGRESS.md`) and every phase below is verified
before moving on. Anything the owner later overrides should be appended here.

## Owner answers (questionnaire, 2026-12-25)

| # | Question | Answer | Consequence |
|---|---|---|---|
| 1 | Notebook targets: Kaggle (2×T4) + Colab (1×T4) in one notebook, or Kaggle only? | **One notebook, Kaggle + Colab auto-detect** | `notebooks/cutcraft_gpu.ipynb` replaces the Kaggle-only file; detects 1 vs 2 GPUs and assigns Whisper/Ollama; local-PC launch path untouched |
| 2 | Notebook LLM strategy (plan §3 says cloud Gemini first; launcher downloads Ollama) | **Both: cloud keys optional, Ollama fallback** | Plan P2.2/P2.4 implemented as Gemini + OpenRouter *presets* over the existing OpenAI-compatible provider (both vendors expose that API), a persisted per-provider/day usage ledger, quota/timeout fallback chain, and an input-hash response cache. No key ⇒ fully offline Ollama. |
| 3 | Captions/titles renderer: Remotion (plan §3) or current ASS? | **Adopt Remotion now** | P5.5: Remotion renders caption/title overlays (transparent clip) composited by FFmpeg, selected by `CUTCRAFT_CAPTIONS=remotion`; ASS remains the automatic fallback when Remotion/Node/Chromium is unavailable — nothing breaks locally by default. |
| 4 | pyannote diarisation (P3.4, needs HF token + CC-BY licence) | **Add optional pyannote, token via env** | Implemented behind `CUTCRAFT_HF_TOKEN`; unset token ⇒ current energy-VAD diarisation, unchanged behaviour. Licence noted in `THIRD_PARTY_NOTICES.md` when installed. |

## Derived decisions

- **Local model:** plan §3 names Ollama `qwen3.5:4b` (text+vision). The launcher
  keeps a configurable default (`qwen3:8b`, the currently verified tag) and tries
  the plan model first in the notebook when `CUTCRAFT_LLM_MODEL` is unset by the
  user, falling back cleanly — recorded here because tag availability varies by
  registry mirror; benchmark to confirm after first notebook run.
- **P3.3 WhisperX deferred:** faster-whisper already yields word timestamps and the
  transcriber aligns edges with energy-VAD; WhisperX would add a second torch
  stack for marginal timing gains. Revisit only if Phase 7 quality data demands it.
- **P5.3 J/L audio-lead cuts deferred:** pacing/punch-ins exist; true J/L (audio
  leading picture across a cut) is a fine-cutter feature not in v1.0 scope.
  Marked `deferred` in PROGRESS.md rather than claimed.
- **Phase 7 blocked on owner:** 20–30 raw videos + human edits are an owner task;
  nothing else in v1.0 waits on it.
- **Notebook UI serving:** the notebook builds the Vue UI (`npm run build` → `ui/dist`)
  because the backend prefers the built app; the pip-installed file set does not
  include `dist` (gitignored). If Node is unavailable the studio cell must fail
  loudly with instructions instead of serving the unbuildable source entry.
- **GPU sharing on 1×T4 (Colab):** Whisper (`large-v3` → consider `small`/`medium`
  on request) and Ollama share the single GPU; the job runner already serialises
  heavy stages, so contention is time-slicing, not OOM by design. Launcher keeps
  Whisper on GPU 0 and puts Ollama on the *last* GPU (GPU 1 on Kaggle, GPU 0 on Colab).
- **Local PC is the control:** every notebook/gateway change must keep
  `cutcraft doctor && cutcraft serve` + the 742-test suite green before commit.
- **Remotion gating (P5.5, owner chose "adopt now"):** Remotion renders a
  transparent VP9 overlay (alpha requires `--codec=vp9 --pixel-format=yuva420p
  --image-format=png` and FFmpeg's `libvpx-vp9` decoder — the native VP9 decoder
  drops WebM alpha). Default stays `CUTCRAFT_CAPTIONS=ass` so the local PC path
  is byte-unchanged; the GPU notebook's NB5 cell opts into Remotion, and every
  failure falls back to ASS automatically. Model default stays `qwen3:8b` until
  the 4b plan model is benchmarked on the notebook (see above).
