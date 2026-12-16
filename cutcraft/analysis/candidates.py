"""Stage 4 - candidate moments with an explainable score breakdown.

Cloned/adapted ideas
  * AutoClip (MIT)       : sentence snap -> duration clamp -> SILENCE alignment (cut in measured troughs, not fixed padding).
  * VideoHighlighter     : expose the individual signals instead of one opaque number. (AGPL: design only, no code copied.)
  * TranscriptCut (MIT)  : never let a model invent timestamps - candidates carry the real ASR word times.
Scores are signals, not truth. The LLM may re-rank them; it cannot change their times.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from ..core.schemas import Brief, Candidate, MediaAsset, Scene, Span, Transcript, Word

SENT_END = re.compile(r"[.!?\u2026\u0964]+[\"')\]]*$")
CONTINUERS = {"and", "but", "so", "because", "which", "that", "then", "also", "or", "plus", "however", "anyway", "और", "लेकिन", "तो", "कि", "क्योंकि", "फिर", "aur", "lekin", "toh", "ki"}
BACKREF = {"it", "this", "that", "they", "he", "she", "these", "those", "them", "ye", "yeh", "woh", "वो", "ये"}
HOOK_WORDS = {"secret", "mistake", "mistakes", "never", "nobody", "stop", "why", "how", "truth", "biggest", "worst", "best", "only", "everyone", "wrong", "myth", "warning", "free", "instantly", "shocking", "crazy", "unbelievable", "lesson", "rule", "problem", "actually",
              "kyun", "kaise", "sach", "raaz", "galti", "kabhi", "sabse", "क्यों", "कैसे", "सच", "राज़", "गलती", "कभी", "सबसे", "रुको"}
WEIGHTS = {"hook": 0.22, "complete": 0.14, "standalone": 0.12, "energy": 0.12, "pace": 0.08, "relevance": 0.16, "visual": 0.04, "duration": 0.12}
SNAP_RADIUS_MS, LEAD_MS, TAIL_MS, MARGIN_MS = 750, 120, 280, 40


@dataclass
class Sentence:
    first: int
    last: int
    start_ms: int
    end_ms: int


def split_sentences(words: list[Word], pause_ms: int = 700, max_words: int = 32) -> list[Sentence]:
    out: list[Sentence] = []
    first = 0
    for i, w in enumerate(words):
        end = i == len(words) - 1
        if not end:
            gap = words[i + 1].start_ms - w.end_ms
            end = bool(SENT_END.search(w.text)) or gap >= pause_ms or (i - first + 1) >= max_words
        if end:
            out.append(Sentence(first, i, words[first].start_ms, w.end_ms))
            first = i + 1
    return out


def snap_boundaries(words: list[Word], i: int, j: int, silences: list[Span], duration_ms: int) -> tuple[int, int]:
    """Place the cut blade inside real silence next to the words, never inside a neighbouring word."""
    start, end = words[i].start_ms, words[j].end_ms
    prev_end = words[i - 1].end_ms if i > 0 else 0
    next_start = words[j + 1].start_ms if j + 1 < len(words) else duration_ms
    cs, ce = None, None
    for s in silences:
        if cs is None and s.end_ms <= start + 30 and start - s.end_ms <= SNAP_RADIUS_MS and s.end_ms - s.start_ms > 120:
            cs = max(s.start_ms + MARGIN_MS, s.end_ms - LEAD_MS)
        if s.start_ms >= end - 30 and s.start_ms - end <= SNAP_RADIUS_MS:
            ce = min(s.end_ms - MARGIN_MS, s.start_ms + TAIL_MS)
            break
    cs = cs if cs is not None else start - 250
    ce = ce if ce is not None else end + 350
    cs = max(cs, prev_end + 20, 0)
    ce = min(ce, next_start - 20, duration_ms)
    cs, ce = min(cs, start), max(ce, end)  # never cut into our own words
    return int(cs), int(ce)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z\u0900-\u097F']{3,}", text.lower())


def _hook(first_sentence: str) -> tuple[float, list[str]]:
    toks = first_sentence.lower().split()
    codes: list[str] = []
    s = 0.0
    if "?" in first_sentence:
        s += 0.25; codes.append("question_hook")
    if re.search(r"\d", first_sentence):
        s += 0.25; codes.append("numeric_hook")
    hw = sum(1 for t in toks if re.sub(r"[^\w\u0900-\u097F]", "", t) in HOOK_WORDS)
    if hw:
        s += 0.25 * min(1, hw / 2); codes.append("strong_opening_words")
    n = len(toks)
    if n <= 12:
        s += 0.25
    elif n <= 20:
        s += 0.12
    return min(1.0, s), codes


def _pace(words: list[Word]) -> float:
    if len(words) < 3:
        return 0.3
    speech_s = max(0.5, sum(w.end_ms - w.start_ms for w in words) / 1000)
    span_s = max(0.5, (words[-1].end_ms - words[0].start_ms) / 1000)
    wps = len(words) / span_s
    sil_share = 1 - min(1, speech_s / span_s)
    base = 1.0 if 2.2 <= wps <= 3.6 else max(0.0, 1 - (2.2 - wps) / 1.2) if wps < 2.2 else max(0.0, 1 - (wps - 3.6) / 1.6)
    return max(0.0, base - max(0, sil_share - 0.25))


def build_candidates(asset: MediaAsset, transcript: Transcript, silences: list[Span], rms: list[float], scenes: list[Scene], brief: Brief,
                     *, min_ms: int = 6000, max_ms: int | None = None, keep: int = 60, hop_ms: int = 100) -> list[Candidate]:
    words = transcript.words
    if len(words) < 1:
        return []
    max_ms = max_ms or min(45_000, int(brief.target_duration_s * 1000 * 0.9))
    max_ms = max(max_ms, min_ms + 2000)
    sents = split_sentences(words)
    texts = [" ".join(w.text for w in words[s.first : s.last + 1]) for s in sents]
    kws = [k.lower() for k in brief.keywords]
    df = {k: sum(1 for t in texts if k in t.lower()) + 1 for k in kws}
    r = np.array(rms or [-60.0])
    p20, p90 = (float(np.percentile(r, 20)), float(np.percentile(r, 90))) if r.size > 5 else (-60.0, -20.0)
    ideal = float(np.clip(brief.target_duration_s / 3, 7, 25)) * 1000
    cuts = [s.start_ms for s in scenes if s.asset_id == asset.asset_id and s.cut_score > 0]
    out: list[Candidate] = []
    for a in range(len(sents)):
        for b in range(a, len(sents)):
            dur = sents[b].end_ms - sents[a].start_ms
            if dur > max_ms:
                break
            if dur < min_ms:
                continue
            i, j = sents[a].first, sents[b].last
            span_words = words[i : j + 1]
            text = " ".join(texts[a : b + 1])
            hook, codes = _hook(texts[a])
            first = texts[a].split()[0].lower().strip(".,!?'\"") if texts[a].split() else ""
            standalone = 0.25 if first in CONTINUERS else 0.55 if first in BACKREF else 1.0
            lo, hi = int(sents[a].start_ms / hop_ms), max(int(sents[a].start_ms / hop_ms) + 1, int(sents[b].end_ms / hop_ms))
            seg = r[lo:hi] if r.size > hi else r[lo:] if r.size > lo else np.array([p20])
            mean_rel = float(np.clip((seg.mean() - p20) / max(6.0, p90 - p20), 0, 1))
            emphasis = float(np.clip(seg.std() / 8.0, 0, 1))
            energy = 0.7 * mean_rel + 0.3 * emphasis
            n_cuts = sum(1 for c in cuts if sents[a].start_ms < c < sents[b].end_ms)
            visual = float(1 - min(1.0, n_cuts / max(1.0, dur / 6000)) * 0.6)
            rel = 0.0
            if kws:
                low = text.lower()
                hit = [k for k in kws if k in low]
                rel = min(1.0, sum(1.0 / np.log2(1 + df[k] + 1) for k in hit) / max(1.0, 0.5 * len(kws)))
                if hit:
                    codes.append("on_brief:" + ",".join(hit[:3]))
            dfit = float(max(0.0, 1 - abs(dur - ideal) / ideal))
            scores = {"hook": hook, "complete": 1.0, "standalone": standalone, "energy": energy, "pace": _pace(span_words), "relevance": rel, "visual": visual, "duration": dfit}
            w = dict(WEIGHTS)
            if not kws:
                w.pop("relevance")
            norm = sum(w.values())
            total = sum(w[k] * scores[k] for k in w) / norm
            if standalone >= 1.0:
                codes.append("standalone")
            if energy > 0.65:
                codes.append("high_energy")
            if scores["pace"] > 0.8:
                codes.append("good_pace")
            if visual > 0.9:
                codes.append("stable_shot")
            codes.append("complete_thought")
            warns = []
            if standalone < 1.0:
                warns.append("opens mid-thought; may need context")
            if transcript.is_placeholder:
                warns.append("no real transcript: scored on audio only")
            s_ms, e_ms = snap_boundaries(words, i, j, silences, asset.duration_ms)
            out.append(Candidate(candidate_id="", asset_id=asset.asset_id, source_start_ms=s_ms, source_end_ms=e_ms, first_word=i, last_word=j,
                                 transcript_text=text, scores={k: round(float(v), 3) for k, v in scores.items()}, total=round(float(total), 4), reason_codes=codes, warnings=warns))
    out.sort(key=lambda c: c.total, reverse=True)
    picked: list[Candidate] = []
    for c in out:  # dedupe overlapping word ranges, keep the best
        if all(_iou(c, p) < 0.5 for p in picked):
            picked.append(c)
        if len(picked) >= keep:
            break
    return picked


def _iou(a: Candidate, b: Candidate) -> float:
    if a.asset_id != b.asset_id:
        return 0.0
    lo, hi = max(a.first_word, b.first_word), min(a.last_word, b.last_word)
    inter = max(0, hi - lo + 1)
    union = (a.last_word - a.first_word + 1) + (b.last_word - b.first_word + 1) - inter
    return inter / union if union else 0.0


def rank_all(per_asset: list[list[Candidate]], keep: int = 80) -> list[Candidate]:
    merged = sorted((c for lst in per_asset for c in lst), key=lambda c: c.total, reverse=True)[:keep]
    return [c.model_copy(update={"candidate_id": f"c{i + 1:03d}"}) for i, c in enumerate(merged)]
