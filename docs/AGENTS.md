# Agents (generated - do not edit; run `python docs/gen_agents_doc.py`)

17 agents, 41 tools, 36 edit operations, 98 gates.

Every agent is a folder: `agent.yaml` (charter + belt + gates), `skill.md` (instructions, data not code), `rules.yaml` (thresholds), `gates.py`, `impl.py`.
Gates marked *advisory* warn but never block. An agent may only call tools and ops listed in its manifest; anything else is refused at run time.

## Assembler (`assembler` v0.2.0, skill v2)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** yes
- **Tools:** `get_faces`, `get_speakers`, `get_multicam`
- **Ops it may use:** `split_clip`, `set_clip_source`
- **Fallback:** none
- **Timeout:** 300 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `multicam_synced` | blocking | |
| `angle_switches_on_turns` | blocking | |
| `min_shot_length` | blocking | |

Rules: `min_sync_confidence: 0.6`, `switch_tolerance_ms: 300`, `min_shot_ms: 1200`, `wide_shot_every_ms: 15000`, `wide_shot_ms: 1200`, `breath_snap_ms: 150`, `speaker_cover: 0.6`, `speaker_exclude_cover: 0.4`, `min_reaction_ms: 400`

> Cuts between synced camera angles on the speaker's turn, now including intra-clip splits at turn boundaries: keeps each shot at or above min_shot_ms, snaps switches onto nearby measured breath edges, and inserts a wide-shot reset every wide_shot_every_ms when a camera sees two or more faces. Audio is aligned by log-energy cross-correlation; the camera that shows a speaker is read from one face track covering that speaker's turns. A wide two-shot is reserved for resets, never used as a speaker switch; reaction shots are not built yet.

## Audio Analyst (`audio_analyst` v0.3.0, skill v3)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** no
- **Tools:** `analyse_audio`, `loudness_measure`, `get_silences`, `detect_beats`, `get_beat_grid`
- **Ops it may use:** none (read-only)
- **Fallback:** none
- **Timeout:** 900 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `silence_map_ok` | blocking | |
| `energy_track_ok` | blocking | |
| `loudness_report_valid` | blocking | |
| `audio_classification_valid` | blocking | |
| `audio_events_valid` | blocking | |
| `beat_grid_valid` | advisory | |
| `music_sections_valid` | advisory | |

Rules: `energy_hop_ms: 100`, `energy_length_slack: 3`, `quiet_source_db: -45`, `min_mean_confidence: 0.5`, `max_event_share: 0.25`, `bpm_min: 40`, `bpm_max: 220`, `min_section_ms: 4000`, `section_slack_ms: 500`

> Measured silence map, energy track, waveform, EBU R128 loudness (integrated LUFS, true peak, LRA), beat grid with accent meter, downbeats and level-based sections, heuristic speech/music/noise/silence classification per 1 s window and breath/lip-smack/laughter/emphasis candidates on footage.

## Caption & Typography Editor (`captioner` v0.2.0, skill v2)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** yes
- **Tools:** `get_transcript`
- **Ops it may use:** `set_caption_style`, `edit_caption_word`, `add_caption_item`
- **Fallback:** none
- **Timeout:** 120 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `placeholder_handled` | blocking | |
| `caption_coverage` | blocking | |
| `readability_ok` | advisory | |
| `safe_area_ok` | blocking | |
| `font_glyph_coverage_ok` | advisory | |
| `locked_regions_untouched` | blocking | |

Rules: `max_cps: 20`, `min_group_ms: 500`, `safe_bottom_portrait: 0.22`, `safe_top_portrait: 0.12`, `safe_bottom_landscape: 0.08`, `safe_top_landscape: 0.06`, `safe_side: 0.08`, `text_block_lines: 2`, `min_px: 40`, `default_max_words: 6`, `size_step_factor: 1.2`

> Decides on/off, applies style directives (size steps, colours, preset, position, words per caption), corrects caption text without touching audio, and repairs readability. Style by content tone and translation arrive later.

