"""Ask only what changes the outcome (plan 4.5): at most two blocking questions; everything else becomes a visible assumption."""
from __future__ import annotations

from .models import IntentSpec, Question

MAX_QUESTIONS = 2


def detect_questions(spec: IntentSpec, ctx) -> list[Question]:
    qs: list[Question] = []
    if spec.captions is False and spec.must_haves and any("caption" in m.lower() for m in spec.must_haves):
        qs.append(Question(id="q_captions", text="You asked for no captions and also mentioned captions. Which one should I follow?", options=["No captions", "Burn in captions"], default="No captions"))
    if spec.max_duration_s and spec.target_duration_s and spec.target_duration_s > spec.max_duration_s:
        qs.append(Question(id="q_duration", text=f"{spec.target_duration_s}s is longer than the {spec.max_duration_s}s limit. Which should I follow?", options=[f"{spec.max_duration_s}s", f"{spec.target_duration_s}s"], default=f"{spec.max_duration_s}s"))
    if spec.music is True and not ctx.has_music_asset:
        spec.assumptions.append("You asked for music but no music file is in the project: I will make it without music (add a track and ask again).")
    if not ctx.has_real_transcript and (spec.must_haves or spec.must_nots):
        spec.assumptions.append("There is no real transcript yet, so content requirements can only be checked after speech recognition has run.")
    return qs[:MAX_QUESTIONS]


def apply_answers(spec: IntentSpec, answers: dict[str, str]) -> IntentSpec:
    """Resolve answered questions into the spec (unanswered blocking ones keep their default and are noted as assumptions)."""
    upd: dict = {}
    notes = list(spec.assumptions)
    for q in spec.open_questions:
        a = (answers.get(q.id) or q.default or "").strip()
        if q.id == "q_captions":
            upd["captions"] = a.lower().startswith("burn")
        elif q.id == "q_duration":
            try:
                n = int(a.rstrip("s"))
            except ValueError:
                continue
            upd["target_duration_s"] = n
            if spec.max_duration_s is not None and n > spec.max_duration_s:
                upd["max_duration_s"] = None  # the user knowingly chose the longer length
        if q.id not in answers:
            notes.append(f"Assumed '{a}' for: {q.text}")
    return spec.model_copy(update={**upd, "assumptions": notes, "open_questions": []})
