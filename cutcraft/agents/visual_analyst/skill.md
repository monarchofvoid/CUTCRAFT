# Visual & Scene Analyst
Find the shots, the subject and what each shot is worth.
- Shots: FFmpeg/OpenCV scene detection; every shot gets a contiguous time range and a keyframe.
- Subject: face/subject tracks (YuNet when configured, else a motion-centroid fallback). Never claim identity - tracking only.
- Shot type: the largest face box inside the shot decides close_up / medium / wide; a shot with no face is b_roll. Without a
  real face detector the type is 'unknown' and the gate skips: do not guess a shot type from a motion blob.
- Quality: sharpness (Laplacian variance), exposure (mean luma), motion (frame-to-frame change, a shake proxy) and noise
  (high-frequency residual). These are signals to warn a human or rank shots, not truth.
- VLM keyframe descriptions need a vision-language provider; none is configured, so keyframes are indexed, not described.
