import shutil
import pytest

from cutcraft import demo
from cutcraft.config import Settings, set_settings
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.analysis.pipeline import run_analysis


@pytest.fixture(scope="session")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("cc")
    s = Settings(home=tmp / "ws", asr_provider="mock", llm_provider="mock")
    set_settings(s)
    ws = Workspace(s.home)
    p = ws.create("test")
    src = demo.make_sample(tmp / "src")
    a = ingest.ingest_file(p, src, src.name, move=False)
    shutil.copy(src.with_suffix(".transcript.json"), p.resolve(a.relative_path).with_suffix(".transcript.json"))
    m = demo.make_music(tmp / "src")
    ma = ingest.ingest_file(p, m, m.name, role="music", move=False)
    run_analysis(p)
    return {"settings": s, "ws": ws, "project": p, "asset": p.asset(a.asset_id), "music": ma, "tmp": tmp, "src": src}
