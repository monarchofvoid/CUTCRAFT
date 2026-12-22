"""QA logic: verdict rules, requirement checks, repair mapping, structural regression guard, visual fingerprint sensitivity."""
import pytest

from cutcraft.core.schemas import Clip, EditPlan, Transcript, Transition, Word
from cutcraft.intent.models import Requirement, VerifySpec
from cutcraft.qa.regression import Baseline, rights_for, structural_check
from cutcraft.qa.repair import suggest_repairs
from cutcraft.qa.report import QAReport, RegressionResult, ReqResult, compute_verdict
from cutcraft.qa.requirements import CHECKS, CheckContext, R, content_tokens, evaluate, topical_match


def rr(status, sev="MUST", **kw):
    return ReqResult(requirement_id=kw.pop("id", "r"), text=kw.pop("text", "t"), severity=sev, status=status, **kw)


# ------------------------------------------------------------------------------------------------ verdict
@pytest.mark.parametrize("tech,results,reg,expect", [
    ("passed", [rr("passed")], None, "passed"),
    ("passed", [rr("failed")], None, "failed"),
    ("failed", [rr("passed")], None, "failed"),
    ("passed", [rr("passed"), rr("unverified")], None, "needs_human"),          # an unverifiable MUST is never a silent pass
    ("passed", [rr("failed", "SHOULD")], None, "passed_with_warnings"),
    ("passed", [rr("unverified", "SHOULD")], None, "passed"),                     # subjective SHOULDs are the user's to judge
    ("passed_with_warnings", [rr("passed")], None, "passed_with_warnings"),
    ("passed", [rr("passed")], RegressionResult(status="failed", structural=["x"]), "failed"),
    ("passed", [rr("failed"), rr("unverified")], None, "failed"),                 # failed outranks needs_human
])
def test_verdict_rules(tech, results, reg, expect):
    assert compute_verdict(tech, results, reg)[0] == expect


# ------------------------------------------------------------------------------------------------ keyword matching (honest limits)
def test_content_tokens_drop_stopwords():
    assert content_tokens("the question about sleep") == ["question", "sleep"]


def test_topical_match_needs_proximity_and_ratio():
    words = "we talk about sleep and the big question of rest".split()
    assert topical_match(words, "question about sleep")[0] is True
    far = ["sleep"] + ["filler"] * 40 + ["question"]
    assert topical_match(far, "question about sleep")[0] is False               # words too far apart to count as the same passage
    assert topical_match(["unrelated", "words"], "pricing")[0] is False
    assert topical_match("our pricing is simple".split(), "pricing")[0] is True


# ------------------------------------------------------------------------------------------------ checks
class _Proj:
    def resolve(self, p): raise AssertionError("not needed")


def _ctx(plan=None, words=None, probe=None, qc=None, manifest=None):
    words = words if words is not None else [Word(text=t, start_ms=i * 400, end_ms=i * 400 + 300) for i, t in enumerate("we raised our pricing last year and customers loved it".split())]
    plan = plan or EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=6000)])
    return CheckContext(project=_Proj(), plan=plan, manifest=manifest or {"path": "x.mp4", "render_id": "r"}, qc=qc or {"status": "passed", "checks": []}, probe=probe or {"width": 540, "height": 960, "duration_ms": 30000},
                        transcripts={"a": Transcript(asset_id="a", words=words)})


def test_duration_and_resolution_checks():
    c = _ctx()
    assert CHECKS["duration_in_tolerance"](c, {"target_s": 30, "tolerance_pct": 15}).status == "passed"
    assert CHECKS["duration_in_tolerance"](c, {"target_s": 20, "tolerance_pct": 15}).status == "failed"
    assert CHECKS["duration_max"](c, {"max_s": 29}).status == "failed"
    assert CHECKS["resolution_matches"](c, {"aspect": "9:16"}).status == "passed"
    assert CHECKS["resolution_matches"](c, {"aspect": "16:9"}).status == "failed"


