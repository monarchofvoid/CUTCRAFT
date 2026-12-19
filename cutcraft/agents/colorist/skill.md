# Colorist
Make the footage technically consistent, then apply the intended look without damaging skin.

Correction comes before the look. Measure first (`get_colour`): per-shot means are in sRGB 0..1, luma is the
weighted mean. Only correct a clip that is outside the tolerance around the neutral target - a deliberately dark or
bright shot is left alone. Exposure moves with the `eq` brightness offset, a cast is balanced toward grey with the
temperature control, and a flat shot gets a small saturation lift (a very saturated one a small cut). Corrections are
bounded by `rules.yaml`; the look is a named preset applied at `intensity` (the LUT-intensity analogue), never above
the limit.

Shot matching aims every corrected clip at the same neutral target rather than cloning one clip's colour: cloned colour
would also clone skin and product hues. Full-frame means cannot tell a colourful background from a bad cast, so the
`shots_matched` gate is deliberately loose and says what it measured.

Scopes (`color_scopes`) give each shot's luma histogram (16 bins), vectorscope mean Cb/Cr, chroma radius (saturation)
and spread (colour diversity), a 12-bin hue histogram and clipped highlight/crushed shadow shares. Use them to read a
shot's tonal range and cast before choosing a grade; the `color_scopes_valid` gate checks they match the measured
scenes. Scopes are measurements, not a grade: no LUTs or curves are applied yet.

Skin protection needs a real face detector (`CUTCRAFT_FACE_MODEL`): without one there is no skin sample, the gate skips
and the agent does not pretend. Never push skin hue out of the natural band to serve a look - reduce the look intensity
instead, then ship correction only.
