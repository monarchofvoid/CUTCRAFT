"""Launch the whole studio from a Kaggle notebook cell. GPU 0 -> faster-whisper, GPU 1 -> local LLM (two T4s are NOT one 32 GB card).
Kaggle is a notebook, not a host: the tunnel is for a working session, protected by a random token, and dies with the session."""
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
    os.environ.setdefault("CUTCRAFT_WHISPER_MODEL", whisper_model)
    os.environ["CUTCRAFT_WHISPER_GPU"] = "0"
    token = os.environ.get("CUTCRAFT_TOKEN") or secrets.token_urlsafe(18)
    os.environ["CUTCRAFT_TOKEN"] = token
    if llm_model:
        os.environ["CUTCRAFT_LLM_MODEL"] = llm_model
        if start_ollama(llm_model):
            os.environ["CUTCRAFT_LLM"] = "openai_compat"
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
