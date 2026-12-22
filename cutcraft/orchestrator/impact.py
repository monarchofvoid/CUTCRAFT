"""Change-type -> agents table and impact analysis (plan 5.5). Deterministic: the same request always schedules the same agents, in the
canonical order, with the downstream agents a timing change invalidates (captions re-time, the mix re-checks) added automatically."""
from __future__ import annotations

from dataclasses import dataclass

CANONICAL = ["intake", "audio_analyst", "visual_analyst", "transcriber", "story_editor", "fine_cutter", "assembler", "dialogue_engineer", "framer", "motion_editor", "colorist", "graphics_designer", "sound_designer", "captioner", "mixer", "renderer", "qa"]
TIMING_AGENTS = {"story_editor", "fine_cutter", "motion_editor"}
DOWNSTREAM_OF_TIMING = ["captioner", "mixer"]


@dataclass(frozen=True)
class Change:
    agent: str
    what: str


CHANGES: dict[str, Change] = {
    "captions.style": Change("captioner", "caption look: size, colour, preset, position, words per caption"),
    "captions.toggle": Change("captioner", "captions on or off"),
    "captions.text": Change("captioner", "correct a caption word (audio untouched)"),
    "captions.readability_fix": Change("captioner", "repair caption readability"),
    "timing.tighten": Change("fine_cutter", "remove dead air"),
    "timing.beat_sync": Change("fine_cutter", "cut on the music's beat"),
    "timing.loosen": Change("fine_cutter", "more breathing room at cuts"),
    "timing.remove_filler": Change("fine_cutter", "remove um/uh fillers"),
    "timing.remove_breath": Change("fine_cutter", "remove measured breath events"),
    "timing.fit_duration": Change("fine_cutter", "fit a length"),
    "timing.merge_tiny": Change("fine_cutter", "remove tiny fragments"),
    "content.hook": Change("story_editor", "a different or stronger opening"),
    "content.retarget": Change("story_editor", "a different overall length"),
    "content.rework": Change("story_editor", "a different version"),
    "content.include": Change("story_editor", "make sure a topic is covered"),
    "content.remove": Change("fine_cutter", "remove the tagged part"),
    "content.exclude": Change("fine_cutter", "remove passages on a topic"),
    "transition.set": Change("fine_cutter", "transitions between clips"),
    "framing.auto": Change("framer", "keep the subject in frame"),
    "framing.focus": Change("framer", "zoom and reframe on the subject"),
    "audio.music": Change("mixer", "music on/off/louder/quieter"),
    "audio.levels": Change("mixer", "voice vs music balance"),
    "audio.loudness_correct": Change("mixer", "correct loudness from measurement"),
    "audio.cleanup": Change("dialogue_engineer", "measured hum/hiss/click/rumble repair and level matching"),
    "audio.sfx": Change("sound_designer", "built-in hits on the cuts, clear of the density limit"),
    "audio.beat_sync": Change("sound_designer", "Snap the hits and the music section to the measured beat grid"),
    "color.correct": Change("colorist", "exposure, cast and saturation correction"),
    "color.match": Change("colorist", "match shots toward one neutral colour"),
    "color.look": Change("colorist", "apply a look at a limited intensity"),
    "motion.speed": Change("motion_editor", "slow motion or a faster clip"),
    "motion.ramp": Change("motion_editor", "a stepped speed ramp inside a clip"),
    "graphics.text": Change("graphics_designer", "a title or lower third from the brand kit, clear of faces and captions"),
}


def agent_for(change_type: str) -> str | None:
    c = CHANGES.get(change_type)
    return c.agent if c else None


def agents_for(change_types: list[str]) -> list[str]:
    """Agents to run for these changes, canonical order, always ending in renderer + qa."""
    s = {agent_for(c) for c in change_types} - {None}
    if s & TIMING_AGENTS:
        s |= set(DOWNSTREAM_OF_TIMING)
    s |= {"renderer", "qa"}
    return [a for a in CANONICAL if a in s]


def explain(change_types: list[str]) -> list[str]:
    """One human line per scheduled agent: why it is in the run (shown in the UI plan)."""
    direct = {agent_for(c): [CHANGES[c].what] for c in change_types if agent_for(c)}
    out = []
    for a in agents_for(change_types):
        if a in direct:
            out.append(f"{a}: {', '.join(direct[a])}")
        elif a in DOWNSTREAM_OF_TIMING:
            out.append(f"{a}: re-check because timing changed")
        elif a == "assembler":
            out.append("assembler: re-cut the camera angles because the source times changed")
        elif a == "renderer":
            out.append("renderer: render the new version")
        elif a == "qa":
            out.append("qa: verify the requirements and that nothing else changed")
    return out