## Colorist (`colorist` v0.2.0, skill v2)

- **Kind:** hybrid | **Resource class:** llm | **Edits the plan:** yes
- **Tools:** `get_colour`, `measure_colour`, `color_scopes`
- **Ops it may use:** `set_color`
- **Fallback:** none
- **Timeout:** 120 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `color_scopes_valid` | blocking | |
| `shots_matched` | advisory | |
| `skin_tone_in_range` | advisory | |
| `exposure_in_range` | advisory | |
| `product_color_preserved` | advisory | |
| `legal_range_ok` | blocking | |
| `locked_regions_untouched` | blocking | |

Rules: `match_delta_e: 18.0`, `product_delta_e: 10.0`, `exposure_min: 0.12`, `exposure_max: 0.88`, `skin_hue: [5, 50]`, `skin_sat_max: 0.65`, `skin_value: [0.15, 0.98]`, `target_luma: 0.5`, `target_tolerance: 0.1`, `brightness_step: 0.5`, `max_brightness_step: 0.18`, `temperature_step: 0.5`, `max_temperature_step: 0.25`, `flat_saturation: 0.1`, `saturated_cap: 0.6`, `saturation_step: 0.12`, `min_change: 0.02`, `look_intensity: 0.8`

> Corrects exposure and cast toward a common neutral target, then applies a look at limited intensity. Scopes (luma histogram, vectorscope chroma mean/radius/spread and hue distribution, clipped highlight/shadow shares) are measured per shot and validated by a gate. Shot matching uses full-frame colour means, so genuinely different content can still differ; skin protection only exists when a real face detector ran. Look intensity is the LUT-intensity analogue (no .cube files are bundled).

## Dialogue Engineer (`dialogue_engineer` v0.2.0, skill v2)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** yes
- **Tools:** `measure_dialogue`
- **Ops it may use:** `set_audio_chain`, `set_clip_gain`
- **Fallback:** none
- **Timeout:** 300 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `noise_floor_improved` | blocking | |
| `no_over_processing` | blocking | |
| `speaker_levels_matched` | blocking | |
| `no_clipping_introduced` | blocking | |
| `no_spectral_artefacts` | blocking | |
| `locked_regions_untouched` | blocking | |

Rules: `hum_prominence_db: 8`, `hiss_db: -15`, `rumble_db: 6`, `click_count: 8`, `clean_floor_db: -55`, `min_improvement_db: 2.0`, `tolerance_db: 0.5`, `max_steps: 5`, `max_intelligibility_drop_db: 1.5`, `max_speech_drop_db: 6.0`, `max_gain_db: 6.0`, `min_gain_step_db: 1.0`, `level_spread_db: 3.0`, `peak_ceiling_db: -0.5`, `spectral_flatness_delta: 0.15`

> Problem-driven FFmpeg chains in the plan's order (cleanup -> EQ -> compression -> de-ess), measured on the 16 kHz derivative before and after. Dereverb, learned denoisers and per-speaker (rather than per-clip) level matching are now built.

## Fine Cutter (`fine_cutter` v0.4.0, skill v4)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** yes
- **Tools:** none
- **Ops it may use:** `tighten_silences`, `edit_transcript_range`, `trim_clip`, `delete_clip`, `set_transition`, `set_crop`, `ripple_delete`, `roll_edit`, `slip_clip`, `slide_clip`
- **Fallback:** none
- **Timeout:** 180 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `no_cut_inside_word` | blocking | |
| `min_clip_length` | blocking | |
| `dead_air_bounded` | blocking | |
| `meaning_preserved` | blocking | |
| `not_over_trimmed` | blocking | |
| `hook_clip_kept` | blocking | |
| `locked_regions_untouched` | blocking | |
| `beat_aligned_cuts` | blocking | |
| `jump_cuts_disguised` | blocking | |
| `no_clicks_at_cuts` | blocking | |
| `turn_pauses_natural` | advisory | |

