"""Phase 1 UI in a real browser (needs `pip install playwright && playwright install chromium`; skipped otherwise).
Drives the 'Direct & QA' tab: instruction -> run -> quality badge + requirements + versions, then a revision from the same box."""
import json
import shutil
import threading
import time

import pytest

pw_mod = pytest.importorskip("playwright.sync_api")

from cutcraft import demo  # noqa: E402
from cutcraft.api.app import create_app  # noqa: E402
from cutcraft.config import Settings, set_settings  # noqa: E402
from cutcraft.media import ingest  # noqa: E402


def _free_port():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_direct_tab_instruct_qa_and_versions_in_a_real_browser(tmp_path):
    import uvicorn

    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    set_settings(s)
    app = create_app(s)
    src, mus = demo.make_sample(tmp_path / "src"), demo.make_music(tmp_path / "src")
    p = app.state.ws.create("UI demo")
    a = ingest.ingest_file(p, src, src.name, move=False)
    shutil.copy(src.with_suffix(".transcript.json"), p.resolve(a.relative_path).with_suffix(".transcript.json"))
    ingest.ingest_file(p, mus, mus.name, role="music", move=False)
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    t0 = time.time()
    while not getattr(srv, "started", False) and time.time() - t0 < 20:
        time.sleep(0.1)
    errs = []
    try:
        with pw_mod.sync_playwright() as pw:
            try:
                b = pw.chromium.launch()
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"no browser available: {str(e)[:80]}")
            pg = b.new_page(viewport={"width": 1500, "height": 900})
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/")
            pg.wait_for_selector('#homeGrid [data-act="open"]')
            pg.locator('#homeGrid [data-act="open"]').first.click()
            pg.click('#rtabs [data-rt="direct"]')
            pg.wait_for_selector("#dSend")
            assert pg.locator("#dTagClip").is_disabled()                      # nothing to tag before a first edit exists
            pg.fill("#dirText", "A punchy 30 second short about pricing mistakes. Must mention pricing.")
            pg.click("#dSend")
            pg.wait_for_selector(".dnote", timeout=15000)
            assert "assumed" in pg.locator(".dnote").first.inner_text().lower() or "Started" in pg.locator(".dnote").first.inner_text()
            end = time.time() + 200
            while time.time() < end:
                runs = app.state.runs.runs_for_project(p.id, 5)
                if runs and all(r["status"] in ("completed", "failed") for r in runs):
                    break
                time.sleep(2)
            pg.click('#rtabs [data-rt="queue"]')
            pg.click('#rtabs [data-rt="direct"]')
            pg.wait_for_selector(".dv", timeout=20000)
            assert pg.locator(".dv").first.inner_text() in ("Passed", "Passed with warnings")
            assert pg.locator(".dql .dq").count() >= 8 and pg.locator(".dver li").count() >= 2
            pg.fill("#dirText", "make the captions bigger and yellow")
            pg.click("#dSend")
            end = time.time() + 100
            while time.time() < end and len(app.state.runs.runs_for_project(p.id, 5)) < 2:
                time.sleep(1)
            assert len(app.state.runs.runs_for_project(p.id, 5)) == 2
            b.close()
    finally:
        srv.should_exit = True
    assert errs == [], errs