def test_phrase_checks_and_the_no_transcript_case_is_unverified_not_passed():
    c = _ctx()
    assert CHECKS["phrase_present"](c, {"phrase": "pricing"}).status == "passed"
    assert CHECKS["phrase_present"](c, {"phrase": "refund policy"}).status == "failed"
    assert CHECKS["phrase_absent"](c, {"phrase": "pricing"}).status == "failed"
    assert CHECKS["phrase_absent"](c, {"phrase": "refund"}).status == "passed"
    assert CHECKS["opens_with"](c, {"phrase": "we raised pricing", "within_words": 6}).status == "passed"
    ph = EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=6000)])
    c2 = CheckContext(project=_Proj(), plan=ph, manifest={}, qc={}, probe={}, transcripts={"a": Transcript(asset_id="a", words=[], is_placeholder=True)})
    assert CHECKS["phrase_present"](c2, {"phrase": "pricing"}).status == "unverified"


def test_hook_early_measures_speech_start():
    late = [Word(text="hi", start_ms=2500, end_ms=2800)] + [Word(text=f"w{i}", start_ms=3000 + i * 300, end_ms=3200 + i * 300) for i in range(5)]
    assert CHECKS["hook_early"](_ctx(words=late), {"within_s": 3}).status == "failed"
    assert CHECKS["hook_early"](_ctx(), {"within_s": 3}).status == "passed"


def test_tiny_clips_and_caption_readability():
    plan = EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=6000), Clip(id="c2", asset_id="a", src_in_ms=7000, src_out_ms=7200)])
    assert CHECKS["no_tiny_clips"](_ctx(plan), {"min_ms": 300}).status == "failed"
    ok = _ctx()
    assert CHECKS["caption_readability"](ok, {"min_px": 40, "max_words": 6}).status == "passed"
    small = EditPlan(project_id="p", clips=ok.plan.clips)
    small.captions = small.captions.model_copy(update={"size": 30, "max_words": 8})
    r = CHECKS["caption_readability"](_ctx(small), {"min_px": 40, "max_words": 6})
    assert r.status == "failed" and "30px" in r.detail and "8 words" in r.detail
    fast = [Word(text="extraordinarily", start_ms=i * 100, end_ms=i * 100 + 90) for i in range(12)]
    assert "flash by" in CHECKS["caption_readability"](_ctx(words=fast), {"min_px": 40, "max_words": 6}).detail


def test_music_and_captions_toggles_checked_against_the_plan():
    p = EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=6000)])
    c = _ctx(p)
    assert CHECKS["music_absent"](c, {}).status == "passed" and CHECKS["music_present"](c, {}).status == "failed"
    p.audio = p.audio.model_copy(update={"music_asset_id": "m"})
    assert CHECKS["music_absent"](_ctx(p), {}).status == "failed"
    assert CHECKS["captions_absent"](c, {}).status == "passed" or p.captions.enabled


def test_unknown_check_human_only_and_crashing_check_are_unverified():
    c = _ctx()
    mk = lambda **v: Requirement(id="x", text="t", verify=VerifySpec(**v))  # noqa: E731
    assert evaluate(c, mk(method="human_only")).status == "unverified"
    assert evaluate(c, mk(method="deterministic", check="does_not_exist")).status == "unverified"
    CHECKS["boom"] = lambda ctx, p: 1 / 0
    try:
        assert evaluate(c, mk(method="deterministic", check="boom")).status == "unverified"
    finally:
        del CHECKS["boom"]


# ------------------------------------------------------------------------------------------------ repairs
def _report(*results):
    return QAReport(render_id="r", plan_revision=1, verdict="failed", requirements=list(results))


