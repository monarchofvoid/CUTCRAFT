"""Revision interpreter (plan 4.7): an instruction (+ scope) -> Directives drawn from a CLOSED set of change types.
Anything the platform cannot do yet is reported as `unsupported` with the phase that adds it: never silently dropped, never faked."""
from __future__ import annotations

import re

from ..core.schemas import EditPlan, ScopeRef
from ..core.store import new_id
from .interpreter import IntentContext, extract_phrases, parse_duration
from .model_pass import model_directives as _model_directives
from .models import SUPPORTED_CHANGES, Directive, IntentSpec, Question, Unsupported
from .scope import Resolved, resolve_tags, resolve_text

COLORS = {"white": "#FFFFFF", "yellow": "#FFD400", "red": "#FF3B30", "green": "#34C759", "blue": "#0A84FF", "orange": "#FF9500", "pink": "#FF2D92", "black": "#000000",
          "cyan": "#32ADE6", "purple": "#AF52DE", "gold": "#FFC933"}
LOOKS = {"cinematic": "cinematic", "teal and orange": "cinematic", "luxury": "luxury", "moody": "moody", "pastel": "pastel",
         "clean": "clean", "natural": "natural", "warm": "warm", "warmer": "warm"}
_CAP = r"(?:captions?|subtitles?|on-?screen text|text)"


def _color_adjust(low: str) -> dict:
    p: dict = {}
    if re.search(r"\b(brighter|lighten|too dark|underexposed)\b", low):
        p["exposure"] = 0.08
    if re.search(r"\b(darker|darken|too bright|overexposed|blown out)\b", low):
        p["exposure"] = -0.08
    if re.search(r"\b(warmer|add warmth|too cool|blue cast|blueish)\b", low):
        p["temperature"] = 0.2
    if re.search(r"\b(cooler|too warm|orange cast|yellow cast)\b", low):
        p["temperature"] = -0.2
    if re.search(r"\b(more saturat\w*|punchier colou?rs?|vivid)\b", low):
        p["saturation"] = 1.15
    if re.search(r"\b(less saturat\w*|desaturat\w*|muted)\b", low):
        p["saturation"] = 0.85
    if re.search(r"\bmore contrast\b", low):
        p["contrast"] = 1.1
    if re.search(r"\b(less contrast|flatter)\b", low):
        p["contrast"] = 0.92
    return p


UNSUPPORTED_RULES = [  # (kind, regex, message, planned_for)
    ("graphics_extra", r"\b(logo|watermark|sticker|emoji|progress bar)\b", "Logo, sticker, emoji and progress-bar graphics are not built yet (titles and lower thirds are)", "Backlog"),
    ("audio_dereverb", r"\b(echo|reverb|roomy)\b", "Dereverb is not built yet (hum, hiss, noise, clicks and rumble are)", "Backlog"),
    ("vfx", r"\b(green screen|remove (?:the )?background|blur (?:the )?(?:face|background)|remove (?:the )?object|rotoscop\w+)\b", "Visual effects need the VFX Artist agent (opt-in)", "Phase 5"),
    ("translate", r"\b(translate|dub|dubbed|subtitles? in (?!english)\w+|in (?:hindi|spanish|french|german|tamil|telugu|bengali|marathi))\b", "Translation needs the Localisation workflow", "Phase 4"),
    ("variants", r"\b(another version|also make (?:a|an)|square version|vertical version|thumbnail|cover image|cut-?downs?)\b", "Extra versions and thumbnails need the Adapter agent", "Phase 4"),
]


