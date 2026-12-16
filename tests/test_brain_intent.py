"""Revision intent: the optional model pass may only add supported change types, with symbolic params."""
from cutcraft.brain.providers.base import DirectiveProposal, RevisionProposal
from cutcraft.core.schemas import Clip, EditPlan
from cutcraft.intent.interpreter import IntentContext
from cutcraft.intent.revision import interpret_revision


class _Model:
    name = "fake:model"

    def __init__(self, directives=None, boom=False):
        self.directives = directives or []
        self.boom = boom

    def interpret_revision(self, text, plan_summary, changes):
        if self.boom:
            raise RuntimeError("model down")
        return RevisionProposal(directives=[DirectiveProposal(**d) for d in self.directives], note="the request reads as a look change")


def _plan():
    return EditPlan(project_id="p", clips=[Clip(id=f"c{i}", asset_id="a", src_in_ms=i * 10000, src_out_ms=i * 10000 + 6000, role="hook" if i == 0 else "body")
                                           for i in range(4)])


def test_a_freeform_request_the_rules_miss_can_become_a_validated_directive():
    s = interpret_revision("it feels like a corporate brochure, make the whole thing a bit more expensive",
                           _plan(), IntentContext(), provider=_Model([{"change_type": "color.look", "params": {"look": "luxury"}}]))
    d = {x.change_type: x for x in s.directives}
    assert d["color.look"].params == {"look": "luxury"} and s.source == "llm+rules"
    assert any(a.startswith("(model)") for a in s.assumptions)


def test_unknown_change_types_and_non_scalar_params_are_dropped():
    s = interpret_revision("do something clever", _plan(), IntentContext(), provider=_Model([
        {"change_type": "vfx.remove_object", "params": {}},
        {"change_type": "color.look", "params": {"look": "moody", "nested": {"x": 1}, "list_ok": [1, 2], "list_bad": [{"x": 1}]}},
    ]))
    by = {x.change_type: x for x in s.directives}
    assert "vfx.remove_object" not in by and set(by) == {"color.look"}
    assert by["color.look"].params == {"look": "moody", "list_ok": [1, 2]}
    assert any("vfx.remove_object" in a for a in s.assumptions)


def test_the_rules_win_when_both_understand_the_same_change():
    s = interpret_revision("make the captions bigger", _plan(), IntentContext(), provider=_Model([{"change_type": "captions.style", "params": {"size": 140}}]))
    styles = [x for x in s.directives if x.change_type == "captions.style"]
    assert len(styles) == 1 and styles[0].params == {"size_step": 1}
    assert all(a != "(model) the request reads as a look change" for a in s.assumptions)


def test_a_broken_model_leaves_the_rules_untouched():
    s = interpret_revision("make the music quieter", _plan(), IntentContext(), provider=_Model(boom=True))
    assert [x.change_type for x in s.directives] == ["audio.music"] and s.source == "rules"
    assert any("model unavailable" in a for a in s.assumptions)


def test_scope_still_comes_from_the_tag_not_the_model():
    s = interpret_revision("this part feels flat", _plan(), IntentContext(), tags=[{"kind": "clip", "clip_ids": ["c1"]}],
                           provider=_Model([{"change_type": "color.look", "params": {"look": "warm"}}]))
    assert [x.scope.clip_ids for x in s.directives] == [["c1"]]


def test_the_offline_provider_adds_nothing_so_behaviour_is_unchanged():
    from cutcraft.brain.providers.mock import MockProvider

    s = interpret_revision("make it better", _plan(), IntentContext(), provider=MockProvider())
    assert s.directives == [] and [q.id for q in s.blocking_questions] == ["q_unclear"] and s.source == "rules"