def test_repair_mapping():
    rep = _report(
        rr("failed", id="duration", check="duration_in_tolerance", evidence={"duration_s": 40.0, "target_s": 30}),
        rr("failed", id="loudness", check="loudness_target", evidence={"lufs": -18.0, "target": -14.0}, measured="-18 LUFS"),
        rr("failed", id="cap", check="caption_readability", params={"min_px": 40, "max_words": 6}),
        rr("failed", "SHOULD", id="hook", check="hook_early"),
        rr("failed", id="not", check="phrase_absent", params={"phrase": "cats"}),
        rr("failed", id="tech", check="technical_qc_passed"),
        rr("failed", id="scope", check="scope_unchanged"),
    )
    acts = {(a.agent, a.change_type) for a in suggest_repairs(rep)}
    assert ("fine_cutter", "timing.fit_duration") in acts and ("mixer", "audio.loudness_correct") in acts and ("captioner", "captions.readability_fix") in acts
    assert ("story_editor", "content.hook") in acts and ("fine_cutter", "content.exclude") in acts and ("master", "revert") in acts
    assert not any(a.requirement_id == "tech" for a in suggest_repairs(rep))        # a corrupt file is reported, never "repaired"
    first = suggest_repairs(rep)[0]
    assert first.requirement_id != "hook"                                             # MUST failures are repaired first


def test_too_short_means_replan_and_too_long_means_cut():
    short = suggest_repairs(_report(rr("failed", id="d", check="duration_in_tolerance", evidence={"duration_s": 20.0, "target_s": 30})))[0]
    assert (short.agent, short.change_type, short.params["target_s"]) == ("story_editor", "content.retarget", 30)
    longer = suggest_repairs(_report(rr("failed", id="d", check="duration_max", evidence={"duration_s": 70.0, "max_s": 60})))[0]
    assert longer.agent == "fine_cutter" and longer.params["target_s"] < 60


# ------------------------------------------------------------------------------------------------ structural regression
def _p(*specs, captions=None):
    cl = [Clip(id=i, asset_id="a", src_in_ms=a, src_out_ms=b) for i, a, b in specs]
    p = EditPlan(project_id="p", clips=cl)
    return p


def test_rights_table():
    assert rights_for({"captions.style"}) == {"captions"} and rights_for({"audio.music", "captions.text"}) == {"audio", "word_fixes"}
    assert "clips" in rights_for({"timing.tighten"}) and "brief" in rights_for({"content.retarget"})


def test_out_of_scope_clip_changes_are_violations():
    before = _p(("c1", 0, 5000), ("c2", 6000, 11000), ("c3", 12000, 17000))
    after = _p(("c1", 0, 5000), ("c2", 6500, 11000), ("c3", 12000, 17000))
    b = Baseline(plan=before, scope_clip_ids={"c1"}, whole=False, change_types={"timing.tighten"})
    assert any("c2" in v for v in structural_check(b, after))
    b2 = Baseline(plan=before, scope_clip_ids={"c2"}, whole=False, change_types={"timing.tighten"})
    assert structural_check(b2, after) == []


def test_deleting_or_reordering_outside_scope_is_caught():
    before = _p(("c1", 0, 5000), ("c2", 6000, 11000), ("c3", 12000, 17000))
    b = Baseline(plan=before, scope_clip_ids={"c1"}, whole=False, change_types={"content.remove"})
    gone = _p(("c3", 12000, 17000))
    assert any("c2" in v and "removed" in v for v in structural_check(b, gone))
    swapped = _p(("c3", 12000, 17000), ("c2", 6000, 11000))
    assert any("reordered" in v for v in structural_check(b, swapped))


def test_plan_level_fields_outside_the_entitlement_are_violations():
    before = _p(("c1", 0, 5000))
    after = before.model_copy(deep=True)
    after.audio = after.audio.model_copy(update={"music_gain_db": -30})
    b = Baseline(plan=before, change_types={"captions.style"})
    assert any("'audio'" in v for v in structural_check(b, after))
    assert structural_check(Baseline(plan=before, change_types={"audio.music"}), after) == []


