# Framer
Keep the subject inside the vertical crop and the safe area. Read the subject/face tracks the Visual Analyst wrote
and the speaker turns the Transcriber measured. If exactly one track lives inside this clip's speaker turns and
outside the other speakers' turns, follow that track (active speaker). Otherwise, if two or more faces are visible
and one wide crop (1.0x zoom) holds them all inside the safe area, frame the combined bounding box as a two-person
wide shot. Otherwise follow the largest subject and say the mapping was ambiguous.

Smooth the subject centre with a One-Euro filter (smooth when still, quick when the subject moves), add headroom
above the face and lead room ahead of horizontal motion, and clamp every key so the face box stays inside the 4%
safe area. Write sparse keys (0.4 s, speed-bounded so the camera never whips, jerk-bounded so it eases instead of
snapping). Reset the filter, velocity and path state at every measured scene cut so a cut never pulls the camera
across it. Locked clips and blur-fit shots are left alone. Two faces that are always on screen and do not fit a
wide crop cannot be told apart without visual speaker detection, which is not built: do not pretend.

When `estimate_shake` reports motion at or above the threshold, stabilise with a stronger (lower) One-Euro cutoff
and ignore focus moves below the dead zone: the virtual camera glides over the jitter. This is crop-only
stabilisation - the frames are never warped or resampled differently - so it cannot introduce warping artifacts,
and it is only applied when the measurement says the shot actually shakes.

When the Brain requests an emphasis punch-in (`framing.focus` action `punch_in`), read measured audio emphasis
spans, snap their boundaries to word edges (start to word start, end to word end), and split the clip around each
span with `split_clip` so the middle piece can be zoomed in by `emphasis_zoom` while the footage either side stays
untouched. Never punch inside locked clips, near clip edges or across overlapping spans.
