"""The CLI loads the repo-root `.env`; real environment variables always win, malformed lines are ignored."""
import os

from cutcraft.config import load_env_file


def test_load_env_file_applies_values_without_overriding_the_environment(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("# comment\n"
                 "\n"
                 "CUTCRAFT_LLM_MODEL=llama3.1:8b\n"
                 "export CUTCRAFT_LLM_URL=\"http://127.0.0.1:11434/v1\"\n"
                 "CUTCRAFT_KEEP=from_file\n"
                 "CUTCRAFT_ASR=auto # trailing comment\n"
                 "not a setting\n"
                 "=no_key\n"
                 "1BAD=nope\n", encoding="utf-8")
    for k in ("CUTCRAFT_LLM_MODEL", "CUTCRAFT_LLM_URL", "CUTCRAFT_KEEP", "CUTCRAFT_ASR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CUTCRAFT_KEEP", "from_shell")

    assert load_env_file(f) == f
    assert os.environ["CUTCRAFT_LLM_MODEL"] == "llama3.1:8b"
    assert os.environ["CUTCRAFT_LLM_URL"] == "http://127.0.0.1:11434/v1"
    assert os.environ["CUTCRAFT_ASR"] == "auto"
    assert os.environ["CUTCRAFT_KEEP"] == "from_shell"  # the real environment wins


def test_load_env_file_missing_returns_none(tmp_path):
    assert load_env_file(tmp_path / "nope.env") is None
