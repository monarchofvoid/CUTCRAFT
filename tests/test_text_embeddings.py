"""Cross-cutting embed_text: OpenAI-compatible /embeddings, normalization/cache, clustering, gate and Story Editor hints."""
import contextlib
import copy
import dataclasses
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cutcraft.agents.base import AgentContext
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.agents.story_editor.impl import StoryEditor
from cutcraft.brain.embeddings import CACHE_FILE, cluster_vectors, embed_texts
from cutcraft.brain.providers.mock import MockProvider
from cutcraft.config import get_settings, set_settings
from cutcraft.core.ops import ToolBeltViolation
from cutcraft.core.schemas import EditPlan
from cutcraft.core.store import Workspace
from cutcraft.tools.registry import ToolBelt


@contextlib.contextmanager
def _embed_server():
    state = {"calls": 0, "inputs": [], "fn": lambda _t: [1.0, 0.0, 0.0], "mode": "ok"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/v1/embeddings":
                self.send_response(404)
                self.end_headers()
                return
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
            state["calls"] += 1
            if state["mode"] == "error":
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "boom"}')
                return
            texts = body.get("input") or []
            state["inputs"].extend(texts)
            if state["mode"] == "zero":
                rows = [{"index": i, "embedding": [0.0, 0.0, 0.0]} for i in range(len(texts))]
            else:
                rows = [{"index": i, "embedding": state["fn"](t)} for i, t in enumerate(texts)]
            payload = json.dumps({"object": "list", "model": body.get("model"), "data": rows}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True)
    th.start()
    try:
        yield state, f"http://127.0.0.1:{srv.server_address[1]}/v1"
    finally:
        srv.shutdown()
        srv.server_close()


def _with_settings(new):
    prev = get_settings()
    set_settings(new)
    return prev


def _vectors(state):
    state["fn"] = lambda t: ([3.0, 4.0, 0.0] if "pric" in t.lower() else [0.0, 4.0, 3.0] if "sleep" in t.lower()
                             else [0.0, 0.0, 4.0])


def test_embed_text_normalizes_caches_degrades_honestly_and_rejects_bad_input(tmp_path):
    s = dataclasses.replace(get_settings(), home=tmp_path / "ws", asr_provider="mock", llm_provider="mock",
                            embed_provider="none")
    prev = _with_settings(s)
    try:
        p = Workspace(s.home).create("embed")
        belt = ToolBelt("story_editor", ["embed_text"], p)
        off = belt.call("embed_text", texts=["pricing mistake"])
        assert off["provider"] == "none" and off["vectors"] == [] and off["keys"] == [] and off["note"]
        for bad in ([], ["  "], ["x" * 2001], [str(i) for i in range(65)]):
            with pytest.raises(ToolBeltViolation):
                belt.call("embed_text", texts=bad)

        with _embed_server() as (state, url):
            _vectors(state)
            online = dataclasses.replace(s, embed_provider="openai_compat", embed_base_url=url, embed_model="fake-embed")
            set_settings(online)
            texts = ["pricing mistake", "sleep better", "pricing strategy", "cat"]
            r = belt.call("embed_text", texts=texts)
            assert r["provider"] == "openai_compat:fake-embed" and r["model"] == "fake-embed" and r["dim"] == 3
            assert r["cached"] is False and state["calls"] == 1 and state["inputs"] == texts
            assert r["vectors"][0] == [0.6, 0.8, 0.0] and r["vectors"][1] == [0.0, 0.8, 0.6]
            assert r["vectors"][3] == [0.0, 0.0, 1.0]
            assert all(len(v) == 3 and abs(sum(x * x for x in v) - 1.0) < 1e-5 for v in r["vectors"])
            assert len(set(r["keys"])) == 4
            cache = json.loads(p.analysis_path(CACHE_FILE).read_text(encoding="utf-8"))
            assert len(cache["entries"]) == 4

            again = belt.call("embed_text", texts=texts)
            assert again["cached"] is True and again["vectors"] == r["vectors"] and state["calls"] == 1

            partial = belt.call("embed_text", texts=["pricing mistake", "new subject"])
            assert partial["cached"] is False and state["calls"] == 2 and state["inputs"][-1:] == ["new subject"]
            assert partial["vectors"][0] == r["vectors"][0] and partial["vectors"][1] == [0.0, 0.0, 1.0]
            assert len(json.loads(p.analysis_path(CACHE_FILE).read_text(encoding="utf-8"))["entries"]) == 5

            state["mode"] = "error"
            failed = belt.call("embed_text", texts=["never cached"])
            assert failed["provider"] == "none" and failed["vectors"] == [] and "500" in failed["error"]
            assert len(json.loads(p.analysis_path(CACHE_FILE).read_text(encoding="utf-8"))["entries"]) == 5

            state["mode"] = "zero"
            zero = belt.call("embed_text", texts=["zero vector"])
            assert zero["provider"] == "none" and "zero norm" in zero["error"]
            state["mode"] = "ok"

            cache_file = p.analysis_path(CACHE_FILE)
            cache_file.unlink()
            direct = embed_texts(p, ["pricing mistake"], settings=online)
            assert direct["cached"] is False and direct["vectors"][0] == r["vectors"][0]
    finally:
        set_settings(prev)


