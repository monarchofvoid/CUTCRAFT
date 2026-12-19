"""Text embeddings via an OpenAI-compatible `/embeddings` endpoint (Ollama, llama.cpp, vLLM, hosted).

Offline, disabled or on a malformed response, callers get provider `none` with a note instead of guessed vectors.
Vectors are L2-normalised and cached per project by (provider, model, text) so repeated runs do not re-embed the same
text. `cluster_vectors` turns normalised vectors into deterministic topic groups and near-duplicate pairs.
"""
from __future__ import annotations

import hashlib
import math

from ..config import Settings, get_settings
from ..core.store import Project, atomic_write_json, read_json

CACHE_FILE = "embeddings.json"
NORM_TOLERANCE = 5e-3


def cache_key(provider: str, model: str, text: str) -> str:
    return hashlib.sha256(f"{provider}\n{model}\n{text}".encode("utf-8")).hexdigest()


def _provider(s: Settings):
    from .providers.openai_compat import OpenAICompatProvider

    mode = (s.embed_provider or "auto").strip().lower()
    if mode == "none":
        return None, "text embeddings disabled (CUTCRAFT_EMBED_PROVIDER=none)"
    if mode not in ("auto", "openai_compat"):
        return None, f"unknown embedding provider mode '{mode}'"
    if mode == "auto":
        if s.llm_provider == "mock":
            return None, "no embedding provider (offline mock mode)"
        p = OpenAICompatProvider(s, role="embed")
        if not s.embed_base_url and not p.reachable():
            return None, "no embedding server reachable"
        return p, ""
    return OpenAICompatProvider(s, role="embed"), ""


def _valid_vector(vec, dim: int | None = None) -> bool:
    if not isinstance(vec, list) or not vec or (dim is not None and len(vec) != dim):
        return False
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)) for x in vec):
        return False
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    return norm > 0 and abs(norm - 1.0) <= NORM_TOLERANCE


def embed_texts(project: Project | None, texts: list[str], settings: Settings | None = None) -> dict:
    """Embed `texts`, using the project cache when present. Always returns a dict; failures degrade to provider none."""
    s = settings or get_settings()
    provider, unavailable = _provider(s)
    if provider is None:
        return {"provider": "none", "model": s.embed_model, "dim": 0, "vectors": [], "keys": [],
                "cached": False, "error": "", "note": unavailable}
    pname, model = provider.name, provider.model
    keys = [cache_key(pname, model, t) for t in texts]
    path = project.analysis_path(CACHE_FILE) if project is not None else None
    cache = read_json(path, {}) if path is not None else {}
    entries = cache.get("entries") if isinstance(cache, dict) and isinstance(cache.get("entries"), dict) else {}

    found: dict[str, list[float]] = {}
    missing: list[tuple[str, str]] = []
    for k, t in zip(keys, texts):
        if k in found or any(mk == k for mk, _mt in missing):
            continue
        e = entries.get(k)
        vec = e.get("vector") if isinstance(e, dict) and e.get("provider") == pname and e.get("model") == model else None
        if _valid_vector(vec):
            found[k] = vec
        else:
            missing.append((k, t))
    cached = not missing
    if missing:
        try:
            raw = provider.embed_texts([t for _k, t in missing])
            if len(raw) != len(missing):
                raise ValueError(f"got {len(raw)} vector(s) for {len(missing)} text(s)")
            dims = {len(v) for v in raw}
            if len(dims) != 1 or next(iter(dims)) <= 0:
                raise ValueError("inconsistent or empty embedding dimensions")
            dim = next(iter(dims))
            normed: dict[str, list[float]] = {}
            for (k, _t), vec in zip(missing, raw):
                if not isinstance(vec, list) or len(vec) != dim:
                    raise ValueError("embedding vector length mismatch")
                vals: list[float] = []
                for x in vec:
                    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
                        raise ValueError("embedding contains a non-finite value")
                    vals.append(float(x))
                n = math.sqrt(sum(x * x for x in vals))
                if n <= 1e-12:
                    raise ValueError("embedding vector has zero norm")
                v = [round(x / n, 6) for x in vals]
                normed[k] = v
                found[k] = v
            if path is not None:
                entries.update({k: {"provider": pname, "model": model, "vector": v} for k, v in normed.items()})
                atomic_write_json(path, {"version": 1, "entries": entries})
        except Exception as e:  # noqa: BLE001 - a model failure degrades to no embeddings, never a failed edit
            return {"provider": "none", "model": model, "dim": 0, "vectors": [], "keys": keys, "cached": False,
                    "error": f"{type(e).__name__}: {str(e)[:180]}", "note": "embedding request failed"}
    vectors = [found[k] for k in keys]
    note = (f"{len(missing)} text(s) embedded, {len(texts) - len(missing)} from cache" if missing
            else f"{len(texts)} text(s) from cache")
    return {"provider": pname, "model": model, "dim": len(vectors[0]) if vectors else 0, "vectors": vectors,
            "keys": keys, "cached": cached, "error": "", "note": note}


def cluster_vectors(candidate_ids: list[str], vectors: list[list[float]], topic_similarity: float,
                    near_duplicate_cosine: float) -> tuple[list[dict], list[dict]]:
    """Deterministic topic groups (connected components over cosine >= topic_similarity) and near-duplicate pairs."""
    if len(candidate_ids) != len(vectors):
        raise ValueError("candidate ids and vectors are not aligned")
    if not 0.0 < topic_similarity <= 1.0 or not 0.0 < near_duplicate_cosine <= 1.0:
        raise ValueError("similarity thresholds must be in (0, 1]")
    n = len(candidate_ids)
    dim = len(vectors[0]) if vectors else 0
    if any(len(v) != dim for v in vectors):
        raise ValueError("vectors have inconsistent dimensions")
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    near: list[dict] = []
    for i in range(n):
        for j in range(i + 1, n):
            cos = max(-1.0, min(1.0, sum(a * b for a, b in zip(vectors[i], vectors[j]))))
            if cos >= topic_similarity:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri
            if cos >= near_duplicate_cosine:
                near.append({"candidate_ids": [candidate_ids[i], candidate_ids[j]], "cosine": round(cos, 4)})
    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    ordered = sorted(groups.values(), key=lambda g: g[0])
    topics = [{"topic_id": f"t{k}", "candidate_ids": [candidate_ids[i] for i in g]} for k, g in enumerate(ordered)]
    return topics, near
