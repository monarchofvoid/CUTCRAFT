"""Custom ASR vocabulary from the brief keywords and brand kit, plus a transcript match report.

Terms are hints for the ASR model (hotwords), never edits: the transcript text is never changed. The report says
which terms were heard exactly and which words came close (Levenshtein distance 1 for <=5 letters, 2 beyond), so a
misspelling of a brand or keyword is visible without silently rewriting words. Near-miss matching is single-token
only and ignores multi-word terms.
"""
from __future__ import annotations

import re

from ..core.schemas import BrandKit, Brief, Transcript

MAX_TERMS = 32
MAX_TERM_CHARS = 40
_PUNCT = re.compile(r"[^\w']+", re.UNICODE)


def clean(text: str) -> str:
    return " ".join(_PUNCT.sub(" ", text or "").split()).casefold()


def sanitize(terms) -> list[str]:
    """Trim, drop empties, dedupe case-insensitively, cap length and count."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in terms or []:
        t = " ".join(str(raw).split())[:MAX_TERM_CHARS].strip()
        if not t or t.casefold() in seen:
            continue
        seen.add(t.casefold())
        out.append(t)
        if len(out) >= MAX_TERMS:
            break
    return out


def compile_terms(brief: Brief | None, brand: BrandKit | None) -> list[str]:
    raw = list(brief.keywords if brief else [])
    if brand is not None and brand.name.strip():
        raw.append(brand.name)
    return sanitize(raw)


def _lev(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[-1]


def term_in_transcript(term: str, t: Transcript) -> bool:
    toks = clean(term).split()
    words = [clean(w.text) for w in t.words]
    return bool(toks) and any(words[i:i + len(toks)] == toks for i in range(len(words) - len(toks) + 1))


def report(t: Transcript, terms, provider: str) -> dict:
    terms = sanitize(terms)
    words = [clean(w.text) for w in t.words]
    matched: list[str] = []
    near: list[dict] = []
    for term in terms:
        toks = clean(term).split()
        if not toks:
            continue
        if term_in_transcript(term, t):
            matched.append(term)
            continue
        if len(toks) == 1:
            limit = 1 if len(toks[0]) <= 5 else 2
            for w, n in zip(t.words, words):
                if n and n != toks[0] and abs(len(n) - len(toks[0])) <= limit and _lev(n, toks[0]) <= limit:
                    near.append({"term": term, "word": w.text, "start_ms": w.start_ms})
                    break
    return {"provider": provider, "placeholder": bool(t.is_placeholder), "words": len(t.words),
            "terms": terms, "matched": matched, "near_misses": near}
