"""R0.4: 500+ phrase intent suite, strict dataset validation, offline runner/CLI, and duration-parser cases."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cutcraft.core.duration import parse_duration
from cutcraft.eval import intent_suite as suite


def _rows():
    return suite.load_dataset()


def _base_rows():
    rows = _rows()
    create = next(r for r in rows if r["id"] == "create_duration_0003_a_thirty_second_short")
    revise = next(r for r in rows if r["id"] == "revise_captions_0160_bigger_captions")
    return copy.deepcopy(create), copy.deepcopy(revise)


def _write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return path


# ----------------------------------------------------------------------------- dataset
def test_committed_dataset_meets_v05_coverage_contract():
    rows = _rows()
    assert len(rows) >= 500 and len({r["id"] for r in rows}) == len(rows)
    suite.validate_dataset(rows)
    assert {r["mode"] for r in rows} == {"create", "revise"}
    assert {r["lang"] for r in rows} == suite.REQUIRED_LANGS
    assert {r["category"] for r in rows} == suite.REQUIRED_CATEGORIES
    used_changes = {c["change_type"] for r in rows if r["mode"] == "revise" for c in r["expect"]["changes"]}
    assert used_changes == set(suite.SUPPORTED_CHANGES)
    used_unsup = {u for r in rows for u in r["expect"].get("unsupported", [])}
    assert used_unsup == suite.UNSUPPORTED_KINDS
    assert all(r.get("fixture") == "standard4" for r in rows if r["mode"] == "revise")


def _mutate_duplicate(rows):
    rows[1]["id"] = rows[0]["id"]


def _mutate_extra_field(rows):
    rows[0]["surprise"] = 1


def _mutate_lang(rows):
    rows[0]["lang"] = "fr"


def _mutate_category(rows):
    rows[0]["category"] = "other"


def _mutate_covers(rows):
    rows[0]["covers"] = []


def _mutate_mode(rows):
    rows[0]["mode"] = "rewrite"


def _mutate_create_missing(rows):
    rows[0]["expect"].pop("target_duration_s")


def _mutate_create_extra(rows):
    rows[0]["expect"]["unknown_knob"] = True


def _mutate_create_platform(rows):
    rows[0]["expect"]["platform"] = "myspace"


def _mutate_create_duration_type(rows):
    rows[0]["expect"]["target_duration_s"] = "30"


def _mutate_create_question(rows):
    rows[0]["expect"]["questions"] = ["q_what"]


def _mutate_create_tags(rows):
    rows[0]["tags"] = [{"kind": "whole"}]


def _mutate_change_type(rows):
    rows[1]["expect"]["changes"][0]["change_type"] = "vfx.magic"


def _mutate_change_scope(rows):
    rows[1]["expect"]["changes"][0]["scope"] = {"kind": "clip"}


def _mutate_unsupported(rows):
    rows[1]["expect"]["unsupported"] = ["hologram"]


def _mutate_revise_fixture(rows):
    rows[1].pop("fixture")


def _mutate_bad_tag_shape(rows):
    rows[1]["tags"] = "c1"


def _mutate_bad_assumption(rows):
    rows[0]["expect"]["assumption_contains"] = [""]


@pytest.mark.parametrize("mutate", [
    _mutate_duplicate, _mutate_extra_field, _mutate_lang, _mutate_category, _mutate_covers,
    _mutate_mode, _mutate_create_missing, _mutate_create_extra, _mutate_create_platform,
    _mutate_create_duration_type, _mutate_create_question, _mutate_create_tags,
    _mutate_change_type, _mutate_change_scope, _mutate_unsupported, _mutate_revise_fixture,
    _mutate_bad_tag_shape, _mutate_bad_assumption,
])
def test_dataset_validation_rejects_malformed_rows(mutate):
    create, revise = _base_rows()
    rows = [create, revise]
    suite.validate_dataset(rows, full=False)
    mutate(rows)
    with pytest.raises(ValueError):
        suite.validate_dataset(rows, full=False)


def test_dataset_full_mode_enforces_size_coverage_and_closed_change_vocabulary():
    create, revise = _base_rows()
    with pytest.raises(ValueError, match="at least 500"):
        suite.validate_dataset([create, revise], full=True)
    rows = copy.deepcopy(_rows())
    for r in rows:
        if "scope:frame" in r["covers"]:
            rest = [c for c in r["covers"] if c != "scope:frame"]
            r["covers"] = rest or ["misc"]
    with pytest.raises(ValueError, match="missing coverage tag"):
        suite.validate_dataset(rows, full=True)
    rows = copy.deepcopy(_rows())
    for r in rows:
        for c in r["expect"].get("changes", []):
            if c["change_type"] == "graphics.text":
                c["change_type"] = "framing.focus"
    with pytest.raises(ValueError, match="never expects change type"):
        suite.validate_dataset(rows, full=True)
    rows = copy.deepcopy(_rows())
    for r in rows:
        r["expect"].pop("unsupported", None)
    with pytest.raises(ValueError, match="missing unsupported kind"):
        suite.validate_dataset(rows, full=True)


# ----------------------------------------------------------------------------- runner
def _runner_rows():
    rows = _rows()
    pick = lambda rid: copy.deepcopy(next(r for r in rows if r["id"] == rid))  # noqa: E731
    passing_create = pick("create_duration_0003_a_thirty_second_short")
    failing_create = copy.deepcopy(passing_create)
    failing_create["id"] += "_failing"
    failing_create["expect"]["target_duration_s"] = 31
    passing_revise = pick("revise_captions_0160_bigger_captions")
    failing_revise = copy.deepcopy(passing_revise)
    failing_revise["id"] += "_failing"
    failing_revise["expect"]["changes"][0]["params"]["size_step"] = 2
    return [
        passing_create, failing_create, passing_revise, failing_revise,
        pick("revise_scopes_0462_bigger_captions_and_tighten"),  # global ignores tag + notes it
        pick("revise_scopes_0463_tighten_the_pauses"),           # time_range scope kept
        pick("revise_scopes_0466_tighten_the_pauses"),           # frame_point -> clip c1
        pick("revise_scopes_0469_tighten_the_pauses"),           # caption words -> clip c0
        pick("revise_scopes_0474_tighten_the_pauses"),           # element tag -> whole (documented limit)
        pick("revise_scopes_0480_tighten_the_pauses"),           # malformed tag ignored with warning
        pick("revise_scopes_0481_make_it_darker"),               # out-of-range tag ignored with warning
    ]


def test_runner_reports_pass_fail_scope_tags_and_writes_deterministic_json(tmp_path):
    ds = _write_jsonl(tmp_path / "phrases.jsonl", _runner_rows())
    out = tmp_path / "report.json"
    rep = suite.run_intent_suite(ds, out=out, full=False)
    assert rep["schema"] == suite.REPORT_SCHEMA
    assert rep["summary"]["total"] == 11
    assert rep["summary"]["passed"] == 9 and rep["summary"]["failed"] == 2 and rep["summary"]["errors"] == 0
    assert rep["summary"]["pass_rate"] == round(9 / 11, 4)
    assert rep["summary"]["meets_min_pass_rate"] is True
    assert rep["by_category"]["create_duration"] == {"total": 2, "passed": 1}
    assert rep["by_category"]["revise_captions"] == {"total": 2, "passed": 1}
    assert rep["by_language"] == {"en": {"total": 11, "passed": 9}}
    by_id = {p["id"]: p for p in rep["phrases"]}
    assert by_id["create_duration_0003_a_thirty_second_short_failing"]["status"] == "failed"
    assert by_id["create_duration_0003_a_thirty_second_short_failing"]["mismatches"] == [
        {"field": "target_duration_s", "expected": 31, "actual": 30}]
    assert by_id["revise_captions_0160_bigger_captions_failing"]["status"] == "failed"
    assert by_id["revise_scopes_0480_tighten_the_pauses"]["status"] == "passed"
    assert json.loads(out.read_text(encoding="utf-8")) == rep

    summary = suite.format_summary(rep)
    assert "CUTCRAFT intent suite" in summary and "9/11 passed" in summary
    assert "FAIL" in summary and "create_duration_0003_a_thirty_second_short_failing" in summary

    out2 = tmp_path / "report2.json"
    rep2 = suite.run_intent_suite(ds, out=out2, full=False)
    assert rep == rep2 and out.read_text(encoding="utf-8") == out2.read_text(encoding="utf-8")


def test_runner_filters_and_threshold_validation(tmp_path):
    rows = _runner_rows()
    ds = _write_jsonl(tmp_path / "phrases.jsonl", rows)
    filtered = suite.run_intent_suite(ds, category="revise_scopes", full=False)
    assert filtered["summary"]["total"] == 7 and filtered["summary"]["failed"] == 0
    assert all(p["category"] == "revise_scopes" for p in filtered["phrases"])

    limited = suite.run_intent_suite(ds, limit=3, full=False)
    assert [p["id"] for p in limited["phrases"]] == [r["id"] for r in rows[:3]]

    one = suite.run_intent_suite(ds, ids=[rows[0]["id"]], full=False)
    assert one["summary"] == {**one["summary"], "total": 1, "passed": 1, "pass_rate": 1.0}

    strict = suite.run_intent_suite(ds, min_pass_rate=0.95, full=False)
    assert strict["summary"]["meets_min_pass_rate"] is False
    with pytest.raises(ValueError, match="unknown category"):
        suite.run_intent_suite(ds, category="nope", full=False)
    with pytest.raises(ValueError, match="unknown phrase id"):
        suite.run_intent_suite(ds, ids=["nope"], full=False)
    assert suite.default_out_path(tmp_path) == tmp_path / "intent_suite_report.json"


# ----------------------------------------------------------------------------- CLI
def test_eval_intent_cli_writes_report_and_exits_on_threshold(tmp_path):
    rows = _runner_rows()[:3]  # 2 passing, 1 failing
    ds = _write_jsonl(tmp_path / "phrases.jsonl", rows)
    out = tmp_path / "report.json"
    cmd = [sys.executable, "-m", "cutcraft", "eval-intent", "--dataset", str(ds), "--out", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r.returncode == 0, r.stdout + "\n" + r.stderr
    assert "CUTCRAFT intent suite" in r.stdout and "2/3 passed" in r.stdout and "report:" in r.stdout
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["schema"] == suite.REPORT_SCHEMA and rep["summary"]["passed"] == 2

    r = subprocess.run([*cmd, "--min-pass-rate", "0.9"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    assert r.returncode == 1 and "report:" in r.stdout

    r = subprocess.run([sys.executable, "-m", "cutcraft", "eval-intent", "--dataset", str(ds),
                        "--out", str(tmp_path / "bad.json"), "--ids", "nope"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r.returncode == 1 and "error:" in r.stdout


def test_eval_intent_cli_survives_non_utf8_console_with_hindi_detail(tmp_path):
    hindi = copy.deepcopy(next(r for r in _rows() if r["id"].startswith("hindi_hinglish_0619")))
    ds = _write_jsonl(tmp_path / "hindi.jsonl", [hindi])
    out = tmp_path / "report.json"
    env = {**os.environ, "PYTHONIOENCODING": "ascii"}
    r = subprocess.run([sys.executable, "-m", "cutcraft", "eval-intent", "--dataset", str(ds), "--out", str(out)],
                       capture_output=True, text=True, encoding="ascii", errors="replace", timeout=60, env=env)
    assert r.returncode == 0, r.stdout + "\n" + r.stderr
    assert "CUTCRAFT intent suite" in r.stdout and "FAIL" in r.stdout
    assert json.loads(out.read_text(encoding="utf-8"))["phrases"][0]["status"] == "failed"


# ----------------------------------------------------------------------------- duration parser cases
@pytest.mark.parametrize("text,expected", [
    # plain digits / units and the 3 s floor
    ("a 30 second short", (30, None)), ("2 seconds", (3, None)), ("45 seconds", (45, None)),
    ("2 minutes", (120, None)),
    # caps: under/about/range/max phrasing
    ("under 45 seconds", (None, 45)), ("below 30 seconds", (None, 30)),
    ("less than 30 seconds", (None, 30)), ("no more than 20 seconds", (None, 20)),
    ("at most 30 seconds", (None, 30)), ("within 30 seconds", (None, 30)),
    ("up to 30 seconds", (None, 30)), ("shorter than 30 seconds", (None, 30)),
    ("max 30 seconds", (None, 30)), ("maximum 30 seconds", (None, 30)),
    ("limited to 30 seconds", (None, 30)), ("not longer than 30 seconds", (None, 30)),
    ("don't make it longer than 30 seconds", (None, 30)),
    ("do not make this any longer than 30 seconds", (None, 30)),
    # word numbers
    ("thirty seconds", (30, None)), ("twenty-five seconds", (25, None)),
    ("a hundred seconds", (100, None)), ("one hundred and twenty seconds", (120, None)),
    ("one thousand five hundred seconds", (1500, None)),
    # compounds
    ("1 minute 15", (75, None)), ("1 minute and 15 seconds", (75, None)),
    ("one minute fifteen seconds", (75, None)), ("1m 15s", (75, None)),
    # mm:ss and h:mm:ss, and non-duration timeline positions
    ("1:15", (75, None)), ("1:02:03", (3723, None)), ("0:45", (45, None)), ("2:30", (150, None)),
    ("version 1:15 is bad", (75, None)), ("from 1:15", (None, None)), ("at 1:15", (None, None)),
    ("from 1:15 to 1:20", (None, None)),
    # ranges
    ("20-30s", (25, 30)), ("20-30 seconds", (25, 30)), ("20 to 30 seconds", (25, 30)),
    ("between 20 and 30 seconds", (25, 30)), ("20 until 30 seconds", (25, 30)),
    ("20\u201330 seconds", (25, 30)), ("between 20 and 30 seconds please", (25, 30)),
    # about / half / decimals
    ("about 2 minutes", (120, None)), ("around 45 seconds", (45, None)),
    ("one and a half minutes", (90, None)), ("two and a half minutes", (150, None)),
    ("half a minute", (30, None)), ("a minute", (60, None)), ("about a minute", (60, None)),
    ("0.5 minutes", (30, None)), ("2.5 minutes", (150, None)),
    # no duration
    ("no numbers here", (None, None)), ("", (None, None)),
])
def test_duration_parser_plan_cases(text, expected):
    assert parse_duration(text) == expected


@pytest.mark.xfail(reason="known duration-parser gap recorded by the R0.4 fallback baseline", strict=False)
@pytest.mark.parametrize("text,expected", [
    ("a minute and a half", (90, None)),
    ("a 30-second short", (30, None)),
    ("between 20s and 30s", (25, 30)),
    ("20 minutes-30 minutes", (1500, 1800)),
])
def test_duration_parser_known_gaps(text, expected):
    assert parse_duration(text) == expected
