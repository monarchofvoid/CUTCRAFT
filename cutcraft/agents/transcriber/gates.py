from __future__ import annotations

import statistics

from ...asr import language as lang_mod, vocabulary as vocab_mod
from ...core.store import read_json
from ...media import align
from ..gates import GateContext, bad, gate, ok, skip


def _real(c: GateContext):
    for aid in c.output.data["assets"]:
        t = c.project.load_transcript(aid)
        yield c.project.asset(aid), t


@gate("language_mix_valid")
def language_mix_valid(c: GateContext):
    checked = 0
    for aid in c.output.data["assets"]:
        t = c.project.load_transcript(aid)
        if t is None or t.is_placeholder or not t.words:
            continue
        a = c.project.asset(aid)
        rep = read_json(c.project.analysis_path(f"langid_{aid}.json"), None)
        if not rep:
            return bad("language_mix_valid", "no language report", "langid_<asset>.json", a.original_filename)
        n = len(t.words)
        langs = rep.get("langs")
        if not isinstance(langs, list) or len(langs) != n or rep.get("words") != n or bool(rep.get("placeholder")):
            return bad("language_mix_valid", f"report says {rep.get('words')} word(s), {len(langs) if isinstance(langs, list) else 'no'} tag(s)",
                       f"transcript has {n} word(s), placeholder=False", a.original_filename)
        if not rep.get("provider") or rep["provider"] == "none":
            return bad("language_mix_valid", "no language provider recorded", "script+lexicon", a.original_filename)
        if not all(isinstance(x, str) and x and x != "und" for x in langs):
            return bad("language_mix_valid", "untagged or neutral word", "a language tag for every word", a.original_filename)
        spans = rep.get("spans")
        if not isinstance(spans, list) or not spans or not all(isinstance(s, dict) for s in spans):
            return bad("language_mix_valid", "no language spans", "contiguous spans over the words", a.original_filename)
        expected: list[list] = []
        for tag in langs:
            b = lang_mod.base_lang(tag)
            if expected and expected[-1][0] == b:
                expected[-1][1] += 1
            else:
                expected.append([b, 1])
        if [[s.get("lang"), s.get("words")] for s in spans] != expected:
            return bad("language_mix_valid", "language spans do not match the word tags", f"{len(expected)} contiguous span(s)", a.original_filename)
        prev_start, prev_end = 0, 0
        for s in spans:
            st, en, wc = s.get("start_ms"), s.get("end_ms"), s.get("words")
            if not isinstance(st, int) or not isinstance(en, int) or not isinstance(wc, int) or wc < 1 or st < 0 or en <= st or st < prev_start or en < prev_end or en > a.duration_ms + 200:
                return bad("language_mix_valid", f"span {s.get('lang')} {st}-{en} ({wc} word(s))", "ordered, in-clip, non-empty spans", a.original_filename)
            prev_start, prev_end = st, en
        switches = len(spans) - 1
        if rep.get("switch_count") != switches or bool(rep.get("code_switched")) != (switches > 0):
            return bad("language_mix_valid", f"{rep.get('switch_count')} switch(es), code_switched={rep.get('code_switched')}",
                       f"{switches} switch(es) across {len(spans)} span(s)", a.original_filename)
        counts: dict[str, int] = {}
        for tag in langs:
            b = lang_mod.base_lang(tag)
            counts[b] = counts.get(b, 0) + 1
        exp_langs = sorted(counts, key=lambda k: (-counts[k], k))
        exp_share = {k: round(counts[k] / n, 4) for k in exp_langs}
        if not isinstance(rep.get("share"), dict) or not isinstance(rep.get("languages"), list) or rep["share"] != exp_share or rep["languages"] != exp_langs or rep.get("dominant") != exp_langs[0]:
            return bad("language_mix_valid", f"share {rep.get('share')}, dominant {rep.get('dominant')}", "shares match the word tags and the dominant language has the largest share", a.original_filename)
        checked += 1
    if not checked:
        return skip("language_mix_valid", "placeholder transcript")
    return ok("language_mix_valid", f"{checked} transcript(s) tagged", "spans, shares and switches match the word tags")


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


