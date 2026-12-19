from __future__ import annotations

from math import isfinite

from ...core.store import read_json
from ...media.beats import grid_problem
from ...media.audio_class import LABELS, CLASSES
from ...media.audio_events import EVENT_TYPES, MAX_BREATH_MS, MAX_EMPHASIS_MS, MAX_LAUGHTER_MS, MAX_LIP_SMACK_MS, MIN_BREATH_MS, MIN_EMPHASIS_MS, MIN_LAUGHTER_MS
from ...media.music_structure import SECTION_KINDS
from ..gates import GateContext, bad, gate, ok, skip


@gate("loudness_report_valid")
def loudness_report_valid(c: GateContext):
    """EBU R128 report per audio asset: measured LUFS/true peak/LRA within sane ranges, matching the cached report."""
    reps = c.output.data.get("loudness") or {}
    if not reps:
        return skip("loudness_report_valid", "no audio assets")
    for aid, rep in reps.items():
        a = c.project.asset(aid)
        stored = read_json(c.project.analysis_path(f"loudness_{aid}.json"), None)
        if not isinstance(stored, dict) or stored.get("provider") != rep.get("provider"):
            return bad("loudness_report_valid", "missing or mismatched loudness report", "ebur128 report for every audio asset", a.original_filename)
        if stored.get("provider") != "ebur128" or stored.get("error"):
            return bad("loudness_report_valid", f"provider {stored.get('provider')}: {stored.get('error') or 'not measured'}", "measured with ebur128", a.original_filename)
        if any(stored.get(k) != rep.get(k) for k in ("lufs", "true_peak", "lra")):
            return bad("loudness_report_valid", "run data differs from the cached report", "same values", a.original_filename)
        lufs, peak, lra = stored.get("lufs"), stored.get("true_peak"), stored.get("lra")
        if not isinstance(lufs, (int, float)) or not isfinite(lufs) or not -100.0 <= lufs <= 5.0:
            return bad("loudness_report_valid", f"integrated loudness {lufs}", "finite LUFS in -100..5", a.original_filename)
        if not isinstance(lra, (int, float)) or not isfinite(lra) or not 0.0 <= lra <= 100.0:
            return bad("loudness_report_valid", f"loudness range {lra}", "finite LRA in 0..100", a.original_filename)
        if lufs > -69.0 and (not isinstance(peak, (int, float)) or not isfinite(peak) or not -100.0 <= peak <= 20.0):
            return bad("loudness_report_valid", f"true peak {peak} at {lufs:.1f} LUFS", "finite dBTP in -100..20", a.original_filename)
        if peak is not None and (not isinstance(peak, (int, float)) or not isfinite(peak) or not -100.0 <= peak <= 20.0):
            return bad("loudness_report_valid", f"true peak {peak}", "finite dBTP in -100..20", a.original_filename)
    return ok("loudness_report_valid", f"{len(reps)} asset(s) loudness measured")


@gate("silence_map_ok")
def silence_map_ok(c: GateContext):
    for aid in c.output.data["assets"]:
        a, sil = c.project.asset(aid), c.project.load_silences(aid)
        prev = -1
        for s in sil:
            if s.start_ms < prev or s.end_ms <= s.start_ms or s.end_ms > a.duration_ms + 100:
                return bad("silence_map_ok", f"bad span {s.start_ms}-{s.end_ms}", "sorted, non-overlapping, inside the clip", a.original_filename)
            prev = s.end_ms
    return ok("silence_map_ok", f"{len(c.output.data['assets'])} asset(s)")


@gate("energy_track_ok")
def energy_track_ok(c: GateContext):
    hop, slack = c.rules["energy_hop_ms"], c.rules["energy_length_slack"]
    for aid in c.output.data["assets"]:
        a, rms = c.project.asset(aid), read_json(c.project.analysis_path(f"rms_{aid}.json"), [])
        exp = a.duration_ms / hop
        if abs(len(rms) - exp) > slack:
            return bad("energy_track_ok", f"{len(rms)} hops", f"{exp:.0f} +/- {slack}", a.original_filename)
    return ok("energy_track_ok", "length matches duration")