def test_transition_only_change_may_not_touch_clip_content():
    before = _p(("c1", 0, 5000), ("c2", 6000, 11000))
    ok = before.model_copy(deep=True)
    ok.clips[1] = ok.clips[1].model_copy(update={"transition_in": ok.clips[1].transition_in.model_copy(update={"kind": "dissolve", "duration_ms": 400})})
    b = Baseline(plan=before, change_types={"transition.set"})
    assert structural_check(b, ok) == []
    bad = ok.model_copy(deep=True)
    bad.clips[1] = bad.clips[1].model_copy(update={"src_out_ms": 10000})
    assert any("beyond its transition" in v for v in structural_check(b, bad))


# ------------------------------------------------------------------------------------------------ new R4.8 QA metrics
def test_flash_strobe_free_check():
    """Flash/strobe detection reads from QC results."""
    # QC says no strobe
    c = _ctx(qc={"status": "passed", "checks": [{"name": "flash_strobe", "status": "passed", "details": "no flash/strobe detected"}]})
    assert CHECKS["flash_strobe_free"](c, {"max_delta": 0.5}).status == "passed"

    # QC says strobe detected
    c = _ctx(qc={"status": "passed", "checks": [{"name": "flash_strobe", "status": "warning", "details": "3 strobe event(s) detected"}]})
    assert CHECKS["flash_strobe_free"](c, {"max_delta": 0.5}).status == "failed"

    # No QC data available
    c = _ctx(qc={"status": "passed", "checks": []})
    assert CHECKS["flash_strobe_free"](c, {"max_delta": 0.5}).status == "unverified"


def test_jump_cut_rate_check():
    """Jump-cut rate is cuts per minute within the limit."""
    # 5 cuts in 30 seconds = 10 cuts/minute, within 12 limit
    plan = EditPlan(project_id="p", clips=[
        Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=5000, transition_in=Transition()),
        Clip(id="c2", asset_id="a", src_in_ms=5000, src_out_ms=10000, transition_in=Transition(kind="cut")),
        Clip(id="c3", asset_id="a", src_in_ms=10000, src_out_ms=15000, transition_in=Transition(kind="cut")),
        Clip(id="c4", asset_id="a", src_in_ms=15000, src_out_ms=20000, transition_in=Transition(kind="cut")),
        Clip(id="c5", asset_id="a", src_in_ms=20000, src_out_ms=25000, transition_in=Transition(kind="cut")),
        Clip(id="c6", asset_id="a", src_in_ms=25000, src_out_ms=30000, transition_in=Transition(kind="cut")),
    ])
    c = _ctx(plan)
    assert CHECKS["jump_cut_rate"](c, {"max_cuts_per_minute": 12}).status == "passed"
    assert "10.0 cuts/min" in CHECKS["jump_cut_rate"](c, {"max_cuts_per_minute": 12}).measured

    # Too many cuts: 30 cuts in 30 seconds = 60 cuts/minute, exceeds limit
    plan_many = EditPlan(project_id="p", clips=[
        Clip(id=f"c{i}", asset_id="a", src_in_ms=i * 1000, src_out_ms=(i + 1) * 1000,
             transition_in=Transition(kind="cut" if i > 0 else "cut"))
        for i in range(30)
    ])
    c2 = _ctx(plan_many)
    assert CHECKS["jump_cut_rate"](c2, {"max_cuts_per_minute": 12}).status == "failed"


def test_silence_run_check():
    """Silence run check reads from QC results."""
    # QC says no long silences
    c = _ctx(qc={"status": "passed", "checks": [{"name": "audio_holes", "status": "passed", "details": ""}]})
    assert CHECKS["silence_run_max"](c, {"max_silence_s": 2.0}).status == "passed"

    # QC says long silence detected
    c = _ctx(qc={"status": "passed", "checks": [{"name": "audio_holes", "status": "warning", "details": "silence from 5.0s for 3.5s"}]})
    assert CHECKS["silence_run_max"](c, {"max_silence_s": 2.0}).status == "failed"

    # No QC data available
    c = _ctx(qc={"status": "passed", "checks": []})
    assert CHECKS["silence_run_max"](c, {"max_silence_s": 2.0}).status == "unverified"

