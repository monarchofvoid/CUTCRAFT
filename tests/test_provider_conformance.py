import asyncio, json, re, socket, threading, time

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from pydantic import BaseModel

from cutcraft.brain import planner
from cutcraft.brain.providers.conformance import capabilities, run_conformance
from cutcraft.brain.providers.mock import MockProvider
from cutcraft.brain.providers.openai_compat import OpenAICompatProvider
from cutcraft.brain.providers.base import ProviderUnsupported, get_provider
from cutcraft.config import Settings


def make_server():
    app = FastAPI()
    calls = {}

    @app.get("/v1/models")
    def models():
        return {"data": [{"id": "x"}]}

    @app.post("/v1/chat/completions")
    async def chat(req: Request):
        b = await req.json()
        mode, prompt = b["model"], b["messages"][-1]["content"]
        calls[mode] = calls.get(mode, 0) + 1
        if mode == "http500":
            return JSONResponse({"error": "boom"}, status_code=500)
        if mode == "slow":
            await asyncio.sleep(3)
        if mode == "rf_unsupported" and (b.get("response_format") or {}).get("type") == "json_schema":
            return JSONResponse({"error": "response_format json_schema unsupported"}, status_code=400)
        if isinstance(prompt, list):
            calls["last_vision_body"] = b
            if mode == "novision":
                return JSONResponse({"error": "this model does not support images"}, status_code=400)
            return {"choices": [{"message": {"role": "assistant", "content": "yellow circle"}}]}
        if b.get("tools"):
            if mode == "notools":
                return {"choices": [{"message": {"role": "assistant", "content": "I cannot call tools."}}]}
            name = b["tools"][0]["function"]["name"]
            return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call_1", "type": "function", "function": {"name": name, "arguments": json.dumps({"ok": True})}}
            ]}}]}
        ids = re.findall(r'"id": "(c\d+)"', prompt)
        if "make the captions larger" in prompt:
            payload = {"ops": [{"tool": "format_disk", "params": {}}], "explanation": "x"} if mode == "hallucinate" else {"ops": [{"tool": "set_caption_style", "params": {"size": 100}}], "explanation": "larger"}
        elif ids:
            pick = ["c901", "c902"] if mode == "hallucinate" else (ids[:1] * 2 if mode == "repeat" else [ids[0], ids[2], ids[3]])
            payload = {"title": "T", "beats": [{"candidate_id": c, "role": "body", "why": "w"} for c in pick]}
        else:
            payload = {"ok": True}
        text = json.dumps(payload)
        if mode == "fenced":
            text = "Sure! Here you go:\n```json\n" + text + "\n```\nHope that helps."
        elif mode == "think":
            text = "<think>let me reason about {this}</think>\n" + text
        elif mode == "flaky_json" and calls[mode] % 2 == 1:
            text = '{"ok": tru'
        return {"choices": [{"message": {"content": text}}]}

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(50):
        if srv.started:
            break
        time.sleep(0.1)
    return srv, port, calls


@pytest.fixture(scope="module")
def server():
    srv, port, calls = make_server()
    yield port, calls
    srv.should_exit = True


def provider(port, model, timeout=20):
    return OpenAICompatProvider(Settings(llm_base_url=f"http://127.0.0.1:{port}/v1", llm_model=model, llm_timeout_s=timeout))


def status(res):
    return {r["check"]: r["status"] for r in res}


@pytest.mark.parametrize("mode", ["good", "fenced", "think"])
def test_well_behaved_model_formats_all_pass(server, mode):
    res = status(run_conformance(provider(server[0], mode)))
    assert res["strict_json"] == "passed" and res["select_story_schema"] == "passed" and res["uses_only_given_ids"] == "passed" and res["proposes_only_real_tools"] == "passed", res


def test_json_that_is_malformed_once_is_repaired_by_retry(server):
    p = provider(server[0], "flaky_json")
    assert p._chat("anything", retries=2) == {"ok": True}  # first reply is broken, the repair prompt gets a valid one


