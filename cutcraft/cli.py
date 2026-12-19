"""`cutcraft serve | doctor | demo`"""
from __future__ import annotations

import argparse
import json
import secrets
import shutil
import sys
from pathlib import Path


def _doctor() -> int:
    from .asr.base import get_asr
    from .brain.providers.base import get_provider
    from .config import get_settings
    from .media.ffmpeg import run

    s = get_settings()
    ok = True
    for tool in (s.ffmpeg, s.ffprobe):
        r = run([tool, "-version"])
        line = r.stdout.splitlines()[0] if r.returncode == 0 and r.stdout else "NOT FOUND"
        ok &= r.returncode == 0
        print(f"{'ok ' if r.returncode == 0 else 'ERR'} {tool}: {line}")
    r = run([s.ffmpeg, "-hide_banner", "-filters"])
    for f in ("ass", "xfade", "sidechaincompress", "loudnorm", "alimiter", "blackdetect", "freezedetect", "silencedetect", "zscale", "tonemap"):
        have = f" {f} " in r.stdout
        ok &= have
        print(f"{'ok ' if have else 'ERR'} ffmpeg filter {f}")
    from .media.face_model import describe as describe_face_model

    print(f"info runtime={s.runtime} workspace={s.home}")
    print(f"info face model: {describe_face_model(s)}")
    print(f"info speech recognition: {get_asr(s).name}")
    p = get_provider(s)
    print(f"info editor brain: {p.name}" + ("  (no local LLM found - using the built-in rule planner)" if p.name.startswith("mock") else ""))
    try:
        from .agents.registry import get_registry

        reg = get_registry()
        caps = reg.capability_map(s)
        print(f"ok  agents: {len(reg.agents)} loaded and validated ({sum(1 for c in caps if c['status'] == 'available')} available, {sum(1 for c in caps if c['status'] == 'degraded')} degraded)")
        for c in caps:
            if c["status"] != "available":
                print(f"info   {c['id']}: {c['status']} - {c['detail']}")
    except ImportError as e:
        ok = False
        print(f"ERR agents: {e}. Run: pip install pyyaml")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"ERR agents: {type(e).__name__}: {e}")
    print(f"info nvidia-smi: {'found' if shutil.which('nvidia-smi') else 'not found (CPU mode)'}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    from .config import load_env_file

    load_env_file()
    ap = argparse.ArgumentParser(prog="cutcraft", description="CUTCRAFT - the AI editing studio")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve", help="start the studio")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8787)
    sv.add_argument("--home", help="workspace folder")
    sv.add_argument("--token", help="require this access token (use it whenever the port is reachable by others)")
    sub.add_parser("doctor", help="check FFmpeg, models and GPU")
    dm = sub.add_parser("demo", help="create a demo project from synthetic sample footage")
    dm.add_argument("--home")
    sub.add_parser("agents", help="list the agents, their tool belts and the checks they must pass")
    ea = sub.add_parser("eval-asr", help="measure speech-recognition accuracy (WER + word timing) of a transcript against a reference you trust")
    ea.add_argument("reference", help="reference transcript JSON ({'words': [...]} or a list of words with text/start_ms)")
    ea.add_argument("hypothesis", help="CUTCRAFT transcript JSON (project analysis/transcript_<asset>.json)")
    ea.add_argument("--max-wer", type=float, default=0.15)
    eg = sub.add_parser("eval-golden", help="run the reproducible golden clip suite and write a JSON report")
    eg.add_argument("--manifest", help="golden manifest JSON (default: golden/manifest.json in this repo)")
    eg.add_argument("--out", help="machine-readable report path (default: <home>/golden_report.json)")
    eg.add_argument("--ids", nargs="+", help="only run these clip ids")
    eg.add_argument("--limit", type=int, help="only run the first N clips")
    eg.add_argument("--kind", choices=["preview", "final"], default="preview")
    eg.add_argument("--home", help="workspace folder for the run")
    eg.add_argument("--llm", action="store_true", help="use the configured LLM provider instead of the offline planner")
    ei = sub.add_parser("eval-intent", help="run the offline intent-phrase suite and write a JSON report")
    ei.add_argument("--dataset", help="phrases JSONL (default: eval/intent_suite/phrases.jsonl in this repo)")
    ei.add_argument("--out", help="machine-readable report path (default: <home>/intent_suite_report.json)")
    ei.add_argument("--category", help="only run this category")
    ei.add_argument("--ids", nargs="+", help="only run these phrase ids")
    ei.add_argument("--limit", type=int, help="only run the first N phrases")
    ei.add_argument("--min-pass-rate", type=float, default=0.0, help="exit 1 when pass rate is below this (0..1)")
    cf = sub.add_parser("conformance", help="test a local LLM against what CUTCRAFT needs from it")
    cf.add_argument("--url", help="OpenAI-compatible base URL, e.g. http://127.0.0.1:11434/v1")
    cf.add_argument("--model", help="model name, e.g. qwen3:8b")
    kg = sub.add_parser("kaggle", help="hybrid mode: pack a job for a Kaggle notebook / ingest its result")
    kg.add_argument("action", choices=["pack", "ingest"])
    kg.add_argument("project")
    kg.add_argument("path", nargs="?")
    a = ap.parse_args(argv)

    from .config import Settings, get_settings, set_settings

    if a.cmd == "doctor":
        return _doctor()
    if a.cmd == "eval-asr":
        from pathlib import Path as _P

        from .eval.asr import report as _rep

        print(json.dumps(_rep(_P(a.reference), _P(a.hypothesis), a.max_wer), indent=2))
        return 0
    if a.cmd == "eval-golden":
        from .brain.providers.base import get_provider
        from .brain.providers.mock import MockProvider
        from .eval.golden import default_out_path, format_summary, run_golden

        s = get_settings()
        out = Path(a.out) if a.out else default_out_path(s.home)
        report = run_golden(Path(a.manifest) if a.manifest else None, out=out, ids=a.ids, limit=a.limit,
                            kind=a.kind, home=s.home, provider=get_provider(s) if a.llm else MockProvider())
        summary = format_summary(report)
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(summary.encode(enc, "replace").decode(enc))  # Hindi detail must not crash cp1252 consoles
        print(f"report: {out}")
        return 0 if not (report["summary"]["failed"] or report["summary"]["errors"]) else 1
    if a.cmd == "eval-intent":
        from .eval.intent_suite import default_out_path, format_summary, run_intent_suite

        s = get_settings()
        out = Path(a.out) if a.out else default_out_path(s.home)
        try:
            report = run_intent_suite(Path(a.dataset) if a.dataset else None, out=out, category=a.category,
                                      ids=a.ids, limit=a.limit, min_pass_rate=a.min_pass_rate,
                                      full=a.dataset is None)
        except ValueError as e:
            print(f"error: {e}")
            return 1
        summary = format_summary(report)
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(summary.encode(enc, "replace").decode(enc))
        print(f"report: {out}")
        s = report["summary"]
        return 0 if not s["errors"] and s["meets_min_pass_rate"] else 1
    if a.cmd == "agents":
        from .agents.registry import get_registry

        for ag in get_registry().agents.values():
            m = ag.manifest
            print(f"{m.id:15} {m.kind:13} {m.resource_class:9} {'EDITS' if m.mutates_plan else 'reads'}  {m.role}")
            print(f"{'':15} tools: {', '.join(m.tools) or '-'} | ops: {', '.join(m.ops) or '-'}")
            print(f"{'':15} gates: {', '.join(g.name + ('*' if g.severity == 'SHOULD' else '') for g in m.gates)}{'  | fallback: ' + m.fallback if m.fallback else ''}")
        print("\n* = advisory (warns, does not block)")
        return 0
    if a.cmd == "conformance":
        from .brain.providers.conformance import capabilities, run_conformance
        from .brain.providers.openai_compat import OpenAICompatProvider

        s = get_settings()
        if a.url:
            s.llm_base_url = a.url
        if a.model:
            s.llm_model = a.model
        res = run_conformance(OpenAICompatProvider(s))
        for r in res:
            print(f"{r['status'].upper():8} {r['check']:28} {r['detail']}")
        cap = capabilities(res)
        print(f"\nTIER: {cap['tier']}  passed: {', '.join(k for k, v in cap['capabilities'].items() if v) or 'none'}")
        print("failed checks do not stop CUTCRAFT: it falls back to the rule-based planner, but the model is not trustworthy for those steps")
        return 1 if any(r["status"] == "failed" for r in res) else 0
    if getattr(a, "home", None):
        s = get_settings()
        s.home = Path(a.home).expanduser()
        set_settings(s)
    if a.cmd == "serve":
        import uvicorn

        from .api.app import create_app

        s = get_settings()
        s.host, s.port = a.host, a.port
        if a.token:
            s.token = a.token
        if a.host not in ("127.0.0.1", "localhost") and not s.token:
            s.token = secrets.token_urlsafe(16)
            print(f"[cutcraft] not bound to localhost -> generated access token: {s.token}")
        set_settings(s)
        link = f"http://{'127.0.0.1' if a.host in ('0.0.0.0', '127.0.0.1') else a.host}:{a.port}/" + (f"?token={s.token}" if s.token else "")
        print(f"[cutcraft] CUTCRAFT {__import__('cutcraft').__version__} - open {link}")
        uvicorn.run(create_app(s), host=a.host, port=a.port, log_level="warning")
        return 0
    if a.cmd == "demo":
        from . import demo
        from .analysis.pipeline import run_analysis
        from .brain.planner import generate_plan
        from .brain.providers.base import get_provider
        from .core.store import Workspace
        from .media import ingest

        s = get_settings()
        ws = Workspace(s.home)
        p = ws.create("Demo: pricing mistakes")
        src = demo.make_sample(s.home / "_demo_src")
        asset = ingest.ingest_file(p, src, src.name, move=False)
        shutil.copy(src.with_suffix(".transcript.json"), p.resolve(asset.relative_path).with_suffix(".transcript.json"))
        music = demo.make_music(s.home / "_demo_src")
        ingest.ingest_file(p, music, music.name, role="music", move=False)
        print("analysing ...")
        print(json.dumps(run_analysis(p, lambda st, f, m: print(f"  {st}: {m}"))))
        plan = generate_plan(p, "A punchy 30 second short about pricing mistakes", get_provider())
        print(f"demo project {p.id}: {len(plan.clips)} clips, open it in the studio (cutcraft serve).")
        return 0
    if a.cmd == "kaggle":
        from .core.store import Workspace
        from .kaggle import job_contract

        s = get_settings()
        p = Workspace(s.home).open(a.project)
        if a.action == "pack":
            out = job_contract.pack_job(p, Path(a.path or s.home / "kaggle_jobs"))
            print(f"job bundle: {out}\nUpload it as a Kaggle dataset, open the CUTCRAFT notebook in 'worker' mode, then run: cutcraft kaggle ingest {p.id} <result.zip>")
        else:
            if not a.path:
                print("give the result .zip path")
                return 2
            print(json.dumps(job_contract.ingest_result(p, Path(a.path))))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
