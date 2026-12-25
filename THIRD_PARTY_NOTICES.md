# Third-party notices and licence register

CUTCRAFT's own source is released under the **MIT License** (`LICENSE`). No third-party source code is copied into
this repository (ideas re-implemented; see `REUSE_AUDIT.md`). Reviewed 2026-12-19 against installed package metadata
and the upstream model licences; re-check at the exact version before any public redistribution.

## Runtime dependencies (pinned in `pyproject.toml`)

| Component | Version | Licence | Notes |
|---|---|---|---|
| FFmpeg / ffprobe | external binary | LGPL-2.1+ or GPL-2.0+/GPL-3.0+ depending on build | Invoked as a separate executable, not bundled. This dev machine's Gyan 9.1 build is `--enable-gpl --enable-version3` (GPL-3.0+); if CUTCRAFT ever bundles FFmpeg, ship the corresponding build/source or use an LGPL build and honour codec licences. |
| PyYAML | 6.0.4 | MIT | |
| FastAPI | 0.165.0 | MIT | |
| Uvicorn | 0.54.0 | BSD-3-Clause | |
| Pydantic | 2.14.4 | MIT | |
| httpx | 0.29.0 | BSD-3-Clause | |
| python-multipart | 0.0.34 | Apache-2.0 | |
| NumPy | 2.5.5 | BSD-3-Clause (bundled components: 0BSD, MIT, Zlib, CC0-1.0) | |

## Optional extras

| Component | Version | Licence | Notes |
|---|---|---|---|
| faster-whisper | 1.2.1 | MIT | ASR extra; pulls MIT CTranslate2 / Apache-2.0 tokenizers etc. per their own metadata. |
| av (PyAV) | 19.0.2 | BSD-3-Clause | ASR extra. |
| PySceneDetect | 0.7.3 | BSD-3-Clause | Scenes extra. |
| OpenCV (`opencv-python-headless` / `opencv-python`) | 4.13.0.92 | Apache-2.0 (OpenCV); wrapper metadata Apache-2.0 | Scenes extra; OpenCV 4.x is Apache-2.0 (not the old BSD-3 releases). |
| pytest | 9.2.0 | MIT | Dev only. |
| Playwright | 1.66.0 | Apache-2.0 | UI tests only; Chromium downloaded separately by `playwright install`, not bundled. |
| pyannote.audio | ≥3.1 (optional `diarise` extra) | MIT (code) | Optional diarisation (P3.4); only used when `CUTCRAFT_HF_TOKEN` is set. |
| Remotion (`remotion`, `@remotion/cli`) | 4.x (`cutcraft/remotion/`) | Remotion licence — free for individuals and organisations up to 3 people; a company licence is required beyond that (see remotion.dev/licensing) | Caption/title overlay rendering (P5.5) behind `CUTCRAFT_CAPTIONS`; not bundled into distributed builds — installed on demand in notebooks. Headless Chromium is downloaded by Remotion at first render. |
| React / React DOM | 18.3.x | MIT | Remotion compositions only. |
| pyannote speaker-diarization models | gated HF downloads | CC-BY-4.0 (weights) | Not bundled; fetched at runtime from Hugging Face after the user accepts the model terms and supplies a token. Attribution: pyannote team / Hervé Bredin et al. |
| setuptools | 82.0.0 | MIT | Build backend only. |

## Models and assets

| Asset | Source | Licence | Decision |
|---|---|---|---|
| Whisper weights (`small` default, `large-v3` on GPU) | `Systran/faster-whisper-*` (converted from OpenAI Whisper) | MIT (model card; verify the exact revision before redistribution) | Not bundled; fetched by faster-whisper at runtime. |
| YuNet face model (`face_detection_yunet_2023mar.onnx`) | OpenCV Zoo, pinned URL + SHA-256 in `cutcraft/media/face_model.py` | MIT (model `LICENSE`, Shiqi Yu 2020; verified 2026-12-19) | Optional auto-fetch only when `CUTCRAFT_FACE_MODEL=auto`; not bundled. |
| Built-in SFX and demo music/sample | Generated at runtime by FFmpeg `lavfi` filters (`cutcraft/sfx.py`, `demo.py`) | none needed (synthesised) | No audio assets bundled. |
| Golden evaluation fixture (`golden/manifest.json`) | Authored for CUTCRAFT R0.3; clips generated at runtime by `cutcraft/eval/golden.py` from FFmpeg `lavfi` | CC0-1.0 (fixture text/specs; FFmpeg is only the generator) | No media binaries bundled; manifest records `rights.id = cc0-synthetic-v1`, cleared, no third-party media. |
| Intent phrase suite (`eval/intent_suite/phrases.jsonl`) | Authored for CUTCRAFT R0.4; 500+ short instruction phrases and expected directives | CC0-1.0 (applies to every phrase and expectation line; `rights.id = cc0-authored-intent-suite-v1`) | No media, no third-party text, no model output; purely textual fixture. |
| Fonts | System fonts via ASS (`Arial` default); no font files bundled | system/OS font licence | Do not bundle fonts without recording an OFL/Apache-cleared file here. Devanagari coverage relies on a system font (e.g. Noto Sans Devanagari, OFL-1.1 if installed). |
| User media / music / SFX | uploaded by the user | user's responsibility | The `license_ok` gate only checks that placed sounds are built-in or user-supplied; it does not clear user uploads. |

## Reference repositories (ideas only, no code copied)

See `REUSE_AUDIT.md`: AutoClip, TranscriptCut, MakeMyClip, Cutroom (MIT), HyperFrames (Apache-2.0), WeftCut/OpenVids/Diffusion Studio (MIT/Apache/MPL), and copyleft VideoHighlighter/AgentShot/Kinewright (design ideas only, no code). Ultralytics/YOLO (AGPL) and other GPL/AGPL/non-commercial assets are excluded.

## Open items

- Confirm the project's MIT licence with the owner before any public release (`LICENSE` is the default matching the reference licences).
- Generate an SBOM and re-audit transitive wheels and the FFmpeg build before shipping binaries.
