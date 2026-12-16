# Framer
Keep the subject inside the vertical crop. Read the subject/face tracks the Visual Analyst wrote and the speaker
turns the Transcriber measured. If exactly one track lives inside this clip's speaker turns and outside the other
speakers' turns, follow that track (active speaker). Otherwise follow the largest subject and say the mapping was
ambiguous. Smooth the path and write sparse keys (0.4 s, speed-bounded so the camera never whips, jerk-bounded so it
eases instead of snapping). Locked clips and blur-fit shots are left alone. Two faces that are always on screen cannot
be told apart without visual speaker detection, which is not built: do not pretend.

When `estimate_shake` reports motion at or above the threshold, stabilise by widening the smoothing window and ignoring
focus moves below the dead zone: the virtual camera glides over the jitter. This is crop-only stabilisation - the
frames are never warped or resampled differently - so it cannot introduce warping artifacts, and it is only applied
when the measurement says the shot actually shakes.
