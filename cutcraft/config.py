"""Runtime configuration. Environment variables only - no config files to lose on a notebook restart.
The CLI additionally loads a repo-root `.env` (see load_env_file) into the environment at startup, so a normal
`python -m cutcraft serve` needs no manual env setup; variables already set in the real environment always win."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path


def load_env_file(path: Path | None = None) -> Path | None:
    """Load KEY=VALUE lines from `.env` (cwd first, then the repo root) into os.environ, without overriding anything
    already set. Returns the file used, or None. No quoting expansion, no interpolation - deliberately tiny."""
    candidates = [path] if path is not None else [Path.cwd() / ".env", Path(__file__).resolve().parent.parent / ".env"]
    for cand in candidates:
        if cand is None or not cand.is_file():
            continue
        for raw in cand.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].lstrip()
            key, sep, value = line.partition("=")
            key = key.strip()
            if not sep or not key or not (key[0].isalpha() or key[0] == "_") or not all(c.isalnum() or c == "_" for c in key):
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            elif " #" in value:
                value = value.split(" #", 1)[0].strip()
            os.environ.setdefault(key, value)
        return cand
    return None


def _is_kaggle() -> bool:
    # Env markers are authoritative; path probes are Linux-only (on Windows,
    # Path("/content") resolves to C:\\content, which can exist on a dev machine).
    import sys

    return bool(os.environ.get("KAGGLE_KERNEL_RUN_TYPE")) or (sys.platform.startswith("linux") and Path("/kaggle/working").exists())


def _is_colab() -> bool:
    import sys

    return bool(os.environ.get("COLAB_RELEASE_TAG")) or (sys.platform.startswith("linux") and Path("/content").exists())


def _default_home() -> Path:
    if _is_kaggle():
        return Path("/kaggle/working/cutcraft_workspace")
    if _is_colab():
        return Path("/content/cutcraft_workspace")
    return Path(os.environ.get("CUTCRAFT_HOME", Path.cwd() / "workspace")).expanduser()


@dataclass
class Settings:
    home: Path = field(default_factory=_default_home)
    runtime: str = field(default_factory=lambda: "kaggle" if _is_kaggle() else "colab" if _is_colab() else "local")
    host: str = "127.0.0.1"  # local-only bind by default (plan section 14)
    port: int = 8787
    token: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_TOKEN", ""))
    ffmpeg: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg")
    ffprobe: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_FFPROBE") or shutil.which("ffprobe") or "ffprobe")
    ffmpeg_timeout_s: float = field(default_factory=lambda: float(os.environ.get("CUTCRAFT_FFMPEG_TIMEOUT", "7200")))
    asr_provider: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_ASR", "auto"))  # auto|faster_whisper|mock
    whisper_model: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_WHISPER_MODEL", ""))
    whisper_device: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_WHISPER_DEVICE", "auto"))
    whisper_gpu_index: int = field(default_factory=lambda: int(os.environ.get("CUTCRAFT_WHISPER_GPU", "0")))
    llm_provider: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_LLM", "auto"))  # auto|mock|openai_compat|ollama|gemini|openrouter
    llm_fallback: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_LLM_FALLBACK", ""))  # comma list of provider names tried in order on failure
    llm_cache: bool = field(default_factory=lambda: os.environ.get("CUTCRAFT_LLM_CACHE", "1").strip().lower() in ("1", "true", "yes", "on"))  # input-hash response cache
    gemini_api_key: str = field(default_factory=lambda: os.environ.get("GEMINI_API_KEY", ""))
    gemini_model: str = field(default_factory=lambda: os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"))
    openrouter_api_key: str = field(default_factory=lambda: os.environ.get("OPENROUTER_API_KEY", ""))
    openrouter_model: str = field(default_factory=lambda: os.environ.get("OPENROUTER_MODEL", "openrouter/auto"))
    llm_base_url: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_LLM_URL", "http://127.0.0.1:11434/v1"))
    llm_model: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_LLM_MODEL", "qwen3:8b"))
    llm_director: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_LLM_DIRECTOR", ""))  # empty = use llm_model
    llm_agent: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_LLM_AGENT", ""))
    vlm: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_VLM", ""))
    llm_timeout_s: float = field(default_factory=lambda: float(os.environ.get("CUTCRAFT_LLM_TIMEOUT", "300")))
    llm_api_key: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_LLM_KEY", "not-needed"))
    llm_cost_in_per_mtok_usd: float = field(default_factory=lambda: float(os.environ.get("CUTCRAFT_LLM_COST_IN_PER_MTOK_USD", "0")))
    llm_cost_out_per_mtok_usd: float = field(default_factory=lambda: float(os.environ.get("CUTCRAFT_LLM_COST_OUT_PER_MTOK_USD", "0")))
    embed_provider: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_EMBED_PROVIDER", "auto"))  # auto|openai_compat|none
    embed_base_url: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_EMBED_URL", ""))  # empty = llm_base_url
    embed_model: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_EMBED_MODEL", "nomic-embed-text"))
    embed_timeout_s: float = field(default_factory=lambda: float(os.environ.get("CUTCRAFT_EMBED_TIMEOUT", "60")))
    face_model: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_FACE_MODEL", ""))  # YuNet ONNX path; empty = motion fallback
    hf_token: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_HF_TOKEN", ""))  # optional pyannote diarisation (needs the `diarise` extra + accepted HF model terms)
    captions_renderer: str = field(default_factory=lambda: os.environ.get("CUTCRAFT_CAPTIONS", "ass"))  # ass|remotion|auto (auto = remotion when installed, else ASS)
    import_dirs: list[Path] = field(default_factory=lambda: _import_dirs())
    max_upload_mb: int = field(default_factory=lambda: int(os.environ.get("CUTCRAFT_MAX_UPLOAD_MB", "4096")))
    max_json_mb: int = field(default_factory=lambda: int(os.environ.get("CUTCRAFT_MAX_JSON_MB", "16")))
    allowed_hosts: list[str] = field(default_factory=lambda: [h.strip().lower() for h in os.environ.get("CUTCRAFT_ALLOWED_HOSTS", "").split(",") if h.strip()])
    plan_v3: bool = field(default_factory=lambda: os.environ.get("CUTCRAFT_PLAN_V3", "1").strip().lower() in ("1", "true", "yes", "on"))  # v3 is the default data model; set CUTCRAFT_PLAN_V3=0 to read 1.7 plans as legacy
    max_source_minutes: int = 60

    def model_for(self, role: str = "director") -> str:
        """Model for one role: CUTCRAFT_LLM_DIRECTOR / CUTCRAFT_LLM_AGENT / CUTCRAFT_VLM / CUTCRAFT_EMBED_MODEL, falling back to llm_model."""
        if role == "embed":
            return self.embed_model
        chosen = {"director": self.llm_director, "agent": self.llm_agent, "vision": self.vlm}.get(role, "")
        return chosen or self.llm_model

    def ensure(self) -> "Settings":
        (self.home / "projects").mkdir(parents=True, exist_ok=True)
        return self


def _import_dirs() -> list[Path]:
    dirs = [Path(p) for p in os.environ.get("CUTCRAFT_IMPORT_DIRS", "").split(os.pathsep) if p]
    if _is_kaggle():
        dirs.append(Path("/kaggle/input"))
    elif _is_colab():
        dirs.append(Path("/content"))
    else:
        dirs += [d for d in (Path.home() / "Videos", Path.home() / "Downloads") if d.exists()]
    return dirs


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings().ensure()
    return _settings


def set_settings(s: Settings) -> None:
    global _settings
    _settings = s.ensure()
