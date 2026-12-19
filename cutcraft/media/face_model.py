"""YuNet face model resolution and auto-fetch (v0.5 Wave A visual_analyst).

CUTCRAFT_FACE_MODEL:
  - a path to a YuNet ONNX file: use it;
  - "auto": use <home>/models/face_detection_yunet_2023mar.onnx, downloading it from the pinned OpenCV Zoo
    (Apache-2.0) URL and checking the pinned SHA-256 first when missing or stale;
  - empty (default): no model, the motion-centroid fallback runs.

Nothing is downloaded unless "auto" is set. A failed download or checksum mismatch returns status "failed" with the
error and leaves no partial file, so callers fall back to motion and record why.
"""
from __future__ import annotations

import urllib.request
from pathlib import Path

from ..config import get_settings
from ..core.store import sha256_file

MODEL_FILENAME = "face_detection_yunet_2023mar.onnx"
MODEL_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
MODEL_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
MODEL_BYTES = 232589
DOWNLOAD_TIMEOUT_S = 30
MAX_DOWNLOAD_BYTES = 4_000_000


def cache_path(settings=None) -> Path:
    return (settings or get_settings()).home / "models" / MODEL_FILENAME


def fetch_model(dest: Path, *, url: str | None = None, sha256: str | None = None,
                timeout: float = DOWNLOAD_TIMEOUT_S) -> dict:
    """Download and checksum-verify the model to `dest` atomically. Returns {ok, path, sha256, error}."""
    url = MODEL_URL if url is None else url
    sha256 = MODEL_SHA256 if sha256 is None else sha256
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - pinned https URL or a test local server
            data = resp.read(MAX_DOWNLOAD_BYTES + 1)
        if len(data) > MAX_DOWNLOAD_BYTES:
            raise ValueError(f"model download exceeds {MAX_DOWNLOAD_BYTES} bytes")
        tmp.write_bytes(data)
        got = sha256_file(tmp)
        if got != sha256:
            raise ValueError(f"checksum mismatch: got {got[:16]}..., expected {sha256[:16]}...")
        tmp.replace(dest)
        return {"ok": True, "path": str(dest), "sha256": got, "error": ""}
    except Exception as e:  # noqa: BLE001 - network/checksum failure degrades honestly to the motion fallback
        tmp.unlink(missing_ok=True)
        return {"ok": False, "path": None, "sha256": "", "error": f"{type(e).__name__}: {str(e)[:160]}"}


def resolve_face_model(settings=None) -> dict:
    """Resolve CUTCRAFT_FACE_MODEL to a usable model file or an honest reason it is unavailable.

    Returns {status: 'yunet'|'motion'|'failed', source: 'file'|'cache'|'fetched'|'none', path, sha256, error}.
    """
    s = settings or get_settings()
    spec = (s.face_model or "").strip()
    out = {"status": "motion", "source": "none", "path": None, "sha256": "", "error": ""}
    if not spec:
        return out
    if spec.lower() != "auto":
        p = Path(spec).expanduser()
        if p.is_file():
            out.update(status="yunet", source="file", path=str(p.resolve()), sha256=sha256_file(p))
        else:
            out.update(status="failed", source="file", error=f"face model not found: {spec}")
        return out
    dest = cache_path(s)
    if dest.is_file() and sha256_file(dest) == MODEL_SHA256:
        out.update(status="yunet", source="cache", path=str(dest), sha256=MODEL_SHA256)
        return out
    r = fetch_model(dest)
    if r["ok"]:
        out.update(status="yunet", source="fetched", path=r["path"], sha256=r["sha256"])
    else:
        out.update(status="failed", source="fetch", error=r["error"])
    return out


def describe(settings=None) -> str:
    """One-line, no-network status for `cutcraft doctor`."""
    s = settings or get_settings()
    spec = (s.face_model or "").strip()
    if not spec:
        return "motion-centroid fallback (set CUTCRAFT_FACE_MODEL=auto to fetch YuNet)"
    if spec.lower() != "auto":
        p = Path(spec).expanduser()
        return f"YuNet at {p}" if p.is_file() else f"configured file missing: {spec} (motion fallback will run)"
    dest = cache_path(s)
    if dest.is_file():
        if sha256_file(dest) == MODEL_SHA256:
            return f"YuNet cached at {dest} (CUTCRAFT_FACE_MODEL=auto)"
        return f"cached YuNet checksum mismatch at {dest}; will re-fetch on first use"
    return f"auto: will fetch YuNet on first use into {dest}"
