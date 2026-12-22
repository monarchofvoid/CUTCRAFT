"""Wave A intake: colour/HDR metadata, tone-mapped proxy + export, A/V start offset, intake gates."""
import os
import shutil
from pathlib import Path

from cutcraft.agents.base import AgentOutput
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.intake import gates as _intake_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import stage_derive
from cutcraft.core.migrations import migrate_plan_v3
from cutcraft.core.schemas import Clip, EditPlan, EditPlanV3, OutputProfile
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg, ffprobe_json
from cutcraft.media.hdr import TONE_MAP
from cutcraft.render.ffmpeg_renderer import SPECS, build_graph, render
from cutcraft.tools.registry import ToolBelt


def _hlg(path: Path, offset_s: float = 0.2) -> Path:
    args = ["-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=30:duration=1,format=yuv420p10le"]
    if offset_s:
        args += ["-itsoffset", f"{offset_s}"]
    args += ["-f", "lavfi", "-i", "sine=frequency=440:duration=1",
             "-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc",
             "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", "-pix_fmt", "yuv420p10le",
             "-c:a", "aac", "-shortest", str(path)]
    ffmpeg(args)
    return path


def _sdr(path: Path) -> Path:
    ffmpeg(["-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=30:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)])
    return path


def _probe_out(path: Path) -> dict:
    return next(s for s in ffprobe_json(path)["streams"] if s["codec_type"] == "video")


def _health_output(aid: str, probe: dict) -> AgentOutput:
    return AgentOutput(data={"health": {aid: {"name": "clip.mp4", "status": "ok", "problems": [], "probe": probe}}})


def test_probe_records_hdr_colour_bit_depth_and_av_offset(tmp_path):
    hlg = _hlg(tmp_path / "hlg.mp4")
    a = ingest.probe_asset(hlg, role="footage", rel="hlg.mp4", original_name="hlg.mp4", sha="0" * 64)
    assert a.probe_version == "2" and a.is_hdr
    assert (a.colour_primaries, a.colour_transfer, a.colour_space) == ("bt2020", "arib-std-b67", "bt2020nc")
    assert a.bit_depth == 10 and 100 <= a.av_offset_ms <= 250

    sdr = _sdr(tmp_path / "sdr.mp4")
    b = ingest.probe_asset(sdr, role="footage", rel="sdr.mp4", original_name="sdr.mp4", sha="0" * 64)
    assert b.probe_version == "2" and not b.is_hdr and b.bit_depth == 8 and b.av_offset_ms == 0


def test_intake_records_tonemaps_hdr_proxy_and_gate_passes(tmp_path):
    p = Workspace(tmp_path / "ws").create("hdr")
    a = ingest.ingest_file(p, _hlg(tmp_path / "hlg.mp4"), "hlg.mp4", move=False)
    a2, cached = stage_derive(p, a)
    assert not cached and a2.is_hdr and a2.av_offset_ms > 50
    proxy = p.resolve(a2.proxy_path)
    pv = _probe_out(proxy)
    assert (pv.get("color_transfer"), pv.get("color_primaries"), pv.get("pix_fmt")) == ("bt709", "bt709", "yuv420p")
    assert p.resolve(a2.thumb_path).exists()

    # the proxy pixels changed: tone-mapping HLG-tagged values is not a passthrough format conversion
    raw = tmp_path / "raw.rgb"
    ffmpeg(["-y", "-hide_banner", "-loglevel", "error", "-i", str(proxy), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", str(raw)])
    naive = tmp_path / "naive.rgb"
    ffmpeg(["-y", "-hide_banner", "-loglevel", "error", "-i", str(p.resolve(a2.relative_path)), "-frames:v", "1", "-vf", "scale=160:120,format=rgb24",
            "-f", "rawvideo", str(naive)])
    x, y = raw.read_bytes(), naive.read_bytes()
    mad = sum(abs(i - j) for i, j in zip(x, y)) / len(x)
    assert mad > 3.0, mad

    belt = ToolBelt("intake", ["probe_asset"], p)
    probe = belt.call("probe_asset", asset_id=a2.asset_id)
    assert probe["hdr"] is True and probe["colour_transfer"] == "arib-std-b67" and probe["bit_depth"] == 10
    ctx = GateContext(project=p, task={}, plan_before=None, plan_after=None, output=_health_output(a2.asset_id, probe), rules={})
    res = GATES["hdr_handled"](ctx)
    assert res.status == "passed" and "1 HDR" in res.measured

    shutil.copy2(p.resolve(a2.relative_path), proxy)  # an untouched HDR proxy must fail the gate
    res = GATES["hdr_handled"](ctx)
    assert res.status == "failed" and res.threshold == "bt709/bt709/yuv420p" and res.measured == "arib-std-b67/bt2020/yuv420p10le"


def test_intake_gate_is_declared_and_sdr_skips_it(tmp_path):
    m = get_registry().get("intake")
    assert "hdr_handled" in [g.name for g in m.manifest.gates] and "hdr_handled" in GATES
    assert m.rules["warn_av_offset_ms"] == 50
    p = Workspace(tmp_path / "ws").create("sdr")
    a = ingest.ingest_file(p, _sdr(tmp_path / "sdr.mp4"), "sdr.mp4", move=False)
    a2, _ = stage_derive(p, a)
    probe = ToolBelt("intake", ["probe_asset"], p).call("probe_asset", asset_id=a2.asset_id)
    assert probe["hdr"] is False
    res = GATES["hdr_handled"](GateContext(project=p, task={}, plan_before=None, plan_after=None,
                                           output=_health_output(a2.asset_id, probe), rules={}))
    assert res.status == "passed" and "no HDR" in res.measured


def test_legacy_probed_asset_refreshes_metadata_and_tonemaps_proxy(tmp_path):
    p = Workspace(tmp_path / "ws").create("legacy")
    a = ingest.ingest_file(p, _hlg(tmp_path / "hlg.mp4"), "hlg.mp4", move=False)
    old = a.model_copy(update={"probe_version": "1", "colour_primaries": None, "colour_transfer": None, "colour_space": None,
                               "bit_depth": 0, "av_offset_ms": 0})
    p.put_asset(old)
    a2, cached = stage_derive(p, old)
    assert not cached and a2.probe_version == "2" and a2.is_hdr and a2.av_offset_ms == a.av_offset_ms
    pv = _probe_out(p.resolve(a2.proxy_path))
    assert (pv.get("color_transfer"), pv.get("color_primaries"), pv.get("pix_fmt")) == ("bt709", "bt709", "yuv420p")


def test_hdr_export_tonemaps_original_while_preview_reads_sdr_proxy_and_sdr_is_untouched(tmp_path):
    p = Workspace(tmp_path / "ws").create("export")
    a = ingest.ingest_file(p, _hlg(tmp_path / "hlg.mp4", offset_s=0), "hlg.mp4", move=False)
    a, _ = stage_derive(p, a)
    profile = OutputProfile(width=320, height=240, fps=30, audio_rate=48000, name="tiny")
    plan = EditPlan(project_id=p.id, profile=profile, clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=900)])
    preview_i, preview_g, _ = build_graph(p, plan, SPECS["preview"], 320, 240, None)
    final_i, final_g, _ = build_graph(p, plan, SPECS["final"], 320, 240, None)
    assert TONE_MAP not in preview_g  # preview reads the already tone-mapped 720p proxy
    assert TONE_MAP in final_g        # final reads the HDR original, so the filtergraph tone-maps it
    v3 = EditPlanV3.model_validate(migrate_plan_v3(plan.model_dump())[0])
    assert TONE_MAP in build_graph(p, v3, SPECS["final"], 320, 240, None)[1]

    man = render(p, plan, "final")
    out = p.resolve(man["path"])
    ov = _probe_out(out)
    assert (ov.get("color_transfer"), ov.get("color_primaries"), ov.get("pix_fmt")) == ("bt709", "bt709", "yuv420p")
    assert (man["width"], man["height"]) == (320, 240)

    b = ingest.ingest_file(p, _sdr(tmp_path / "sdr.mp4"), "sdr.mp4", move=False)
    b, _ = stage_derive(p, b)
    sdr_plan = EditPlan(project_id=p.id, profile=profile, clips=[Clip(id="c1", asset_id=b.asset_id, src_in_ms=0, src_out_ms=900)])
    assert TONE_MAP not in build_graph(p, sdr_plan, SPECS["final"], 320, 240, None)[1]


def _input_ss_pairs(inputs: list[str], file_arg: str) -> list[str]:
    """Return the -ss values for each -i <file_arg> entry in a flat ffmpeg args list."""
    out = []
    i = 0
    while i < len(inputs) - 1:
        if inputs[i] == "-i" and inputs[i + 1] == file_arg:
            # pattern: -ss <val> -t <val> -i <path>
            out.append(inputs[i - 3])
        i += 1
    return out


def test_av_start_offset_is_corrected_in_export_timing(tmp_path):
    """R3.1: measured A/V start offset is corrected in render - audio is pulled from
    stream-time src_in_ms - offset so it lines up with video at wall time."""
    hlg = _hlg(tmp_path / "hlg_offset.mp4", offset_s=0.2)  # audio starts ~200ms after video
    p = Workspace(tmp_path / "ws").create("offset")
    a = ingest.ingest_file(p, hlg, "hlg_offset.mp4", move=False)
    assert a.av_offset_ms >= 150  # offset was measured at ingest
    a, _ = stage_derive(p, a)
    profile = OutputProfile(width=320, height=240, fps=30, audio_rate=48000, name="tiny")
    offset_ms = int(a.av_offset_ms)
    # clip starts at 500ms: video -ss 0.500, audio -ss (500 - offset_ms)
    plan = EditPlan(project_id=p.id, profile=profile,
                    clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=500, src_out_ms=900)])
    inputs, graph, _ = build_graph(p, plan, SPECS["final"], 320, 240, None)
    file_arg = str(p.resolve(a.relative_path))
    ss = _input_ss_pairs(inputs, file_arg)
    assert len(ss) == 2, f"expected 2 inputs (video + corrected audio), got {len(ss)}: {inputs}"
    expected_audio_ss = f"{(500 - offset_ms) / 1000:.3f}"
    assert "0.500" in ss and expected_audio_ss in ss, (ss, expected_audio_ss)


