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


class FallbackProvider:
    """Tries providers in order; the first success wins. Quota errors, timeouts and
    bad-JSON failures fall through to the next provider (plan P2.4). The last
    error is re-raised when every provider fails — failures stay visible."""

    def __init__(self, providers: list):
        if not providers:
            raise ValueError("FallbackProvider needs at least one provider")
        self._providers = providers
        self.name = "fallback:" + ">".join(p.name for p in providers)
        self.model = getattr(providers[0], "model", "")

    def _try(self, method: str, *args, **kwargs):
        last: Exception | None = None
        for p in self._providers:
            try:
                return getattr(p, method)(*args, **kwargs)
            except Exception as e:  # noqa: BLE001 - any provider failure falls through; the last one surfaces
                last = e
        assert last is not None
        raise last

    def select_story(self, *a, **kw):
        return self._try("select_story", *a, **kw)

    def propose_ops(self, *a, **kw):
        return self._try("propose_ops", *a, **kw)

    def interpret_revision(self, *a, **kw):
        return self._try("interpret_revision", *a, **kw)

    def plan_run(self, *a, **kw):
        return self._try("plan_run", *a, **kw)

    def chat_json(self, *a, **kw):
        return self._try("chat_json", *a, **kw)

    def chat_structured(self, *a, **kw):
        return self._try("chat_structured", *a, **kw)

    def chat_tools(self, *a, **kw):
        return self._try("chat_tools", *a, **kw)

    def describe_frames(self, *a, **kw):
        return self._try("describe_frames", *a, **kw)

    def embed_texts(self, *a, **kw):
        return self._try("embed_texts", *a, **kw)

    def reachable(self) -> bool:
        return any(p.reachable() for p in self._providers if hasattr(p, "reachable"))

    @property
    def capabilities(self) -> dict:
        return self._providers[0].capabilities

    def supports(self, feature: str) -> bool:
        return self._providers[0].supports(feature)


# Cloud presets (plan P2.2): Gemini and OpenRouter both expose an
# OpenAI-compatible chat API, so a preset is just base URL + key + default model.
PRESETS = {
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "key": "gemini_api_key", "model": "gemini_model", "key_env": "GEMINI_API_KEY"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "key": "openrouter_api_key", "model": "openrouter_model", "key_env": "OPENROUTER_API_KEY"},
}


def _preset_provider(s: Settings, name: str, role: str):
    import dataclasses

    from .openai_compat import OpenAICompatProvider

    spec = PRESETS[name]
    key = getattr(s, spec["key"])
    if not key:
        raise ValueError(f"CUTCRAFT_LLM={name} needs {spec['key_env']} set (env only, never committed)")
    # Per-role models (llm_director etc.) only apply to the generic endpoint;
    # presets use their own model unless CUTCRAFT_LLM_MODEL was explicitly set
    # via the role fields, which Settings.model_for already resolves first.
    model = (s.llm_director if role == "director" else s.llm_agent if role == "agent" else s.vlm if role == "vision" else "") or getattr(s, spec["model"])
    s2 = dataclasses.replace(s, llm_base_url=spec["base_url"], llm_api_key=key, llm_model=model)
    return OpenAICompatProvider(s2, role=role)


def _build_provider(s: Settings, name: str, role: str) -> ModelProvider:
    from .mock import MockProvider
    from .openai_compat import OpenAICompatProvider

    if name == "mock":
        return MockProvider()
    if name in PRESETS:
        return _preset_provider(s, name, role)
    if name in ("openai_compat", "ollama"):
        return OpenAICompatProvider(s, role=role)
    raise ValueError(f"unknown LLM provider {name!r} (expected mock|openai_compat|ollama|gemini|openrouter)")


def get_provider(settings: Settings | None = None, role: str = "director") -> ModelProvider:
    s = settings or get_settings()
    from .mock import MockProvider
    from .openai_compat import OpenAICompatProvider

    chain = [n.strip() for n in (s.llm_fallback or "").split(",") if n.strip()]
    if chain:
        return FallbackProvider([_build_provider(s, n, role) for n in chain])
    if s.llm_provider not in ("mock", "openai_compat", "ollama", *PRESETS):
        p = OpenAICompatProvider(s, role=role)  # auto (or unrecognised): local LLM server if answering, else deterministic planner
        return p if p.reachable() else MockProvider()
    return _build_provider(s, s.llm_provider, role)