def test_hallucinated_ids_and_tools_are_reported_not_trusted(server):
    res = status(run_conformance(provider(server[0], "hallucinate")))
    assert res["uses_only_given_ids"] == "failed" and res["proposes_only_real_tools"] == "failed"


def test_repeated_points_are_reported(server):
    assert status(run_conformance(provider(server[0], "repeat")))["no_repeats"] == "failed"


def test_server_errors_and_timeouts_are_reported_cleanly(server):
    res = run_conformance(provider(server[0], "http500"))
    assert any(r["status"] == "failed" and "HTTPStatusError" in r["detail"] for r in res)
    t0 = time.time()
    res = status(run_conformance(provider(server[0], "slow", timeout=1)))
    assert res["strict_json"] == "failed" and time.time() - t0 < 20


def test_unreachable_server_is_one_clear_failure():
    res = run_conformance(OpenAICompatProvider(Settings(llm_base_url="http://127.0.0.1:9/v1", llm_model="x")))
    assert res == [{"check": "reachable", "status": "failed", "detail": res[0]["detail"]}] and "running" in res[0]["detail"]


def test_tool_calling_and_structured_output_are_tested(server):
    res = status(run_conformance(provider(server[0], "good")))
    assert res["structured_output"] == "passed" and res["native_tool_calls"] == "passed" and res["vision"] == "passed"
    cap = capabilities(run_conformance(provider(server[0], "good")))
    assert cap["capabilities"]["json_choices"] and cap["capabilities"]["structured_output"] and cap["capabilities"]["native_tools"]
    assert cap["capabilities"]["vision"]
    assert cap["tier"] in ("agent", "director")
    bad = status(run_conformance(provider(server[0], "notools")))
    assert bad["native_tool_calls"] == "failed" and bad["structured_output"] == "passed"
    assert capabilities(run_conformance(provider(server[0], "notools")))["tier"] == "basic"
    no = run_conformance(provider(server[0], "novision"))
    assert status(no)["vision"] == "failed"
    assert capabilities(no)["capabilities"]["vision"] is False and capabilities(no)["tier"] == "agent"