def _caption_style(low: str) -> dict:
    p: dict = {}
    if re.search(r"\b(bigger|larger|increase|enlarge|more visible|too small|hard to read)\b", low):
        p["size_step"] = 2 if re.search(r"\b(much|way|a lot|huge|far)\b", low) else 1
    elif re.search(r"\b(smaller|reduce|decrease|too big|too large|less intrusive)\b", low):
        p["size_step"] = -1
    m = re.search(r"\bsize\s*(?:to|of)?\s*(\d{2,3})\b", low)
    if m:
        p["size"] = max(24, min(200, int(m.group(1))))
    hl = re.search(rf"\bhighlight(?:s|ed|ing)?\s+(?:the\s+)?(?:words?\s+)?(?:in\s+|with\s+|colou?r\s+|to\s+)?({'|'.join(COLORS)})\b", low)
    if hl:
        p["highlight"] = COLORS[hl.group(1)]
    cm = re.search(rf"\b({'|'.join(COLORS)})\s+{_CAP}\b", low) or re.search(rf"\b{_CAP}\s+(?:in|to|colou?r|should be|to be)\s+({'|'.join(COLORS)})\b", low)
    if cm:
        p["color"] = COLORS[cm.group(1)]
    elif re.search(rf"\b{_CAP}\b", low):  # 'bigger and yellow' - a colour word anywhere in a caption sentence (highlight colours were handled above)
        loose = [c for c in re.findall(rf"\b({'|'.join(COLORS)})\b", low) if not hl or COLORS[c] != p.get("highlight")]
        if loose:
            p["color"] = COLORS[loose[0]]
    pm = re.search(r"\b(clean|pop|boxed|minimal|karaoke|bold box|box)\b", low)
    if pm and re.search(r"\b(style|preset|look|captions?|subtitles?)\b", low):
        p["preset"] = {"karaoke": "pop", "box": "boxed", "bold box": "boxed"}.get(pm.group(1), pm.group(1))
    pos = re.search(r"\b(?:captions?|subtitles?|text)\b[^.]*?\b(top|middle|center|centre|bottom)\b|\b(?:move|put|place)\b[^.]*?\b(top|middle|center|centre|bottom)\b", low)
    if pos:
        w = pos.group(1) or pos.group(2)
        p["position"] = {"middle": "center", "centre": "center"}.get(w, w)
    wp = re.search(r"\b(\d)\s*words?\s*(?:per|a|each)\s*(?:line|caption|screen)\b", low)
    if wp:
        p["max_words"] = max(1, min(10, int(wp.group(1))))
    elif re.search(r"\b(fewer|less) words\b|\bshorter (?:lines|captions)\b", low):
        p["max_words_step"] = -1
    elif re.search(r"\bmore words\b|\blonger (?:lines|captions)\b", low):
        p["max_words_step"] = 1
    return p