@gate("audio_classification_valid")
def audio_classification_valid(c: GateContext):
    ids = c.output.data.get("assets") or []
    if not ids:
        return skip("audio_classification_valid", "no audio assets")
    confs: list[float] = []
    for aid in ids:
        a = c.project.asset(aid)
        rep = read_json(c.project.analysis_path(f"audio_class_{aid}.json"), None)
        if not rep or rep.get("provider") == "none" or not rep.get("windows"):
            return bad("audio_classification_valid", "missing classification report", "provider + 1 s windows for every audio asset", a.original_filename)
        wins, prev = rep["windows"], 0
        for w in wins:
            if w.get("start_ms") != prev or w.get("end_ms", 0) <= w["start_ms"] or w.get("label") not in LABELS:
                return bad("audio_classification_valid", "bad window span/label", "contiguous windows covering the clip, label in speech/music/noise/silence", a.original_filename)
            prev = w["end_ms"]
            sc = [w.get(k, 0.0) for k in CLASSES]
            conf = w.get("confidence", 0.0)
            if not 0.0 <= conf <= 1.0:
                return bad("audio_classification_valid", f"bad confidence {conf}", "0..1", a.original_filename)
            if w["label"] == "silence":
                if abs(conf - 1.0) > 0.01 or max(sc) > 0.001:
                    return bad("audio_classification_valid", "silence window carries class scores", "silence-only window", a.original_filename)
            else:
                if abs(sum(sc) - 1.0) > 0.01 or CLASSES[sc.index(max(sc))] != w["label"] or abs(conf - max(sc)) > 0.01:
                    return bad("audio_classification_valid", "label does not match the measured scores", "label = argmax score = confidence", a.original_filename)
                confs.append(conf)
        if abs(prev - a.duration_ms) > 1:
            return bad("audio_classification_valid", f"windows cover {prev} ms", f"{a.duration_ms} ms", a.original_filename)
        total = sum(w["end_ms"] - w["start_ms"] for w in wins) or 1
        for k in LABELS:
            calc = sum(w["end_ms"] - w["start_ms"] for w in wins if w["label"] == k) / total
            if abs(calc - rep.get("shares", {}).get(k, -1)) > 0.01:
                return bad("audio_classification_valid", f"{k} share mismatch", "shares match the windows", a.original_filename)
    if not confs:
        return ok("audio_classification_valid", f"{len(ids)} asset(s), silence only", ">= mean confidence")
    mean = sum(confs) / len(confs)
    lim = c.rules["min_mean_confidence"]
    measured = f"{len(ids)} asset(s), mean confidence {mean:.2f}"
    return ok("audio_classification_valid", measured, f">= {lim:.2f} mean confidence") if mean >= lim else bad(
        "audio_classification_valid", measured, f">= {lim:.2f} mean confidence", "classification is too uncertain")


@gate("audio_events_valid")
def audio_events_valid(c: GateContext):
    ids = c.output.data.get("assets") or []
    if not ids:
        return skip("audio_events_valid", "no audio assets")
    lim, total_events, total_dur = c.rules["max_event_share"], 0, 0
    for aid in ids:
        a = c.project.asset(aid)
        rep = read_json(c.project.analysis_path(f"audio_events_{aid}.json"), None)
        if not rep or rep.get("provider") == "none":
            return bad("audio_events_valid", "missing event report", "provider + events for every audio asset", a.original_filename)
        prev = 0
        for e in rep.get("events") or []:
            kind = e.get("type")
            if kind not in EVENT_TYPES:
                return bad("audio_events_valid", f"unknown event type {kind}", "breath, lip_smack, laughter or emphasis", a.original_filename)
            if e.get("start_ms", -1) < prev or e.get("end_ms", 0) <= e["start_ms"] or e["end_ms"] > a.duration_ms + 50:
                return bad("audio_events_valid", f"bad span {e.get('start_ms')}-{e.get('end_ms')}", "sorted, non-overlapping, inside the clip", a.original_filename)
            dur = e["end_ms"] - e["start_ms"]
            if e.get("duration_ms") != dur or not 0.0 <= e.get("flatness", -1.0) <= 1.0:
                return bad("audio_events_valid", "duration/flatness mismatch", "duration = end-start, flatness 0..1", a.original_filename)
            lo, hi = {"breath": (MIN_BREATH_MS, MAX_BREATH_MS), "lip_smack": (1, MAX_LIP_SMACK_MS),
                      "laughter": (MIN_LAUGHTER_MS, MAX_LAUGHTER_MS), "emphasis": (MIN_EMPHASIS_MS, MAX_EMPHASIS_MS)}[kind]
            if not lo <= dur <= hi:
                return bad("audio_events_valid", f"{kind} of {dur} ms", f"{lo}-{hi} ms", a.original_filename)
            prev = e["end_ms"]
            total_dur += dur
        exp = {k: sum(1 for e in rep.get("events") or [] if e.get("type") == k) for k in EVENT_TYPES}
        if rep.get("counts") != exp:
            return bad("audio_events_valid", f"counts {rep.get('counts')}", f"match events {exp}", a.original_filename)
        total_events += len(rep.get("events") or [])
    share = total_dur / max(1, sum(c.project.asset(aid).duration_ms for aid in ids))
    measured = f"{len(ids)} asset(s), {total_events} event(s), {share:.1%} of audio"
    return ok("audio_events_valid", measured, f"<= {lim:.0%} event share") if share <= lim else bad(
        "audio_events_valid", measured, f"<= {lim:.0%} event share", "transient detector is firing across too much of the audio")