def test_describe_frames_sends_local_images_as_data_urls(server, tmp_path):
    img = tmp_path / "frame.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    p = provider(server[0], "good")
    assert p.describe_frames([img], "what is this?") == "yellow circle"
    body = server[1]["last_vision_body"]
    content = body["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "what is this?"}
    assert content[1]["type"] == "image_url" and content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert p.describe_frames(["https://example.com/a.jpg", "data:image/png;base64,abc"], "x") == "yellow circle"
    content = server[1]["last_vision_body"]["messages"][0]["content"]
    assert [c["image_url"]["url"] for c in content[1:]] == ["https://example.com/a.jpg", "data:image/png;base64,abc"]
    with pytest.raises(ValueError):
        p.describe_frames([], "x")


def test_per_role_models_come_from_env_and_fall_back(monkeypatch):
    for k in ("CUTCRAFT_LLM_MODEL", "CUTCRAFT_LLM_DIRECTOR", "CUTCRAFT_LLM_AGENT", "CUTCRAFT_VLM", "CUTCRAFT_LLM"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CUTCRAFT_LLM_MODEL", "base")
    monkeypatch.setenv("CUTCRAFT_LLM_DIRECTOR", "dir")
    monkeypatch.setenv("CUTCRAFT_LLM_AGENT", "agent")
    monkeypatch.setenv("CUTCRAFT_VLM", "vlm")
    s = Settings()
    assert [s.model_for(r) for r in ("director", "agent", "vision")] == ["dir", "agent", "vlm"]
    s.llm_provider = "openai_compat"
    assert [get_provider(s, role=r).model for r in ("director", "agent", "vision")] == ["dir", "agent", "vlm"]
    plain = Settings(llm_provider="openai_compat", llm_model="base", llm_director="", llm_agent="", vlm="")
    assert [plain.model_for(r) for r in ("director", "agent", "vision")] == ["base", "base", "base"]
    assert get_provider(plain).model == "base" and OpenAICompatProvider(plain, role="agent").model == "base"
    monkeypatch.setenv("CUTCRAFT_EMBED_MODEL", "embed")
    monkeypatch.setenv("CUTCRAFT_EMBED_URL", "http://127.0.0.1:9999/v1")
    embed = OpenAICompatProvider(Settings(), role="embed")
    assert embed.model == "embed" and embed.base == "http://127.0.0.1:9999/v1"


def test_structured_output_falls_back_when_server_rejects_json_schema(server):
    class Probe(BaseModel):
        ok: bool

    p = provider(server[0], "rf_unsupported")
    assert p.chat_structured("sys", 'Reply with exactly this JSON: {"ok": true}', Probe) == Probe(ok=True)


def test_mock_provider_reports_no_structured_or_tool_support():
    class Probe(BaseModel):
        ok: bool

    m = MockProvider()
    with pytest.raises(ProviderUnsupported):
        m.chat_structured("s", "u", Probe)
    with pytest.raises(ProviderUnsupported):
        m.chat_tools("s", "u", [])
    with pytest.raises(ProviderUnsupported):
        m.describe_frames(["x.png"], "what is this?")


def test_story_planning_survives_a_lying_or_broken_model(env, server):
    """Whatever the model says, the plan only ever contains real, measured candidates."""
    p = env["project"]
    for mode in ("hallucinate", "http500", "good"):
        sp = planner.plan_story(p, "30 second short about pricing", provider(server[0], mode), target_duration_s=30)
        real = {(c.asset_id, c.source_start_ms, c.source_end_ms) for c in p.load_candidates()}
        assert sp.clips and all((c.asset_id, c.src_in_ms, c.src_out_ms) in real for c in sp.clips)
        if mode != "good":
            assert "fallback" in sp.provenance["note"]


def test_mock_capabilities_tier_is_basic():
    m = MockProvider()
    caps = m.capabilities
    assert caps["tier"] == "basic"
    assert caps["capabilities"]["json_choices"] is True
    assert caps["capabilities"]["structured_output"] is False
    assert caps["capabilities"]["native_tools"] is False
    assert caps["capabilities"]["vision"] is False
    assert caps["capabilities"]["revision"] is False
    assert caps["capabilities"]["run_plan"] is False
    assert m.supports("json_choices") is True
    assert m.supports("structured_output") is False
    assert m.supports("native_tools") is False
    assert m.supports("vision") is False
    assert m.supports("revision") is False
    assert m.supports("run_plan") is False


def test_openai_compat_capabilities_from_conformance(server):
    """Capabilities are measured by running conformance once and cached."""
    p = provider(server[0], "good")
    caps = p.capabilities
    assert "tier" in caps
    assert "capabilities" in caps
    assert isinstance(caps["capabilities"]["json_choices"], bool)
    assert isinstance(caps["capabilities"]["native_tools"], bool)
    assert isinstance(caps["capabilities"]["vision"], bool)
    # cached: second access returns same object
    assert p.capabilities is caps
    # supports() mirrors capabilities
    assert p.supports("native_tools") == caps["capabilities"]["native_tools"]
    assert p.supports("vision") == caps["capabilities"]["vision"]


def test_openai_compat_notools_tier_is_basic(server):
    """A model that can't call tools degrades to 'basic' tier."""
    p = provider(server[0], "notools")
    caps = p.capabilities
    assert caps["tier"] == "basic"
    assert caps["capabilities"]["native_tools"] is False
    assert p.supports("native_tools") is False


def test_openai_compat_novision_tier_is_agent_no_vision(server):
    """A model without vision stays 'agent' tier but vision=False."""
    p = provider(server[0], "novision")
    caps = p.capabilities
    assert caps["tier"] == "agent"
    assert caps["capabilities"]["vision"] is False
    assert p.supports("vision") is False
