"""One duration parser for every instruction (plan 3.5). Text -> (target_s, max_s) in whole seconds.

Covers digits, word numbers, mm:ss / h:mm:ss, compound forms ("1 minute 15", "1 minute and 15 seconds"), ranges
("20-30s", "between 20 and 30 seconds") and "under"/"about" phrasing. A range yields its midpoint as the target and its
upper bound as the max; a cap ("under 45 seconds", "don't make it longer than 30") yields only a max.
The caller owns the limits: the Brief clamps to 5..180 s and the agents clamp their own parameters.

shortcut: a colon value is not a duration when it follows from/at/start ("from 1:15"), but "edit at 1:15" is still read
as 75 s; add a player-selection cue when a real timeline UI exists.
"""
from __future__ import annotations

import re

_UNIT = r"(?:seconds?|secs?|sec|s|minutes?|mins?|min|m)"
_UNIT_C = r"(seconds?|secs?|sec|s|minutes?|mins?|min|m)"
_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: (i + 2) * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_WORDS = "|".join([*_TENS, *_ONES])
_NUMBER_WORD = rf"(?:{_WORDS}|hundred|thousand)(?:[\s-]+(?:and[\s-]+)?(?:{_WORDS}|hundred))*"
_CAP = (r"(?:under|below|less than|max(?:imum)?(?: of)?|at most|no more than|not (?:longer|more) than|"
        r"don't (?:make (?:it|this) )?(?:any )?longer than|do not (?:make (?:it|this) )?(?:any )?longer than|"
        r"shorter than|within|up to|limited to)")


def _words_to_digits(text: str) -> str:
    def repl(m: re.Match) -> str:
        total = cur = 0
        for w in re.split(r"[\s-]+", m.group(0)):
            if w in ("and", ""):
                continue
            if w == "hundred":
                cur = max(1, cur) * 100
            elif w == "thousand":
                total += max(1, cur) * 1000
                cur = 0
            elif w in _ONES:
                cur += _ONES[w]
            elif w in _TENS:
                cur += _TENS[w]
        return str(total + cur)

    return re.sub(rf"\b{_NUMBER_WORD}\b", repl, text)


def _secs(n: float, unit: str) -> int:
    return round(n * 60) if unit.startswith("m") else round(n)


def parse_duration(text: str) -> tuple[int | None, int | None]:
    """-> (target_s, max_s). "about 2 minutes" -> (120, None); "under 45 seconds" -> (None, 45); "1:15" -> (75, None)."""
    low = (text or "").lower().replace("–", "-").replace("—", "-")
    low = _words_to_digits(low)
    # "1 and a half minutes" -> 1.5 minutes; "half a minute" -> 0.5 minutes
    low = re.sub(r"\b(\d+(?:\.\d+)?)\s+and\s+a\s+half\s+(minutes?|mins?|m)\b", lambda m: f"{float(m.group(1)) + 0.5} {m.group(2)}", low)
    low = re.sub(r"\bhalf\s+(?:a\s+|an\s+)?(minutes?|mins?|m)\b", r"0.5 \1", low)
    low = re.sub(rf"\b(?:a|an)\s+{_UNIT}\b", lambda m: "1 " + m.group(0).split()[-1], low)
    amount = rf"(\d+(?:\.\d+)?)\s*{_UNIT_C}"

    # "1:15" / "1:02:03", unless it reads as a timeline position
    cm = re.search(r"\b(\d{1,2}):([0-5]\d)(?::([0-5]\d))?\b", low)
    if cm and not re.search(r"\b(?:from|between|until|till|start(?:s|ing)?|at)\s*$", low[: cm.start()]):
        a, b, c = cm.group(1), cm.group(2), cm.group(3)
        secs = int(a) * 3600 + int(b) * 60 + int(c) if c else int(a) * 60 + int(b)
        if secs >= 3:
            return secs, None

    cap = re.search(rf"\b{_CAP}\s+{amount}\b", low)
    if cap:
        return None, max(3, _secs(float(cap.group(1)), cap.group(2)))
    rng = re.search(rf"\bbetween\s+(\d+(?:\.\d+)?)\s*(?:and|to|-)\s*(\d+(?:\.\d+)?)\s*{_UNIT_C}\b", low)
    if rng:
        a, b, unit = rng.group(1), rng.group(2), rng.group(3)
    else:
        rng = re.search(rf"\b(\d{{1,3}}(?:\.\d+)?)\s*(?:-|to|until)\s*(\d{{1,3}}(?:\.\d+)?)\s*{_UNIT_C}\b", low)
        a, b, unit = (rng.group(1), rng.group(2), rng.group(3)) if rng else ("", "", "")
    if rng:
        ta, tb = _secs(float(a), unit), _secs(float(b), unit)
        return max(3, (ta + tb) // 2), max(3, max(ta, tb))
    comp = re.search(rf"\b(\d+(?:\.\d+)?)\s*(?:minutes?|mins?|min|m)\s*(?:and\s+)?(\d+(?:\.\d+)?)\s*(?:seconds?|secs?|sec|s)?\b", low)
    if comp:
        return max(3, round(float(comp.group(1)) * 60 + float(comp.group(2)))), None
    one = re.search(rf"\b(\d{{1,4}}(?:\.\d+)?)\s*{_UNIT_C}\b", low)
    if one:
        return max(3, _secs(float(one.group(1)), one.group(2))), None
    return None, None
