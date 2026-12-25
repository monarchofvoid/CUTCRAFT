"""Plan P3.4: optional pyannote diarisation behind CUTCRAFT_HF_TOKEN.

The pyannote pipeline is faked via sys.modules — no network, no gated model
download. Without a token (or without the package) the MFCC path is unchanged.
"""
import sys
import types

import pytest

from cutcraft.core.schemas import Transcript, Word
from cutcraft.media.diarisation import diarise_pyannote


class _Seg:
    def __init__(self, start, end):
        self.start, self.end = start, end


class _Ann:
    def itertracks(self, yield_label=True):
        yield _Seg(0.0, 1.2), None, "SPEAKER_00"
        yield _Seg(1.2, 2.0), None, "SPEAKER_00"
        yield _Seg(2.1, 3.5), None, "SPEAKER_01"


class _Pipeline:
    @staticmethod
    def from_pretrained(model, token=None, use_auth_token=None):
        assert model.startswith("pyannote/")
        assert token == "hf-test-token"
        return lambda wav: _Ann()


@pytest.fixture()
def fake_pyannote(monkeypatch):
    pkg = types.ModuleType("pyannote")
    audio = types.ModuleType("pyannote.audio")
    audio.Pipeline = _Pipeline
    pkg.audio = audio
    monkeypatch.setitem(sys.modules, "pyannote", pkg)
    monkeypatch.setitem(sys.modules, "pyannote.audio", audio)


def _transcript():
    return Transcript(asset_id="a1", words=[
        Word(text="hello", start_ms=100, end_ms=500),
        Word(text="there", start_ms=600, end_ms=1000),
        Word(text="hi", start_ms=2200, end_ms=2600),
    ])


def test_pyannote_turns_mapped_to_s1_s2(fake_pyannote, tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"fake")
    d = diarise_pyannote(wav, _transcript(), "hf-test-token")
    assert d is not None and d.provider == "pyannote"
    assert d.speakers == ["S1", "S2"]
    assert [(t.speaker, t.start_ms, t.end_ms) for t in d.turns] == [
        ("S1", 0, 2000),   # adjacent same-speaker segments merged
        ("S2", 2100, 3500),
    ]


def test_pyannote_unavailable_returns_none(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "pyannote.audio", None)  # import fails
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"fake")
    assert diarise_pyannote(wav, _transcript(), "hf-test-token") is None


def test_hf_token_comes_from_env_only(monkeypatch):
    from cutcraft.config import Settings

    monkeypatch.setenv("CUTCRAFT_HF_TOKEN", "tok-from-env")
    assert Settings().hf_token == "tok-from-env"
    monkeypatch.delenv("CUTCRAFT_HF_TOKEN")
    assert Settings().hf_token == ""
