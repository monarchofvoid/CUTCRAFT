"""Contracts of the Intent Engine. Everything here is plain data so it can be persisted, shown in the UI and replayed in tests."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field

from ..core.schemas import ScopeRef, Strict

Severity = Literal["MUST", "SHOULD"]
VerifyMethod = Literal["deterministic", "plan_structural", "transcript", "perceptual", "human_only"]

# change types a revision can request. SUPPORTED ones have an agent today; the others are recognised and reported honestly
# (a request is never silently ignored) until the agent that owns them ships.
SUPPORTED_CHANGES = (
    "captions.style", "captions.text", "captions.toggle",
    "timing.tighten", "timing.loosen", "timing.remove_filler", "timing.beat_sync",
    "content.hook", "content.retarget", "content.remove", "content.rework",
    "audio.music", "audio.levels", "audio.cleanup", "audio.sfx", "audio.beat_sync",
    "transition.set",
    "framing.auto", "framing.focus",
    "color.correct", "color.match", "color.look",
    "motion.speed", "motion.ramp",
    "graphics.text",
)


class VerifySpec(Strict):
    method: VerifyMethod
    check: str = ""                                   # name in qa.requirements.CHECKS ("" for human_only)
    params: dict = Field(default_factory=dict)


class Requirement(Strict):
    id: str
    text: str                                         # the human sentence shown in the UI / QA report
    severity: Severity = "MUST"
    source: Literal["user", "platform_default", "assumption", "tag"] = "user"
    verify: VerifySpec
    owner_agents: list[str] = Field(default_factory=list)
    scope: ScopeRef = Field(default_factory=ScopeRef)
    status: Literal["active", "superseded", "removed"] = "active"
    note: str = ""


class Question(Strict):
    id: str
    text: str
    options: list[str] = Field(default_factory=list)
    default: str = ""
    blocking: bool = True


class Directive(Strict):
    """One concrete change a revision asks for. Params are SYMBOLIC or validated numbers; agents turn them into ops."""
    change_type: str
    params: dict = Field(default_factory=dict)
    scope: ScopeRef = Field(default_factory=ScopeRef)
    text: str = ""


class Unsupported(Strict):
    kind: str
    message: str
    planned_for: str = ""


class IntentSpec(Strict):
    intent_id: str
    raw_text: str
    mode: Literal["create", "revise"] = "create"
    category: str = "short_form"
    platform: str = "generic"
    language: Literal["auto", "en", "hi", "hinglish"] = "auto"
    tone: str = ""
    style: Literal["balanced", "punchy", "calm"] = "balanced"
    target_duration_s: Optional[int] = None
    max_duration_s: Optional[int] = None
    max_duration_source: Optional[Literal["user", "platform"]] = None
    aspect: Optional[Literal["9:16", "1:1", "16:9"]] = None
    captions: Optional[bool] = None                   # None = not stated (default on)
    music: Optional[bool] = None
    must_haves: list[str] = Field(default_factory=list)
    must_nots: list[str] = Field(default_factory=list)
    opens_with: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    open_questions: list[Question] = Field(default_factory=list)
    requirements: list[Requirement] = Field(default_factory=list)
    directives: list[Directive] = Field(default_factory=list)
    unsupported: list[Unsupported] = Field(default_factory=list)
    scope: ScopeRef = Field(default_factory=ScopeRef)
    source: Literal["rules", "llm+rules"] = "rules"
    keywords: list[str] = Field(default_factory=list)

    @property
    def blocking_questions(self) -> list[Question]:
        return [q for q in self.open_questions if q.blocking]
