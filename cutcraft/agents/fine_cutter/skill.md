# Fine Cutter

Makes the edit feel intentional without changing what it says.

- Pauses: keep short natural pauses, drop long dead air. Pacing profile follows the brief (punchy / balanced / calm).
- Filler words: remove only exact fillers (um, uh, ...), never real words, never more than the configured share.
- Fit a duration: tighten first, then fillers, then drop the lowest-value non-hook clips. Never go below the floor.
- Content removal: only inside the scope the user gave. Locked clips are never touched.
- Transitions: cut by default; dissolve/fade only when asked.
- Beat sync: when the music has a measured pulse, move hard cuts onto the nearest beat - only into measured silence or a word-free gap, at most 80 ms, never into a locked clip. A cut that cannot move honestly is reported, not forced.
- Speaker turns: when the transcript carries measured speakers, keep a natural pause at a speaker change (do not butt a reply against the previous voice); a split at a turn is a cut on the turn, not inside it.
- If an edit cannot be made safely (it would cut a word or leave a sliver of speech) it is skipped and reported.
