from __future__ import annotations

from math import isfinite
from pathlib import Path

from ...core.store import read_json, sha256_file
from ..gates import GateContext, bad, gate, ok, skip


@gate("scene_index_ok")
def scene_index_ok(c: GateContext):
    slack, kf_total, kf_have = c.rules["contiguity_slack_ms"], 0, 0
    for aid in c.output.data["assets"]:
        a = c.project.asset(aid)
        sc = sorted((s for s in c.project.load_scenes() if s.asset_id == aid), key=lambda s: s.start_ms)
        if not sc:
            return bad("scene_index_ok", "0 shots", ">= 1", a.original_filename)
        if sc[0].start_ms > slack or abs(sc[-1].end_ms - a.duration_ms) > slack:
            return bad("scene_index_ok", f"covers {sc[0].start_ms}-{sc[-1].end_ms} ms", f"0-{a.duration_ms} ms", a.original_filename)
        if any(abs(b.start_ms - a_.end_ms) > slack for a_, b in zip(sc, sc[1:])):
            return bad("scene_index_ok", "gap between shots", "contiguous", a.original_filename)
        kf_total += len(sc)
        kf_have += sum(1 for s in sc if s.keyframe and (c.project.root / s.keyframe).exists())
    share = kf_have / max(1, kf_total)
    return ok("scene_index_ok", f"contiguous, {share:.0%} keyframes") if share >= c.rules["min_keyframe_share"] else bad("scene_index_ok", f"{share:.0%} keyframes", f">= {c.rules['min_keyframe_share']:.0%}")


@gate("face_index_ok")
def face_index_ok(c: GateContext):
    providers = c.output.data.get("providers") or {}
    if not providers or all(p == "none" for p in providers.values()):
        return skip("face_index_ok", "no face detector available")
    for aid in c.output.data.get("assets") or []:
        a = c.project.asset(aid)
        report = read_json(c.project.analysis_path(f"faces_{aid}.json"), {})
        provider, tracks = c.project.load_faces(aid)
        if report.get("provider") != provider or providers.get(aid) != provider:
            return bad("face_index_ok", "face report provider differs from the run", provider, aid)
        model = report.get("model")
        if not isinstance(model, dict) or model.get("status") not in ("yunet", "motion", "failed"):
            return bad("face_index_ok", "face report has no model resolution", "model record", aid)
        if provider == "yunet":
            if model.get("status") != "yunet" or model.get("source") not in ("file", "cache", "fetched"):
                return bad("face_index_ok", f"provider yunet without a resolved model ({model.get('status')}/{model.get('source')})", "verified YuNet model", aid)
            mp = Path(str(model.get("path") or ""))
            if not mp.is_file():
                return bad("face_index_ok", "resolved face model file is missing", str(mp), aid)
            if model.get("sha256") != sha256_file(mp):
                return bad("face_index_ok", "face model hash mismatch", model.get("sha256"), aid)
        for t in tracks:
            ts = [b.t_ms for b in t.boxes]
            if any(b <= a_ for a_, b in zip(ts, ts[1:])):
                return bad("face_index_ok", "track times not increasing", "strictly increasing", t.track_id)
            if ts[-1] > a.duration_ms:
                return bad("face_index_ok", f"box at {ts[-1]} ms", f"<= {a.duration_ms} ms", t.track_id)
    return ok("face_index_ok", f"{len(providers)} asset(s) indexed")


@gate("shot_labels_assigned")
def shot_labels_assigned(c: GateContext):
    """A shot type is only labelable when a real face detector ran; the motion fallback is reported, not guessed."""
    face = c.output.data.get("providers") or {}
    total = labelled = 0
    for aid in c.output.data.get("assets") or []:
        if face.get(aid) != "yunet":
            continue
        _p, shots = c.project.load_shots(aid)
        total += len(shots)
        labelled += sum(1 for s in shots if s.shot_type != "unknown")
    if not total:
        return skip("shot_labels_assigned", "no face model: shot types cannot be told")
    share = labelled / total
    lim = c.rules["min_shot_label_share"]
    return ok("shot_labels_assigned", f"{labelled}/{total} shot(s) labelled ({share:.0%})", f">= {lim:.0%}") if share >= lim else bad(
        "shot_labels_assigned", f"{share:.0%}", f">= {lim:.0%}", "some shots have no type")


@gate("quality_scores_present")
def quality_scores_present(c: GateContext):
    checked = 0
    for aid in c.output.data.get("assets") or []:
        provider, shots = c.project.load_shots(aid)
        if provider == "none":
            continue
        for s in shots:
            checked += 1
            vals = (s.sharpness, s.exposure, s.motion, s.noise)
            if not all(isfinite(v) and v >= 0 for v in vals) or s.exposure > 1:
                return bad("quality_scores_present", f"shot {s.shot_id}: {vals}", "finite, >= 0, exposure 0..1")
    if not checked:
        return skip("quality_scores_present", "no measured shots")
    return ok("quality_scores_present", f"{checked} shot(s) scored")


