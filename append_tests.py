content = '''

# ------------------------------------------------------------------------------------------------ R5.3 template system
def test_all_template_kinds_have_defaults():
    from cutcraft.agents.graphics_designer.impl import TEMPLATES
    for kind in ("title", "lower_third", "callout", "progress_bar", "logo", "sticker", "end_card"):
        assert kind in TEMPLATES, f"missing template {kind}"
        t = TEMPLATES[kind]
        assert "kind" in t and "size" in t and "position" in t and "duration_ms" in t and "animation" in t


def test_agent_places_template_graphics_at_brand_defaults():
    project, plan = GraphicsProject(face_y=0.45), _plan()
    belt = ToolBelt("graphics_designer", ["get_brand"], project)
    task = {"objective": {"directives": [{"change_type": "graphics.text",
                                          "params": {"text": "Pricing without fear", "kind": "callout"}}]}}
    out = GraphicsDesigner().run(_ctx(plan, project, belt, task=task))
    assert out.ops and out.ops[0]["tool"] == "add_overlay"
    assert out.ops[0]["params"]["kind"] == "callout"
    assert out.ops[0]["params"]["size"] == 48  # template default
    graded = _apply(plan, out)
    o = graded.overlays[0]
    assert o.kind == "callout"
    assert o.font == BRAND.font
    for name in ("text_size_legible", "min_dwell_ms", "no_collision", "contrast_ok", "brand_conformance",
                 "safe_zones_all_aspects"):
        result = _gate(name, plan, graded, project)
        assert result.status in ("passed", "skipped"), (name, result)


def test_safe_zones_all_aspects_gate_flags_collision_and_passes_clear():
    from cutcraft.agents.graphics_designer.gates import safe_zones_all_aspects
    from cutcraft.agents.gates import GateContext

    project = GraphicsProject(face_y=0.45)

    # center caption zone at all aspect ratios overlaps center overlays
    plan = _plan()
    plan.captions.position = "center"
    after = plan.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="Hello",
                                                        start_ms=300, end_ms=2000, position="center", size=96)]})
    ctx = GateContext(project=project, task={}, plan_before=_plan(), plan_after=after, output=None, rules=RULES)
    assert safe_zones_all_aspects(ctx).status == "failed"

    # top overlays are clear at all aspect ratios
    plan2 = _plan()
    plan2.captions.position = "bottom"
    after2 = plan2.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="Hello",
                                                          start_ms=300, end_ms=2000, position="top", size=96)]})
    ctx2 = GateContext(project=project, task={}, plan_before=plan2, plan_after=after2, output=None, rules=RULES)
    assert safe_zones_all_aspects(ctx2).status == "passed"


def test_template_contrast_at_3_aspect_ratios():
    from cutcraft.agents.graphics_designer.gates import contrast_ok
    from cutcraft.agents.gates import GateContext

    # bright text on bright shot fails at all aspect ratios
    plan = _plan()
    after = plan.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="Hello",
                                                        start_ms=300, end_ms=2000, position="top", size=96,
                                                        color="#FFFFFF")]})
    ctx = GateContext(project=GraphicsProject(rgb=(0.95, 0.95, 0.95)), task={}, plan_before=_plan(),
                      plan_after=after, output=None, rules=RULES)
    assert contrast_ok(ctx).status == "failed"

    # bright text on dark shot passes at all aspect ratios
    plan2 = _plan()
    after2 = plan2.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="Hello",
                                                          start_ms=300, end_ms=2000, position="top", size=96,
                                                          color="#FFFFFF")]})
    ctx2 = GateContext(project=GraphicsProject(rgb=(0.1, 0.1, 0.1)), task={}, plan_before=plan2,
                       plan_after=after2, output=None, rules=RULES)
    assert contrast_ok(ctx2).status == "passed"
'''
with open("tests/test_phase3_graphics.py", "a") as f:
    f.write(content)
print("done")
