import json, re, socket, threading, time

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from cutcraft.brain import planner
from cutcraft.brain.providers.conformance import run_conformance
from cutcraft.brain.providers.openai_compat import OpenAICompatProvider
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
            time.sleep(3)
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


def test_story_planning_survives_a_lying_or_broken_model(env, server):
    """Whatever the model says, the plan only ever contains real, measured candidates."""
    p = env["project"]
    for mode in ("hallucinate", "http500", "good"):
        sp = planner.plan_story(p, "30 second short about pricing", provider(server[0], mode), target_duration_s=30)
        real = {(c.asset_id, c.source_start_ms, c.source_end_ms) for c in p.load_candidates()}
        assert sp.clips and all((c.asset_id, c.src_in_ms, c.src_out_ms) in real for c in sp.clips)
        if mode != "good":
            assert "fallback" in sp.provenance["note"]