Rules: `profiles: {'punchy': {'max_gap_ms': 300, 'keep_ms': 80}, 'balanced': {'max_gap_ms': 450, 'keep_ms': 120}, 'calm': {'max_gap_ms': 700, 'keep_ms': 200}}`, `snappy_override: {'max_gap_ms': 280, 'keep_ms': 70}`, `filler_words: ['um', 'umm', 'uh', 'uhh', 'uhm', 'er', 'erm', 'hmm', 'mm', 'mmm', 'ah', 'aah', 'eh', 'अं', 'उम']`, `filler_max_ms: 900`, `filler_max_share: 0.15`, `min_clip_ms: 300`, `dead_air_gate_ms: 1500`, `max_shrink_share: 0.6`, `loosen_tail_ms: 300`, `loosen_head_ms: 180`, `fit_floor_share: 0.6`, `beat_snap_ms: 80`, `beat_alignment_ms: 40`, `turn_keep_ms: 220`, `min_turn_pause_ms: 300`, `jump_cut_min_gap_ms: 120`, `punch_in_zoom: 1.08`, `zero_crossing_window_ms: 15`

> Pacing and cleanliness: removes dead air and clear filler words, removes measured breath/lip-smack events from the transcript, fits a duration, applies transitions, moves hard cuts onto the measured beat inside silence (snapped to audio zero crossings to avoid clicks), keeps a natural pause at a measured speaker change, and hides jump cuts it creates or touches with alternating punch-in zoom (preserving custom framing and locked clips). Every edit is simulated first; edges never land inside a word; locked clips are skipped. Not in this version: J/L audio-lead cuts, beat-synced transitions, SFX placement.

## Framer (`framer` v0.4.0, skill v4)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** yes
- **Tools:** `get_faces`, `get_speakers`, `estimate_shake`, `get_shots`
- **Ops it may use:** `set_crop_path`, `set_crop`, `split_clip`
- **Fallback:** none
- **Timeout:** 180 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `subject_in_frame` | blocking | |
| `active_speaker_framed` | blocking | |
| `framing_smooth` | blocking | |
| `emphasis_punch_ins` | blocking | |
| `locked_regions_untouched` | blocking | |

Rules: `key_interval_ms: 400`, `max_pan_per_s: 0.45`, `max_jerk_per_s2: 5.0`, `min_subject_share: 0.98`, `safe_margin: 0.04`, `headroom: 0.18`, `lead_room: 0.12`, `lead_room_vmax: 0.15`, `zoom_step: 1.15`, `max_zoom: 2.5`, `min_track_boxes: 2`, `speaker_cover: 0.6`, `speaker_exclude_cover: 0.4`, `shake_threshold: 0.02`, `stable_dead_zone: 0.01`, `one_euro_min_cutoff: 1.2`, `one_euro_beta: 0.02`, `one_euro_d_cutoff: 1.0`, `motion_min_cutoff: 0.8`, `stable_min_cutoff: 0.08`, `multi_sync_ms: 600`, `emphasis_zoom: 1.25`, `emphasis_min_ms: 300`, `min_punch_piece_ms: 400`, `max_emphasis_punch_ins: 3`, `emphasis_min_overlap: 0.5`, `saliency_min_strength: 0.1`, `saliency_box_share: 0.35`

> Follows the clip's measured speaker when one face track can be tied to that speaker, else a wide two-person shot when both faces fit inside the safe area, else the largest subject. The crop path uses One-Euro smoothing with headroom/lead-room offsets, keeps faces inside the 4% safe area, resets at scene cuts and is bounded in pan speed and jerk. When the measured shot motion is high, the virtual camera is stabilised with a lower One-Euro cutoff and a dead zone (crop only: no pixel warping). An emphasis request splits the clip around measured audio emphasis spans (word-boundary snapped) and punches the middle piece in. A static two-shot where both faces are always visible and do not fit a wide crop still needs visual speaker detection for angle choice: the framer keeps the dominant subject and says the mapping was ambiguous.

