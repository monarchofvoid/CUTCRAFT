"""Create-mode interpretation: text -> IntentSpec. Deterministic rules first (works offline, same text -> same intent);
an optional LLM pass may ADD must-haves/tone but is schema-validated and never overrides what the rules extracted."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..brain.brief import parse_brief
from ..core.duration import parse_duration
from ..core.schemas import ScopeRef
from ..core.store import new_id
from .models import IntentSpec

PLATFORMS: dict[str, dict] = yaml.safe_load((Path(__file__).with_name("platforms.yaml")).read_text(encoding="utf-8"))
SUBJECTIVE_TONES = ("funny", "humorous", "humourous", "emotional", "cinematic", "inspiring", "inspirational", "professional", "premium", "elegant", "dramatic", "luxurious", "playful",
                    "serious", "friendly", "authoritative", "warm", "exciting", "mysterious", "bold")
_TOGGLE_NOUNS = ("caption", "captions", "subtitle", "subtitles", "music", "ums", "um", "filler", "fillers", "pauses", "pause", "silence", "silences", "dead air", "intro", "outro", "transitions", "transition")


@dataclass
class IntentContext:
    """Facts about the project that change how text is read (never modifies them)."""
    has_music_asset: bool = False
    has_real_transcript: bool = True
    clip_count: int = 0
    languages: list[str] = field(default_factory=list)


def detect_platform(text: str) -> str:
    low = text.lower()
    best, best_len = "generic", 0
    for pid, d in PLATFORMS.items():
        for a in d.get("aliases", []):
            if re.search(rf"\b{re.escape(a)}\b", low) and len(a) > best_len:
                best, best_len = pid, len(a)
    return best


def _trim_phrase(p: str) -> str:
    p = p.strip().strip("\"'“”‘’ .,:;!-")
    p = re.split(r"\s+(?:and then|and also|and|but|then|so that|because|since|while|although)\s+|[,;]", p, maxsplit=1)[0]
    p = re.sub(r"^(?:the|a|an|that|about|our|my|your|any)\s+", "", p.strip(), flags=re.I)
    words = p.split()
    return " ".join(words[:7]).strip(" \"'.,")


def _quoted(s: str) -> list[str]:
    return [m.strip() for m in re.findall(r"[\"“]([^\"”]{2,80})[\"”]", s)]


_MUST = [
    r"(?:must|need(?:s)? to|have to|has to|should definitely)\s+(?:include|mention|cover|say|have|contain|show|keep|feature)\s+(.+)",
    r"(?:make sure|ensure|be sure)(?:\s+that)?(?:\s+(?:you|it|we|to))*\s*(?:include|mention|cover|say|keep|has|have|show|contains?)?\s+(.+)",
    r"\b(?:include|mention|cover|keep)\s+(.+)",
]
_OPEN = r"\b(?:open|start|begin)(?:ning)?\s+with\s+(.+)"
_NOT = r"\b(?:don'?t|do not|never|avoid|without|skip|must not|should not|shouldn'?t)\s+(?:(?:mention|include|say|show|use|add|put|enable|turn on|have|talk about|cover|keep|play)(?:ing)?\s+)?(.+)"
_NO = r"(?:^|[\s,;])no\s+(.+)"
_TOGGLE_VERB = r"^(?:add|use|put|include|show|enable|turn on|play|make|have|keep|with)\s+"


def extract_phrases(text: str) -> tuple[list[str], list[str], list[str]]:
    """-> (must_haves, must_nots, opens_with). Toggles ('no music', 'no captions', 'no ums') are NOT phrases."""
    must, nots, opens = [], [], []
    starts = r"(?:no|don'?t|do not|never|avoid|without|skip|must|make sure|ensure|be sure|open|start|begin|include|mention|cover)\b"
    clauses: list[str] = []
    for sent in re.split(r"[.;\n!?]+", text):   # one sentence may hold several directives: "no music, must mention pricing and don't say cats"
        clauses += re.split(rf"\s*(?:,|\band\b)\s*(?={starts})", sent, flags=re.I)
    for sent in clauses:
        s = sent.strip()
        if not s:
            continue
        low = s.lower()
        q = _quoted(s)
        om = re.search(_OPEN, low)
        if om:
            opens.append(q[0] if q else _trim_phrase(om.group(1)))
            continue
        nm = re.search(_NOT, low) or re.search(_NO, low)
        if nm:
            ph = q[0] if q else _trim_phrase(nm.group(1))
            if ph and not any(re.sub(_TOGGLE_VERB, "", ph.lower()).startswith(n) for n in _TOGGLE_NOUNS) and len(ph) > 2:
                nots.append(ph)
            continue
        for rx in _MUST:
            m = re.search(rx, low)
            if m:
                ph = q[0] if q else _trim_phrase(m.group(1))
                if ph and not any(re.sub(_TOGGLE_VERB, "", ph.lower()).startswith(n) for n in _TOGGLE_NOUNS) and len(ph) > 2:
                    must.append(ph)
                break
    dedupe = lambda xs: list(dict.fromkeys(x for x in xs if x))  # noqa: E731
    return dedupe(must), dedupe(nots), dedupe(opens)


def detect_language(text: str) -> str:
    low = text.lower()
    if re.search(r"hinglish", low):
        return "hinglish"
    if re.search(r"[\u0900-\u097F]", text) or re.search(r"\b(?:in|to|into)\s+hindi\b|\bhindi\b", low):
        return "hi"
    if re.search(r"\b(?:in|to)\s+english\b", low):
        return "en"
    return "auto"


def _explicit_toggle(low: str, noun_rx: str) -> bool | None:
    if re.search(rf"\b(?:no|without|remove|turn off|disable)\s+(?:the\s+)?{noun_rx}\b", low):
        return False
    if re.search(rf"\b(?:don'?t|do not|never|avoid|skip)\s+(?:use|add|include|put|play|enable|turn on)\s+(?:the\s+)?{noun_rx}\b", low):
        return False
    if re.search(rf"\b(?:with|add|include|burn(?:ed|t)?[- ]in|turn on|enable)\s+(?:the\s+)?(?:\w+\s+)?{noun_rx}\b", low):
        return True
    return None


def interpret_create(text: str, ctx: IntentContext | None = None, provider: Any = None, rules_only: bool = False) -> IntentSpec:
    ctx = ctx or IntentContext()
    raw = (text or "").strip()
    low = raw.lower()
    brief = parse_brief(raw)
    platform = detect_platform(raw)
    pdef = PLATFORMS.get(platform, {})
    target, mx = parse_duration(raw)
    mx_source = "user" if mx is not None else None
    assumptions: list[str] = []

    aspect = None
    if re.search(r"\b(16\s*:\s*9|landscape|horizontal)\b", low):
        aspect = "16:9"
    elif re.search(r"\b(1\s*:\s*1|square)\b", low):
        aspect = "1:1"
    elif re.search(r"\b(9\s*:\s*16|vertical|portrait|reel|reels|shorts?|tiktok|story|stories)\b", low):
        aspect = "9:16"
    if aspect is None and pdef.get("aspect"):
        aspect = pdef["aspect"]
        assumptions.append(f"Format {aspect} chosen for {pdef['label']}.")
    if aspect is None:
        aspect = "9:16"
        assumptions.append("No format given: making a vertical 9:16 video.")

    if target is None and mx is not None:
        target = max(3, round(mx * 0.9))
        assumptions.append(f"Aiming for about {target}s so the result stays under {mx}s.")
    if target is None:
        target = 30
        assumptions.append("No length given: aiming for about 30 seconds.")
    if mx is None and pdef.get("max_duration_s"):
        mx, mx_source = pdef["max_duration_s"], "platform"
        assumptions.append(f"Kept within {mx}s, a conservative limit for {pdef['label']} (change it if yours is longer).")
    target = max(5, min(180, target))

    captions = _explicit_toggle(low, r"(?:captions?|subtitles?)")
    music = _explicit_toggle(low, r"music")
    style = brief.style
    must, nots, opens = extract_phrases(raw)
    tone = next((t for t in SUBJECTIVE_TONES if re.search(rf"\b{t}\b", low)), "")
    spec = IntentSpec(intent_id=new_id("intent"), raw_text=raw, mode="create", category="short_form" if aspect == "9:16" else "talking_head", platform=platform,
                      language=detect_language(raw), tone=tone, style=style, target_duration_s=target, max_duration_s=mx, max_duration_source=mx_source, aspect=aspect,  # type: ignore[arg-type]
                      captions=captions, music=music, must_haves=must, opens_with=opens, must_nots=nots, assumptions=assumptions, keywords=brief.keywords,
                      scope=ScopeRef(kind="whole"))
    if provider is not None and not rules_only:
        if getattr(provider, "supports", lambda f: False)("structured_output"):
            spec = _llm_refine(provider, raw, spec)
        spec = _model_directives_pass(provider, raw, spec)
    from .clarify import detect_questions
    from .ledger import build_requirements

    spec.open_questions = detect_questions(spec, ctx)
    spec.requirements = build_requirements(spec, ctx)
    return spec


_CREATE_MODEL_CHANGES = ("captions.style", "captions.toggle", "transition.set", "framing.auto", "framing.focus",
                         "audio.music", "audio.levels", "audio.cleanup", "audio.sfx", "audio.beat_sync",
                         "color.correct", "color.match", "color.look", "motion.speed", "motion.ramp", "graphics.text")


def _model_directives_pass(provider: Any, raw: str, spec: IntentSpec) -> IntentSpec:
    """A create request may also name finishing choices (a look, a ramp, a title) the rules did not hear."""
    from .model_pass import model_directives

    notes = list(spec.assumptions)
    extra = model_directives(provider, raw, None, list(spec.directives), notes, allowed=_CREATE_MODEL_CHANGES)
    if not extra:
        return spec.model_copy(update={"assumptions": notes}) if notes != list(spec.assumptions) else spec
    return spec.model_copy(update={"directives": extra, "assumptions": notes, "source": "llm+rules"})


_ALLOWED_CATEGORY = {"short_form", "talking_head", "podcast_clip", "product_ad", "tutorial", "interview"}


def _llm_refine(provider: Any, raw: str, spec: IntentSpec) -> IntentSpec:
    """Optional model pass. Whitelisted keys only, bounded sizes, additive merge. Any failure -> the rules-only spec."""
    fn = getattr(provider, "interpret_intent", None)
    if not callable(fn):
        return spec
    try:
        d = fn(raw, {"must_haves": "list[str]", "must_nots": "list[str]", "tone": "str", "category": "str", "assumptions": "list[str]"})
    except Exception:  # noqa: BLE001
        return spec
    if not isinstance(d, dict):
        return spec

    def strs(v: Any, n: int = 8) -> list[str]:
        return [x.strip()[:80] for x in v if isinstance(x, str) and 2 < len(x.strip())][:n] if isinstance(v, list) else []

    upd: dict[str, Any] = {}
    mh = list(dict.fromkeys(strs(d.get("must_haves")) + spec.must_haves))
    mn = list(dict.fromkeys(strs(d.get("must_nots")) + spec.must_nots))
    if mh != spec.must_haves or mn != spec.must_nots:
        upd.update(must_haves=mh[:10], must_nots=mn[:10])
    if not spec.tone and isinstance(d.get("tone"), str) and 0 < len(d["tone"].strip()) <= 30:
        upd["tone"] = d["tone"].strip().lower()
    if isinstance(d.get("category"), str) and d["category"] in _ALLOWED_CATEGORY and spec.category == "short_form":
        upd["category"] = d["category"]
    extra = [f"(model) {a}" for a in strs(d.get("assumptions"), 3)]
    if extra:
        upd["assumptions"] = spec.assumptions + extra
    if not upd:
        return spec
    upd["source"] = "llm+rules"
    new = spec.model_copy(update=upd)
    return new
