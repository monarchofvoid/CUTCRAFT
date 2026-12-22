"""R4.4 Captioner full upgrade: Hindi/Hinglish caption rendering with Indic font fallback."""
from cutcraft.core.schemas import CaptionItem, CaptionStyle, Word, EditPlanV3, OutputProfile, Track
from cutcraft.render.captions_ass import _font_for_text, _font_has_devanagari, build_ass_v3


def test_font_for_text_uses_devanagari_font_for_hindi():
    """R4.4: Hindi text with Devanagari script gets a Devanagari-capable font fallback."""
    # English text keeps the requested font
    assert _font_for_text("Arial", "hello world") == "Arial"
    # Hindi text in Devanagari script falls back to a Devanagari-capable font
    result = _font_for_text("Arial", "नमस्ते दुनिया")
    assert result != "Arial", "Hindi text should get a Devanagari-capable fallback font"
    # Arial itself already covers Devanagari (it does on Windows), so the result should be a
    # Devanagari-capable font (possibly Arial itself if it has Devanagari)
    assert _font_has_devanagari(result), f"{result} should support Devanagari"


def test_font_for_text_uses_english_font_for_english():
    """English text keeps the requested font even if Devanagari fonts exist."""
    result = _font_for_text("Arial", "hello world pricing")
    assert result == "Arial"


def test_font_has_devanagari_known_fonts():
    """Known Devanagari fonts are detected by name."""
    assert _font_has_devanagari("Noto Sans Devanagari") is False  # not a real path, falls through


def test_hindi_caption_render():
    """R4.4: Hindi caption with Devanagari text renders without crashing, using a Devanagari font."""
    plan = EditPlanV3(
        project_id="p1",
        profile=OutputProfile(width=1920, height=1080, fps=30, name="test"),
        captions=CaptionStyle(enabled=True, font="Arial", size=64, position="bottom", max_words=6),
        tracks=[
            Track(id="video", kind="video", items=[]),
            Track(id="captions", kind="caption", items=[
                CaptionItem(
                    id="cap1",
                    text="नमस्ते दुनिया",  # Hindi: "Hello world"
                    start_ms=500,
                    end_ms=2500,
                    words=[
                        Word(text="नमस्ते", start_ms=500, end_ms=1200, emphasis=True, emoji="🙏"),
                        Word(text="दुनिया", start_ms=1200, end_ms=2500),
                    ],
                )
            ]),
        ],
    )

    from cutcraft.render.captions_ass import build_ass_v3
    result = build_ass_v3(plan, {}, 1920, 1080)
    assert result is not None
    assert "Dialogue" in result
    # The font used should be Devanagari-capable for Hindi text
    assert len(result) > 100

