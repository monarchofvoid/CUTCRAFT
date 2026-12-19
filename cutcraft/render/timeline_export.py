"""Timeline interchange export (v0.5 plan renderer / cross-cutting `export_timeline`).

Exports the main story cut to CMX3600 EDL, FCPXML and OpenTimelineIO JSON. Source ranges, timeline order and speed
are carried; transitions are flattened to cuts (reported), and captions, overlays, music/SFX, colour and crop/transform
are not represented (also reported). No third-party dependency: EDL/FCPXML are text/XML, OTIO is the documented JSON
schema. An unsupported plan degrades to provider `none` with the error instead of writing a wrong timeline.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

from ..core.schemas import EditPlan
from ..core.store import Project, atomic_write_json, sha256_file
from ..core.timebase import clip_length_ms, layout

FORMATS = ("edl", "fcpxml", "otio")
PROVIDER = "timeline_v1"
OMITTED = ["captions", "overlays", "music and sound effects", "colour grade", "crop/transform", "audio effects"]
TC_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2}):(\d{2})$")


def frames_for_ms(ms: int, fps: int) -> int:
    return int(round(ms * fps / 1000))


def timecode(frames: int, fps: int) -> str:
    frames = max(0, int(frames))
    ff = frames % fps
    total = frames // fps
    return f"{total // 3600:02d}:{(total // 60) % 60:02d}:{total % 60:02d}:{ff:02d}"


def parse_timecode(text: str, fps: int) -> int:
    m = TC_RE.match(text or "")
    if not m:
        raise ValueError(f"bad timecode {text!r}")
    h, mi, s, f = (int(x) for x in m.groups())
    if f >= fps:
        raise ValueError(f"frame {f} outside {fps} fps timecode")
    return ((h * 60 + mi) * 60 + s) * fps + f


def timeline_segments(plan: EditPlan) -> tuple[list[dict], list[dict]]:
    """Flattened main-story cut (transitions become adjacent cuts) plus the transitions that were flattened."""
    out, transitions, cursor = [], [], 0
    for p in layout(plan):
        c = p.clip
        length = clip_length_ms(c)
        start, end = cursor, cursor + length
        out.append({"clip_id": c.id, "asset_id": c.asset_id, "role": c.role, "src_in_ms": c.src_in_ms,
                    "src_out_ms": c.src_out_ms, "source_ms": c.source_ms, "speed": c.speed,
                    "tl_start_ms": start, "tl_end_ms": end})
        if p.overlap_ms:
            transitions.append({"clip_id": c.id, "kind": c.transition_in.kind, "duration_ms": p.overlap_ms})
        cursor = end
    return out, transitions


def _fcp_time(ms: int) -> str:
    f = Fraction(int(ms), 1000)
    return f"{f.numerator}s" if f.denominator == 1 else f"{f.numerator}/{f.denominator}s"


def parse_fcp_time(text: str) -> int:
    """FCPXML time (``5s``, ``1001/30000s``) -> integer milliseconds."""
    t = (text or "").strip()
    if not t.endswith("s") or not t[:-1]:
        raise ValueError(f"bad FCPXML time {text!r}")
    return int(round(Fraction(t[:-1]) * 1000))


def _safe(text: str) -> str:
    return " ".join(str(text).replace("\r", " ").replace("\n", " ").split())[:120]


def build_edl(plan: EditPlan, segments: list[dict]) -> str:
    fps = plan.profile.fps
    lines = [f"TITLE: {_safe(plan.title or plan.project_id)}", "FCM: NON-DROP FRAME", ""]
    for i, s in enumerate(segments, 1):
        src_in, src_out = frames_for_ms(s["src_in_ms"], fps), frames_for_ms(s["src_out_ms"], fps)
        rec_in, rec_out = frames_for_ms(s["tl_start_ms"], fps), frames_for_ms(s["tl_end_ms"], fps)
        lines.append(f"{i:03d}  AX       V     C        {timecode(src_in, fps)} {timecode(src_out, fps)} "
                     f"{timecode(rec_in, fps)} {timecode(rec_out, fps)}")
        lines.append(f"* FROM CLIP NAME: {_safe(s['clip_id'])}")
        lines.append(f"* CUTCRAFT CLIP ID: {_safe(s['clip_id'])}")
        lines.append(f"* CUTCRAFT SPEED: {s['speed']}")
        lines.append("")
    return "\n".join(lines)


def parse_edl(text: str, fps: int) -> list[dict]:
    events: list[dict] = []
    for line in (text or "").splitlines():
        m = re.match(r"^(\d{3,})\s+\S+\s+V\s+([CD])\s+(?:(\d+)\s+)?(\d{2}:\d{2}:\d{2}:\d{2})\s+"
                     r"(\d{2}:\d{2}:\d{2}:\d{2})\s+(\d{2}:\d{2}:\d{2}:\d{2})\s+(\d{2}:\d{2}:\d{2}:\d{2})", line)
        if not m:
            continue
        events.append({"event": int(m.group(1)), "code": m.group(2),
                       "src_in": parse_timecode(m.group(4), fps), "src_out": parse_timecode(m.group(5), fps),
                       "rec_in": parse_timecode(m.group(6), fps), "rec_out": parse_timecode(m.group(7), fps)})
    return events


def build_fcpxml(project: Project, plan: EditPlan, segments: list[dict]) -> str:
    fps = plan.profile.fps
    root = ET.Element("fcpxml", {"version": "1.9"})
    res = ET.SubElement(root, "resources")
    ET.SubElement(res, "format", {"id": "r1", "name": f"CUTCRAFT {plan.profile.width}x{plan.profile.height} {fps}p",
                                  "frameDuration": f"1/{fps}s", "width": str(plan.profile.width),
                                  "height": str(plan.profile.height)})
    assets = {a.asset_id: a for a in project.assets()}
    used: dict[str, str] = {}
    for s in segments:
        aid = s["asset_id"]
        if aid in used:
            continue
        a = assets.get(aid)
        if a is None:
            raise ValueError(f"unknown asset {aid}")
        ref = f"a{len(used) + 1}"
        used[aid] = ref
        dur = max(int(a.duration_ms), s["src_out_ms"])
        el = ET.SubElement(res, "asset", {"id": ref, "name": aid, "start": "0s", "duration": _fcp_time(dur),
                                          "hasVideo": "1", "hasAudio": "1" if a.has_audio else "0", "format": "r1"})
        ET.SubElement(el, "media-rep", {"kind": "original-media", "src": project.resolve(a.relative_path).as_uri()})
    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", {"name": "CUTCRAFT"})
    proj = ET.SubElement(event, "project", {"name": _safe(plan.title or plan.project_id)})
    duration = segments[-1]["tl_end_ms"] if segments else 0
    seq = ET.SubElement(proj, "sequence", {"format": "r1", "duration": _fcp_time(duration),
                                           "tcStart": "0s", "tcFormat": "NDF"})
    spine = ET.SubElement(seq, "spine")
    for s in segments:
        clip = ET.SubElement(spine, "asset-clip", {
            "ref": used[s["asset_id"]], "name": _safe(s["clip_id"]),
            "offset": _fcp_time(s["tl_start_ms"]), "start": _fcp_time(s["src_in_ms"]),
            "duration": _fcp_time(s["tl_end_ms"] - s["tl_start_ms"])})
        if abs(float(s["speed"]) - 1.0) > 1e-9:
            tm = ET.SubElement(clip, "timeMap")
            ET.SubElement(tm, "timept", {"time": "0s", "value": "0s", "interp": "linear"})
            ET.SubElement(tm, "timept", {"time": _fcp_time(s["tl_end_ms"] - s["tl_start_ms"]),
                                         "value": _fcp_time(s["source_ms"]), "interp": "linear"})
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding="unicode")


def parse_fcpxml(text: str) -> dict:
    root = ET.fromstring(text)
    if root.tag != "fcpxml":
        raise ValueError("not an FCPXML document")
    seq = root.find(".//sequence")
    if seq is None:
        raise ValueError("FCPXML has no sequence")
    clips = []
    for el in root.findall(".//spine/asset-clip"):
        tm = el.find("timeMap")
        speed_ms = None
        if tm is not None:
            pts = tm.findall("timept")
            if len(pts) != 2:
                raise ValueError("timeMap must have two timepts")
            speed_ms = parse_fcp_time(pts[1].get("value", ""))
        clips.append({"ref": el.get("ref"), "offset_ms": parse_fcp_time(el.get("offset", "")),
                      "start_ms": parse_fcp_time(el.get("start", "")),
                      "duration_ms": parse_fcp_time(el.get("duration", "")), "source_ms": speed_ms})
    return {"duration_ms": parse_fcp_time(seq.get("duration", "")), "format": seq.get("format"), "clips": clips}


def build_otio(project: Project, plan: EditPlan, segments: list[dict]) -> dict:
    assets = {a.asset_id: a for a in project.assets()}
    children = []
    for s in segments:
        a = assets.get(s["asset_id"])
        if a is None:
            raise ValueError(f"unknown asset {s['asset_id']}")
        effects = []
        if abs(float(s["speed"]) - 1.0) > 1e-9:
            effects.append({"OTIO_SCHEMA": "LinearTimeWarp.1", "name": "speed",
                            "time_scalar": float(s["speed"]), "metadata": {}})
        children.append({
            "OTIO_SCHEMA": "Clip.1", "name": s["clip_id"], "enabled": True,
            "source_range": {"OTIO_SCHEMA": "TimeRange.1",
                             "start_time": {"OTIO_SCHEMA": "RationalTime.1", "rate": 1000.0, "value": s["src_in_ms"]},
                             "duration": {"OTIO_SCHEMA": "RationalTime.1", "rate": 1000.0, "value": s["source_ms"]}},
            "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "name": Path(a.relative_path).name,
                                "target_url": project.resolve(a.relative_path).as_uri(),
                                "available_range": {"OTIO_SCHEMA": "TimeRange.1",
                                                    "start_time": {"OTIO_SCHEMA": "RationalTime.1", "rate": 1000.0, "value": 0},
                                                    "duration": {"OTIO_SCHEMA": "RationalTime.1", "rate": 1000.0,
                                                                 "value": max(int(a.duration_ms), s["src_out_ms"])}},
                                "metadata": {}},
            "metadata": {"cutcraft": {"asset_id": s["asset_id"], "role": s["role"], "speed": s["speed"],
                                      "tl_start_ms": s["tl_start_ms"], "tl_end_ms": s["tl_end_ms"]}},
            "effects": effects, "markers": [],
        })
    track = {"OTIO_SCHEMA": "Track.1", "name": "V1", "kind": "Video", "metadata": {}, "source_range": None,
             "effects": [], "markers": [], "children": children}
    stack = {"OTIO_SCHEMA": "Stack.1", "name": "tracks", "metadata": {}, "source_range": None,
             "effects": [], "markers": [], "children": [track]}
    return {"OTIO_SCHEMA": "Timeline.1", "name": _safe(plan.title or plan.project_id), "global_start_time": None,
            "metadata": {"cutcraft": {"project_id": plan.project_id, "revision": plan.revision,
                                      "fps": plan.profile.fps, "duration_ms": segments[-1]["tl_end_ms"] if segments else 0}},
            "tracks": stack, "effects": [], "markers": []}


def parse_otio(doc: dict) -> list[dict]:
    if not isinstance(doc, dict) or doc.get("OTIO_SCHEMA") != "Timeline.1":
        raise ValueError("not an OTIO Timeline")
    tracks = doc.get("tracks") or {}
    track = next((t for t in tracks.get("children", []) if t.get("OTIO_SCHEMA") == "Track.1"), None)
    if track is None:
        raise ValueError("OTIO has no track")
    out = []
    for clip in track.get("children", []):
        if clip.get("OTIO_SCHEMA") != "Clip.1":
            raise ValueError("OTIO track contains a non-clip item")
        sr = clip.get("source_range") or {}
        start = (sr.get("start_time") or {}).get("value")
        dur = (sr.get("duration") or {}).get("value")
        if not isinstance(start, (int, float)) or not isinstance(dur, (int, float)):
            raise ValueError("OTIO clip has no millisecond source range")
        meta = ((clip.get("metadata") or {}).get("cutcraft") or {})
        speed = meta.get("speed", 1.0)
        warps = [e for e in clip.get("effects", []) if e.get("OTIO_SCHEMA") == "LinearTimeWarp.1"]
        if warps:
            speed = warps[0].get("time_scalar")
        out.append({"clip_id": clip.get("name"), "asset_id": meta.get("asset_id"), "start_ms": int(start),
                    "duration_ms": int(dur), "speed": speed, "tl_start_ms": meta.get("tl_start_ms"),
                    "tl_end_ms": meta.get("tl_end_ms")})
    return out


def export_timeline(project: Project, manifest: dict) -> dict:
    """Write EDL/FCPXML/OTIO beside the render and a report; failures degrade to provider none."""
    rid = manifest["render_id"]
    outdir = Path(manifest["path"]).parent
    report_rel = f"reports/timeline_{rid}.json"
    paths = {fmt: (outdir / f"{rid}.{fmt}").as_posix() for fmt in FORMATS}
    base = {"render_id": rid, "provider": "none", "project_id": "", "plan_revision": 0, "fps": 0,
            "width": 0, "height": 0, "duration_ms": 0, "segments": [], "transitions_flattened": [],
            "omitted": list(OMITTED), "formats": {fmt: {"path": paths[fmt], "sha256": ""} for fmt in FORMATS},
            "report_path": report_rel, "error": ""}
    try:
        plan = project.plan()
        if plan is None:
            raise ValueError("there is no edit plan to export")
        segments, transitions = timeline_segments(plan)
        if not segments:
            raise ValueError("the timeline is empty")
        texts = {"edl": build_edl(plan, segments), "fcpxml": build_fcpxml(project, plan, segments)}
        docs = {"otio": build_otio(project, plan, segments)}
        for fmt in ("edl", "fcpxml"):
            tmp = project.resolve(paths[fmt]).with_suffix(f".part.{fmt}")
            tmp.write_text(texts[fmt], encoding="utf-8")
            tmp.replace(project.resolve(paths[fmt]))
        tmp = project.resolve(paths["otio"]).with_suffix(".part.otio")
        tmp.write_text(json.dumps(docs["otio"], indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(project.resolve(paths["otio"]))
        base.update(provider=PROVIDER, project_id=plan.project_id, plan_revision=plan.revision,
                    fps=plan.profile.fps, width=plan.profile.width, height=plan.profile.height,
                    duration_ms=segments[-1]["tl_end_ms"], segments=segments, transitions_flattened=transitions,
                    formats={fmt: {"path": paths[fmt], "sha256": sha256_file(project.resolve(paths[fmt]))}
                             for fmt in FORMATS})
    except Exception as e:  # noqa: BLE001 - an export failure never breaks the render
        base["error"] = f"{type(e).__name__}: {str(e)[:180]}"
    atomic_write_json(project.resolve(report_rel), base)
    return base
