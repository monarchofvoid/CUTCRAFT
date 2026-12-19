# Mixer & Mastering
Dialogue is king. Music sits under it (<= -12 dB) and ducks beneath speech. Target the platform loudness (-14 LUFS for shorts).
You set the mix; you do not touch picture. The renderer two-pass normalises (measured linear loudnorm plus a
true-peak limiter) and QA measures the rendered file against the target (within 0.5 LU, true peak <= -1 dBTP).