@gate("saliency_scores_present")
def saliency_scores_present(c: GateContext):
    """Per-shot saliency centre/strength/area must be finite and inside their ranges; skipped when no shots were measured."""
    checked = 0
    for aid in c.output.data.get("assets") or []:
        provider, shots = c.project.load_shots(aid)
        if provider == "none":
            continue
        for s in shots:
            checked += 1
            vals = (s.salient_x, s.salient_y, s.saliency_strength, s.saliency_area)
            if not all(isfinite(v) for v in vals):
                return bad("saliency_scores_present", f"shot {s.shot_id}: non-finite saliency {vals}", "finite values")
            if not (0 <= s.salient_x <= 1 and 0 <= s.salient_y <= 1):
                return bad("saliency_scores_present", f"shot {s.shot_id}: centre ({s.salient_x}, {s.salient_y})", "centre in 0..1")
            if not (0 <= s.saliency_strength <= 1 and 0 <= s.saliency_area <= 1):
                return bad("saliency_scores_present", f"shot {s.shot_id}: strength {s.saliency_strength}, area {s.saliency_area}", "strength and area in 0..1")
            if s.saliency_strength > 0 and s.saliency_area <= 0:
                return bad("saliency_scores_present", f"shot {s.shot_id}: strength {s.saliency_strength} with zero area", "area > 0 when strength > 0")
    if not checked:
        return skip("saliency_scores_present", "no measured shots")
    return ok("saliency_scores_present", f"{checked} shot(s) saliency scored")


@gate("shot_captions_valid")
def shot_captions_valid(c: GateContext):
    """Vision captions must match the scene index; skipped when no vision provider produced any."""
    cap_max = c.rules.get("max_caption_chars", 280)
    ran = {aid: p for aid, p in (c.output.data.get("caption_providers") or {}).items() if p and p != "none"}
    if not ran:
        return skip("shot_captions_valid", "no vision model produced shot captions")
    checked = 0
    for aid, cprov in ran.items():
        rep = read_json(c.project.analysis_path(f"vlm_captions_{aid}.json"), None)
        shots = rep.get("shots") if isinstance(rep, dict) else None
        if not isinstance(shots, list) or rep.get("provider") != cprov:
            return bad("shot_captions_valid", "missing or mismatched caption report", cprov, aid)
        scenes = sorted((s for s in c.project.load_scenes() if s.asset_id == aid), key=lambda s: s.start_ms)
        by_id = {s.get("shot_id"): s for s in shots if isinstance(s, dict)}
        if len(shots) != len(scenes) or len(by_id) != len(scenes):
            return bad("shot_captions_valid", f"{len(shots)} caption(s)", f"{len(scenes)} shot(s)", aid)
        for sc in scenes:
            s = by_id.get(sc.scene_id)
            if s is None or s.get("asset_id") != aid or s.get("start_ms") != sc.start_ms or s.get("end_ms") != sc.end_ms:
                return bad("shot_captions_valid", f"caption '{sc.scene_id}' does not match its shot", "same id and ms", aid)
            cap = str(s.get("caption") or "")
            if s.get("error") or not cap.strip():
                return bad("shot_captions_valid", f"shot {sc.scene_id}: {s.get('error') or 'empty caption'}", "non-empty caption", aid)
            if len(cap) > cap_max:
                return bad("shot_captions_valid", f"shot {sc.scene_id}: {len(cap)} chars", f"<= {cap_max} chars", aid)
            if not s.get("provider") or s.get("provider") == "none" or not s.get("keyframe_sha256"):
                return bad("shot_captions_valid", f"shot {sc.scene_id}: missing provider/keyframe hash", "provider + keyframe_sha256", aid)
            checked += 1
    return ok("shot_captions_valid", f"{checked} shot caption(s) valid")


@gate("ocr_frames_valid")
def ocr_frames_valid(c: GateContext):
    """On-screen text must match the scene index and keyframe/provider; empty text is valid (no text seen)."""
    cap_max = c.rules.get("max_ocr_chars", 300)
    ran = {aid: p for aid, p in (c.output.data.get("ocr_providers") or {}).items() if p and p != "none"}
    if not ran:
        return skip("ocr_frames_valid", "no vision model read on-screen text")
    checked = 0
    for aid, cprov in ran.items():
        rep = read_json(c.project.analysis_path(f"ocr_{aid}.json"), None)
        shots = rep.get("shots") if isinstance(rep, dict) else None
        if not isinstance(shots, list) or rep.get("provider") != cprov:
            return bad("ocr_frames_valid", "missing or mismatched OCR report", cprov, aid)
        scenes = sorted((s for s in c.project.load_scenes() if s.asset_id == aid), key=lambda s: s.start_ms)
        by_id = {s.get("shot_id"): s for s in shots if isinstance(s, dict)}
        if len(shots) != len(scenes) or len(by_id) != len(scenes):
            return bad("ocr_frames_valid", f"{len(shots)} OCR shot(s)", f"{len(scenes)} shot(s)", aid)
        for sc in scenes:
            s = by_id.get(sc.scene_id)
            if s is None or s.get("asset_id") != aid or s.get("start_ms") != sc.start_ms or s.get("end_ms") != sc.end_ms:
                return bad("ocr_frames_valid", f"OCR '{sc.scene_id}' does not match its shot", "same id and ms", aid)
            text = s.get("text")
            if s.get("error") or not isinstance(text, str):
                return bad("ocr_frames_valid", f"shot {sc.scene_id}: {s.get('error') or 'text is not a string'}", "no error, string text", aid)
            if len(text) > cap_max:
                return bad("ocr_frames_valid", f"shot {sc.scene_id}: {len(text)} chars", f"<= {cap_max} chars", aid)
            if not s.get("provider") or s.get("provider") == "none" or not s.get("keyframe_sha256"):
                return bad("ocr_frames_valid", f"shot {sc.scene_id}: missing provider/keyframe hash", "provider + keyframe_sha256", aid)
            checked += 1
    return ok("ocr_frames_valid", f"{checked} shot OCR result(s) valid")


