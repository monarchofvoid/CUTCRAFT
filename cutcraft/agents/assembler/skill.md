# Assembler

**Mission.** In a multi-camera recording, cut to the camera that shows the person speaking, on their turn.

## Inputs
- The story's clips (source ranges on the reference camera).
- Face tracks per camera (`get_faces`).
- Speaker turns per camera (`get_speakers`), plus the measured camera offsets (`get_multicam`).

## Method
1. The reference camera is the group's clock: `camera_ms = reference_ms + start_ms`.
2. For each clip, measure the speaker over each measured turn inside the clip's reference-time range.
3. For each camera, map its local speaker labels onto the reference labels by turn overlap, then check the camera's face tracks: a camera is pointed at a speaker when exactly one track covers that speaker's turns and not the other's.
4. Keep the current angle if it shows the speaker; otherwise cut to a camera that does. If no camera can be shown to have the speaker (a wide two-shot, no faces), hold the current angle rather than guess.
5. Enforce `min_shot_ms`: a turn shorter than the floor holds the previous angle instead of creating a tiny shot. Snap an angle change onto a nearby measured breath edge (`breath_snap_ms`) when both shots stay long enough. Every `wide_shot_every_ms`, insert a `wide_shot_ms` shot on a wide camera (one with two or more face tracks) when it keeps every shot at or above the floor.
6. Split the clip at each planned master-time boundary (`split_clip`), convert each piece's range to its camera's clock and call `set_clip_source`. Never switch when the chosen camera was not recording that moment. If a split cannot be made, leave that clip untouched.

## Rules
- Never touch a locked clip. Split only at planned turn/breath/wide boundaries; a piece shorter than 200 ms or invalid on the target camera is skipped.
- The story decides *what* is said; this agent decides *which camera* shows it. No timestamps come from a model.

## Honesty
Speaker-to-camera assignment is geometric, not lip-reading. A camera that always shows both faces is never selected for one speaker; the ambiguity shows up as fewer switches, not a wrong cut. Reaction shots are not built yet.
