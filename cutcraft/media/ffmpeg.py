"""The only place subprocesses are spawned. Always argument arrays, never a shell string (plan section 14)."""
from __future__ import annotations

import json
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


def run(args: list[str], *, cwd: Optional[Path] = None, timeout: Optional[int] = None) -> subprocess.CompletedProcess:
    cmd = [str(a) for a in args]
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    except FileNotFoundError as e:
        raise FFmpegError(f"{cmd[0]} not found - install FFmpeg and make sure it is on PATH (or set CUTCRAFT_FFMPEG)") from e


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


def ffmpeg_with_progress(args: list[str], total_ms: int, on_progress: Callable[[float], None] | None, cwd: Optional[Path] = None, cancel=None) -> str:
    """Run ffmpeg, parsing `-progress pipe:1`. Percentages come from real encoded time, never invented."""
    cmd = [get_settings().ffmpeg, "-hide_banner", "-nostdin", "-progress", "pipe:1", "-nostats", *map(str, args)]
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    assert proc.stdout is not None and proc.stderr is not None
    import threading

    err: list[str] = []
    t = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)  # type: ignore[union-attr]
    t.start()
    for line in proc.stdout:
        if cancel is not None and cancel.is_set():
            proc.kill()
            proc.wait()
            raise RenderCancelled("render cancelled")
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                us = int(line.split("=")[1])
                if on_progress and total_ms > 0:
                    on_progress(min(0.99, us / 1000 / total_ms))
            except ValueError:
                pass
    proc.wait()
    t.join(timeout=2)
    stderr = "".join(err)
    if proc.returncode != 0:
        lines = [l for l in stderr.strip().splitlines() if l.strip()]
        culprit = next((l for l in lines if "Unrecognized option" in l or "No such filter" in l or "Error" in l and "filter" in l.lower()), "")
        tail = " | ".join(x for x in dict.fromkeys([culprit, lines[-1] if lines else ""]) if x)
        raise FFmpegError(f"render failed ({proc.returncode}): {tail}", stderr)
    return stderr
