"""Built-in sound-effects library, synthesised with FFmpeg on demand. Nothing to download, nothing to license:
every sound is generated from maths in a lavfi expression, so there are no copyright questions."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from .media.ffmpeg import ffmpeg

SR = 48000
END_ALIGNED = {"riser"}  # these sounds land on a hit with their END, not their start
# name -> (description, lavfi source expression)
LIBRARY: dict[str, tuple[str, str]] = {
    "whoosh": ("Soft air sweep for transitions", f"anoisesrc=d=0.9:c=pink:r={SR}:a=0.7,highpass=f=250,lowpass=f=7000,afade=t=in:d=0.35,afade=t=out:st=0.35:d=0.55"),
    "pop": ("Short bubble pop for text and emphasis", f"aevalsrc='0.8*sin(2*PI*(900-1800*t)*t)*exp(-28*t)':d=0.25:s={SR}"),
    "click": ("Light UI click", f"anoisesrc=d=0.06:c=white:r={SR}:a=0.8,highpass=f=2500,afade=t=out:d=0.06"),
    "riser": ("1.5 s rising tension sweep", f"aevalsrc='0.45*sin(2*PI*(180*t+260*t*t))*min(1,t/1.2)':d=1.6:s={SR}"),
    "impact": ("Low boom for a hard hit", f"aevalsrc='0.95*sin(2*PI*55*t)*exp(-3.5*t)+0.35*(random(0)-0.5)*exp(-14*t)':d=1.2:s={SR}"),
    "ding": ("Bright bell for a key point", f"aevalsrc='0.5*sin(2*PI*1320*t)*exp(-4.5*t)+0.2*sin(2*PI*1980*t)*exp(-6*t)':d=1.3:s={SR}"),
    "swipe": ("Quick swipe for slide transitions", f"anoisesrc=d=0.45:c=white:r={SR}:a=0.6,highpass=f=600,lowpass=f=9000,afade=t=in:d=0.12,afade=t=out:st=0.12:d=0.33"),
}


def make_sfx(name: str, out_dir: Path) -> Path:
    if name not in LIBRARY:
        raise KeyError(name)
    out = out_dir / f"sfx_{name}.wav"
    ffmpeg(["-y", "-f", "lavfi", "-i", LIBRARY[name][1], "-ac", "2", "-ar", str(SR), "-c:a", "pcm_s16le", str(out)])
    return out


def materialise(project, name: str):
    """Create a built-in sound inside the project once (idempotent). Returns the MediaAsset."""
    from .media import ingest

    if name not in LIBRARY:
        raise KeyError(name)
    label = f"sfx_{name}.wav"
    for a in project.assets():
        if a.role == "sfx" and a.original_filename == label:
            return a
    tmp = Path(tempfile.mkdtemp(prefix="cutcraft_sfx_"))
    try:
        return ingest.ingest_file(project, make_sfx(name, tmp), label, role="sfx", move=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def catalog() -> list[dict]:
    return [{"name": n, "description": d} for n, (d, _) in LIBRARY.items()]
