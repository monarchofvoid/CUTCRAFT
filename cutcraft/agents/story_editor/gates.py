from __future__ import annotations

import math
import re

from ...brain.embeddings import CACHE_FILE, cluster_vectors
from ...core.store import read_json
from ...core.timebase import plan_duration_ms, words_for_clip
from ..gates import GateContext, bad, gate, ok, skip

END = re.compile(r"[.!?\u2026\u0964][\"')\]]*$")


@gate("embedding_index_valid")
def embedding_index_valid(c: GateContext):
    """Recorded topic clusters and near-duplicate pairs must match normalized vectors in the project's embedding cache."""
    data = (c.output.data.get("embeddings") if getattr(c, "output", None) is not None else None) or {}
    if not isinstance(data, dict) or data.get("provider", "none") == "none":
        return skip("embedding_index_valid", "no text embeddings measured (no embedding provider)")
    provider, model, dim = data.get("provider"), data.get("model"), data.get("dim")
    if not isinstance(provider, str) or not provider or not isinstance(model, str) or not model:
        return bad("embedding_index_valid", "missing embedding provider/model", "provider and model names")
    keys, cids = data.get("keys"), data.get("candidate_ids")
    if (not isinstance(cids, list) or not cids or any(not isinstance(x, str) or not x for x in cids)
            or len(set(cids)) != len(cids)):
        return bad("embedding_index_valid", "candidate ids missing or duplicated", "unique candidate ids", provider)
    if not isinstance(keys, list) or len(keys) != len(cids) or any(not isinstance(k, str) or not k for k in keys):
        return bad("embedding_index_valid", "embedding keys do not align with candidate ids", f"{len(cids)} key(s)", provider)
    if isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0:
        return bad("embedding_index_valid", f"dimension {dim!r}", "positive integer", provider)
    cache = read_json(c.project.analysis_path(CACHE_FILE), None)
    entries = cache.get("entries") if isinstance(cache, dict) else None
    if not isinstance(entries, dict):
        return bad("embedding_index_valid", "missing embedding cache", CACHE_FILE, provider)
    vectors: list[list[float]] = []
    for key in keys:
        e = entries.get(key)
        if not isinstance(e, dict):
            return bad("embedding_index_valid", f"missing cached embedding {key[:10]}", "cache entry", provider)
        if e.get("provider") != provider or e.get("model") != model:
            return bad("embedding_index_valid", f"cached embedding {key[:10]} provider/model mismatch", f"{provider}/{model}", provider)
        vec = e.get("vector")
        if not isinstance(vec, list) or len(vec) != dim:
            return bad("embedding_index_valid", f"cached embedding {key[:10]} dimension mismatch", f"{dim} values", provider)
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)) for x in vec):
            return bad("embedding_index_valid", f"cached embedding {key[:10]} has a non-finite value", "finite numbers", provider)
        norm = math.sqrt(sum(float(x) * float(x) for x in vec))
        if abs(norm - 1.0) > 5e-3:
            return bad("embedding_index_valid", f"cached embedding {key[:10]} norm {norm:.4f}", "1.0 +/- 0.005", provider)
        vectors.append([float(x) for x in vec])
    thr_t, thr_d = data.get("topic_similarity"), data.get("near_duplicate_cosine")
    for name, thr in (("topic_similarity", thr_t), ("near_duplicate_cosine", thr_d)):
        if isinstance(thr, bool) or not isinstance(thr, (int, float)) or not math.isfinite(float(thr)) or not 0.0 < float(thr) <= 1.0:
            return bad("embedding_index_valid", f"{name} {thr!r}", "number in (0, 1]", provider)
    try:
        topics, dups = cluster_vectors(cids, vectors, float(thr_t), float(thr_d))
    except ValueError as e:
        return bad("embedding_index_valid", str(e), "aligned normalized vectors", provider)
    if data.get("topics") != topics:
        return bad("embedding_index_valid", "recorded topic clusters do not match the embeddings", f"{len(topics)} recomputed cluster(s)", provider)
    if data.get("near_duplicates") != dups:
        return bad("embedding_index_valid", "recorded near-duplicate pairs do not match the embeddings", f"{len(dups)} recomputed pair(s)", provider)
    return ok("embedding_index_valid", f"{len(keys)} vector(s), {len(topics)} topic(s), {len(dups)} near-duplicate pair(s) verified", f"{provider} {dim}-d")


