/* Commands for timeline operations - called from the editor UI. */
import { useStore } from './store';
import { op, tlToSrc, layoutPlan, placedAt, toast } from './utils';
import { Player } from './player';
import { apiUploadSfx } from './api';

export const Cmd = {
  async split() {
    const S = useStore();
    const plan = S.pd?.plan;
    if (!plan?.clips?.length) return;
    const it = placedAt(layoutPlan(plan), Player.t);
    if (!it || Player.t <= it.start || Player.t >= it.end) {
      toast('Move the playhead inside a clip to split it', true);
      return;
    }
    await op('split_clip', { clip_id: it.clip.id, at_src_ms: Math.round(tlToSrc(it, Player.t)) });
  },

  async duplicate() {
    const S = useStore();
    const sel = S.sel;
    if (!sel || sel.type !== 'clip') return;
    const c = S.pd?.plan?.clips.find((x: any) => x.id === sel.id);
    if (c) await op('duplicate_clip', { clip_id: c.id });
  },

  async remove() {
    const S = useStore();
    const s = S.sel;
    if (!s) return;
    if (s.type === 'clip') { S.setSel(null); await op('delete_clip', { clip_id: s.id }); }
    else if (s.type === 'sound') { S.setSel(null); await op('remove_sound', { sound_id: s.id }); }
    else if (s.type === 'overlay') { S.setSel(null); await op('remove_overlay', { overlay_id: s.id }); }
    else if (s.type === 'bed') { S.setSel(null); await op('set_audio_mix', { clear_music: true }); }
  },

  async toggleMute() {
    const S = useStore();
    const sel = S.sel;
    if (!sel) return;
    if (sel.type === 'clip') {
      const c = S.pd?.plan?.clips.find((x: any) => x.id === sel.id);
      if (c) await op('set_clip_audio', { clip_id: c.id, muted: !c.muted });
    } else if (sel.type === 'sound') {
      const snd = S.pd?.plan?.sounds.find((x: any) => x.id === sel.id);
      if (snd) await op('update_sound', { sound_id: snd.id, muted: !snd.muted });
    }
  },

  async addSoundAtPlayhead(name: string) {
    const S = useStore();
    if (!S.pid) return;
    const a = await apiUploadSfx(S.pid, name);
    await op('add_sound', { asset_id: a.asset_id, start_ms: Math.round(Player.t) });
  },
};