def test_cluster_vectors_golden_topics_and_near_duplicates():
    cids = ["a", "b", "c", "d", "e", "f"]
    vecs = [[1.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.70710678, 0.70710678, 0.0], [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0], [-1.0, 0.0, 0.0]]
    topics, dups = cluster_vectors(cids, vecs, 0.45, 0.82)
    assert topics == [
        {"topic_id": "t0", "candidate_ids": ["a", "b", "c", "d"]},
        {"topic_id": "t1", "candidate_ids": ["e"]},
        {"topic_id": "t2", "candidate_ids": ["f"]},
    ]
    assert dups == [{"candidate_ids": ["a", "b"], "cosine": 1.0}]
    assert cluster_vectors(cids, vecs, 0.75, 0.99)[0] == [
        {"topic_id": "t0", "candidate_ids": ["a", "b"]},
        {"topic_id": "t1", "candidate_ids": ["c"]},
        {"topic_id": "t2", "candidate_ids": ["d"]},
        {"topic_id": "t3", "candidate_ids": ["e"]},
        {"topic_id": "t4", "candidate_ids": ["f"]},
    ]
    for bad in ((cids, vecs[:2], 0.5, 0.8), (cids, vecs, 0.0, 0.8), (cids, vecs, 0.5, 1.2)):
        with pytest.raises(ValueError):
            cluster_vectors(*bad)


def _story_ctx(project, rules):
    reg = get_registry()
    m = reg.get("story_editor").manifest
    belt = ToolBelt("story_editor", m.tools, project)
    return AgentContext(
        project=project, run_id="embed-run", task={"agent": "story_editor", "timeout_s": 120,
                                                   "objective": {"brief": "a punchy 30 second short about pricing mistakes",
                                                                 "target_duration_s": 30}},
        plan=EditPlan(project_id=project.id), blackboard={}, toolbelt=belt, rules=rules, skill="", settings=None,
        provider=MockProvider(), attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(),
        deadline=time.time() + 120, emit=lambda *_a: None)


def _gate(project, data, rules):
    out = type("O", (), {"data": {"embeddings": data}})()
    return GATES["embedding_index_valid"](GateContext(project=project, task={}, plan_before=None, plan_after=None,
                                                      output=out, rules=rules, assets={}, transcripts={}))