@gate("beat_grid_valid")
def beat_grid_valid(c: GateContext):
    grids = c.output.data.get("beats") or {}
    if not grids:
        return skip("beat_grid_valid", "no music pulse to measure")
    bpm = []
    for aid in grids:
        g, a = c.project.load_beats(aid), c.project.asset(aid)
        if not g or not g.beats_ms:
            continue
        problem = grid_problem(g, a.duration_ms, c.rules)
        if problem:
            return bad("beat_grid_valid", problem, "monotonic, inside the source, 40-220 BPM", a.original_filename)
        bpm.append(f"{g.bpm:.0f}")
    return ok("beat_grid_valid", f"{', '.join(bpm)} BPM", "monotonic, 40-220 BPM")


@gate("music_sections_valid")
def music_sections_valid(c: GateContext):
    grids = c.output.data.get("beats") or {}
    if not grids:
        return skip("music_sections_valid", "no music pulse to measure")
    lim, slack = c.rules["min_section_ms"], c.rules["section_slack_ms"]
    for aid in grids:
        g, a = c.project.load_beats(aid), c.project.asset(aid)
        if not g or not g.beats_ms:
            continue
        if not g.sections:
            return bad("music_sections_valid", "no section report", "intro/verse/drop/outro spans", a.original_filename)
        prev = 0
        for sec in g.sections:
            if sec.kind not in SECTION_KINDS:
                return bad("music_sections_valid", f"unknown section {sec.kind}", "intro, verse, drop or outro", a.original_filename)
            if sec.start_ms != prev or sec.end_ms <= sec.start_ms:
                return bad("music_sections_valid", f"section {sec.start_ms}-{sec.end_ms} ms",
                           "contiguous, non-empty sections", a.original_filename)
            if sec.end_ms > a.duration_ms + slack:
                return bad("music_sections_valid", f"section ends at {sec.end_ms} ms",
                           f"inside the source ({a.duration_ms} ms)", a.original_filename)
            if sec.end_ms - sec.start_ms < lim - slack:
                return bad("music_sections_valid", f"{sec.kind} of {sec.end_ms - sec.start_ms} ms",
                           f">= {lim} ms", a.original_filename)
            prev = sec.end_ms
        if abs(prev - a.duration_ms) > slack:
            return bad("music_sections_valid", f"sections cover {prev} of {a.duration_ms} ms", "the whole clip", a.original_filename)
        if g.meter:
            if g.meter not in (2, 3, 4):
                return bad("music_sections_valid", f"meter {g.meter}", "2, 3 or 4 beats per bar", a.original_filename)
            d = g.downbeats_ms
            if len(d) < 2 or any(y <= x for x, y in zip(d, d[1:])):
                return bad("music_sections_valid", f"{len(d)} downbeat(s)", "at least 2, strictly increasing", a.original_filename)
            if not all(any(abs(x - b) <= 50 for b in g.beats_ms) for x in d):
                return bad("music_sections_valid", "downbeat off the beat grid", "every downbeat on a measured beat", a.original_filename)
            gaps = sorted(y - x for x, y in zip(d, d[1:]))
            beat_gaps = sorted(y - x for x, y in zip(g.beats_ms, g.beats_ms[1:]))
            med, expect = gaps[len(gaps) // 2], g.meter * beat_gaps[len(beat_gaps) // 2]
            if abs(med - expect) > max(120, 0.2 * expect):
                return bad("music_sections_valid", f"downbeat spacing {med} ms", f"~{expect} ms ({g.meter} beats)", a.original_filename)
    return ok("music_sections_valid", f"{len(grids)} music asset(s)", f"sections >= {lim} ms, downbeats on the grid")
