"""The only place subprocesses are spawned. Always argument arrays, never a shell string (plan section 14)."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Callable, Optional

from ..config import get_settings


class RenderCancelled(RuntimeError):
    """The user cancelled (or the task timed out) while FFmpeg was running."""


class FFmpegError(RuntimeError):
    def __init__(self, msg: str, stderr: str = ""):
        super().__init__(msg)
        self.stderr = stderr


def run(args: list[str], *, cwd: Optional[Path] = None, timeout: Optional[float] = None) -> subprocess.CompletedProcess:
    cmd = [str(a) for a in args]
    limit = get_settings().ffmpeg_timeout_s if timeout is None else timeout
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=limit, encoding="utf-8", errors="replace")
    except FileNotFoundError as e:
        raise FFmpegError(f"{cmd[0]} not found - install FFmpeg and make sure it is on PATH (or set CUTCRAFT_FFMPEG)") from e
    except subprocess.TimeoutExpired as e:
        raise FFmpegError(f"{cmd[0]} timed out after {limit:g}s") from e


def ffmpeg(args: list[str], **kw) -> subprocess.CompletedProcess:
    r = run([get_settings().ffmpeg, "-hide_banner", "-nostdin", *args], **kw)
    if r.returncode != 0:
        raise FFmpegError(f"ffmpeg failed ({r.returncode}): {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else ''}", r.stderr)
    return r


def ffprobe_json(path: Path) -> dict:
    r = run([get_settings().ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
    if r.returncode != 0:
        raise FFmpegError(f"ffprobe could not read {path.name}: {r.stderr.strip()[:200]}", r.stderr)
    return json.loads(r.stdout or "{}")


def ffmpeg_with_progress(args: list[str], total_ms: int, on_progress: Callable[[float], None] | None, cwd: Optional[Path] = None,
                         cancel=None, timeout: Optional[float] = None) -> str:
    """Run ffmpeg, parsing `-progress pipe:1`. Percentages come from real encoded time, never invented.
    A watchdog polls cancel and timeout even when FFmpeg stalls without printing progress."""
    import threading
    import time

    limit = get_settings().ffmpeg_timeout_s if timeout is None else timeout
    cmd = [get_settings().ffmpeg, "-hide_banner", "-nostdin", "-progress", "pipe:1", "-nostats", *map(str, args)]
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=1, text=True, encoding="utf-8", errors="replace")
    assert proc.stdout is not None and proc.stderr is not None

    err: list[str] = []
    progress: list[float | None] = [None]

    def pump_stderr() -> None:
        try:
            err.append(proc.stderr.read())  # type: ignore[union-attr]
        finally:
            try:
                proc.stderr.close()  # type: ignore[union-attr]
            except OSError:
                pass

    def pump_progress() -> None:
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                    try:
                        us = int(line.split("=", 1)[1])
                        if total_ms > 0:
                            progress[0] = min(0.99, us / 1000 / total_ms)
                    except ValueError:
                        pass
        finally:
            try:
                proc.stdout.close()  # type: ignore[union-attr]
            except OSError:
                pass

    err_t = threading.Thread(target=pump_stderr, daemon=True)
    out_t = threading.Thread(target=pump_progress, daemon=True)
    err_t.start()
    out_t.start()

    def kill() -> None:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001 - already gone
            pass

    deadline = time.monotonic() + limit if limit else None
    last = None
    try:
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                kill()
                raise RenderCancelled("render cancelled")
            if deadline is not None and time.monotonic() > deadline:
                kill()
                raise FFmpegError(f"ffmpeg timed out after {limit:g}s")
            v = progress[0]
            if v is not None and v != last and on_progress:
                last = v
                on_progress(v)
            time.sleep(0.05)
        out_t.join(timeout=2)
        err_t.join(timeout=2)
        v = progress[0]
        if v is not None and v != last and on_progress:
            on_progress(v)
    except BaseException:
        if proc.poll() is None:
            kill()
        raise
    stderr = "".join(err)
    if proc.returncode != 0:
        lines = [l for l in stderr.strip().splitlines() if l.strip()]
        culprit = next((l for l in lines if "Unrecognized option" in l or "No such filter" in l or "Error" in l and "filter" in l.lower()), "")
        tail = " | ".join(x for x in dict.fromkeys([culprit, lines[-1] if lines else ""]) if x)
        raise FFmpegError(f"render failed ({proc.returncode}): {tail}", stderr)
    return stderr


# Candidate hardware H.264 encoders in preference order. Hardware encoding is opt-in via
# CUTCRAFT_HW_ENCODER; without it, libx264 is always used (avoids regressions where an
# advertised encoder doesn't handle real content). Each call probes ffmpeg once (fast) so there
# is no global cache to leak between tests.
_HW_ENCODERS = ["h264_nvenc", "h264_amf", "h264_qsv", "h264_videotoolbox"]


def _encoder_works(enc: str) -> bool:
    """Smoke-test a hardware encoder by encoding 1 s of test video to null. Fast and safe."""
    import subprocess
    try:
        r = run([
            get_settings().ffmpeg, "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=64x64:duration=1",
            "-c:v", enc, "-f", "null", "-",
        ], timeout=30)
        return r.returncode == 0
    except (FFmpegError, subprocess.TimeoutExpired, OSError):  # noqa: BLE001
        return False


def detect_hw_encoder(preferred: str | None = None) -> str | None:
    """Return an available hardware H.264 encoder name, or None to use libx264.

    Hardware encoding is opt-in: set ``CUTCRAFT_HW_ENCODER`` to a specific encoder name (or
    ``auto`` to probe all candidates) to enable it. Without it, libx264 is used. Probes
    `ffmpeg -encoders` and smoke-tests each candidate; the first one that actually encodes is
    returned. Keeps the arg-array rule: no shell strings.
    """
    env_enc = os.environ.get("CUTCRAFT_HW_ENCODER")
    if env_enc is None and preferred is None:
        return None
    preferred = preferred or env_enc
    order = [e for e in _HW_ENCODERS] if preferred == "auto" else [preferred]
    for enc in order:
        try:
            r = run([get_settings().ffmpeg, "-hide_banner", "-encoders"])
            if enc not in r.stdout.split():
                continue
            if _encoder_works(enc):
                return enc
        except FFmpegError:  # ffmpeg missing or broken: stay on libx264
            break
    return None