## Graphics Designer (`graphics_designer` v0.2.0, skill v2)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** yes
- **Tools:** `get_brand`
- **Ops it may use:** `add_overlay`, `add_graphic`
- **Fallback:** none
- **Timeout:** 120 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `text_size_legible` | blocking | |
| `min_dwell_ms` | blocking | |
| `no_collision` | blocking | |
| `contrast_ok` | blocking | |
| `brand_conformance` | blocking | |
| `safe_zones_all_aspects` | blocking | |
| `locked_regions_untouched` | blocking | |

Rules: `title_min_px: 64`, `lower_third_min_px: 40`, `min_dwell_ms: 1200`, `ms_per_word: 250`, `dwell_pad_ms: 500`, `contrast_min: 4.5`, `animation: pop`, `animation_ms: 300`, `default_start_ms: 300`, `max_overlays: 6`, `caption_zones: {'top': [0.08, 0.16], 'center': [0.4, 0.6], 'bottom': [0.8, 0.9]}`, `caption_zones_9_16: {'top': [0.1, 0.22], 'center': [0.42, 0.58], 'bottom': [0.72, 1.0]}`, `caption_zones_1_1: {'top': [0.1, 0.2], 'center': [0.45, 0.55], 'bottom': [0.8, 0.9]}`, `caption_zones_16_9: {'top': [0.08, 0.16], 'center': [0.4, 0.6], 'bottom': [0.8, 0.9]}`, `overlay_zones: {'top': [0.06, 0.2], 'center': [0.42, 0.58], 'bottom': [0.58, 0.7]}`, `positions: {'title': ['top', 'center', 'bottom'], 'lower_third': ['bottom', 'top', 'center'], 'callout': ['top', 'center', 'bottom'], 'progress_bar': ['bottom', 'top', 'center'], 'logo': ['top', 'center', 'bottom'], 'sticker': ['center', 'top', 'bottom'], 'end_card': ['center', 'bottom', 'top']}`

> Adds titled text overlays (title, lower third) and template graphics (callout, progress_bar, logo, sticker, end_card) using the project brand kit, picks a position that avoids the caption zone and measured faces, and animates through the ASS renderer (fade/pop). Safe-zone checks run at 9:16, 1:1 and 16:9 aspect ratios.

## Intake & Technical Inspector (`intake` v0.1.0, skill v1)

- **Kind:** deterministic | **Resource class:** cpu_heavy | **Edits the plan:** no
- **Tools:** `probe_asset`, `verify_integrity`, `derive_media`
- **Ops it may use:** none (read-only)
- **Fallback:** none
- **Timeout:** 1800 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `probe_complete` | blocking | |
| `proxy_ok` | blocking | |
| `integrity_ok` | blocking | |
| `vfr_handled` | blocking | |
| `orientation_ok` | blocking | |
| `hdr_handled` | blocking | |

Rules: `proxy_tolerance_ms: 80`, `orientation_aspect_tolerance: 0.02`, `warn_short_side_px: 540`, `common_sample_rates: [44100, 48000, 32000, 22050, 16000]`, `warn_av_offset_ms: 50`

## Mixer & Mastering (`mixer` v0.3.0, skill v3)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** yes
- **Tools:** none
- **Ops it may use:** `set_audio_mix`
- **Fallback:** none
- **Timeout:** 120 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `loudness_target_in_range` | blocking | |
| `music_asset_valid` | blocking | |
| `ducking_when_music` | advisory | |
| `dialogue_priority` | blocking | |
| `correction_bounded` | blocking | |
| `locked_regions_untouched` | blocking | |

Rules: `platform_lufs: -14`, `lufs_min: -23`, `lufs_max: -9`, `max_music_gain_db: -12`, `music_step_db: 3`, `dialogue_step_db: 2`, `max_correction_db: 3`, `true_peak_margin_db: 0.3`, `min_correction_db: 0.2`, `platform_lufs_map: {'shorts': -14, 'reels': -14, 'tiktok': -14, 'long_form': -20}`, `duck_depth_db: -10`, `duck_attack_ms: 50`, `duck_release_ms: 200`

