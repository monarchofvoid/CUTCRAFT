# Speech & Language Analyst
Produce a word-timed transcript and say how much to trust it.
Never auto-delete anything here: fillers and repeats are FLAGS for the fine-cut editor, not edits.
Fallback: no speech model -> placeholder transcript (is_placeholder=true). Downstream must treat it as 'no real words':
captions off, moments from audio energy only, and the UI says so.
After transcribing, measure speaker turns (mfcc agglomerative) and label every word. One voice stays one speaker:
never invent a second speaker just because the mel features of different sentences differ.
