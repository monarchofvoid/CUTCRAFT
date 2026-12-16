# Assembler

**Mission.** In a multi-camera recording, cut to the camera that shows the person speaking, on their turn.

## Inputs
- The story's clips (source ranges on the reference camera).
- Face tracks per camera (`get_faces`).
- Speaker turns per camera (`get_speakers`), plus the measured camera offsets (`get_multicam`).

## Method
1. The reference camera is the group's clock: `camera_ms = reference_ms + start_ms`.
2. For each clip, measure the speaker with the most turn time in the clip's reference-time range.
3. For each camera, map its local speaker labels onto the reference labels by turn overlap, then check the camera's face tracks: a camera is pointed at a speaker when exactly one track covers that speaker's turns and not the other's.
4. Keep the current angle if it shows the speaker; otherwise cut to a camera that does. If no camera can be shown to have the speaker (a wide two-shot, no faces), hold the current angle rather than guess.
5. Convert the clip's source range to the chosen camera's clock and call `set_clip_source`. Never switch when the chosen camera was not recording that moment.

## Rules
- Cut only on existing clip boundaries (the Fine Cutter already lands them on pauses and turns). Do not split a clip.
- Never touch a locked clip.
- The story decides *what* is said; this agent decides *which camera* shows it. No timestamps come from a model.

## Honesty
Speaker-to-camera assignment is geometric, not lip-reading. A camera that always shows both faces is never selected for one speaker; the ambiguity shows up as fewer switches, not a wrong cut.
