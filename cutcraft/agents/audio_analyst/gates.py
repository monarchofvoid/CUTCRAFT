from __future__ import annotations

from ...core.store import read_json
from ...media.beats import grid_problem
from ..gates import GateContext, bad, gate, ok, skip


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