def classify(text: str) -> tuple[list[Directive], list[Unsupported]]:
    low = text.lower().strip()
    ds: dict[str, dict] = {}
    unsup: list[Unsupported] = []
    mentions_caption = bool(re.search(rf"\b{_CAP}\b", low))

    if re.search(rf"\b(?:remove|hide|turn off|disable|get rid of|delete|no)\s+(?:the\s+)?(?:captions?|subtitles?)\b", low) \
            or re.search(r"\b(?:don'?t|do not|never|avoid|skip|stop)\s+(?:add|show|turn on|enable|burn)\b[^.]{0,12}\b(?:captions?|subtitles?)\b", low):
        ds["captions.toggle"] = {"enabled": False}
    elif re.search(r"\b(?:add|show|turn on|enable|burn in)\s+(?:the\s+)?(?:captions?|subtitles?)\b", low) and not re.search(r"\b(translate|in (?!english)\w+ subtitles)\b", low):
        ds["captions.toggle"] = {"enabled": True}
    tx = re.search(r"[\"“']([^\"”']{1,40})[\"”']\s*(?:should (?:be|say|read)|->|to|=>|is wrong[, ]*(?:it'?s|should be)?)\s*[\"“']([^\"”']{1,40})[\"”']", text, re.I) or \
        re.search(r"\b(?:change|fix|correct|replace)\s+[\"“']?([^\"”']{1,40}?)[\"”']?\s+(?:to|with)\s+[\"“']?([^\"”']{1,40}?)[\"”']?(?:\s+in the captions?)?$", text.strip(), re.I) if mentions_caption or re.search(r"\b(typo|misspell|spelled|spelling)\b", low) else None
    if tx:
        ds["captions.text"] = {"from": tx.group(1).strip(), "to": tx.group(2).strip()}
    elif re.search(r"\b(typo|misspell\w*|spelled wrong|spelling)\b", low):
        ds["captions.text"] = {}
    if "captions.toggle" not in ds and "captions.text" not in ds:
        cs = _caption_style(low) if (mentions_caption or re.search(rf"\bhighlight(?:s|ed|ing)?\s+(?:the\s+)?(?:words?\s+)?(?:in\s+|with\s+)?(?:{'|'.join(COLORS)})\b", low) or re.search(r"\b(bigger|larger|smaller)\s+(?:font|text)\b", low) or re.search(r"\bfont\b", low)) else {}
        if cs:
            ds["captions.style"] = cs

    if re.search(r"\b(ums?|uhs?|uhm+|erm+|filler(?: words?)?|stutter\w*|false starts?|hesitations?)\b", low):
        ds["timing.remove_filler"] = {}
    if re.search(r"\b(tighten\w*|snappier|snappy|too slow|drags?|dragging|dead air|silences?|pauses?|faster pac\w+|cut (?:it )?down|trim (?:it|the video)|shorter|tighter|speed up the pac\w+|less (?:waiting|gaps?))\b", low) \
            and not re.search(r"\b(more|longer|add|bigger)\s+(?:pauses?|space|breathing)\b", low):
        ds["timing.tighten"] = {"style": "snappy" if re.search(r"\b(snappy|snappier|fast|punchy)\b", low) else "normal"}
    if re.search(r"\b(breath\w*|too (?:fast|choppy|rushed|jumpy|abrupt)|slower pac\w+|more (?:space|room|pauses?|pacing)|let it (?:breathe|sit)|calmer pac\w+|relax(?:ed)? the pac\w+)\b", low):
        ds["timing.loosen"] = {}
        ds.pop("timing.tighten", None)

    if re.search(r"\b(hook|opening line|start stronger|stronger (?:opening|start|open\w*)|better (?:opening|start)|first (?:\d+ )?seconds?|grab(?:s|bing)? (?:attention|them))\b", low) or re.search(r"\b(?:open|start|begin)(?:ning)? with\b", low):
        ds["content.hook"] = {}
        opens = extract_phrases(text)[2]
        if opens:
            ds["content.hook"]["opens_with"] = opens[0]
    tgt, mx = parse_duration(text)
    if (tgt or mx) and re.search(r"\b(make it|make this|change (?:it|the length)|cut (?:it )?to|trim (?:it )?to|shorten (?:it )?to|extend (?:it )?to|length|duration|long|instead|should be|aim for|around|about|under|total)\b", low):
        ds["content.retarget"] = {"target_s": tgt or max(5, round((mx or 30) * 0.9)), **({"max_s": mx} if mx else {})}
    elif re.search(r"\b(longer|extend|more content|add more)\b", low) and not re.search(r"\b(?:pauses?|captions?)\b", low):
        ds["content.retarget"] = {"delta_pct": 25}
    if re.search(r"\b(?:remove|delete|cut|drop|take out|get rid of|trim out)\s+(?:this|that|the|these|those)\s+(?:part|clip|bit|section|segment|intro|outro|ending|opening|beginning|moment)\b", low):
        ds["content.remove"] = {}
    if re.search(r"\b(start over|from scratch|redo (?:it|everything|the whole)|completely different|totally different|different version|try again|re-?make it)\b", low):
        ds["content.rework"] = {}

    if re.search(r"\b(re-?frame|auto[- ]?frame|crop|keep (?:me|the subject|the face|my face) in (?:frame|shot)|follow (?:me|the (?:subject|speaker))|face (?:is )?(?:cut off|cropped)|(?:centre|center) me)\b", low):
        ds["framing.auto"] = {}
    if re.search(r"\bpunch[- ]?ins?\b", low):
        ds["framing.focus"] = {"action": "punch_in"}
    else:
        zm = re.search(r"\b(zoom (?:in|out)|closer|close[- ]?up)\b", low)
        if zm:
            ds["framing.focus"] = {"action": "out" if "out" in zm.group(1) else "in"}

    sp = re.search(r"\b(slow[- ]?mo(?:tion)?|speed (?:up|down)|faster|slower|speed ramp|ramp|time[- ]?lapse|half[- ]?speed)\b", low)
    if sp and not ({"timing.tighten", "timing.loosen"} & set(ds) and "mo" not in sp.group(1)):
        if "ramp" in sp.group(1):
            ds["motion.ramp"] = {"action": "slow" if re.search(r"\bslow|ramp down", low) else "fast"}
        else:
            ds["motion.speed"] = {"action": "slow" if re.search(r"slow|half|time", sp.group(1)) else "fast"}

    gfx = re.search(r"\b(title card|title|lower third|text overlay|on-?screen text|end card|call to action|cta)\b", low)
    if gfx:
        g: dict = {"kind": "lower_third" if "lower third" in low else "title"}
        quoted = re.search(r"[\"“'‘]([^\"”'’]{1,80})[\"”'’]", text)
        if quoted:
            g["text"] = quoted.group(1).strip()
        else:
            said = re.search(r"\b(?:saying|that says|that reads|which says|with (?:the )?(?:text|words?))\s*[:\-]?\s*(.{2,80}?)(?:\s+(?:at|in|on) the (?:start|end|bottom|top|middle|center)|\s+for \d|\s*[.!?]$|$)", text, re.I)
            if said:
                g["text"] = said.group(1).strip(" \"“”'‘’.,!?")
        pos = re.search(r"\b(top|middle|centre|center|bottom)\b", low)
        if pos:
            g["position"] = {"middle": "center", "centre": "center"}.get(pos.group(1), pos.group(1))
        if re.search(r"\b(end|ending|outro|last|final)\b", low):
            g["at"] = "end"
        elif re.search(r"\b(start|starting|opening|intro|beginning|first)\b", low):
            g["at"] = "start"
        ds["graphics.text"] = g

    if not (mentions_caption and "captions.style" in ds):
        look = next((v for k, v in LOOKS.items() if re.search(rf"\b{re.escape(k)}\b", low)), None)
        if look == "clean" and re.search(r"\bclean(?:ing|ed)?\s+up\b", low):
            look = None  # "clean up the audio" is dialogue work, not a colour look
        if look:
            ds["color.look"] = {"look": look}
        else:
            adjust = _color_adjust(low)
            if adjust or re.search(r"\b(white[- ]?balance|colou?r (?:cast|balance|correct\w*|grad(?:e|ing)|filter)|fix (?:the )?colou?rs?|too (?:blue|orange|green|yellow))\b", low):
                ds["color.correct"] = adjust
        if re.search(r"\b(?:match\w*|consistent|same)\b[^.]{0,25}\b(?:colou?rs?|shots?|clips?)\b|\b(?:colou?rs?|shots?|clips?)\b[^.]{0,20}\b(?:match|consistent)\b|\binconsistent colou?rs?\b", low):
            ds["color.match"] = {}

    if re.search(r"\bmusic\b|\b(?:background|bg) (?:track|audio|sound)\b", low):
        m: dict = {}
        if re.search(r"\b(?:remove|no|without|turn off|mute|get rid of|kill)\b[^.]{0,20}\bmusic\b|\bmusic\b[^.]{0,12}\b(off|out|away)\b"
                     r"|\b(?:don'?t|do not|never|avoid|skip)\s+(?:use|add|put|include|play)\b[^.]{0,10}\bmusic\b", low):
            m["action"] = "remove"
        elif re.search(r"\b(louder|turn up|increase|raise|boost|too (?:quiet|low|soft)|more music)\b", low):
            m["action"] = "up"
        elif re.search(r"\b(quieter|lower|turn down|softer|reduce|decrease|too (?:loud|much|strong)|drowns?|overpower\w*|less music)\b", low):
            m["action"] = "down"
        elif re.search(r"\b(add|put|use|with)\b[^.]{0,15}\bmusic\b", low):
            m["action"] = "add"
        if m:
            ds["audio.music"] = m
    if re.search(r"\b(voice|dialogue|speech|speaker|vocals?|talking|narration|volume|audio)\b", low) and "audio.music" not in ds:
        a = None
        if re.search(r"\b(louder|turn up|boost|increase|too (?:quiet|low|soft)|can'?t hear|hard to hear)\b", low):
            a = "up"
        elif re.search(r"\b(quieter|turn down|lower|softer|reduce|too (?:loud|harsh))\b", low):
            a = "down"
        if a and not re.search(rf"\b{_CAP}\b", low):
            ds["audio.levels"] = {"action": a}

    issue = re.search(r"\b(clean(?:ed)?\s*(?:up)?|cleanup|denoise|de-?noise|de-?ess|noise|noisy|hum(?:ming)?|buzz(?:ing)?|hiss(?:ing)?|static|clicks?|pops?|muffled|muddy|wind|rumble)\b", low)
    if issue and (re.search(r"\b(audio|voice|sound|dialogue|speech|mic|recording|vocals?)\b", low) or re.search(r"\b(hum|hiss|denoise|de-?noise|de-?ess|rumble|static)\b", low)):
        problems = [name for rx, name in ((r"\bhum|buzz", "hum"), (r"\bhiss|static", "hiss"), (r"\bde-?ess|harsh s", "deess"),
                                          (r"\bclicks?|pops?", "clicks"), (r"\bwind|rumble", "wind"), (r"\bmuddy|muffled", "muddy")) if re.search(rx, low)]
        ds["audio.cleanup"] = {"problems": problems}

    beat_sync = bool(re.search(r"\b(beats?|tempo)\b", low) and (
        re.search(r"\b(sync|align|snap|put|place|start)\w*\s+(?:the\s+|all\s+)?(?:sound effects?|sfx|effects?|whoosh(?:es)?|hits?|music)\b", low)
        or re.search(r"\b(sound effects?|sfx|effects?|whoosh(?:es)?|hits?)\b[^.]{0,20}\b(?:on|to)\s+(?:the\s+)?beats?\b", low)))
    sounds = re.search(r"\b(sound effects?|sfx|whoosh(?:es)?|swoosh(?:es)?|risers?|stings?|foley|impacts?|dings?)\b", low) or \
        (re.search(r"\bpops?\b|\bclicks?\b|\bswipes?\b", low) and re.search(r"\b(sounds?|audio|sfx|effects?|add|place)\b", low))
    if sounds and not beat_sync:
        sfx: dict = {}
        if re.search(r"\b(remove|delete|clear|get rid of|take out|mute|kill|no)\b[^.]{0,20}\b(sound effects?|sfx|effects?|whooshes?)\b|\b(sound effects?|sfx|effects?|whooshes?)\b[^.]{0,12}\b(off|out|away)\b", low):
            sfx["action"] = "clear"
        kinds = [k for rx, k in ((r"\bwhoosh(?:es)?|swoosh(?:es)?", "whoosh"), (r"\brisers?", "riser"), (r"\bimpacts?", "impact"),
                                 (r"\bdings?", "ding"), (r"\bpops?", "pop"), (r"\bclicks?", "click"), (r"\bswipes?", "swipe")) if re.search(rx, low)]
        if kinds:
            sfx["kinds"] = kinds
        ds["audio.sfx"] = sfx
    if beat_sync:
        ds["audio.beat_sync"] = {}

    tm = re.search(r"\b(cross-?fade|dissolve|fade|wipe|slide|hard cuts?|straight cuts?|no transitions?|cuts? only)\b", low)
    if tm and re.search(r"\b(transitions?|cuts?|fade|dissolve|crossfade|wipe|slide)\b", low) and not re.search(r"\bfade[- ]?out\b.*\bmusic\b", low):
        w = tm.group(1)
        kind = "cut" if re.search(r"cut|no transition", w) else "dissolve" if "dissolve" in w or "cross" in w else "fade" if "fade" in w else "wipeleft" if "wipe" in w else "slideup"
        ds["transition.set"] = {"kind": kind}

    if not beat_sync and re.search(r"\bbeat[- ]?sync\w*|\b(?:cut|cutting|cuts|edit|edits)\b[^.]{0,20}\b(?:on|to|with)\s+(?:the\s+)?(?:beat|beats|music|tempo)\b|\bsync\w*\b[^.]{0,20}\b(?:to|with)\s+(?:the\s+)?(?:beat|beats|music|tempo)\b", low):
        ds["timing.beat_sync"] = {}

    for kind, rx, msg, phase in UNSUPPORTED_RULES:
        if re.search(rx, low):
            unsup.append(Unsupported(kind=kind, message=msg, planned_for=phase))
    return [Directive(change_type=k, params=v, text=text) for k, v in ds.items()], unsup


