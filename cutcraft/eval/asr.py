"""Speech-recognition accuracy harness (plan 7.4 / Phase 1: measure BEFORE trusting a model).
Word error rate and word-start timing error between a reference transcript you trust and what CUTCRAFT's transcriber produced.
Pure Python (no model, no network): it measures whatever ASR provider you configured, on YOUR footage."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from ..asr import language as language_mod

_PUNCT = re.compile(r"[^\w\u0900-\u097f]+", re.UNICODE)


def normalize(text: str) -> list[str]:
    """Lower-case, strip punctuation and combining marks that vary by writer, keep Devanagari letters + matras (Hindi/Hinglish safe)."""
    t = unicodedata.normalize("NFC", text).lower()
    return [w for w in (_PUNCT.sub("", x) for x in t.split()) if w]


def _align(ref: list[str], hyp: list[str]):
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]))
    i, j, pairs, sub, dele, ins, events = n, m, [], 0, 0, 0, []
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            if ref[i - 1] != hyp[j - 1]:
                sub += 1
                events.append(("sub", i - 1, j - 1))
            else:
                pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            dele += 1; events.append(("del", i - 1, None)); i -= 1
        else:
            ins += 1; events.append(("ins", None, j - 1)); j -= 1
    return sub, dele, ins, pairs[::-1], events


def evaluate(ref_words: list[dict], hyp_words: list[dict]) -> dict:
    """ref/hyp: [{'text','start_ms',...}] (hyp from the transcriber). -> WER overall and per language,
    error breakdown, and timing error on the words that matched. Language buckets come from the reference text
    (or its optional 'lang' field) through the same script+lexicon tagger, never from an acoustic label."""
    r = [(normalize(w["text"]) or [""])[0] for w in ref_words]
    h = [(normalize(w["text"]) or [""])[0] for w in hyp_words]
    r_i = [i for i, x in enumerate(r) if x]
    h_i = [i for i, x in enumerate(h) if x]
    rr, hh = [r[i] for i in r_i], [h[i] for i in h_i]
    r_tags = language_mod.tag_words([w.get("text", "") for w in ref_words])
    h_tags = language_mod.tag_words([w.get("text", "") for w in hyp_words])
    r_langs = [language_mod.base_lang(w["lang"]) if w.get("lang") else language_mod.base_lang(r_tags[i]) for i, w in enumerate(ref_words)]
    h_langs = [language_mod.base_lang(tag) for tag in h_tags]
    rr_langs = [r_langs[i] for i in r_i]
    hh_langs = [h_langs[i] for i in h_i]
    sub, dele, ins, pairs, events = _align(rr, hh)
    errs = [abs(ref_words[r_i[a]]["start_ms"] - hyp_words[h_i[b]]["start_ms"]) for a, b in pairs if "start_ms" in ref_words[r_i[a]]]
    errs.sort()
    n = max(1, len(rr))
    counts: dict[str, int] = {}
    for lang in rr_langs:
        counts[lang] = counts.get(lang, 0) + 1
    errors: dict[str, int] = {}
    for kind, a, b in events:
        lang = rr_langs[a] if kind in ("sub", "del") else hh_langs[b]
        errors[lang] = errors.get(lang, 0) + 1
    by_language = {lang: {"words_ref": counts.get(lang, 0), "errors": errors.get(lang, 0), "wer": round(errors.get(lang, 0) / max(1, counts.get(lang, 0)), 4)}
                   for lang in sorted(set(counts) | set(errors))}
    return {"words_ref": len(rr), "words_hyp": len(hh), "wer": round((sub + dele + ins) / n, 4), "substitutions": sub, "deletions": dele, "insertions": ins,
            "wer_by_language": by_language,
            "timing_median_ms": errs[len(errs) // 2] if errs else None, "timing_p90_ms": errs[int(len(errs) * 0.9)] if errs else None, "matched_words": len(pairs)}


def _load(path: Path) -> list[dict]:
    d = json.loads(path.read_text(encoding="utf-8"))
    return d["words"] if isinstance(d, dict) else d


def report(ref_path: Path, hyp_path: Path, max_wer: float = 0.15) -> dict:
    res = evaluate(_load(ref_path), _load(hyp_path))
    failed = sorted(lang for lang, v in res["wer_by_language"].items() if v["wer"] > max_wer)
    res["failed_languages"] = failed
    res["verdict"] = "usable" if res["wer"] <= max_wer and not failed else "needs a better model or cleaner audio"
    res["threshold_wer"] = max_wer
    res["threshold_wer_by_language"] = max_wer
    res["note"] = "Measured on this one clip. WER is gated overall and per language (the worst language can fail the verdict). Judge a model on several clips of your own speakers, languages and audio quality before relying on captions or word-level cuts."
    return res
