"""Phase 2 model gateway (planv1.0 P2.2/P2.4): cloud presets, fallback chain,
persisted usage ledger, input-hash cache. HTTP is faked — no network, no keys."""
import json

import pytest

from cutcraft.brain.providers.base import get_provider
from cutcraft.config import Settings
import cutcraft.brain.providers.openai_compat as compat


class FakeResp:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


OK = FakeResp(200, {
    "choices": [{"message": {"content": '{"ok": true}'}}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
})


def _settings(tmp_path, **kw):
    return Settings(home=tmp_path / "ws", **kw)


def test_local_runtime_not_confused_with_colab(tmp_path, monkeypatch):
    # Regression: Path("/content") on Windows is C:\\content, which exists on some
    # dev machines — platform detection must stay env/Linux-only.
    monkeypatch.delenv("COLAB_RELEASE_TAG", raising=False)
    monkeypatch.delenv("KAGGLE_KERNEL_RUN_TYPE", raising=False)
    s = Settings(home=tmp_path / "ws")
    assert s.runtime in ("local", "windows") or not s.runtime.startswith("colab")
    monkeypatch.setenv("COLAB_RELEASE_TAG", "release-test")
    assert Settings(home=tmp_path / "ws").runtime == "colab"


def test_gemini_preset_requires_key(tmp_path):
    s = _settings(tmp_path, llm_provider="gemini")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        get_provider(s)


def test_gemini_and_openrouter_presets_wire_base_key_model(tmp_path):
    g = get_provider(_settings(tmp_path, llm_provider="gemini", gemini_api_key="g-key"))
    assert g.base == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert g.key == "g-key" and g.model == "gemini-2.5-flash"

    o = get_provider(_settings(tmp_path, llm_provider="openrouter", openrouter_api_key="o-key", openrouter_model="some/model"))
    assert o.base == "https://openrouter.ai/api/v1"
    assert o.key == "o-key" and o.model == "some/model"


def test_fallback_recovers_from_quota_error(tmp_path, monkeypatch):
    def always_429(url, **kw):
        return FakeResp(429, {})

    monkeypatch.setattr(compat.httpx, "post", always_429)
    s = _settings(tmp_path, llm_provider="gemini", gemini_api_key="g-key", llm_fallback="gemini,mock", llm_cache=False)
    p = get_provider(s)
    assert p.name.startswith("fallback:")
    out = p.chat_json("sys", "user")
    assert isinstance(out, dict)  # answered by the mock fallback


def test_fallback_recovers_from_bad_json(tmp_path, monkeypatch):
    calls = {"n": 0}

    def bad_json(url, **kw):
        calls["n"] += 1
        return FakeResp(200, {"choices": [{"message": {"content": "not json at all"}}]})

    monkeypatch.setattr(compat.httpx, "post", bad_json)
    s = _settings(tmp_path, llm_provider="gemini", gemini_api_key="g-key", llm_fallback="gemini,mock", llm_cache=False)
    out = get_provider(s).chat_json("sys", "user")
    assert isinstance(out, dict)
    assert calls["n"] == 3  # provider-internal retries exhausted before falling through


def test_ledger_persisted_and_key_not_leaked(tmp_path, monkeypatch):
    monkeypatch.setattr(compat.httpx, "post", lambda url, **kw: OK)
    s = _settings(tmp_path, llm_provider="gemini", gemini_api_key="super-secret-key", llm_cache=False)
    p = get_provider(s)
    p.chat_json("sys", "one")
    p.chat_json("sys", "two")
    ledger = json.loads((tmp_path / "ws" / "llm_usage.json").read_text(encoding="utf-8"))
    (day,) = ledger.values()
    (bucket,) = day.values()
    assert bucket["calls"] == 2
    assert bucket["prompt_tokens"] == 20 and bucket["completion_tokens"] == 10
    text = (tmp_path / "ws" / "llm_usage.json").read_text(encoding="utf-8")
    assert "super-secret-key" not in text
    assert "super-secret-key" not in json.dumps(p.calls)


def test_poisoned_cache_entry_is_a_miss_not_a_failure(tmp_path, monkeypatch):
    """Regression: content cached before validation (older builds) must not
    propagate as a hard failure on later runs — it is treated as a cache miss."""
    import hashlib

    calls = {"n": 0}

    def counting(url, **kw):
        calls["n"] += 1
        return OK

    monkeypatch.setattr(compat.httpx, "post", counting)
    s = _settings(tmp_path, llm_provider="openai_compat", llm_cache=True)
    p = get_provider(s)
    key = hashlib.sha256(f"{p.model}\nsys\nuser".encode()).hexdigest()
    cache_file = tmp_path / "ws" / "cache" / "llm" / f"{key}.json"
    cache_file.parent.mkdir(parents=True)
    cache_file.write_text(json.dumps({"content": "not json at all"}), encoding="utf-8")
    assert p.chat_json("sys", "user") == {"ok": True}
    assert calls["n"] == 1  # fell through to HTTP exactly once


def test_response_cache_avoids_second_http_call(tmp_path, monkeypatch):
    calls = {"n": 0}

    def counting(url, **kw):
        calls["n"] += 1
        return OK

    monkeypatch.setattr(compat.httpx, "post", counting)
    s = _settings(tmp_path, llm_provider="openai_compat", llm_cache=True)
    p = get_provider(s)
    assert p.chat_json("sys", "same prompt") == {"ok": True}
    assert p.chat_json("sys", "same prompt") == {"ok": True}
    assert calls["n"] == 1
    p.chat_json("sys", "different prompt")
    assert calls["n"] == 2
