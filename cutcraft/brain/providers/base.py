"""ModelProvider adapter - the ONLY way the app talks to a language model (plan section 6.1).
Backends: mock (deterministic, offline), openai_compat (Ollama / llama.cpp server / vLLM, local or on Kaggle)."""
from __future__ import annotations

import json
import re
from typing import Literal, Protocol, TypeVar

import httpx
from pydantic import BaseModel, Field

from ...config import Settings, get_settings

T = TypeVar("T", bound=BaseModel)


class ProviderUnsupported(RuntimeError):
    """The provider (for example the offline mock) has no model that can answer this kind of call."""


class Beat(BaseModel):
    candidate_id: str
    role: Literal["hook", "setup", "body", "payoff", "close"] = "body"
    why: str = ""


class StorySelection(BaseModel):
    title: str = ""
    beats: list[Beat] = Field(default_factory=list)


class OpRequest(BaseModel):
    tool: str
    params: dict = Field(default_factory=dict)


class OpList(BaseModel):
    ops: list[OpRequest] = Field(default_factory=list)
    explanation: str = ""


class DirectiveProposal(BaseModel):
    change_type: str
    params: dict = Field(default_factory=dict)
    why: str = ""


class RevisionProposal(BaseModel):
    directives: list[DirectiveProposal] = Field(default_factory=list)
    note: str = ""


class RunProposal(BaseModel):
    agents: list[str] = Field(default_factory=list)
    note: str = ""


class ToolCall(BaseModel):
    id: str = ""
    name: str
    arguments: dict = Field(default_factory=dict)


class ToolTurn(BaseModel):
    """One assistant turn from a native tool-calling request: prose and/or calls into the offered tools."""

    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)


class ModelProvider(Protocol):
    name: str

    def select_story(self, brief: dict, candidates: list[dict], budget_ms: int) -> StorySelection: ...
    def propose_ops(self, plan_summary: dict, feedback: str, tools: list[dict], errors: list[str] | None = None) -> OpList: ...
    def interpret_revision(self, text: str, plan_summary: dict, changes: list[dict]) -> RevisionProposal: ...
    def plan_run(self, text: str, summary: dict, agents: list[dict], canonical: list[str]) -> RunProposal: ...
    def chat_json(self, system: str, user: str) -> dict: ...
    def chat_structured(self, system: str, user: str, schema: type[T]) -> T: ...
    def chat_tools(self, system: str, user: str, tools: list[dict]) -> ToolTurn: ...
    def describe_frames(self, images: list, prompt: str) -> str: ...
    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    @property
    def capabilities(self) -> dict:
        """Conformance results: {"tier": str, "capabilities": {feature: bool}}.
        Lazily computed; providers cache after first measurement."""
        ...

    def supports(self, feature: str) -> bool:
        """True when this provider has been measured to support `feature`
        (one of: json_choices, structured_output, native_tools, vision, revision, run_plan)."""
        ...


def extract_json(text: str) -> dict:
    """Tolerate <think> blocks, markdown fences and chatter around the JSON object."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in model output")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise ValueError("unterminated JSON in model output")


def get_provider(settings: Settings | None = None, role: str = "director") -> ModelProvider:
    s = settings or get_settings()
    from .mock import MockProvider
    from .openai_compat import OpenAICompatProvider

    if s.llm_provider == "mock":
        return MockProvider()
    if s.llm_provider == "openai_compat":
        return OpenAICompatProvider(s, role=role)
    p = OpenAICompatProvider(s, role=role)  # auto: use a local LLM server if one is answering, else the deterministic planner
    return p if p.reachable() else MockProvider()