GLOBAL_ONLY = {"captions.style", "captions.toggle", "audio.music", "audio.levels", "audio.sfx", "audio.beat_sync", "content.retarget", "content.rework", "transition.set"}

_NEG_CUE = re.compile(r"\b(?:don'?t|do not|doesn'?t|didn'?t|never|avoid|skip|stop|no|without|not)\b")
_TASTE_MOVES = {
    "energetic": ({"timing.tighten": {"style": "snappy"}, "framing.focus": {"action": "in"}, "audio.music": {"action": "up"}, "captions.style": {"preset": "pop"}},
                  "tighter pacing, punch-ins, a louder music bed and a punchier caption style"),
    "calm": ({"timing.loosen": {}, "audio.music": {"action": "down"}, "captions.style": {"preset": "minimal"}},
             "more breathing room, a quieter music bed and a calmer caption style"),
}
_TASTE_RX = {"energetic": r"(?:energetic|high[- ]energy|hype|punch(?:y|ier)|dynamic|exciting|vibrant|more energy)",
             "calm": r"(?:calm(?:er)?|relaxed|chill(?:er)?|gentle)"}
_TASTE_CUE = r"\b(?:make|give|add|needs?|want|keep|turn|more|less|too|overly|bit|little|way|really|very)\b[^.]{0,24}"


