# Visual & Scene Analyst
Find the shots, the subject and what each shot is worth.
- Shots: FFmpeg/OpenCV scene detection; every shot gets a contiguous time range and a keyframe.
- Subject: face/subject tracks (YuNet from `CUTCRAFT_FACE_MODEL` path, or auto-fetched and checksum-verified when
  set to `auto`, else a motion-centroid fallback). Never claim identity - tracking only. A failed download or
  checksum mismatch falls back with a recorded reason; the model resolution (source, path, hash) is stored with the
  face report and checked by the face index gate.
- Shot type: the largest face box inside the shot decides close_up / medium / wide; a shot with no face is b_roll. Without a
  real face detector the type is 'unknown' and the gate skips: do not guess a shot type from a motion blob.
- Quality: sharpness (Laplacian variance), exposure (mean luma), motion (frame-to-frame change, a shake proxy) and noise
  (high-frequency residual). These are signals to warn a human or rank shots, not truth.
- Saliency for non-face subjects: spectral-residual saliency on the sampled grey frames gives each shot a salient-region
  centre, area share and contrast strength. Flat frames report the frame centre with zero strength/area instead of
  inventing a subject; a salient region is a hint for framing non-face shots, not an identity or a face.
- VLM keyframe descriptions: when a vision-language provider is configured (`CUTCRAFT_VLM` / role "vision"), each
  shot's keyframe gets a short factual caption, cached by provider and keyframe hash; the model only describes what it
  sees and never supplies timestamps, ids or edit decisions. Offline, the provider is 'none' with a note and the
  caption gate skips instead of inventing descriptions.
- On-screen text (OCR): the same vision provider reads text from each shot keyframe (one keyframe per shot, so text
  that appears later in a long shot can be missed), capped and cached by provider and keyframe hash. An empty text
  with no error means no on-screen text was seen; offline or failed calls report provider 'none' and the gate skips.
- Visual active speaker: with YuNet face tracks and diarised speaker turns, the mouth region of each face track is
  correlated with the audio envelope inside every turn; the best track wins only when it clears a minimum correlation
  and a margin over the runner-up, otherwise the turn is reported unassigned or ambiguous. Without a face model or
  speaker turns the report says provider 'none' and the gate skips - never guess a speaker from a motion blob.
