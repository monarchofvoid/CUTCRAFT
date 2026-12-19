"""Word-level language ID with code-switch handling (plan section 4 transcriber).

Rule-based and deterministic: Unicode script per word (Devanagari -> hi, other Indic/Arabic scripts -> their code)
plus a small Roman-Hindi lexicon for Latin-script Hinglish (hai, nahi, kya, ... -> hi-Latn). It measures the mix;
it never rewrites, drops or relabels words. Roman-Hindi detection is lexical, so a Hindi word spelled like an
English word (or an unknown romanisation) is counted as English.
"""
from __future__ import annotations

import re
import unicodedata

from ..core.schemas import Transcript

PROVIDER = "script+lexicon"

_SCRIPTS = (
    ("\u0900", "\u097f", "hi"),  # Devanagari
    ("\u0980", "\u09ff", "bn"),
    ("\u0a00", "\u0a7f", "pa"),
    ("\u0a80", "\u0aff", "gu"),
    ("\u0b80", "\u0bff", "ta"),
    ("\u0c00", "\u0c7f", "te"),
    ("\u0c80", "\u0cff", "kn"),
    ("\u0d00", "\u0d7f", "ml"),
    ("\u0b00", "\u0b7f", "or"),
    ("\u0600", "\u06ff", "ur"),
)
_LETTERS = re.compile(r"[^\W\d_]+", re.UNICODE)

# Common Roman-Hindi function words. Ambiguous English spellings (the, to, me, is, us, in, do, main, hi, par, char)
# are deliberately left out so English sentences are not tagged as Hinglish.
ROMAN_HINDI = frozenset("""
hai hain hoon hote hoti hota tha thi nahi nahin nai kya kyun kyon kaise kaisa kaisi kab kahan kaun kitna kitni
aur lekin magar phir fir bhi toh ji haan mein ke ki ka ko se tak liye hum tum aap yeh ye woh wo vo apna apni apne
mera meri mere tera teri tere hamara hamari tumhara kuch kuchh sab log logon abhi ab aaj kal parso pehle baad
bahut bohot accha acha achha theek thik chahiye chaiye karna karte karta karti kar karo karne kiye kijiye
raha rahi rahe gaya gayi gaye hua hui hue hoga hogi honge matlab yaani ya bas sirf sach baat bhai yaar dost
paisa paise kaam wala wali wale walon koi koyi ek teen paanch bol bolta bolti bole keh kehta kehti sun suno
samajh samjho diya dena lo liya lena jao jaana aao aana bana banao banaya banti banta mil mila mile chalo chal
""".split())


def base_lang(tag: str) -> str:
    """'hi-Latn' -> 'hi'; keeps the mix and per-language WER bucket in base languages."""
    return (tag or "und").split("-")[0] or "und"


def tag_word(text: str) -> str:
    """Detailed tag for one word: 'hi', 'hi-Latn', another script's code, 'en' or 'und' (no letters)."""
    t = unicodedata.normalize("NFC", text or "")
    for lo, hi, code in _SCRIPTS:
        if any(lo <= ch <= hi for ch in t):
            return code
    letters = "".join(_LETTERS.findall(t)).casefold()
    if not letters:
        return "und"
    if any(ord(ch) > 127 for ch in letters):
        return "en"  # other Latin-script text (accented words) stays English for this Hinglish-focused tagger
    return "hi-Latn" if letters in ROMAN_HINDI else "en"


def tag_words(texts) -> list[str]:
    """Tag every word; neutral tokens (numbers, punctuation) inherit the previous language, else the next one."""
    raw = [tag_word(str(t)) for t in texts]
    known = [i for i, tag in enumerate(raw) if tag != "und"]
    if not known:
        return ["und"] * len(raw)
    out, prev = [], "und"
    for tag in raw:
        if tag == "und":
            out.append(prev if prev != "und" else raw[known[0]])
        else:
            out.append(tag)
            prev = tag
    return out


def detect(t: Transcript) -> dict:
    """Word tags, contiguous base-language spans, shares and switch count. Placeholder/empty -> provider none."""
    if t.is_placeholder or not t.words:
        return {"provider": "none", "placeholder": bool(t.is_placeholder), "words": len(t.words), "langs": [], "spans": [],
                "languages": [], "dominant": "und", "share": {}, "switch_count": 0, "code_switched": False}
    tags = tag_words([w.text for w in t.words])
    spans: list[dict] = []
    for w, tag in zip(t.words, tags):
        b = base_lang(tag)
        if spans and spans[-1]["lang"] == b:
            spans[-1]["end_ms"] = max(spans[-1]["end_ms"], w.end_ms)
            spans[-1]["words"] += 1
        else:
            spans.append({"lang": b, "start_ms": w.start_ms, "end_ms": w.end_ms, "words": 1})
    counts: dict[str, int] = {}
    for tag in tags:
        b = base_lang(tag)
        counts[b] = counts.get(b, 0) + 1
    total = len(tags)
    languages = sorted(counts, key=lambda k: (-counts[k], k))
    share = {k: round(counts[k] / total, 4) for k in languages}
    return {"provider": PROVIDER, "placeholder": False, "words": total, "langs": tags, "spans": spans,
            "languages": languages, "dominant": languages[0], "share": share,
            "switch_count": len(spans) - 1, "code_switched": len(spans) > 1}


def report(t: Transcript, provider: str = PROVIDER) -> dict:
    r = detect(t)
    if r["provider"] != "none":
        r["provider"] = provider
    return r
