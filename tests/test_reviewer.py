"""Reviewer (plan 3.6): a 0-5 scorecard from measured facts, defects mapped to agents, served over the API, and a stop
when a repair cycle does not raise the score."""
from fastapi.testclient import TestClient

from cutcraft.api.app import create_app
from cutcraft.brain.reviewer import Dimension, Review, no_gain, review, save_review
from cutcraft.config import Settings, set_settings
from cutcraft.core.schemas import Clip, EditPlan
from cutcraft.core.store import Workspace


def _plan(p, n=3) -> EditPlan:
    cands = p.load_candidates()[:n]
    return EditPlan(project_id=p.id, clips=[Clip(id=f"c{i}", asset_id=c.asset_id, src_in_ms=c.source_start_ms, src_out_ms=c.source_end_ms,
                                                 candidate_id=c.candidate_id, role="hook" if i == 0 else "body") for i, c in enumerate(cands)])


def _report(**over) -> dict:
    base = {"render_id": "r1", "plan_revision": 1, "verdict": "passed",
            "requirements": [{"requirement_id": "d", "check": "duration_in_tolerance", "status": "passed", "severity": "MUST",
                              "measured": "30.0s", "expected": "30s", "detail": "", "owner_agents": ["fine_cutter"], "params": {}, "evidence": {}}],
            "technical": {"status": "passed", "checks": [{"name": "streams", "status": "passed", "details": ""},
                                                         {"name": "black_frames", "status": "passed", "details": ""}]},
            "audio": {"lufs": -14.0, "true_peak": -1.2}, "perceptual": [], "regression": None, "repairs": []}
    base.update(over)
    return base


def test_the_reviewer_scores_eight_dimensions_from_measurements(env):
    p = env["project"]
    plan = _plan(p)
    rev = review(p, plan, _report())
    assert [d.key for d in rev.dimensions] == ["hook", "clarity", "pacing", "visuals", "audio", "captions", "fit", "brand_safety"]
    assert 0 <= rev.score <= 5 and rev.grade in ("strong", "good", "fair", "weak")
    h = p.load_candidates()[0].scores["hook"]
    hook = next(d for d in rev.dimensions if d.key == "hook")
    assert hook.score == next((s for floor, s in ((0.70, 5.0), (0.50, 4.0), (0.30, 3.0), (0.15, 2.0)) if h >= floor), 1.0)
    assert "opening hook" in hook.measured
    audio = next(d for d in rev.dimensions if d.key == "audio")
    assert audio.score == 5 and "-14.0 LUFS" in audio.measured and "dBTP" in audio.measured
    assert "median clip" in next(d for d in rev.dimensions if d.key == "pacing").measured


def test_a_failed_loudness_check_lowers_audio_and_becomes_a_mixer_defect(env):
    p = env["project"]
    rep = _report(verdict="failed", requirements=[{"requirement_id": "L", "check": "loudness_target", "status": "failed", "severity": "MUST",
                                                   "measured": "-20.4 LUFS", "expected": "-14 LUFS", "detail": "6 LU under target",
                                                   "owner_agents": ["mixer"], "params": {}, "evidence": {}}],
                  repairs=[{"requirement_id": "L", "check": "loudness_target", "agent": "mixer", "change_type": "audio.loudness_correct",
                            "params": {}, "reason": "-20.4 LUFS is 6 LU under target"}])
    rev = review(p, _plan(p), rep)
    audio = next(d for d in rev.dimensions if d.key == "audio")
    assert audio.score < 5 and "loudness_target: failed" in audio.evidence
    d = next(x for x in rev.defects if x.change_type == "audio.loudness_correct")
    assert d.agent == "mixer" and d.dimension == "audio" and "6 LU" in d.evidence


def test_a_weak_opening_and_placeholder_transcript_are_reported(env, monkeypatch):
    p = env["project"]
    cands = p.load_candidates()
    weak = cands[0].model_copy(update={"scores": {**cands[0].scores, "hook": 0.1}})
    monkeypatch.setattr(p, "load_candidates", lambda: [weak])
    t = p.transcripts()[weak.asset_id].model_copy(update={"is_placeholder": True, "words": []})
    monkeypatch.setattr(p, "transcripts", lambda: {weak.asset_id: t})
    rev = review(p, _plan(p), _report())
    assert next(d for d in rev.dimensions if d.key == "hook").score == 1.0
    assert any(d.change_type == "content.hook" and d.agent == "story_editor" for d in rev.defects)
    assert any(d.agent == "transcriber" for d in rev.defects)


def test_the_latest_review_is_served_over_the_api(tmp_path):
    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    set_settings(s)
    c = TestClient(create_app(s), base_url="http://127.0.0.1")
    pid = c.post("/api/projects", json={"name": "review"}).json()["id"]
    assert c.get(f"/api/projects/{pid}/review").status_code == 404
    save_review(Workspace(s.home).open(pid),
                Review(render_id="r1", plan_revision=1, score=3.5, grade="good", dimensions=[Dimension(key="hook", score=3.0, measured="x")]))
    r = c.get(f"/api/projects/{pid}/review")
    assert r.status_code == 200 and r.json()["score"] == 3.5 and r.json()["dimensions"][0]["key"] == "hook"


def test_the_improve_loop_stops_when_the_score_does_not_rise():
    assert no_gain(3.5, 3.5) and no_gain(3.5, 3.4)
    assert not no_gain(3.5, 3.75) and not no_gain(None, 3.0) and not no_gain(3.5, None)
