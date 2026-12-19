"""Offline intent-phrase suite (v0.5 R0.4): 500+ authored phrases -> expected intent, scored against today's rules.

Runs in a few seconds with no media, no provider and no network. Re-run with a model by `R2.2`; this runner
measures the regex fallback only. Report includes one entry per phrase and pass rates by category/language.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from ..config import get_settings
from ..core.schemas import Clip, EditPlan, Transcript, Word
from ..core.store import atomic_write_json
from ..intent.interpreter import IntentContext, PLATFORMS, interpret_create
from ..intent.models import SUPPORTED_CHANGES
from ..intent.revision import interpret_revision
from ..intent.scope import Resolved

REPORT_SCHEMA = "intent-suite-report-v1"
DEFAULT_DATASET = Path(__file__).resolve().parents[2] / "eval" / "intent_suite" / "phrases.jsonl"
REQUIRED_LANGS = {"en", "hi", "hinglish"}
REQUIRED_CATEGORIES = {
    "create_duration", "create_format", "create_content", "revise_captions", "revise_timing", "revise_audio",
    "revise_visual", "revise_scopes", "revise_references", "taste_negation", "unsupported_clarify", "hindi_hinglish",
}
REQUIRED_COVERAGE = {
    "negation", "duration:word", "duration:mmss", "duration:compound", "duration:range", "duration:under",
    "duration:about", "scope:clip", "scope:range", "scope:element", "scope:caption_words", "scope:frame", "taste",
    "reference:ordinal", "reference:intro_outro", "reference:topic", "unsupported", "language:hindi",
    "language:hinglish",
}
UNSUPPORTED_KINDS = {"graphics_extra", "audio_dereverb", "vfx", "translate", "variants"}
REQUIRED_CHANGES = set(SUPPORTED_CHANGES)
QUESTION_IDS = {"q_captions", "q_duration", "q_caption_fix", "q_scope", "q_remove", "q_unclear"}
CREATE_EXPECT_KEYS = {
    "platform", "aspect", "language", "tone", "style", "target_duration_s", "max_duration_s",
    "max_duration_source", "captions", "music", "must_haves", "must_nots", "opens_with", "questions",
    "assumption_contains",
}
REVISE_EXPECT_KEYS = {"changes", "unsupported", "questions", "assumption_contains"}
ROW_KEYS = {"id", "category", "lang", "covers", "mode", "text", "expect", "tags", "context", "fixture"}
FIXTURES = {"standard4"}
_ASPECTS = {"9:16", "1:1", "16:9"}
_LANGUAGES = {"auto", "en", "hi", "hinglish"}
_STYLES = {"balanced", "punchy", "calm"}


def _fixture_clips() -> list[Clip]:
    return [Clip(id=f"c{i}", asset_id="a", src_in_ms=i * 6000, src_out_ms=(i + 1) * 6000) for i in range(4)]


def _fixture_transcript() -> Transcript:
    raw = [
        [("today", 500), ("we", 900), ("talk", 1300), ("about", 1700), ("pricing", 2100), ("basics", 3000)],
        [("also", 6500), ("taxes", 6900), ("matter", 7300)],
        [("later", 12500), ("we", 12900), ("discuss", 13300), ("pricing", 13700), ("and", 14100), ("costs", 14500)],
        [("thanks", 18500), ("for", 18900), ("watching", 19300)],
    ]
    words = [Word(text=t, start_ms=s, end_ms=s + 250) for group in raw for t, s in group]
    return Transcript(asset_id="a", language="en", model="intent-suite-fixture", words=words)


def load_dataset(path: Path | None = None) -> list[dict]:
    p = Path(path) if path else DEFAULT_DATASET
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    validate_dataset(rows)
    return rows


def _bad(where: str, msg: str) -> None:
    raise ValueError(f"{where}: {msg}")


def _validate_scope(where: str, scope: Any) -> None:
    if not isinstance(scope, dict):
        _bad(where, "scope must be an object")
    try:
        from ..core.schemas import ScopeRef

        ScopeRef.model_validate(scope)
    except Exception as e:  # noqa: BLE001
        _bad(where, f"invalid scope ({str(e)[:120]})")


def validate_dataset(rows: list[dict], *, full: bool = True) -> None:
    """Strict entry schema + closed vocabularies; full mode also enforces size/coverage for the committed dataset."""
    if not isinstance(rows, list) or (full and len(rows) < 500):
        raise ValueError("intent suite needs at least 500 phrases")
    ids: set[str] = set()
    langs: Counter = Counter()
    cats: Counter = Counter()
    covers: Counter = Counter()
    used_changes: set[str] = set()
    used_unsup: set[str] = set()
    for i, row in enumerate(rows):
        where = f"row {i + 1}"
        if not isinstance(row, dict):
            _bad(where, "must be an object")
        extra = set(row) - ROW_KEYS
        if extra:
            _bad(where, f"unknown field(s) {sorted(extra)}")
        rid = row.get("id")
        if not isinstance(rid, str) or not rid or rid in ids:
            _bad(where, f"missing or duplicate id {rid!r}")
        ids.add(rid)
        where = rid
        if not isinstance(row.get("text"), str) or not row["text"].strip():
            _bad(where, "text is required")
        if row.get("lang") not in REQUIRED_LANGS:
            _bad(where, f"lang must be one of {sorted(REQUIRED_LANGS)}")
        if row.get("category") not in REQUIRED_CATEGORIES:
            _bad(where, f"unknown category {row.get('category')!r}")
        cov = row.get("covers")
        if not isinstance(cov, list) or not cov or not all(isinstance(c, str) and c for c in cov):
            _bad(where, "covers must be a non-empty list of tags")
        if row.get("mode") not in ("create", "revise"):
            _bad(where, f"mode must be create or revise, got {row.get('mode')!r}")
        exp = row.get("expect")
        if not isinstance(exp, dict):
            _bad(where, "expect must be an object")
        if "tags" in row and (not isinstance(row["tags"], list) or not all(isinstance(t, dict) for t in row["tags"])):
            _bad(where, "tags must be a list of tag objects")
        if "context" in row:
            ctx = row["context"]
            if not isinstance(ctx, dict) or set(ctx) - {"has_music_asset"} or not all(isinstance(v, bool) for v in ctx.values()):
                _bad(where, "context only supports boolean has_music_asset")
        if "fixture" in row and row["fixture"] not in FIXTURES:
            _bad(where, f"unknown fixture {row['fixture']!r}")
        if row["mode"] == "revise" and row.get("fixture") not in FIXTURES:
            _bad(where, "revise rows need a known fixture")
        if row["mode"] == "create" and ("fixture" in row or "tags" in row):
            _bad(where, "create rows cannot carry fixture/tags")
        if "assumption_contains" in exp and (not isinstance(exp["assumption_contains"], list) or not all(isinstance(s, str) and s for s in exp["assumption_contains"])):
            _bad(where, "assumption_contains must be a list of non-empty strings")
        if exp.get("questions") is not None:
            qs = exp["questions"]
            if not isinstance(qs, list) or any(q not in QUESTION_IDS for q in qs):
                _bad(where, f"unknown question id(s) in {qs!r}")

        if row["mode"] == "create":
            if set(exp) - CREATE_EXPECT_KEYS:
                _bad(where, f"unknown create expectation field(s) {sorted(set(exp) - CREATE_EXPECT_KEYS)}")
            required = CREATE_EXPECT_KEYS - {"assumption_contains"}
            if not required <= set(exp):
                _bad(where, f"missing create expectation field(s) {sorted(required - set(exp))}")
            if exp["platform"] not in PLATFORMS:
                _bad(where, f"unknown platform {exp['platform']!r}")
            if exp["aspect"] not in _ASPECTS or exp["language"] not in _LANGUAGES or exp["style"] not in _STYLES:
                _bad(where, "bad aspect/language/style expectation")
            if exp["max_duration_source"] not in (None, "user", "platform"):
                _bad(where, "max_duration_source must be user, platform or null")
            for key in ("target_duration_s", "max_duration_s"):
                v = exp[key]
                if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v <= 0):
                    _bad(where, f"{key} must be a positive int or null")
            if not isinstance(exp["tone"], str):
                _bad(where, "tone must be a string")
            for key in ("captions", "music"):
                if exp[key] not in (None, True, False) or not (exp[key] is None or isinstance(exp[key], bool)):
                    _bad(where, f"{key} must be true, false or null")
            for key in ("must_haves", "must_nots", "opens_with"):
                if not isinstance(exp[key], list) or not all(isinstance(x, str) for x in exp[key]):
                    _bad(where, f"{key} must be a list of strings")
        else:
            if set(exp) - REVISE_EXPECT_KEYS:
                _bad(where, f"unknown revise expectation field(s) {sorted(set(exp) - REVISE_EXPECT_KEYS)}")
            if not isinstance(exp.get("changes"), list):
                _bad(where, "changes must be a list")
            for ch in exp["changes"]:
                if not isinstance(ch, dict) or set(ch) - {"change_type", "params", "scope"}:
                    _bad(where, "each change must be {change_type, params?, scope?}")
                if ch.get("change_type") not in SUPPORTED_CHANGES:
                    _bad(where, f"change_type {ch.get('change_type')!r} is not in SUPPORTED_CHANGES")
                if "params" in ch and not isinstance(ch["params"], dict):
                    _bad(where, "change params must be an object")
                if "scope" in ch:
                    _validate_scope(where, ch["scope"])
                used_changes.add(ch["change_type"])
            unsup = exp.get("unsupported", [])
            if not isinstance(unsup, list) or any(u not in UNSUPPORTED_KINDS for u in unsup):
                _bad(where, f"unknown unsupported kind(s) in {unsup!r}")
            used_unsup.update(unsup)
        langs[row["lang"]] += 1
        cats[row["category"]] += 1
        covers.update(cov)
    if not full:
        return
    if not REQUIRED_LANGS <= set(langs):
        raise ValueError(f"intent suite missing language(s): {sorted(REQUIRED_LANGS - set(langs))}")
    if not REQUIRED_CATEGORIES <= set(cats):
        raise ValueError(f"intent suite missing category(ies): {sorted(REQUIRED_CATEGORIES - set(cats))}")
    if not REQUIRED_COVERAGE <= set(covers):
        raise ValueError(f"intent suite missing coverage tag(s): {sorted(REQUIRED_COVERAGE - set(covers))}")
    if not REQUIRED_CHANGES <= used_changes:
        raise ValueError(f"intent suite never expects change type(s): {sorted(REQUIRED_CHANGES - used_changes)}")
    if not UNSUPPORTED_KINDS <= used_unsup:
        raise ValueError(f"intent suite missing unsupported kind(s): {sorted(UNSUPPORTED_KINDS - used_unsup)}")


def _create_actual(spec) -> dict:
    return {
        "platform": spec.platform,
        "aspect": spec.aspect,
        "language": spec.language,
        "tone": spec.tone,
        "style": spec.style,
        "target_duration_s": spec.target_duration_s,
        "max_duration_s": spec.max_duration_s,
        "max_duration_source": spec.max_duration_source,
        "captions": spec.captions,
        "music": spec.music,
        "must_haves": spec.must_haves,
        "must_nots": spec.must_nots,
        "opens_with": spec.opens_with,
        "questions": [q.id for q in spec.open_questions],
        "assumptions": spec.assumptions,
    }


def _scope_view(scope: dict) -> dict:
    from ..core.schemas import ScopeRef

    return ScopeRef.model_validate(scope).model_dump(exclude_none=True)


def _revise_actual(spec) -> dict:
    return {
        "changes": [
            {"change_type": d.change_type, "params": d.params, "scope": d.scope.model_dump(exclude_none=True)}
            for d in spec.directives
        ],
        "unsupported": [u.kind for u in spec.unsupported],
        "questions": [q.id for q in spec.open_questions],
        "assumptions": spec.assumptions,
    }


def _canon_change(ch: dict) -> dict:
    return {
        "change_type": ch["change_type"],
        "params": ch.get("params") or {},
        "scope": _scope_view(ch.get("scope") or {"kind": "whole"}),
    }


def compare_expectations(mode: str, expect: dict, actual: dict) -> list[dict]:
    """Every mismatch is {field, expected, actual}; empty list means the phrase passed."""
    out: list[dict] = []
    if mode == "create":
        for key in CREATE_EXPECT_KEYS - {"assumption_contains"}:
            if key in expect and actual.get(key) != expect[key]:
                out.append({"field": key, "expected": expect[key], "actual": actual.get(key)})
        assumptions = actual.get("assumptions", [])
        for needle in expect.get("assumption_contains", []):
            if not any(needle in a for a in assumptions):
                out.append({"field": "assumption_contains", "expected": needle, "actual": assumptions})
        return out
    exp_ch = sorted((_canon_change(c) for c in expect["changes"]), key=lambda c: (c["change_type"], json.dumps(c["params"], sort_keys=True)))
    act_ch = sorted((_canon_change(c) for c in actual["changes"]), key=lambda c: (c["change_type"], json.dumps(c["params"], sort_keys=True)))
    if exp_ch != act_ch:
        out.append({"field": "changes", "expected": exp_ch, "actual": act_ch})
    exp_u, act_u = Counter(expect.get("unsupported", [])), Counter(actual["unsupported"])
    if exp_u != act_u:
        out.append({"field": "unsupported", "expected": sorted(expect.get("unsupported", [])), "actual": sorted(actual["unsupported"])})
    exp_q, act_q = expect.get("questions", []), actual["questions"]
    if exp_q != act_q:
        out.append({"field": "questions", "expected": exp_q, "actual": act_q})
    assumptions = actual.get("assumptions", [])
    for needle in expect.get("assumption_contains", []):
        if not any(needle in a for a in assumptions):
            out.append({"field": "assumption_contains", "expected": needle, "actual": assumptions})
    return out


def evaluate_entry(row: dict) -> dict:
    """Run one phrase through the offline rules and compare with its expectation."""
    base = {"id": row["id"], "category": row["category"], "lang": row["lang"], "mode": row["mode"]}
    try:
        if row["mode"] == "create":
            spec = interpret_create(row["text"], IntentContext(**(row.get("context") or {})), provider=None, rules_only=True)
            actual = _create_actual(spec)
        else:
            plan = EditPlan(project_id="intent-suite", clips=_fixture_clips())
            transcripts = {"a": _fixture_transcript()}
            spec = interpret_revision(row["text"], plan, ctx=IntentContext(**(row.get("context") or {})),
                                      tags=row.get("tags"), transcripts=transcripts, provider=None)
            actual = _revise_actual(spec)
        mismatches = compare_expectations(row["mode"], row["expect"], actual)
        return {**base, "status": "passed" if not mismatches else "failed", "mismatches": mismatches}
    except Exception as e:  # noqa: BLE001 - one bad phrase must not hide the rest of the suite
        return {**base, "status": "error", "error": f"{type(e).__name__}: {str(e)[:300]}", "mismatches": []}


def format_summary(report: dict) -> str:
    s = report["summary"]
    lines = [f"CUTCRAFT intent suite ({report.get('dataset')}): {s['passed']}/{s['total']} passed "
             f"({s['pass_rate'] * 100:.1f}%), {s['failed']} failed, {s['errors']} errors"]
    lines.append("by category: " + ", ".join(f"{k} {v['passed']}/{v['total']}" for k, v in report.get("by_category", {}).items()))
    lines.append("by language: " + ", ".join(f"{k} {v['passed']}/{v['total']}" for k, v in report.get("by_language", {}).items()))
    for r in report.get("phrases", []):
        if r.get("status") != "passed":
            first = r.get("mismatches", [{}])[0] if r.get("mismatches") else {}
            detail = r.get("error") or f"{first.get('field')}: expected {first.get('expected')!r}, got {first.get('actual')!r}"
            lines.append(f"{'ERROR' if r['status'] == 'error' else 'FAIL ':5} {r['id']} [{r['category']}/{r['lang']}] {detail}")
    return "\n".join(lines)


def run_intent_suite(dataset: Path | None = None, *, out: Path | None = None, category: str | None = None,
                     ids: list[str] | None = None, limit: int | None = None, min_pass_rate: float = 0.0,
                     full: bool = True) -> dict:
    """Run the suite, optionally write the JSON report when `out` is given, and return the report."""
    rows = [json.loads(line) for line in Path(dataset or DEFAULT_DATASET).read_text(encoding="utf-8").splitlines() if line.strip()]
    validate_dataset(rows, full=full)
    if category:
        if category not in {r["category"] for r in rows}:
            raise ValueError(f"unknown category {category!r}")
        rows = [r for r in rows if r["category"] == category]
    if ids:
        wanted = set(ids)
        unknown = wanted - {r["id"] for r in rows}
        if unknown:
            raise ValueError(f"unknown phrase id(s): {sorted(unknown)}")
        rows = [r for r in rows if r["id"] in wanted]
    if limit is not None:
        rows = rows[:max(0, int(limit))]
    results = [evaluate_entry(r) for r in rows]

    def _bucket(key: str) -> dict[str, dict]:
        buckets = sorted({r[key] for r in results})
        return {b: {"total": sum(r[key] == b for r in results), "passed": sum(r[key] == b and r["status"] == "passed" for r in results)}
                for b in buckets}

    total = len(results)
    passed = sum(r["status"] == "passed" for r in results)
    report = {
        "schema": REPORT_SCHEMA,
        "dataset": str(Path(dataset) if dataset else DEFAULT_DATASET),
        "phrases": results,
        "summary": {
            "total": total, "passed": passed,
            "failed": sum(r["status"] == "failed" for r in results),
            "errors": sum(r["status"] == "error" for r in results),
            "pass_rate": round(passed / total, 4) if total else 0.0,
            "min_pass_rate": min_pass_rate,
            "meets_min_pass_rate": (passed / total if total else 0.0) >= min_pass_rate,
        },
        "by_category": _bucket("category"),
        "by_language": _bucket("lang"),
    }
    if out:
        atomic_write_json(Path(out), report)
    return report


def default_out_path(home: Path | None = None) -> Path:
    return (Path(home) if home else get_settings().home) / "intent_suite_report.json"


assert all(isinstance(x, str) for x in SUPPORTED_CHANGES)