def _negated_effects(text: str) -> set[str]:
    """What the request said NOT to do, read per clause: "don't use music, make captions bigger" -> {"music"}."""
    out: set[str] = set()
    for clause in re.split(r"[.;\n!?,]+|\band\b", text.lower()):
        if not _NEG_CUE.search(clause):
            continue
        if re.search(r"\bnot only\b", clause) and not re.search(r"\b(?:don'?t|do not|never|avoid|skip|stop|no|without)\b", clause):
            continue  # "not only bigger captions but also louder music" is a positive ask
        if re.search(r"\b(?:captions?|subtitles?|on-?screen text)\b", clause):
            out.add("captions")
        if re.search(r"\bmusic\b|\b(?:background|bg) (?:track|audio|sound)\b", clause):
            out.add("music")
        if re.search(r"\b(?:bigger|larger|increase|enlarge|more visible)\b", clause):
            out.add("bigger")
        if re.search(r"\b(?:louder|turn up|raise|boost)\b", clause):
            out.add("louder")
        if re.search(r"\b(?:faster|speed up|quicker|tighten|snappier|punchier)\b", clause):
            out.add("faster")
        if re.search(r"\b(?:slower|slow down|more (?:space|breathing|room))\b", clause):
            out.add("slower")
        if re.search(r"\b(?:hook|opening line|stronger (?:opening|start))\b", clause):
            out.add("hook")
    return out