> Sets the music bed and loudness target, applies music/voice level requests, and corrects loudness from what QA actually measured on the render (target compensation within +/-3 dB, true-peak aware). The renderer masters in two passes (measured linear loudnorm + true-peak limiter; silent audio skips loudnorm) and QA requires the rendered file within 0.5 LU of -14 LUFS and true peak <= -1 dBTP. Voice cleanup (noise, de-ess) arrives with the Dialogue Engineer.

## Motion Editor (`motion_editor` v0.1.0, skill v1)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** yes
- **Tools:** none
- **Ops it may use:** `set_speed`, `set_speed_ramp`, `set_keyframe`, `set_transform`
- **Fallback:** none
- **Timeout:** 120 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `speed_within_limits` | blocking | |
| `ramp_bounded` | blocking | |
| `transition_budget` | advisory | |
| `locked_regions_untouched` | blocking | |

Rules: `min_speed: 0.5`, `max_speed: 2.0`, `slow_factor: 0.5`, `fast_factor: 2.0`, `max_ramp_ratio: 2.0`, `min_segment_ms: 250`, `transitions_per_30s: 3`

> Speed changes and stepped speed ramps (a clip split in two, each half at its own speed). The renderer already applies speed to picture and audio together, so A/V stays in sync. No interpolation is used, so a very slow clip can look choppy; smooth ramps and freeze frames are not built.

## Quality Inspector (`qa` v0.2.0, skill v2)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** no
- **Tools:** `run_qa_suite`
- **Ops it may use:** none (read-only)
- **Fallback:** none
- **Timeout:** 1200 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `qa_completed` | blocking | |
| `qa_requirements_evaluated` | blocking | |
| `qa_verdict_consistent` | blocking | |

Rules: `verdict_map: {'passed': 'passed', 'passed_with_warnings': 'passed_with_warnings', 'failed': 'failed'}`

> Independent of every editing agent. Verifies the Requirements Ledger, runs objective technical QC, and (for re-edits) guards against regressions outside the changed scope. The verdict is computed by code.

## Render Engineer (`renderer` v0.4.0, skill v4)

- **Kind:** deterministic | **Resource class:** cpu_heavy | **Edits the plan:** no
- **Tools:** `render_video`, `probe_output`, `decode_check`, `thumbnail_pick`, `export_timeline`
- **Ops it may use:** none (read-only)
- **Fallback:** none
- **Timeout:** 7200 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `output_probe_matches_profile` | blocking | |
| `duration_matches_plan` | blocking | |
| `av_sync_ok` | blocking | |
| `deterministic_hash` | advisory | |
| `playback_complete` | blocking | |
| `thumbnail_cover_valid` | blocking | |
| `timeline_export_valid` | blocking | |

Rules: `duration_tolerance_ms: 80`, `av_sync_tolerance_ms: 60`

## Sound Designer (`sound_designer` v0.1.0, skill v1)

- **Kind:** deterministic | **Resource class:** light | **Edits the plan:** yes
- **Tools:** `make_sfx`, `detect_beats`
- **Ops it may use:** `add_sound`, `update_sound`, `remove_sound`, `set_audio_mix`
- **Fallback:** none
- **Timeout:** 180 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `music_fits_duration` | blocking | |
| `sfx_density_ok` | blocking | |
| `license_ok` | blocking | |
| `beat_aligned_hits` | advisory | |
| `sfx_no_speech_mask` | blocking | |
| `music_mood_match` | blocking | |
| `locked_regions_untouched` | blocking | |

Rules: `sfx_min_gap_ms: 2000`, `sfx_max_count: 8`, `sfx_gain_db: -8.0`, `beat_tolerance_ms: 40`, `bpm_min: 40`, `bpm_max: 220`, `riser_lead_ms: 1600`, `beat_snap_max_ms: 400`, `music_fade_in_ms: 400`, `min_fade_out_ms: 100`