def test_story_editor_offline_skip_online_hints_and_gate_seeded_defects(env):
    p = env["project"]
    reg = get_registry()
    m = reg.get("story_editor").manifest
    rules = reg.get("story_editor").rules
    assert "embed_text" in m.tools and "embedding_index_valid" in {g.name for g in m.gates}
    assert m.skill_version == 3 and rules["embed_topic_cosine"] < rules["embed_near_duplicate_cosine"]

    prev = get_settings()
    try:
        set_settings(dataclasses.replace(env["settings"], embed_provider="none"))
        out_off = StoryEditor().run(_story_ctx(p, rules))
        assert out_off.data["embeddings"]["provider"] == "none"
        assert any("semantic embeddings unavailable" in n for n in out_off.decision_notes)
        assert _gate(p, out_off.data["embeddings"], rules).status == "skipped"

        with _embed_server() as (state, url):
            cands = p.load_candidates()
            assert len(cands) >= 3, "the demo fixture needs several candidate moments"
            mapping = {}
            for i, c in enumerate(cands[:48]):
                axis = i % 3
                mapping[str(c.transcript_text)[:500]] = [1.0 if axis == 0 else 0.0,
                                                         1.0 if axis == 1 else 0.0,
                                                         1.0 if axis == 2 else 0.0]
            keys = list(mapping)
            mapping[keys[1]] = list(mapping[keys[0]])
            state["fn"] = lambda t: mapping.get(t, [0.0, 0.0, 1.0])
            set_settings(dataclasses.replace(env["settings"], embed_provider="openai_compat",
                                             embed_base_url=url, embed_model="fake-embed"))
            out = StoryEditor().run(_story_ctx(p, rules))
            emb = out.data["embeddings"]
            assert emb["provider"] == "openai_compat:fake-embed" and emb["model"] == "fake-embed" and emb["dim"] == 3
            assert len(emb["keys"]) == len(emb["candidate_ids"]) == len(mapping) and state["calls"] == 1
            assert len(emb["topics"]) >= 2 and emb["near_duplicates"]
            assert sorted(cid for t in emb["topics"] for cid in t["candidate_ids"]) == sorted(emb["candidate_ids"])
            assert any("semantic embeddings" in n and "topic cluster" in n for n in out.decision_notes)
            assert any("possible repeated take/point" in n for n in out.decision_notes)
            good_gate = _gate(p, emb, rules)
            assert good_gate.status == "passed" and "vector(s)" in good_gate.measured

            calls = state["calls"]
            out_cached = StoryEditor().run(_story_ctx(p, rules))
            assert out_cached.data["embeddings"] == emb and state["calls"] == calls

            cache_path = p.analysis_path(CACHE_FILE)
            good_cache = json.loads(cache_path.read_text(encoding="utf-8"))
            assert _gate(p, emb, rules).status == "passed"
            assert _gate(p, {**emb, "provider": "none"}, rules).status == "skipped"

            def check(mutate, data_mutate=None):
                cache, data = copy.deepcopy(good_cache), copy.deepcopy(emb)
                mutate(cache, data)
                if data_mutate:
                    data_mutate(data)
                cache_path.write_text(json.dumps(cache), encoding="utf-8")
                return _gate(p, data, rules).status

            def drop_entry(c, _d):
                c["entries"].pop(emb["keys"][0])

            assert check(drop_entry) == "failed"
            assert check(lambda c, _d: c["entries"][emb["keys"][0]].update(provider="other")) == "failed"
            assert check(lambda c, _d: c["entries"][emb["keys"][0]].update(model="other")) == "failed"
            assert check(lambda c, _d: c["entries"][emb["keys"][0]]["vector"].append(0.0)) == "failed"
            assert check(lambda c, _d: c["entries"][emb["keys"][0]]["vector"].__setitem__(0, float("nan"))) == "failed"
            assert check(lambda c, _d: c["entries"][emb["keys"][0]].update(vector=[0.0, 0.0, 0.0])) == "failed"
            assert check(lambda c, _d: c["entries"][emb["keys"][0]].update(vector=[2.0, 0.0, 0.0])) == "failed"
            assert check(lambda _c, d: d["keys"].pop()) == "failed"
            assert check(lambda _c, d: d["candidate_ids"].__setitem__(1, d["candidate_ids"][0])) == "failed"
            assert check(lambda _c, d: d.update(topics=[])) == "failed"
            assert check(lambda _c, d: d.update(topics=d["topics"][:1])) == "failed"
            assert check(lambda _c, d: d.update(near_duplicates=[])) == "failed"
            assert check(lambda _c, d: d.update(topic_similarity=0.0)) == "failed"
            assert check(lambda _c, d: d.update(near_duplicate_cosine=1.5)) == "failed"
            cache_path.unlink()
            assert _gate(p, emb, rules).status == "failed"
    finally:
        set_settings(prev)
