"""Regression guard (plan 10.5): a re-edit may change what was asked and NOTHING else.
Two layers: (1) plan-structural - a diff of the plan against the baseline version, checked against what each change type is entitled to touch;
(2) visual - perceptual hashes of frames from clips outside the scope, compared between the old and new render.
The visual layer is a heuristic (dHash, caption band excluded); the structural layer is exact."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass, field

from ..config import get_settings
from ..core.schemas import EditPlan
from ..core.timebase import clip_length_ms, layout
from .report import RegressionResult

PLAN_KEYS = ("profile", "brief", "title", "story", "clips", "captions", "audio", "overlays", "sounds", "locks", "word_fixes")
RIGHTS = {
    "captions.style": {"captions"}, "captions.toggle": {"captions"}, "captions.readability_fix": {"captions"}, "captions.text": {"word_fixes"},
    "timing.": {"clips"}, "content.": {"clips", "brief", "title", "story"},
    "audio.music": {"audio"}, "audio.levels": {"audio"}, "audio.loudness_correct": {"audio"}, "audio.cleanup": {"clips"},
    "audio.sfx": {"sounds", "audio"}, "audio.beat_sync": {"sounds", "audio"},
    "transition.set": {"clips"}, "framing.": {"clips"}, "color.": {"clips"}, "motion.": {"clips"}, "graphics.": {"overlays"},
}
DHASH_MAX_DISTANCE = 10      # of 64 bits; tuned so re-encoding noise passes and a different shot fails (see tests)


@dataclass
class Baseline:
    plan: EditPlan | None
    revision: int = 0
    render: dict | None = None                 # manifest of the render that matches `revision`
    scope_clip_ids: set = field(default_factory=set)
    whole: bool = True                         # the change applies to the whole video
    change_types: set = field(default_factory=set)


def rights_for(change_types: set) -> set:
    out: set = set()
    for ct in change_types:
        for k, v in RIGHTS.items():
            if ct == k or (k.endswith(".") and ct.startswith(k)):
                out |= v
    return out


def structural_check(b: Baseline, after: EditPlan) -> list[str]:
    if b.plan is None:
        return []
    rights = rights_for(b.change_types)
    bad: list[str] = []
    bd, ad = b.plan.model_dump(), after.model_dump()
    for k in PLAN_KEYS:
        if k == "clips" or bd[k] == ad[k]:
            continue
        if k not in rights:
            bad.append(f"'{k}' was changed but the request only entitles: {', '.join(sorted(rights)) or 'nothing'}")
    if "clips" not in rights:
        if bd["clips"] != ad["clips"]:
            bad.append("clips were changed but this request does not touch the timeline")
        return bad
    only_transitions = b.change_types <= {"transition.set"}
    before = {c.id: c for c in b.plan.clips}
    now = {c.id: c for c in after.clips}
    for cid, old in before.items():
        in_scope = b.whole or cid in b.scope_clip_ids
        new = now.get(cid)
        if only_transitions:
            if new is None:
                bad.append(f"clip {cid} was removed by a transition-only change")
            elif {**old.model_dump(), "transition_in": None} != {**new.model_dump(), "transition_in": None}:
                bad.append(f"clip {cid} changed beyond its transition")
            continue
        if in_scope:
            continue
        if new is None:
            bad.append(f"clip {cid} outside the requested part was removed")
        elif new.model_dump() != old.model_dump():
            bad.append(f"clip {cid} outside the requested part was modified")
    keep_before = [c.id for c in b.plan.clips if (not b.whole and c.id not in b.scope_clip_ids) or only_transitions]
    keep_after = [c.id for c in after.clips if c.id in set(keep_before)]
    if keep_after != [i for i in keep_before if i in now]:
        bad.append("clips outside the requested part were reordered")
    return bad


def _dhash(path, t_s: float, caption_pos: str | None) -> int | None:
    """9x8 grayscale difference hash of one frame, ignoring the band where captions live."""
    crop = {"bottom": "crop=iw:ih*0.55:0:0,", "top": "crop=iw:ih*0.55:0:ih*0.45,", "center": "crop=iw:ih*0.3:0:0,"}.get(caption_pos or "", "")
    cmd = [get_settings().ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-ss", f"{max(0.0, t_s):.3f}", "-i", str(path), "-frames:v", "1", "-vf", f"{crop}scale=9:8:flags=area,format=gray", "-f", "rawvideo", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=60)
    except Exception:  # noqa: BLE001
        return None
    if r.returncode != 0 or len(r.stdout) < 72:
        return None
    px = r.stdout[:72]
    h = 0
    for y in range(8):
        for x in range(8):
            h = (h << 1) | (1 if px[y * 9 + x] > px[y * 9 + x + 1] else 0)
    return h


def visual_check(project, b: Baseline, after: EditPlan, manifest: dict, max_samples: int = 6) -> tuple[list[str], int]:
    if b.plan is None or b.render is None:
        return [], 0
    old_path, new_path = project.resolve(b.render["path"]), project.resolve(manifest["path"])
    if not (old_path.exists() and new_path.exists()):
        return [], 0
    before, now = {p.clip.id: p for p in layout(b.plan)}, {p.clip.id: p for p in layout(after)}
    same = [cid for cid, p in before.items() if cid in now and p.clip.model_dump() == now[cid].clip.model_dump() and (b.whole or cid not in b.scope_clip_ids)
            and clip_length_ms(p.clip) >= 800]
    if not same:
        return [], 0
    step = max(1, len(same) // max_samples)
    bad, n = [], 0
    pos = after.captions.position if after.captions.enabled else None
    for cid in same[::step][:max_samples]:
        a, c = before[cid], now[cid]
        ta, tc = (a.tl_start_ms + a.length_ms / 2) / 1000, (c.tl_start_ms + c.length_ms / 2) / 1000
        ha, hc = _dhash(old_path, ta, pos), _dhash(new_path, tc, pos)
        if ha is None or hc is None:
            continue
        n += 1
        d = bin(ha ^ hc).count("1")
        if d > DHASH_MAX_DISTANCE:
            bad.append(f"clip {cid} looks different from the previous version (frame hash distance {d}/64)")
    return bad, n


def run_regression(project, b: Baseline | None, after: EditPlan, manifest: dict) -> RegressionResult:
    if b is None or b.plan is None:
        return RegressionResult(status="skipped", detail="no earlier version to compare against")
    st = structural_check(b, after)
    vis: list[str] = []
    n = 0
    skip_note = ""
    if "captions" in rights_for(b.change_types):
        skip_note = "visual comparison skipped: this change restyles captions on every frame"
    elif b.render is None:
        skip_note = "no earlier render to compare pixels with: structural check only"
    else:
        vis, n = visual_check(project, b, after, manifest)
        if n == 0:
            skip_note = "no unchanged clip long enough to sample: structural check only"
    ok = not st and not vis
    return RegressionResult(status="passed" if ok else "failed", structural=st, visual=vis, checked_frames=n, detail=skip_note or f"{n} frame(s) outside the change matched the previous version")
