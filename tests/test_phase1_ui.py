"""Phase 1 UI in a real browser (needs `pip install playwright && playwright install chromium`; skipped otherwise).
Drives the 'Direct & QA' tab: instruction -> run -> quality badge + requirements + versions, then a revision from the same box."""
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
