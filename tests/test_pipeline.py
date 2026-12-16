import json
from cutcraft.analysis.candidates import snap_boundaries, split_sentences
from cutcraft.brain import planner
from cutcraft.brain.providers.base import StorySelection, Beat, extract_json, get_provider
from cutcraft.brain.providers.mock import MockProvider
from cutcraft.core import ops
from cutcraft.core.schemas import Span, Word, Transcript
from cutcraft.render.ffmpeg_renderer import crop_box
from cutcraft.core.schemas import Clip, CropSpec


def test_analysis_artifacts(env):
    p, a = env["project"], env["asset"]
    t = p.load_transcript(a.asset_id)
    assert len(t.words) == 105 and not t.is_placeholder
    assert (p.root / a.proxy_path).exists() and p.asset(a.asset_id).proxy_height == 720
    assert len(p.load_silences(a.asset_id)) >= 8


def test_originals_are_immutable_and_dedup(env):
    from cutcraft.media import ingest
    p = env["project"]
    before = len(p.assets())
    again = ingest.ingest_file(p, env["src"], env["src"].name, move=False)
    assert again.asset_id == env["asset"].asset_id and len(p.assets()) == before


def test_stretched_asr_word_ends_at_the_pause():
    """Whisper can stretch a word's end across a pause ('cinematic' 136.8-141.1 s); the transcriber gate then blocks the run."""
    from cutcraft.asr.base import repair_word_timings

    t = Transcript(asset_id="a", model="test", words=[
        Word(text="premium", start_ms=136540, end_ms=136820),
        Word(text="cinematic", start_ms=136820, end_ms=141080),
        Word(text="look.", start_ms=141080, end_ms=141600),
    ])
    assert repair_word_timings(t, [Span(start_ms=137162, end_ms=137681)]) == 1
    assert (t.words[1].start_ms, t.words[1].end_ms) == (136820, 137162)
    assert t.words[0].end_ms == 136820 and t.words[2].end_ms == 141600   # other words untouched
    assert repair_word_timings(t, [Span(start_ms=4100, end_ms=4200)]) == 0  # no pause inside: leave it for the gate


def test_cached_transcript_is_repaired_without_running_asr_again(env):
    """A project analysed before the repair keeps its cached transcript; the fix must not force a re-transcription."""
    p, a = env["project"], env["asset"]
    f = p.analysis_path(f"transcript_{a.asset_id}.json")
    d = json.loads(f.read_text(encoding="utf-8"))
    sil = next(s for s in sorted(p.load_silences(a.asset_id), key=lambda s: s.start_ms) if s.start_ms > 1000)
    d["words"][0].update(start_ms=max(0, sil.start_ms - 3200), end_ms=sil.start_ms + 500)  # what Whisper does: end stretched across the pause
    f.write_text(json.dumps(d), encoding="utf-8")

    from cutcraft.analysis.pipeline import stage_asr

    assert stage_asr(p, a, None) is True                 # cache hit: the ASR model is never called
    assert p.load_transcript(a.asset_id).words[0].end_ms == sil.start_ms


def test_boundaries_sit_in_silence_and_never_inside_words():
    words = [Word(text="a", start_ms=1000, end_ms=1400), Word(text="b.", start_ms=1500, end_ms=1900), Word(text="c", start_ms=3500, end_ms=3900)]
    s, e = snap_boundaries(words, 0, 1, [Span(start_ms=0, end_ms=900), Span(start_ms=2000, end_ms=3400)], 10000)
    assert 0 <= s <= 1000 and 1900 <= e <= 3500 and s >= 780 and e <= 2280
    s, e = snap_boundaries(words, 0, 1, [], 10000)  # fallback padding
    assert s == 750 and e == 2250 or e <= 3480


def test_candidates_are_complete_sentences_with_explanations(env):
    for c in env["project"].load_candidates():
        assert c.scores and c.reason_codes and c.duration_ms >= 6000
        assert c.transcript_text.rstrip()[-1] in ".?!"


def test_mock_planner_is_deterministic_and_valid(env):
    p = env["project"]
    a = planner.generate_plan(p, "A punchy 30 second short about pricing mistakes", MockProvider())
    b = planner.generate_plan(p, "A punchy 30 second short about pricing mistakes", MockProvider())
    assert [(c.src_in_ms, c.src_out_ms) for c in a.clips] == [(c.src_in_ms, c.src_out_ms) for c in b.clips]
    assert a.clips[0].role == "hook" and 15_000 <= sum(c.source_ms for c in a.clips) <= 45_000
    ctx = planner.make_ctx(p)
    ops.validate_plan(a, ctx)  # does not raise: every range is inside real footage
    assert a.brief.keywords and a.audio.music_asset_id


def test_model_cannot_invent_moments(env):
    class Liar:
        name = "liar"
        def select_story(self, brief, cands, budget):
            return StorySelection(title="x", beats=[Beat(candidate_id="c999", role="hook"), Beat(candidate_id=cands[0]["candidate_id"], role="body")])
        def propose_ops(self, *a, **k):
            raise RuntimeError("down")
    plan = planner.generate_plan(env["project"], "short", Liar())
    assert len(plan.clips) == 1 and plan.clips[0].candidate_id == "c001"


def test_provider_failure_falls_back_to_rules(env):
    class Broken:
        name = "broken"
        def select_story(self, *a, **k): raise ConnectionError("no server")
    plan = planner.generate_plan(env["project"], "short about pricing", Broken())
    assert plan.clips and "fallback" in plan.provenance["note"]


def test_revision_applies_registry_ops_and_respects_locks(env):
    p = env["project"]
    plan = planner.generate_plan(p, "30 second short about pricing", MockProvider())
    r = planner.revise_plan(p, "make the captions larger and lower the music", MockProvider())
    assert r["changed"] and r["plan"]["captions"]["size"] > plan.captions.size and r["plan"]["audio"]["music_gain_db"] < plan.audio.music_gain_db
    cur = p.plan()
    p.commit_plan(cur.model_copy(update={"clips": [c.model_copy(update={"locked": True}) for c in cur.clips]}), "lock all", "user")
    r = planner.revise_plan(p, "speed it up", MockProvider())
    assert not r["changed"] and "locked" in r["explanation"]
    r = planner.revise_plan(p, "xyzzy gibberish", MockProvider())
    assert not r["changed"]


def test_extract_json_handles_noise():
    assert extract_json('<think>hmm {"a":1}</think>\n```json\n{"ops": [{"tool": "x", "params": {"s": "}"}}]}\n``` thanks') == {"ops": [{"tool": "x", "params": {"s": "}"}}]}


def test_crop_box_is_even_inside_frame_and_aspect_correct():
    c = Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=5000, crop=CropSpec(focus_x=1.0, zoom=1.5))
    w, h, x, y = crop_box(1920, 1080, 9 / 16, c)
    assert w % 2 == h % 2 == x % 2 == y % 2 == 0 and x + w <= 1920 and abs(w / h - 9 / 16) < 0.01 and x == 1920 - w