@gate("hook_present")
def hook_present(c: GateContext):
    p = c.plan_after
    if not p or not p.clips:
        return bad("hook_present", "no clips", ">= 1")
    first = p.clips[0]
    if first.role != "hook":
        return bad("hook_present", f"opening role '{first.role}'", "hook")
    t = c.transcripts.get(first.asset_id)
    if not t or t.is_placeholder:
        return ok("hook_present", "opening clip marked hook", detail="timing not measurable without a real transcript")
    ws = words_for_clip(first, t)
    off = (ws[0].start_ms - first.src_in_ms) if ws else None
    lim = c.rules["hook_start_max_ms"]
    return ok("hook_present", f"first word at +{off} ms", f"<= {lim} ms") if off is not None and off <= lim else bad("hook_present", f"first word at +{off} ms", f"<= {lim} ms", "dead air at the top of the opening clip")


@gate("duration_within_budget")
def duration_within_budget(c: GateContext):
    p = c.plan_after
    target, dur = p.brief.target_duration_s * 1000, plan_duration_ms(p)
    tol = max(c.rules["duration_tolerance_floor_ms"], target * c.rules["duration_tolerance_share"])
    return ok("duration_within_budget", f"{dur / 1000:.1f}s", f"{target / 1000:.0f}s +/- {tol / 1000:.1f}s") if abs(dur - target) <= tol else bad("duration_within_budget", f"{dur / 1000:.1f}s", f"{target / 1000:.0f}s +/- {tol / 1000:.1f}s")


@gate("no_mid_sentence_start_or_end")
def no_mid_sentence(c: GateContext):
    pause, viol, checked = c.rules["sentence_pause_ms"], 0, 0
    for cl in c.plan_after.clips:
        t = c.transcripts.get(cl.asset_id)
        if not t or t.is_placeholder or not t.words:
            continue
        ws = t.words
        inside = [i for i, w in enumerate(ws) if cl.src_in_ms <= (w.start_ms + w.end_ms) // 2 < cl.src_out_ms]
        if not inside:
            continue
        checked += 1
        i0, i1 = inside[0], inside[-1]
        starts = i0 == 0 or END.search(ws[i0 - 1].text) or ws[i0].start_ms - ws[i0 - 1].end_ms >= pause
        ends = i1 == len(ws) - 1 or END.search(ws[i1].text) or ws[i1 + 1].start_ms - ws[i1].end_ms >= pause
        viol += (0 if starts else 1) + (0 if ends else 1)
    if not checked:
        return skip("no_mid_sentence_start_or_end", "placeholder transcript")
    return ok("no_mid_sentence_start_or_end", f"{viol} violations in {checked} clip(s)", "0") if viol == 0 else bad("no_mid_sentence_start_or_end", f"{viol} violations", "0", "a clip starts or ends in the middle of a sentence")


@gate("all_selected_ids_valid")
def all_selected_ids_valid(c: GateContext):
    cands = {x.candidate_id: x for x in c.project.load_candidates()}
    for cl in c.plan_after.clips:
        x = cands.get(cl.candidate_id or "")
        if x is None:
            return bad("all_selected_ids_valid", f"unknown candidate {cl.candidate_id}", "a measured candidate id")
        if (x.source_start_ms, x.source_end_ms, x.asset_id) != (cl.src_in_ms, cl.src_out_ms, cl.asset_id):
            return bad("all_selected_ids_valid", f"clip differs from {x.candidate_id}", "exact candidate range", "a timestamp did not come from the analysis")
    return ok("all_selected_ids_valid", f"{len(c.plan_after.clips)} clip(s) match their candidates")