> Opt-in sound design: built-in synthesised hits (never fetched, so licensing is unambiguous) placed on hard cuts and the payoff, snapped to the music's measured beat grid. Section-aware music drops gain during hook sections; multiple music cues supported. Music bed's section start and fade-in are set when the track covers the edit. There is no crossfade at a loop point and no ambience layer; ducking stays with the mixer.

## Story Editor (`story_editor` v0.3.0, skill v3)

- **Kind:** hybrid | **Resource class:** llm | **Edits the plan:** yes
- **Tools:** `plan_story`, `list_candidates`, `get_transcript`, `embed_text`
- **Ops it may use:** `init_plan`, `add_clip`, `delete_clip`, `move_clip`, `set_title`, `add_track`, `move_item`, `add_marker`
- **Fallback:** deterministic_selection
- **Timeout:** 900 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `hook_present` | blocking | |
| `duration_within_budget` | blocking | |
| `no_mid_sentence_start_or_end` | blocking | |
| `all_selected_ids_valid` | blocking | |
| `embedding_index_valid` | blocking | |
| `locked_regions_untouched` | blocking | |

Rules: `hook_start_max_ms: 1500`, `duration_tolerance_floor_ms: 5000`, `duration_tolerance_share: 0.35`, `sentence_pause_ms: 700`, `weak_hook_score: 0.31`, `embed_topic_cosine: 0.45`, `embed_near_duplicate_cosine: 0.82`

> The model only chooses candidate ids and roles. Every timestamp comes from measured analysis; code builds the clips. Candidate moments are embedded when an embedding provider is reachable (provider 'none' offline): topic clusters and near-duplicate pairs are measured and recorded, not yet used to re-rank the model's choice.

## Speech & Language Analyst (`transcriber` v0.3.0, skill v3)

- **Kind:** hybrid | **Resource class:** gpu | **Edits the plan:** no
- **Tools:** `transcribe`, `align_words`, `diarize`, `get_transcript`, `get_silences`, `get_speakers`
- **Ops it may use:** none (read-only)
- **Fallback:** placeholder_transcript
- **Timeout:** 3600 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `coverage` | blocking | |
| `word_timing_sane` | blocking | |
| `language_assigned` | blocking | |
| `speaker_labels_consistent` | blocking | |
| `confidence_report` | advisory | |
| `word_edges_aligned` | blocking | |
| `vocabulary_report_valid` | blocking | |
| `language_mix_valid` | blocking | |

Rules: `coverage_min: 0.98`, `min_speech_region_ms: 500`, `max_word_ms: 3000`, `max_overlap_ms: 40`, `low_confidence: 0.5`, `max_low_confidence_share: 0.15`, `max_speakers: 4`, `max_edge_error_ms: 30`, `max_vocab_terms: 32`, `max_term_chars: 40`

> Word-timed ASR + imported transcripts, with measured speaker turns, per-word speaker labels, energy-VAD word-edge alignment, custom vocabulary hints from the brief keywords and brand kit (reported as exact matches and near misses, never rewritten) and rule-based word-level language mix with code-switch spans (script + Roman-Hindi lexicon; never rewrites words). Acoustic forced alignment and stronger diarisation are still open Phase 3 items.

## Visual & Scene Analyst (`visual_analyst` v0.8.0, skill v8)

- **Kind:** hybrid | **Resource class:** cpu_heavy | **Edits the plan:** no
- **Tools:** `detect_scenes`, `get_scenes`, `detect_faces`, `get_faces`, `measure_shots`, `get_shots`, `vlm_describe`, `ocr_frames`, `active_speaker`
- **Ops it may use:** none (read-only)
- **Fallback:** none
- **Timeout:** 1800 s

| Gate | Severity | Threshold (rules.yaml) |
|---|---|---|
| `scene_index_ok` | blocking | |
| `face_index_ok` | blocking | |
| `shot_labels_assigned` | blocking | |
| `quality_scores_present` | blocking | |
| `saliency_scores_present` | blocking | |
| `shot_captions_valid` | blocking | |
| `ocr_frames_valid` | blocking | |
| `active_speaker_valid` | blocking | |