def test_no_av_offset_means_single_input(tmp_path):
    """When av_offset_ms is 0, only one input is added (no redundant audio input)."""
    sdr = _sdr(tmp_path / "sdr_no_offset.mp4")
    p = Workspace(tmp_path / "ws").create("noffset")
    a = ingest.ingest_file(p, sdr, "sdr_no_offset.mp4", move=False)
    assert a.av_offset_ms == 0
    a, _ = stage_derive(p, a)
    profile = OutputProfile(width=320, height=240, fps=30, audio_rate=48000, name="tiny")
    plan = EditPlan(project_id=p.id, profile=profile,
                    clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=900)])
    inputs, graph, _ = build_graph(p, plan, SPECS["final"], 320, 240, None)
    file_arg = str(p.resolve(a.relative_path))
    ss = _input_ss_pairs(inputs, file_arg)
    assert len(ss) == 1, f"expected 1 input when no offset, got {len(ss)}: {inputs}"
    assert ss == ["0.000"], ss


def test_detect_hw_encoder_defaults_to_none():
    """Hardware encoder detection is opt-in (CUTCRAFT_HW_ENCODER); defaults to libx264 (None)."""
    from cutcraft.media.ffmpeg import detect_hw_encoder
    assert detect_hw_encoder() is None
    assert detect_hw_encoder("h264_nvenc") is None
