from __future__ import annotations

from ..base import Agent, AgentContext, AgentOutput


class Mixer(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        p, out, R = ctx.plan, AgentOutput(), ctx.rules
        dirs = {d["change_type"]: d.get("params", {}) for d in (ctx.objective.get("directives") or [])}
        music = next((a for a in ctx.project.assets() if a.role == "music"), None)
        want: dict = {}
        au = p.audio
        has_music = au.music_asset_id is not None

        if not dirs:  # create run: follow the brief
            if music and p.brief.music and au.music_asset_id is None:
                want["music_asset_id"] = music.asset_id
                out.decision_notes.append(f"music bed '{music.original_filename}' attached under the dialogue (ducked, {au.music_gain_db:.0f} dB)")
            elif p.brief.music and not music:
                out.decision_notes.append("no music file in the project: dialogue only")
        if "audio.music" in dirs:
            self._music(ctx, dirs["audio.music"], music, want, out)
            has_music = bool(want.get("music_asset_id") or (au.music_asset_id and not want.get("clear_music")))
        if "audio.levels" in dirs:
            self._levels(dirs["audio.levels"], has_music, au, R, want, out)
        if "audio.loudness_correct" in dirs:
            self._correct(dirs["audio.loudness_correct"], au, R, want, out)

        want = {k: v for k, v in want.items() if (k == "clear_music" and v) or (k != "clear_music" and getattr(au, k) != v)}
        if want:
            out.ops.append({"tool": "set_audio_mix", "params": want})
        elif not out.decision_notes and not out.warnings:
            out.decision_notes.append("audio mix already matches the brief; no change needed")
        on = bool(want.get("music_asset_id") or (au.music_asset_id and not want.get("clear_music")))
        out.handoffs["renderer"] = f"Target {want.get('loudness_lufs', au.loudness_lufs)} LUFS; music {'on' if on else 'off'}."
        out.data = {"applied": want}
        return out

    def _music(self, ctx, d: dict, music, want: dict, out: AgentOutput) -> None:
        au, R, a = ctx.plan.audio, ctx.rules, d.get("action")
        if a == "remove":
            if au.music_asset_id:
                want["clear_music"] = True
                out.decision_notes.append("music removed as asked")
            else:
                out.decision_notes.append("there was no music to remove")
        elif a in ("up", "down"):
            if not au.music_asset_id:
                out.warnings.append("There is no music in this edit to change.")
                return
            step = R["music_step_db"] * (1 if a == "up" else -1)
            new = max(-48.0, min(float(R["max_music_gain_db"]), au.music_gain_db + step))
            if new == au.music_gain_db:
                out.warnings.append(f"Music is already at its {'loudest' if a == 'up' else 'quietest'} allowed level ({au.music_gain_db:.0f} dB under the voice).")
            else:
                want["music_gain_db"] = new
                want["duck_depth_db"] = float(R["duck_depth_db"])
                out.decision_notes.append(f"music {'raised' if a == 'up' else 'lowered'}: {au.music_gain_db:.0f} dB -> {new:.0f} dB")
        elif a == "add":
            if au.music_asset_id:
                out.decision_notes.append("music is already on")
            elif music:
                want["music_asset_id"] = music.asset_id
                want["duck_depth_db"] = float(R["duck_depth_db"])
                out.decision_notes.append(f"music bed '{music.original_filename}' added (ducked {R['duck_depth_db']:.0f} dB under speech)")
            else:
                out.warnings.append("There is no music file in the project to add. Upload one first.")

    def _levels(self, d: dict, has_music: bool, au, R: dict, want: dict, out: AgentOutput) -> None:
        if not has_music:
            out.warnings.append(f"Overall loudness is normalised to the platform target ({R['platform_lufs']} LUFS), so with no music the voice cannot be made louder without breaking it.")
            return
        step = R["dialogue_step_db"] * (1 if d.get("action") == "up" else -1)
        new = max(-24.0, min(12.0, au.dialogue_gain_db + step))
        if new == au.dialogue_gain_db:
            out.warnings.append("The voice is already at its limit.")
            return
        want["dialogue_gain_db"] = new
        out.decision_notes.append(f"voice vs music balance: dialogue {au.dialogue_gain_db:+.0f} dB -> {new:+.0f} dB")

    def _correct(self, d: dict, au, R: dict, want: dict, out: AgentOutput) -> None:
        """Measure-then-correct: QA measured the rendered file; move the loudnorm target to cancel the observed error, within a bounded range."""
        measured, target_param, tp = d.get("measured_lufs"), d.get("target_lufs"), d.get("true_peak")
        # Per-platform target: use platform-specific LUFS if platform specified
        platform = d.get("platform") or ctx.brief.platform if hasattr(ctx.brief, "platform") else None
        platform_target = None
        if platform:
            platform_target = float(R.get("platform_lufs_map", {}).get(platform, R["platform_lufs"]))
        ref = float(platform_target) if platform_target is not None else float(R["platform_lufs"])
        lim = float(R["max_correction_db"])
        new = au.loudness_lufs
        if measured is not None:
            new = au.loudness_lufs + (float(target_param) - float(measured))
        if tp is not None and float(tp) > -1.0:
            new = min(new, au.loudness_lufs) - (float(tp) + 1.0) - R["true_peak_margin_db"]
        new = round(max(ref - lim, min(ref + lim, new, float(R["lufs_max"]))), 1)
        if abs(new - au.loudness_lufs) < R["min_correction_db"]:
            out.warnings.append("Loudness could not be corrected further within the allowed range.")
            return
        want["loudness_lufs"] = new
        out.decision_notes.append(f"measured {measured if measured is not None else 'n/a'} LUFS (true peak {tp if tp is not None else 'n/a'}) against {target_param}: loudness target {au.loudness_lufs} -> {new} LUFS")


AGENT = Mixer
