from __future__ import annotations

from ..gates import GateContext, bad, gate, ok, skip


def _real(c: GateContext):
    for aid in c.output.data["assets"]:
        t = c.project.load_transcript(aid)
        yield c.project.asset(aid), t


@gate("coverage")
def coverage(c: GateContext):
    need, got, worst = 0.0, 0.0, 1.0
    seen = False
    for a, t in _real(c):
        if t is None or t.is_placeholder:
            continue
        seen = True
        sil = sorted(c.project.load_silences(a.asset_id), key=lambda s: s.start_ms)
        regions, cur = [], 0
        for s in sil:
            if s.start_ms - cur >= c.rules["min_speech_region_ms"]:
                regions.append((cur, s.start_ms))
            cur = max(cur, s.end_ms)
        if a.duration_ms - cur >= c.rules["min_speech_region_ms"]:
            regions.append((cur, a.duration_ms))
        for r0, r1 in regions:
            need += r1 - r0
            if any(r0 <= (w.start_ms + w.end_ms) / 2 < r1 for w in t.words):
                got += r1 - r0
    if not seen:
        return skip("coverage", "placeholder transcript: nothing to measure")
    share = got / need if need else 1.0
    return ok("coverage", f"{share:.1%}", f">= {c.rules['coverage_min']:.0%}") if share >= c.rules["coverage_min"] else bad("coverage", f"{share:.1%}", f">= {c.rules['coverage_min']:.0%}", "speech regions without any recognised word")


@gate("word_timing_sane")
def word_timing_sane(c: GateContext):
    maxw, maxo = c.rules["max_word_ms"], c.rules["max_overlap_ms"]
    for a, t in _real(c):
        if t is None or t.is_placeholder:
            continue
        prev_end = 0
        for i, w in enumerate(t.words):
            if w.end_ms <= w.start_ms or w.end_ms - w.start_ms > maxw or w.start_ms < prev_end - maxo or w.end_ms > a.duration_ms + 200:
                return bad("word_timing_sane", f"word #{i} '{w.text}' {w.start_ms}-{w.end_ms}", "monotonic, no overlaps, <= 3 s", a.original_filename)
            prev_end = max(prev_end, w.end_ms)
    return ok("word_timing_sane", "monotonic and bounded")


@gate("language_assigned")
def language_assigned(c: GateContext):
    langs, seen = [], False
    for a, t in _real(c):
        if t is None or t.is_placeholder:
            continue
        seen = True
        if t.language in ("", "und"):
            return bad("language_assigned", "undetermined", "a language code", a.original_filename)
        langs.append(t.language)
    return ok("language_assigned", ", ".join(sorted(set(langs)))) if seen else skip("language_assigned", "placeholder transcript")


@gate("confidence_report")
def confidence_report(c: GateContext):
    words = low = 0
    for a, t in _real(c):
        if t is None or t.is_placeholder:
            continue
        words += len(t.words)
        low += sum(1 for w in t.words if w.prob < c.rules["low_confidence"])
    if not words:
        return skip("confidence_report", "placeholder transcript")
    share, lim = low / words, c.rules["max_low_confidence_share"]
    return ok("confidence_report", f"{low} of {words} words below {c.rules['low_confidence']}", f"<= {lim:.0%}") if share <= lim else bad("confidence_report", f"{share:.0%} low-confidence", f"<= {lim:.0%}", "review the transcript before trusting captions")


@gate("speaker_labels_consistent")
def speaker_labels_consistent(c: GateContext):
    checked, total = 0, 0
    for aid in c.output.data["assets"]:
        t, d = c.project.load_transcript(aid), c.project.load_diarisation(aid)
        if t is None or t.is_placeholder or d is None or d.provider == "none":
            continue
        checked += 1
        if not d.turns or len(d.speakers) > c.rules["max_speakers"]:
            return bad("speaker_labels_consistent", f"{len(d.speakers)} speaker(s), {len(d.turns)} turn(s)", f"1-{c.rules['max_speakers']} speakers with turns")
        prev_end = -1
        for turn in d.turns:
            if turn.end_ms <= turn.start_ms or turn.start_ms < prev_end or turn.speaker not in d.speakers:
                return bad("speaker_labels_consistent", f"turn {turn.speaker} {turn.start_ms}-{turn.end_ms}", "ordered, non-overlapping turns")
            prev_end = turn.end_ms
        for w in t.words:
            mid = (w.start_ms + w.end_ms) // 2
            if not w.speaker or not any(x.speaker == w.speaker and x.start_ms <= mid <= x.end_ms for x in d.turns):
                return bad("speaker_labels_consistent", f"word '{w.text}' at {w.start_ms} labelled {w.speaker or 'none'}", "every word inside a turn of its speaker")
        total += len(d.speakers)
    if not checked:
        return skip("speaker_labels_consistent", "placeholder transcript or no diarisation")
    return ok("speaker_labels_consistent", f"{checked} asset(s), {total} speaker label(s)")