def _taste_moves(text: str, have: set[str]) -> tuple[dict[str, dict], str]:
    """A vague taste word becomes concrete, measured moves; a negated or explicitly-set aspect is skipped (plan 3.5)."""
    for clause in re.split(r"[.;\n!?,]+", text.lower()):
        if re.search(r"\bnot\s+(?:energetic|punchy|hype)\s+enough\b|\bneeds? more energy\b", clause):
            kind = "energetic"
        elif _NEG_CUE.search(clause):
            continue
        elif re.search(rf"\b(?:too|overly)\s+{_TASTE_RX['energetic']}\b", clause):
            kind = "calm"  # "too energetic" asks for less, not more
        elif re.search(rf"\bless\s+{_TASTE_RX['energetic']}\b", clause):
            kind = "calm"
        elif re.search(rf"{_TASTE_CUE}\b{_TASTE_RX['energetic']}\b", clause):
            kind = "energetic"
        elif re.search(rf"{_TASTE_CUE}\b{_TASTE_RX['calm']}\b", clause):
            kind = "calm"
        else:
            continue
        moves, why = _TASTE_MOVES[kind]
        return {k: v for k, v in moves.items() if k not in have}, why
    return {}, ""


def _sanitize(text: str, directives: list[Directive], notes: list[str]) -> list[Directive]:
    """Deterministic negation pass after the rules and the model (plan 3.5): never run a change the user said not to."""
    neg = _negated_effects(text)
    if not neg:
        return directives
    out: list[Directive] = []
    for d in directives:
        ct, p, upd, drop = d.change_type, dict(d.params), {}, False
        if "captions" in neg and ct == "captions.toggle" and p.get("enabled"):
            upd, why = {"enabled": False}, "captions off"
        elif "music" in neg and ct == "audio.music" and p.get("action") == "add":
            upd, why = {"action": "remove"}, "no music"
        elif "music" in neg and ct == "audio.music" and p.get("action") == "up":
            drop, why = True, "you said not to turn the music up"
        elif "bigger" in neg and ct == "captions.style" and (p.get("size_step") or 0) > 0:
            upd, why = {"size_step": None}, "you said not bigger"
        elif "faster" in neg and (ct == "timing.tighten" or (ct == "motion.speed" and p.get("action") == "fast")):
            drop, why = True, "you said not faster"
        elif "slower" in neg and (ct == "timing.loosen" or (ct == "motion.speed" and p.get("action") == "slow")):
            drop, why = True, "you said not slower"
        elif "louder" in neg and p.get("action") == "up" and ct in ("audio.levels", "audio.music"):
            drop, why = True, "you said not louder"
        elif "hook" in neg and ct == "content.hook":
            drop, why = True, "you said not to change the opening"
        if drop:
            notes.append(f"Ignored a {ct} change: {why}.")
            continue
        if upd:
            p = {k: v for k, v in {**p, **upd}.items() if v is not None}
            notes.append(f"Adjusted {ct}: {why}.")
            d = d.model_copy(update={"params": p})
            if not p:
                continue
        out.append(d)
    return out


