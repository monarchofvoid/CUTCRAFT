# Intent-phrase suite (v0.5 R0.4)

`phrases.jsonl` is a 685-phrase, authored, CC0 fixture for measuring CUTCRAFT's text-to-intent path
offline. It contains **no media, no third-party text and no model output**; phrase texts and
expectations were written for this repository (`rights.id = cc0-authored-intent-suite-v1`).
The suite measures today's deterministic rules fallback (`interpret_create(..., rules_only=True)`
and `interpret_revision(..., provider=None)`), not an LLM. The LLM-first path is tracked
separately by roadmap item R2.2.

## Coverage

- 685 unique ids: 176 `create`, 509 `revise`; languages `en` (612), `hi` (38), `hinglish` (35).
- Required coverage tags on every required category/language: negations, vague taste, word-number /
  `mm:ss` / compound / range / under / about durations, clip / time-range / element / caption-word /
  frame scopes, ordinal / intro-outro / spoken-topic references, unsupported asks, clarification.
- Revise rows use the deterministic `standard4` fixture: four 6 s clips `c0..c3` (0-24 s), with a
  transcript that places "pricing" in `c0` and `c2` and "taxes" in `c1`.
- Expected revise directives come only from the closed `SUPPORTED_CHANGES` vocabulary; every change
  type and every `UNSUPPORTED_KINDS` value appears at least once. Expectations are compared as a
  set (order-independent) including params and resolved scope.

## Row format

```json
{"id":"...", "category":"...", "lang":"en|hi|hinglish", "covers":["..."], "mode":"create|revise",
 "text":"...", "expect":{...}, "tags":[...], "context":{"has_music_asset":false}, "fixture":"standard4"}
```

- `create.expect`: `platform, aspect, language, tone, style, target_duration_s, max_duration_s,
  max_duration_source, captions, music, must_haves, must_nots, opens_with, questions` plus optional
  `assumption_contains` (case-sensitive substrings checked in `spec.assumptions`).
- `revise.expect`: `changes: [{change_type, params?, scope?}]` plus optional `unsupported`,
  `questions`, `assumption_contains`. Each `change_type` must be in `SUPPORTED_CHANGES` and each
  `unsupported` kind in `UNSUPPORTED_KINDS`; `scope` is validated with `ScopeRef`.
- `tags` are optional UI scope tags for revise rows. Intentionally malformed or out-of-range tags
  are allowed in the dataset to test that the resolver warns/ignores them rather than trusting them.
  Note: `element` tags validate but currently resolve to whole-video scope because scope resolution
  works through clips; that limitation is recorded in the expectations and docs.

## Run

```bash
python -m cutcraft eval-intent                       # full suite -> <home>/intent_suite_report.json
python -m cutcraft eval-intent --out report.json --min-pass-rate 0.85
python -m cutcraft eval-intent --category revise_audio --ids <id>...
```

The command runs in well under a second, writes deterministic JSON (`schema:
intent-suite-report-v1`, no timestamps) with per-phrase status/mismatches and pass rates by
category and language, and exits 1 on dataset/eval errors or when the pass rate is below
`--min-pass-rate`.

## Baseline (19 Dec 2026, rules fallback)

**587 / 685 passed (85.69%), 98 failed, 0 errors** - full output is reproducible with
`python -m cutcraft eval-intent`. By language: `en 560/612`, `hinglish 25/35`, `hi 2/38`.
By category: `create_content 37/39`, `create_duration 67/70`, `create_format 47/49`,
`hindi_hinglish 27/73`, `revise_audio 64/78`, `revise_captions 61/67`, `revise_references 30/41`,
`revise_scopes 33/33`, `revise_timing 68/72`, `revise_visual 78/80`, `taste_negation 30/38`,
`unsupported_clarify 45/45`.

The failures are intentional measurement of current fallback gaps, not silently waived:

- **Hindi/Hinglish (46):** the rules are English-only, so Devanagari/Hinglish create parameters,
  revise phrases and unsupported asks mostly fall through to defaults or `q_unclear`.
- **Audio/music/SFX (14):** missing or over-matching triggers (`skip music`, `turn the music down`,
  `raise the volume`, `avoid music`, `play some music`, `turn off the sound effects`); "remove
  clicks/pops" also adds SFX cleanup/placement, and "add a pop sound" also triggers cleanup.
- **References (11):** "first/last N seconds" and "from X to Y" phrases also fire `content.hook` /
  `content.retarget`; spoken-topic matching requires verb + "about" and stops only at sentence end,
  so "where I mention taxes", "where I discuss pricing", "where I cover pricing" and "the part
  about taxes brighter" miss.
- **Negation/clarification (8 + 6 captions):** "don't remove the music/captions", "never use
  captions", "don't highlight ...", "don't make it darker", "bigger but not yellow" and
  "energetic but don't include music" either apply the negated change or lose the positive part;
  "shorter captions" also tightens pacing.
- **Timing/visual (6):** `slow it down`, `ramp it down` (reversed to fast), `loosen the pacing`,
  `improve the opening`; `too warm` becomes a warm look instead of cooling; "add more contrast"
  also triggers retargeting.
- **Create (7):** `a minute and a half` -> 60 s; `9:16` is parsed as a duration (9:16 -> 556 s,
  clamped to 180 + q_duration); `with music and captions` / `must have captions` do not set
  captions; "no more than 20 seconds" / "don't make it longer than 30 seconds" leak into
  `must_nots`; "must cover pricing and taxes" drops "taxes".

The suite is a calibration baseline for R2.2 (LLM-first intent) and later parser fixes; do not
read the pass rate as model quality.
