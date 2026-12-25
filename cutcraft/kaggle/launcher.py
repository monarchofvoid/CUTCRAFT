"""Launch the whole studio from a Kaggle or Colab notebook cell.
GPU 0 -> faster-whisper; the last GPU -> local LLM (Kaggle T4 x2 keeps them apart;
Colab's single T4 shares one card — the job runner serialises heavy stages, so the
models time-slice instead of co-residing). A notebook is not a host: the tunnel is
for a working session, protected by a random token, and dies with the session."""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

import httpx


def detect_gpus() -> int:
    """GPU count via nvidia-smi (present on Kaggle and Colab); 0 when unavailable."""
    try:
        r = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=15)
        n = sum(1 for line in r.stdout.splitlines() if line.strip().startswith("GPU "))
        return n or 0
    except Exception:
        return 0


def assign_gpus(count: int) -> tuple[int, int]:
    """(whisper_gpu, ollama_gpu): whisper on 0, ollama on the last GPU (same card when only one)."""
    count = max(1, count)
    return 0, count - 1


def start_ollama(model: str = "qwen3:8b", gpu: int = 1, timeout: int = 600) -> bool:
    if not shutil.which("ollama"):
        subprocess.run("curl -fsSL https://ollama.com/install.sh | sh", shell=True, check=False)  # fixed string, no user input
    if not shutil.which("ollama"):
        print("[cutcraft] ollama install failed - falling back to the built-in rule planner")
        return False
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": str(gpu), "OLLAMA_HOST": "127.0.0.1:11434"}
    subprocess.Popen(["ollama", "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    while time.time() - t0 < 60:
        try:
            if httpx.get("http://127.0.0.1:11434/api/tags", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(1)
    r = subprocess.run(["ollama", "pull", model], env=env, timeout=timeout)
    return r.returncode == 0


def start_tunnel(port: int) -> str | None:
    exe = Path("/tmp/cloudflared")
    if not exe.exists():
        subprocess.run(["curl", "-fsSL", "-o", str(exe), "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"], check=False)
        exe.chmod(0o755)
    if not exe.exists():
        return None
    proc = subprocess.Popen([str(exe), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    url: list[str] = []

    def pump():
        for line in proc.stdout:  # type: ignore[union-attr]
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and not url:
                url.append(m.group(0))

    threading.Thread(target=pump, daemon=True).start()
    for _ in range(40):
        if url:
            return url[0]
        time.sleep(0.5)
    return None


def launch(port: int = 8787, llm_model: str | None = "qwen3:8b", tunnel: bool = True, whisper_model: str = "large-v3") -> dict:
    gpus = detect_gpus()
    whisper_gpu, ollama_gpu = assign_gpus(gpus)
    print(f"[cutcraft] GPUs detected: {gpus} (whisper on GPU {whisper_gpu}, ollama on GPU {ollama_gpu})")
    os.environ.setdefault("CUTCRAFT_WHISPER_MODEL", whisper_model)
    os.environ["CUTCRAFT_WHISPER_GPU"] = str(whisper_gpu)
    if gpus:
        os.environ.setdefault("CUTCRAFT_WHISPER_DEVICE", "cuda")
    token = os.environ.get("CUTCRAFT_TOKEN") or secrets.token_urlsafe(18)
    os.environ["CUTCRAFT_TOKEN"] = token
    llm_ready = False
    if llm_model:
        os.environ["CUTCRAFT_LLM_MODEL"] = llm_model
        llm_ready = start_ollama(llm_model, gpu=ollama_gpu)
        if llm_ready:
            os.environ["CUTCRAFT_LLM"] = "openai_compat"
    if not llm_ready and (os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENROUTER_API_KEY")):
        # Cloud preset (Phase 2 gateway): the notebook may set CUTCRAFT_LLM=
        # gemini|openrouter itself; only fill the gap when it did not choose.
        os.environ.setdefault("CUTCRAFT_LLM", "gemini" if os.environ.get("GEMINI_API_KEY") else "openrouter")
        print("[cutcraft] using cloud LLM provider from environment keys")
    # The studio needs the built UI (ui/dist); the source entry cannot run as-is.
    ui_dir = Path(__file__).resolve().parent.parent / "ui"
    if not (ui_dir / "dist" / "index.html").exists():
        print("[cutcraft] WARNING: ui/dist is missing — build the UI first "
              "(cd cutcraft/ui && npm ci && npm run build), or the studio page will not load.")
    from ..api.app import create_app
    from ..config import Settings, set_settings

    s = Settings()
    s.port, s.token = port, token
    set_settings(s)
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(create_app(s), host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    time.sleep(2)
    url = start_tunnel(port) if tunnel else None
    link = f"{url}/?token={token}" if url else f"http://127.0.0.1:{port}/?token={token}"
    print(f"\nCUTCRAFT is running. Open: {link}\n(keep this cell running; the link stops working when the session ends)")
    return {"link": link, "token": token, "server": server}