def interpret_revision(text: str, plan: EditPlan | None, ctx: IntentContext | None = None, tags: list[dict] | None = None, transcripts: dict | None = None,
                       provider=None) -> IntentSpec:
    ctx = ctx or IntentContext()
    raw = (text or "").strip()
    res: Resolved = resolve_tags(plan, tags, transcripts)
    notes: list[str] = list(res.warnings)

    use_llm = provider is not None and getattr(provider, "supports", lambda f: False)("json_choices")

    if use_llm:
        # LLM-first: model proposes directives from the closed change set; rules fill gaps for anything
        # the model missed. Model takes precedence on the same change type.
        model_dirs = _model_directives(provider, raw, plan, [], notes)
        model_cts = {d.change_type for d in model_dirs}
        rule_dirs, unsup = classify(raw)
        rule_dirs = [d for d in rule_dirs if d.change_type not in model_cts]
        directives = model_dirs + rule_dirs
        source = "llm+rules" if model_dirs else "rules"
    else:
        # Rules-first: deterministic extraction, then the optional model pass adds what rules missed.
        directives, unsup = classify(raw)
        extra = _model_directives(provider, raw, plan, directives, notes)
        directives = directives + extra
        source = "llm+rules" if extra else "rules"

    taste, why = _taste_moves(raw, {d.change_type for d in directives})
    existing_cts = {d.change_type for d in directives}
    for ct, params in taste.items():
        if ct not in existing_cts:
            directives.append(Directive(change_type=ct, params=params, text=raw))
            existing_cts.add(ct)
    if why:
        notes.append(f"Read that as {why}.")
    directives = _sanitize(raw, directives, notes)
    questions: list[Question] = []
    if not tags:
        t = resolve_text(plan, raw, transcripts)
        if t is not None:
            if t.ambiguous:
                opts = [f"{i + 1}: {c.id}" for i, c in enumerate((plan.clips if plan else [])[:6])]
                if directives and any(d.change_type not in GLOBAL_ONLY for d in directives):
                    questions.append(Question(id="q_scope", text="Which part do you mean? Tag it on the timeline, or pick one.", options=opts or ["The whole video"], default="The whole video"))
            else:
                res = t
    scope = res.scope
    out_d: list[Directive] = []
    for d in directives:
        if scope.kind != "whole" and d.change_type in GLOBAL_ONLY:
            notes.append(f"'{d.change_type}' applies to the whole video, so your tag was not used for it.")
            out_d.append(d.model_copy(update={"scope": ScopeRef(kind="whole")}))
        elif d.change_type.startswith("content.remove") and scope.kind == "whole":
            questions.append(Question(id="q_remove", text="Which part should I remove? Tag it on the timeline first.", options=["Cancel"], default="Cancel"))
            out_d.append(d.model_copy(update={"scope": scope}))
        else:
            out_d.append(d.model_copy(update={"scope": scope}))
    for d in out_d:
        if d.change_type == "captions.text" and not (d.params.get("from") and d.params.get("to") is not None):
            questions.append(Question(id="q_caption_fix", text='Which caption word is wrong, and what should it say? Reply like: change "Chuck craft" to "CutCraft".', options=[], default="", blocking=True))
    if not out_d and not unsup:
        questions.append(Question(id="q_unclear", text="I could not tell what to change. Try: 'bigger captions', 'tighten the pauses', 'quieter music', 'stronger hook', or 'make it 20 seconds'.", options=[], default="", blocking=True))
    spec = IntentSpec(intent_id=new_id("intent"), raw_text=raw, mode="revise", scope=scope, directives=out_d, unsupported=unsup, assumptions=notes, open_questions=questions[:2],
                      source=source)
    from .ledger import build_revision_requirements

    spec.requirements = build_revision_requirements(spec, raw)
    return spec


assert all(isinstance(x, str) for x in SUPPORTED_CHANGES)
