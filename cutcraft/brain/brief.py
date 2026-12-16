"""Brief -> structured constraints. Pure code, so it works with no model at all; an LLM can refine it."""
from __future__ import annotations

import re

from ..core.duration import parse_duration
from ..core.schemas import Brief

STOP = set("a an the and or but if then so to of in on for with at by from is are was were be been it this that these those i you we they he she my your our their me us them make made want need give create edit video clip short reel about into out up down very really just some any more most can will would should could please".split())


def parse_brief(text: str, base: Brief | None = None) -> Brief:
    t = (text or "").strip()
    low = t.lower()
    b = (base or Brief()).model_copy(update={"text": t})
    target, mx = parse_duration(low)
    if target or mx:
        b = b.model_copy(update={"target_duration_s": max(5, min(180, target or mx))})
    if re.search(r"\b(16\s*:\s*9|landscape|youtube video|horizontal)\b", low):
        b = b.model_copy(update={"aspect": "16:9"})
    elif re.search(r"\b(1\s*:\s*1|square)\b", low):
        b = b.model_copy(update={"aspect": "1:1"})
    elif re.search(r"\b(9\s*:\s*16|vertical|reel|shorts?|tiktok|story)\b", low):
        b = b.model_copy(update={"aspect": "9:16"})
    if re.search(r"\b(no captions?|without captions?|no subtitles?)\b", low):
        b = b.model_copy(update={"captions": False})
    if re.search(r"\b(no music|without music)\b", low):
        b = b.model_copy(update={"music": False})
    if re.search(r"\b(fast|punchy|energetic|high[- ]energy|snappy|hype)\b", low):
        b = b.model_copy(update={"style": "punchy"})
    elif re.search(r"\b(calm|slow|relaxed|thoughtful|gentle|reflective)\b", low):
        b = b.model_copy(update={"style": "calm"})
    kws = [w for w in re.findall(r"[a-zA-Z\u0900-\u097F][a-zA-Z\u0900-\u097F'-]{2,}", low) if w not in STOP]
    seen, out = set(), []
    for w in kws:
        if w not in seen and not w.isdigit():
            seen.add(w)
            out.append(w)
    drop = {"seconds", "second", "secs", "minutes", "minute", "mins", "vertical", "landscape", "square", "captions", "subtitles", "music", "punchy", "calm", "fast", "slow", "energetic", "tiktok", "shorts", "reel", "story", "youtube", "horizontal"}
    return b.model_copy(update={"keywords": [w for w in out if w not in drop][:12]})
