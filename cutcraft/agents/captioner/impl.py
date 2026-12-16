from __future__ import annotations

import re

from pydantic import ValidationError

from ...core.schemas import HEX, CaptionStyle
from ...core.timebase import timeline_words
from ..base import Agent, AgentContext, AgentOutput


def used_assets(plan) -> set:
    return {c.asset_id for c in plan.clips}


def _tok(s: str) -> str:
    return re.sub(r"[^\w\u0900-\u097f]+", "", s.lower())


class Captioner(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        p, out, R = ctx.plan, AgentOutput(), ctx.rules
        trs = {a: ctx.toolbelt.call("get_transcript", asset_id=a) for a in used_assets(p)}
        placeholder = any((t is None) or t["is_placeholder"] for t in trs.values())
        dirs = {d["change_type"]: d.get("params", {}) for d in (ctx.objective.get("directives") or [])}
        upd: dict = {}
        cs = p.captions

        if not dirs:  # create run: follow the brief
            want = bool(p.brief.captions) and not placeholder
            if cs.enabled != want:
                upd["enabled"] = want
                out.decision_notes.append("captions turned " + ("on" if want else "off") + (" (no real transcript)" if placeholder else ""))
            else:
                out.decision_notes.append(f"captions already {'on' if want else 'off'}; no change needed")
            if placeholder and p.brief.captions:
                out.warnings.append("Captions are off because there is no real transcript.")
        else:
            if "captions.toggle" in dirs:
                on = bool(dirs["captions.toggle"].get("enabled"))
                if on and placeholder:
                    out.warnings.append("Captions cannot be turned on: there is no real transcript (run speech recognition first).")
                elif cs.enabled != on:
                    upd["enabled"] = on
                    out.decision_notes.append("captions turned " + ("on" if on else "off") + " as asked")
                else:
                    out.decision_notes.append(f"captions were already {'on' if on else 'off'}")
            if "captions.style" in dirs:
                upd.update(self._style(cs, dirs["captions.style"], R, out))
            if "captions.readability_fix" in dirs:
                upd.update(self._readability(cs, dirs["captions.readability_fix"], R, out))
            if "captions.text" in dirs:
                self._text_fix(ctx, dirs["captions.text"], out)

        # house rules on every run: no captions without real speech text, and a caption must be readable on a phone
        if placeholder and upd.get("enabled", cs.enabled):
            upd["enabled"] = False
            out.decision_notes.append("captions turned off: there is no real transcript to caption")
        enabled = upd.get("enabled", cs.enabled)
        if enabled and not placeholder:
            floor = {}
            if upd.get("size", cs.size) < R["min_px"]:
                floor["size"] = R["min_px"]
            if upd.get("max_words", cs.max_words) > R["default_max_words"]:
                floor["max_words"] = R["default_max_words"]
            if floor:
                upd.update(floor)
                out.decision_notes.append("raised captions to the readable minimum (" + ", ".join(f"{k} {v}" for k, v in floor.items()) + ")")
        upd = {k: v for k, v in upd.items() if getattr(cs, k) != v}
        if upd:
            try:
                CaptionStyle.model_validate({**cs.model_dump(), **upd})
                out.ops.insert(0, {"tool": "set_caption_style", "params": upd})
            except ValidationError as e:
                out.warnings.append(f"caption style change refused: {str(e)[:100]}")
        out.cached = False
        out.data = {"placeholder": placeholder, "applied": upd}
        out.handoffs["renderer"] = f"Captions {'enabled' if enabled else 'disabled'}, style '{upd.get('preset', cs.preset)}'."
        return out

    def _style(self, cs: CaptionStyle, d: dict, R: dict, out: AgentOutput) -> dict:
        u: dict = {}
        if d.get("size"):
            u["size"] = int(d["size"])
        elif d.get("size_step"):
            u["size"] = max(24, min(200, round(cs.size * R["size_step_factor"] ** int(d["size_step"]))))
        for k in ("color", "highlight"):
            if d.get(k):
                if HEX.match(str(d[k])):
                    u[k] = str(d[k]).upper()
                else:
                    out.warnings.append(f"ignored an invalid {k}: {d[k]}")
        for k in ("preset", "position"):
            if d.get(k):
                u[k] = d[k]
        if d.get("max_words"):
            u["max_words"] = max(1, min(10, int(d["max_words"])))
        elif d.get("max_words_step"):
            u["max_words"] = max(1, min(10, cs.max_words + int(d["max_words_step"])))
        if u:
            out.decision_notes.append("caption style: " + ", ".join(f"{k} {cs.model_dump()[k]} -> {v}" for k, v in u.items() if cs.model_dump().get(k) != v))
        else:
            out.warnings.append("I could not tell which caption style to change (try 'bigger', 'yellow', 'top', '3 words per line').")
        return u

    def _readability(self, cs: CaptionStyle, d: dict, R: dict, out: AgentOutput) -> dict:
        u: dict = {}
        if cs.size < d.get("min_px", R["min_px"]):
            u["size"] = int(d.get("min_px", R["min_px"])) + 8
        mw = int(d.get("max_words", R["default_max_words"]))
        if cs.max_words > mw:
            u["max_words"] = mw
        else:  # already within limits: the failure was reading speed, so show fewer words at a time
            u["max_words"] = max(1, cs.max_words - 1)
        out.decision_notes.append("readability repair: " + (", ".join(f"{k} -> {v}" for k, v in u.items()) or "no change possible"))
        return u

    def _text_fix(self, ctx: AgentContext, d: dict, out: AgentOutput) -> None:
        frm, to = (d.get("from") or "").strip(), d.get("to")
        if not frm or to is None:
            out.warnings.append('Tell me which caption word is wrong and what it should say, e.g.: change "Chuck craft" to "CutCraft".')
            return
        ft = [_tok(x) for x in frm.split() if _tok(x)]
        trs = ctx.project.transcripts()
        tw = timeline_words(ctx.plan, trs)
        seq = [(w, _tok(w.text)) for w, *_ in tw]
        hits, i = 0, 0
        seen: set = set()
        to_words = str(to).split()
        while i + len(ft) <= len(seq):
            if [t for _w, t in seq[i:i + len(ft)]] == ft:
                span = seq[i:i + len(ft)]
                for k, (w, _t) in enumerate(span):
                    asset = next(c.asset_id for c in ctx.plan.clips if w in trs.get(c.asset_id, type("x", (), {"words": []})()).words)
                    if (asset, w.start_ms) in seen:
                        continue
                    seen.add((asset, w.start_ms))
                    txt = to_words[k] if k < len(to_words) else ""
                    if k == len(span) - 1 and len(to_words) > len(span):
                        txt = " ".join(to_words[k:])
                    if k == len(span) - 1 and txt:
                        m = re.search(r"[.,!?;:]+$", w.text)
                        txt += m.group(0) if m and not re.search(r"[.,!?;:]+$", txt) else ""
                    out.ops.append({"tool": "edit_caption_word", "params": {"asset_id": asset, "start_ms": w.start_ms, "text": txt}})
                hits += 1
                i += len(ft)
            else:
                i += 1
        if hits:
            out.decision_notes.append(f"corrected '{frm}' to '{to}' in {hits} place(s); the audio is unchanged")
        else:
            out.warnings.append(f"I could not find '{frm}' in the captions that are showing.")


AGENT = Captioner
