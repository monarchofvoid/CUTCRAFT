"""Media Brief (plan 3.1, Perceive): one compact, measured outline of the footage an LLM can read.

Built on demand from cached analysis - no model, no new stage, no invented numbers. A one-hour source cannot fit in a
prompt, so the top level is an outline (where each topic is spoken, by whom, how loud, what the shots look like) and the
existing get_transcript / get_shots / get_speakers tools drill down into any one source. An absent measurement is
reported as absent.

shortcut: the outline splits on pauses and length, not on topics; a source with no silence gaps becomes one long item.
Add a semantic topic pass when a model that fits the prompt budget is available.
"""
from __future__ import annotations

from ..core.store import Project, read_json

DARK, BRIGHT = 0.12, 0.88  # the colorist's exposure band (agents/colorist/rules.yaml)
QUIET_DB = -45.0           # mean loudness below this needs speech cleanup
SILENT_SHARE = 0.5         # more than half the source being silence is worth knowing
MAX_ITEMS = 40
MAX_CHARS = 4000
GAP_MS = 900               # a pause this long starts a new outline item
MAX_ITEM_MS = 20_000


def _mmss(ms: int) -> str:
    return f"{ms // 60_000}:{ms % 60_000 // 1000:02d}"


def _energy(rms: list[float], buckets: int = 24) -> list[int]:
    """Mean dBFS per equal slice of the source, so the shape of the loudness curve survives any source length."""
    if not rms:
        return []
    size = max(1, -(-len(rms) // buckets))
    return [round(sum(rms[i:i + size]) / len(rms[i:i + size])) for i in range(0, len(rms), size)]


def _outline(t, asset_id: str) -> list[dict]:
    chunks, cur = [], []
    for w in t.words:
        if cur and (w.start_ms - cur[-1].end_ms >= GAP_MS or w.end_ms - cur[0].start_ms >= MAX_ITEM_MS):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return [{"asset": asset_id, "at": _mmss(ch[0].start_ms), "sec": round((ch[-1].end_ms - ch[0].start_ms) / 1000, 1),
             "speaker": next((w.speaker for w in ch if w.speaker), ""), "text": " ".join(w.text for w in ch).strip()}
            for ch in chunks]


def build_media_brief(project: Project, *, max_items: int = MAX_ITEMS, max_chars: int = MAX_CHARS) -> dict:
    """The outline the story step reads: sources, what is said where, speakers, loudness curve, shots and real gaps."""
    sources, outline, flags = [], [], []
    chars = 0
    for a in project.footage():
        t = project.load_transcript(a.asset_id)
        d = project.load_diarisation(a.asset_id)
        face_provider, tracks = project.load_faces(a.asset_id)
        shot_provider, shots = project.load_shots(a.asset_id)
        rms = read_json(project.analysis_path(f"rms_{a.asset_id}.json"), [])
        sil = project.load_silences(a.asset_id)
        name = a.original_filename

        speech = "none" if not (t and t.words) else "placeholder" if t.is_placeholder else "real"
        sec = {}
        for turn in (d.turns if d else []):
            sec[turn.speaker] = sec.get(turn.speaker, 0) + (turn.end_ms - turn.start_ms)
        total = sum(sec.values())
        by_type: dict[str, int] = {}
        for s in shots:
            by_type[s.shot_type] = by_type.get(s.shot_type, 0) + 1
        silent_ms = sum(s.end_ms - s.start_ms for s in sil)
        sources.append({
            "asset_id": a.asset_id, "file": name, "sec": round(a.duration_ms / 1000, 1),
            "speech": speech, "silence_share": round(silent_ms / max(1, a.duration_ms), 2),
            "speakers": [{"id": k, "share": round(v / total, 2)} for k, v in sorted(sec.items(), key=lambda kv: -kv[1])],
            "energy_db": _energy(rms), "shots": by_type, "shot_provider": shot_provider, "faces": face_provider,
        })

        if speech == "none":
            flags.append(f"{name}: no speech found")
        elif speech == "placeholder":
            flags.append(f"{name}: the transcript is a placeholder (mock ASR), so there is no outline of what is said")
        if speech == "real" and len(outline) < max_items:
            for row in _outline(t, a.asset_id):
                if len(outline) >= max_items or chars + len(row["text"]) > max_chars:
                    break
                outline.append(row)
                chars += len(row["text"])
        if d is None or not d.turns:
            flags.append(f"{name}: speakers not separated (one voice, or no diarisation)")
        if face_provider == "none":
            flags.append(f"{name}: subjects are not tracked (no face detector), so framing cannot be checked")
        elif face_provider == "motion":
            flags.append(f"{name}: subjects tracked by motion only, so shot labels are 'unknown'")
        dark = sum(1 for s in shots if s.exposure < DARK)
        blown = sum(1 for s in shots if s.exposure > BRIGHT)
        if dark:
            flags.append(f"{name}: {dark} shot(s) are crushed (mean luma below {DARK})")
        if blown:
            flags.append(f"{name}: {blown} shot(s) are blown (mean luma above {BRIGHT})")
        if rms and sum(rms) / len(rms) < QUIET_DB:
            flags.append(f"{name}: the audio is quiet (mean {round(sum(rms) / len(rms))} dB), so speech cleanup is needed")
        if silent_ms / max(1, a.duration_ms) > SILENT_SHARE:
            flags.append(f"{name}: more than {int(SILENT_SHARE * 100)}% of the source is silence")

    music = []
    for a in project.assets():
        if a.role != "music":
            continue
        g = project.load_beats(a.asset_id)
        bpm = round(g.bpm, 1) if g else 0.0
        music.append({"file": a.original_filename, "sec": round(a.duration_ms / 1000, 1), "bpm": bpm})
        if not bpm:
            flags.append(f"music '{a.original_filename}' has no measurable pulse, so no beat-synced cuts")

    return {"sources": sources, "outline": outline, "music": music, "flags": flags}