def test_transcript_panel_cuts_restores_and_moves_words_in_a_real_browser(tmp_path):
    import uvicorn

    from cutcraft.core.schemas import Clip, EditPlan, Transcript, Word

    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    set_settings(s)
    app = create_app(s)
    src = demo.make_sample(tmp_path / "src", size="320x180", slot_s=1)
    p = app.state.ws.create("Transcript edit")
    a = ingest.ingest_file(p, src, src.name, move=False)
    t = Transcript(asset_id=a.asset_id, language="en", model="imported", words=[
        Word(text="Keep", start_ms=0, end_ms=400), Word(text="this", start_ms=500, end_ms=900),
        Word(text="line", start_ms=1000, end_ms=1400),
        Word(text="cut", start_ms=2500, end_ms=2900), Word(text="this", start_ms=3000, end_ms=3400),
        Word(text="second", start_ms=4200, end_ms=4700), Word(text="clip", start_ms=4800, end_ms=5200),
    ])
    tp = p.analysis_path(f"transcript_{a.asset_id}.json")
    tp.parent.mkdir(parents=True, exist_ok=True)
    tp.write_text(json.dumps(t.model_dump()), encoding="utf-8")
    p.commit_plan(EditPlan(project_id=p.id, clips=[
        Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=2000),
        Clip(id="c2", asset_id=a.asset_id, src_in_ms=4000, src_out_ms=6000),
    ]), "test draft", "user")
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    t0 = time.time()
    while not getattr(srv, "started", False) and time.time() - t0 < 20:
        time.sleep(0.1)
    errs = []

    try:
        with pw_mod.sync_playwright() as pw:
            try:
                b = pw.chromium.launch()
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"no browser available: {str(e)[:80]}")
            pg = b.new_page(viewport={"width": 1500, "height": 900})
            pg.on("pageerror", lambda e: errs.append(str(e)))

            def wait_ranges(expected, timeout=10):
                want = [list(x) for x in expected]
                end = time.time() + timeout
                last = None
                while time.time() < end:
                    last = pg.evaluate("() => S.pd && S.pd.plan ? S.pd.plan.clips.map((c) => [c.src_in_ms, c.src_out_ms]) : null")
                    if last == want:
                        return
                    time.sleep(0.05)
                raise AssertionError(f"UI plan ranges {last} != {expected}")

            pg.goto(f"http://127.0.0.1:{port}/")
            pg.wait_for_selector('#homeGrid [data-act="open"]')
            pg.locator('#homeGrid [data-act="open"]').first.click()
            pg.click('#tabs [data-tab="transcript"]')
            pg.wait_for_selector("#trList .trw")
            assert pg.locator("#trList .trw").count() == 7
            assert pg.locator("#trList .trw.cut").count() == 2
            for bid in ("trCut", "trRestore", "trEarlier", "trLater"):
                assert pg.locator(f"#{bid}").is_disabled(), bid

            pg.locator('#trList .trw[data-wi="0"]').click()
            pg.wait_for_selector("#trCut:not([disabled])")
            assert pg.locator("#trEarlier").is_disabled() and not pg.locator("#trLater").is_disabled()
            assert "1 word selected" in pg.locator("#trSelInfo").inner_text()
            pg.locator('#trList .trw[data-wi="2"]').click(modifiers=["Shift"])
            pg.wait_for_function("document.getElementById('trSelInfo').textContent.includes('3 words selected')")
            pg.click("#trLater")
            wait_ranges([(1400, 2000), (0, 1400), (4000, 6000)])
            pg.wait_for_function("!document.getElementById('trEarlier').disabled && !document.getElementById('trLater').disabled")
            pg.click("#trEarlier")
            wait_ranges([(0, 1400), (1400, 2000), (4000, 6000)])
            pg.wait_for_function("document.getElementById('trEarlier').disabled && !document.getElementById('trLater').disabled")

            pg.locator('#trList .trw[data-wi="3"]').click()
            pg.wait_for_selector("#trRestore:not([disabled])")
            assert pg.locator("#trCut").is_disabled() and pg.locator("#trEarlier").is_disabled()
            pg.click("#trRestore")
            wait_ranges([(0, 1400), (1400, 2000), (2500, 2900), (4000, 6000)])
            pg.wait_for_function("document.getElementById('trRestore').disabled")

            pg.locator('#trList .trw[data-wi="5"]').click()
            pg.locator('#trList .trw[data-wi="6"]').click(modifiers=["Shift"])
            pg.wait_for_selector("#trCut:not([disabled])")
            pg.click("#trCut")
            wait_ranges([(0, 1400), (1400, 2000), (2500, 2900), (4000, 4200), (5200, 6000)])
            pg.wait_for_function("document.querySelectorAll('#trList .trw.cut').length === 3")

            pg.locator('#trList .trw[data-wi="5"]').click()
            pg.locator('#trList .trw[data-wi="6"]').click(modifiers=["Shift"])
            pg.wait_for_selector("#trRestore:not([disabled])")
            pg.click("#trRestore")
            wait_ranges([(0, 1400), (1400, 2000), (2500, 2900), (4000, 4200), (4200, 5200), (5200, 6000)])
            pg.wait_for_function("document.querySelectorAll('#trList .trw.cut').length === 1")
            b.close()
    finally:
        srv.should_exit = True
    assert errs == [], errs