Rules: `contiguity_slack_ms: 50`, `min_keyframe_share: 0.9`, `min_track_samples: 2`, `min_shot_label_share: 0.95`, `max_caption_chars: 280`, `max_ocr_chars: 300`, `min_active_speaker_corr: 0.25`

> Shot boundaries, subject/face tracks (YuNet from CUTCRAFT_FACE_MODEL or auto-fetched and checksum-verified when set to 'auto', else a coarse motion fallback), per-shot label + quality and spectral-residual saliency scores (sharpness, exposure, motion, noise, salient centre/strength/area) measured from grey frames, a cached vision-model caption and on-screen text read per shot keyframe when a vision provider is configured (provider 'none' with a note offline), and visual active-speaker detection (mouth-region motion correlated with audio per diarised turn, needs YuNet face tracks; provider 'none' with a note otherwise). Shot types need a real face detector; the motion fallback reports 'unknown' instead of guessing. Landmarks and blink flags are still open Phase 3 items.

## Tools

| Tool | Family | Cost | Description |
|---|---|---|---|
| `derive_media` | media | cpu:high, gpu:none, io:high | Proxy (720p), thumbnail and 16 kHz audio for one asset; cached by content. |
| `probe_asset` | media | cpu:low, gpu:none, io:low | Technical facts about an asset: variable frame rate, sample rate, codec, display size. |
| `verify_integrity` | media | cpu:medium, gpu:none, io:high | Decode the first and last seconds of the source and report errors. |
| `analyse_audio` | media | cpu:medium, gpu:none, io:low | Silence map, energy track, waveform, speech/music/noise/silence classification and breath/lip-smack/laughter/emphasis candidates for one asset. |
| `measure_dialogue` | analysis | cpu:medium, gpu:none, io:low | Measured dialogue problems (noise floor, hum, hiss, rumble, clicks, speech level), optionally through a cleanup chain. |
| `make_sfx` | media | cpu:light, gpu:none, io:low | Materialise a built-in synthesised sound effect into the project (idempotent). |
| `loudness_measure` | analysis | cpu:light, gpu:none, io:low | Measured EBU R128 loudness for an asset: integrated LUFS, true peak dBTP and loudness range, cached (provider 'none' with a note when there is no audio). |
| `detect_beats` | media | cpu:medium, gpu:none, io:low | Beat grid (BPM, beat times, meter, downbeats, energy sections) for a music asset, cached. |
| `detect_scenes` | media | cpu:high, gpu:none, io:low | Shot boundaries and keyframes for one asset. |
| `detect_faces` | media | cpu:high, gpu:none, io:low | Face/subject tracks for one asset (YuNet from CUTCRAFT_FACE_MODEL path, or auto-fetched/verified with 'auto', else a motion-centroid fallback); reports the model resolution. |
| `measure_shots` | media | cpu:medium, gpu:none, io:low | Per-shot label (close_up/medium/wide/b_roll) and quality scores (sharpness, exposure, motion, noise), cached. |
| `vlm_describe` | model | cpu:low, gpu:none, io:low | Vision-model caption per shot from its keyframe (cached by provider and keyframe hash; provider 'none' when no vision model is configured). |
| `ocr_frames` | model | cpu:low, gpu:none, io:low | On-screen text per shot read by the vision provider from its keyframe (cached by provider and keyframe hash; empty text = none seen; provider 'none' offline). |
| `embed_text` | model | cpu:low, gpu:none, io:low | Embed text with an OpenAI-compatible embedding model; L2-normalised vectors cached by provider, model and text (provider 'none' with a note offline). |
| `measure_colour` | media | cpu:medium, gpu:none, io:low | Per-shot colour means (sRGB, luma, saturation), a skin sample when a face detector ran and cached scopes. |
| `color_scopes` | analysis | cpu:medium, gpu:none, io:low | Per-shot luma histogram (16 bins), vectorscope chroma mean/radius/spread, hue histogram (12 bins) and clipped highlight/shadow shares, cached. |
| `active_speaker` | media | cpu:high, gpu:none, io:low | Visual active speaker per diarised turn: mouth-region motion correlated with the audio envelope and matched to YuNet face tracks (provider 'none' when no face model or no turns). |
| `transcribe` | model | cpu:high, gpu:optional, io:low | Word-timed transcript (faster-whisper, imported sidecar, or placeholder fallback) with an optional custom vocabulary hotword hint and a measured language mix. |
| `align_words` | analysis | cpu:medium, gpu:none, io:low | Snap word edges to measured speech activity (energy VAD) and report the boundary error; cached. |
| `diarize` | model | cpu:medium, gpu:none, io:low | Speaker turns and per-word speaker labels for an asset, measured from the audio and cached. |
| `plan_story` | model | cpu:low, gpu:none, io:low | Rank candidate moments against the brief and choose the story (model picks ids only; code does all timing). |
| `get_transcript` | analysis | cpu:low, gpu:none, io:low | Read the transcript of an asset. |
| `get_silences` | analysis | cpu:low, gpu:none, io:low | Read the silence map of an asset. |
| `get_scenes` | analysis | cpu:low, gpu:none, io:low | Read the scene index of the project. |
| `get_faces` | analysis | cpu:low, gpu:none, io:low | Read the subject/face tracks of an asset (provider + tracks). |
| `get_shots` | analysis | cpu:low, gpu:none, io:low | Read the shot labels and quality scores of an asset (provider + shots). |
| `get_colour` | analysis | cpu:low, gpu:none, io:low | Read the measured per-shot colour of an asset (provider + shots). |
| `get_brand` | analysis | cpu:low, gpu:none, io:low | Read the project's brand kit (name, font, colours, title/lower-third sizes) for graphics. |
| `get_beat_grid` | analysis | cpu:low, gpu:none, io:low | Read the beat grid of an asset (BPM, beat times, provider, meter, downbeats, sections). |
| `get_speakers` | analysis | cpu:low, gpu:none, io:low | Read the speaker turns of an asset (provider, speakers, turns). |
| `sync_cameras` | analysis | cpu:high, gpu:none, io:low | Align multi-camera footage by its audio; returns groups with each camera's offset from the reference clock. |
| `get_multicam` | analysis | cpu:low, gpu:none, io:low | Read the measured multi-camera groups and audio offsets. |
| `estimate_shake` | analysis | cpu:low, gpu:none, io:low | Shake/handheld score for a source range, from the measured shot motion (0 = still). |
| `list_candidates` | analysis | cpu:low, gpu:none, io:low | Read the ranked candidate moments. |
| `render_video` | media | cpu:high, gpu:none, io:high | Render the current plan to MP4 (preview = half-size proxy render, final = full quality). |
| `probe_output` | media | cpu:low, gpu:none, io:low | ffprobe the rendered file: size, codecs, stream durations. |
| `decode_check` | media | cpu:medium, gpu:none, io:high | Decode the whole rendered file and report any error (playback_complete). |
| `thumbnail_pick` | media | cpu:low, gpu:none, io:high | Pick the best cover frame of a rendered video from measured sharpness, exposure, contrast, colour and saliency; writes a JPEG cover and report (provider 'none' if undecodable). |
| `export_timeline` | media | cpu:low, gpu:none, io:low | Export the main story cut beside a render as CMX3600 EDL, FCPXML and OTIO JSON with a report (transitions flattened to cuts; captions, overlays and the audio mix are omitted; provider 'none' on failure). |
| `run_technical_qc` | media | cpu:medium, gpu:none, io:high | Objective QC of a render (black/frozen frames, audio holes, peaks, duration, profile, captions, word cuts). |
| `run_qa_suite` | media | cpu:medium, gpu:none, io:high | Full QA: technical QC + every requirement in the ledger + regression guard against the previous version. Returns the report with a computed verdict and repair suggestions. |