@gate("word_edges_aligned")
def word_edges_aligned(c: GateContext):
    lim, edges, silent, checked = c.rules["max_edge_error_ms"], [], [], 0
    for a, t in _real(c):
        if t is None or t.is_placeholder or not t.words:
            continue
        wav = c.project.resolve(a.audio_path) if a.audio_path else None
        if not wav or not wav.exists():
            continue
        checked += 1
        m = align.measure(wav, t.words)
        if m["silent_words"]:
            silent.append(f"{a.original_filename}: {m['silent_words']} word(s) in silence")
        edges += m["errors_ms"]
    if not checked:
        return skip("word_edges_aligned", "placeholder transcript or no audio")
    if silent:
        return bad("word_edges_aligned", silent[0], "0 words in silence", "; ".join(silent[:2]))
    if not edges:
        return ok("word_edges_aligned", f"{checked} asset(s), no pause-adjacent edges", f"<= {lim} ms median")
    med = statistics.median(edges)
    measured = f"median {med:.1f} ms over {len(edges)} pause-adjacent edge(s), worst {max(edges)} ms"
    return ok("word_edges_aligned", measured, f"<= {lim} ms median") if med <= lim else bad("word_edges_aligned", measured, f"<= {lim} ms median", "word edges drift from the measured speech transitions; run align_words")


@gate("vocabulary_report_valid")
def vocabulary_report_valid(c: GateContext):
    checked, terms_seen = 0, 0
    for aid in c.output.data["assets"]:
        t = c.project.load_transcript(aid)
        if t is None or t.is_placeholder:
            continue
        a = c.project.asset(aid)
        rep = read_json(c.project.analysis_path(f"asr_vocab_{aid}.json"), None)
        if not rep:
            return bad("vocabulary_report_valid", "no vocabulary report", "asr_vocab_<asset>.json", a.original_filename)
        checked += 1
        terms, lim_t, lim_c = rep.get("terms"), c.rules["max_vocab_terms"], c.rules["max_term_chars"]
        if not isinstance(terms, list) or terms != vocab_mod.sanitize(terms) or len(terms) > lim_t or any(len(x) > lim_c for x in terms):
            return bad("vocabulary_report_valid", f"bad term list ({len(terms) if isinstance(terms, list) else terms})",
                       f"<= {lim_t} unique terms, <= {lim_c} chars each", a.original_filename)
        if rep.get("words") != len(t.words) or bool(rep.get("placeholder")) != t.is_placeholder:
            return bad("vocabulary_report_valid", f"report says {rep.get('words')} word(s), placeholder={rep.get('placeholder')}",
                       f"transcript has {len(t.words)} word(s), placeholder={t.is_placeholder}", a.original_filename)
        if not rep.get("provider"):
            return bad("vocabulary_report_valid", "no ASR provider recorded", "a provider name", a.original_filename)
        matched = rep.get("matched") or []
        if not isinstance(matched, list) or any(m not in terms or not vocab_mod.term_in_transcript(m, t) for m in matched):
            return bad("vocabulary_report_valid", f"matched {matched}", "terms actually heard in the transcript", a.original_filename)
        heard = {vocab_mod.clean(w.text) for w in t.words}
        for nm in rep.get("near_misses") or []:
            start = nm.get("start_ms")
            if nm.get("term") not in terms or vocab_mod.clean(str(nm.get("word", ""))) not in heard:
                return bad("vocabulary_report_valid", f"near miss {nm}", "a vocabulary term and a transcript word", a.original_filename)
            if not isinstance(start, int) or start < 0 or start > a.duration_ms:
                return bad("vocabulary_report_valid", f"near miss at {start} ms", f"inside the clip ({a.duration_ms} ms)", a.original_filename)
        terms_seen += len(terms)
    if not checked:
        return skip("vocabulary_report_valid", "placeholder transcript")
    return ok("vocabulary_report_valid", f"{checked} transcript(s), {terms_seen} term(s)", f"<= {c.rules['max_vocab_terms']} clean terms, consistent matches")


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