@gate("active_speaker_valid")
def active_speaker_valid(c: GateContext):
    """Visual active-speaker report: skipped when no face model produced mouth-motion matches."""
    ran = {aid: p for aid, p in (c.output.data.get("active_speaker_providers") or {}).items() if p and p != "none"}
    if not ran:
        return skip("active_speaker_valid", "no diarised turns or no face model for visual active speaker")
    min_corr = c.rules.get("min_active_speaker_corr", 0.25)
    checked = 0
    for aid, prov in ran.items():
        rep = read_json(c.project.analysis_path(f"active_speaker_{aid}.json"), None)
        if not isinstance(rep, dict) or rep.get("provider") != prov or rep.get("asset_id") != aid:
            return bad("active_speaker_valid", "missing or mismatched active-speaker report", prov, aid)
        _fp, face_tracks = c.project.load_faces(aid)
        track_ids = {t.track_id for t in face_tracks}
        if set(rep.get("tracks") or []) != track_ids:
            return bad("active_speaker_valid", "track list differs from face tracks", "same track ids", aid)
        d = c.project.load_diarisation(aid)
        turns = rep.get("turns") or []
        if d is None or len(turns) != len(d.turns):
            return bad("active_speaker_valid", f"{len(turns)} turn(s)", f"{len(d.turns) if d else 0} diarised turn(s)", aid)
        for t, u in zip(turns, d.turns):
            if (t.get("speaker"), t.get("start_ms"), t.get("end_ms")) != (u.speaker, u.start_ms, u.end_ms):
                return bad("active_speaker_valid", f"turn {t.get('speaker')} does not match diarisation", "same speaker and ms", aid)
            tid, corr, margin = t.get("track_id"), t.get("correlation"), t.get("margin")
            if tid is not None:
                if tid not in track_ids:
                    return bad("active_speaker_valid", f"unknown track id '{tid}'", "known face track", aid)
                if not isinstance(corr, (int, float)) or not isfinite(corr) or not (-1.0 <= corr <= 1.0):
                    return bad("active_speaker_valid", f"bad correlation {corr}", "-1..1", aid)
                if corr < min_corr:
                    return bad("active_speaker_valid", f"correlation {corr}", f">= {min_corr}", aid)
                if not isinstance(margin, (int, float)) or not isfinite(margin) or margin < 0:
                    return bad("active_speaker_valid", f"bad margin {margin}", ">= 0", aid)
                if t.get("ambiguous"):
                    return bad("active_speaker_valid", "assigned turn marked ambiguous", "not ambiguous", aid)
            checked += 1
        if rep.get("assigned") != sum(1 for t in turns if t.get("track_id") is not None):
            return bad("active_speaker_valid", f"assigned={rep.get('assigned')}", "count of assigned turns", aid)
        if rep.get("ambiguous") != sum(1 for t in turns if t.get("ambiguous")):
            return bad("active_speaker_valid", f"ambiguous={rep.get('ambiguous')}", "count of ambiguous turns", aid)
        total: dict[str, int] = {}
        won: dict[str, dict[str, int]] = {}
        for t in turns:
            total[t["speaker"]] = total.get(t["speaker"], 0) + (t["end_ms"] - t["start_ms"])
            if t.get("track_id") is not None:
                b = won.setdefault(t["speaker"], {})
                b[t["track_id"]] = b.get(t["track_id"], 0) + (t["end_ms"] - t["start_ms"])
        for speaker, tid in (rep.get("speaker_tracks") or {}).items():
            if tid not in track_ids:
                return bad("active_speaker_valid", f"speaker {speaker} mapped to unknown track '{tid}'", "known face track", aid)
            if won.get(speaker, {}).get(tid, 0) < 0.5 * total.get(speaker, 0):
                return bad("active_speaker_valid", f"speaker {speaker} -> {tid} is not the majority match", ">= 50% of turn time", aid)
    return ok("active_speaker_valid", f"{checked} turn(s) validated") if checked else skip("active_speaker_valid", "no speaker turns checked")
