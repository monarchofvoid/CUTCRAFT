/* Commands for timeline operations - called from UI */
import { useStore } from './store';
import { op } from './utils';

export const Cmd = {
  async split() {
    const S = useStore();
    const it = S.pd?.plan?.clips.find((c: any) => {
      const t = Player.t;
      return t >= (S.pd?.plan?.clips.find((x: any) => x.id === c.id)?.src_in_ms || 0) &&
             t < (S.pd?.plan?.clips.find((x: any) => x.id === c.id)?.src_out_ms || 0);
    });
    if (!it) return;
    const src = Math.round(tlToSrc(it, Player.t));
    await op('split_clip', { clip_id: it.clip.id, at_src_ms: src });
  },

  async duplicate() {
    const S = useStore();
    const c = S.sel?.type === 'clip' ? S.pd?.plan?.clips.find((x: any) => x.id === S.sel.id) : null;
    if (c) await op('duplicate_clip', { clip_id: c.id });
  },

  async remove() {
    const S = useStore();
    const s = S.sel;
    if (!s) return;
    if (s.type === 'clip') { select(null); await op('delete_clip', { clip_id: s.id }); }
    else if (s.type === 'sound') { select(null); await op('remove_sound', { sound_id: s.id }); }
    else if (s.type === 'overlay') { select(null); await op('remove_overlay', { overlay_id: s.id }); }
    else if (s.type === 'bed') { select(null); await op('set_audio_mix', { clear_music: true }); }
  },

  async toggleMute() {
    const S = useStore();
    const c = S.sel?.type === 'clip' ? S.pd?.plan?.clips.find((x: any) => x.id === S.sel.id) : null;
    const snd = S.sel?.type === 'sound' ? S.pd?.plan?.sounds.find((x: any) => x.id === S.sel.id) : null;
    if (c) await op('set_clip_audio', { clip_id: c.id, muted: !c.muted });
    else if (snd) await op('update_sound', { sound_id: snd.id, muted: !snd.muted });
  },

  async addSoundAtPlayhead(name: string) {
    const S = useStore();
    const a = await ensureSfx(name);
    await op('add_sound', { asset_id: a.asset_id, start_ms: Math.round(Player.t) });
  },
};

import { op } from './utils';
import { Player } from './player';
import { select } from './timeline-ops';
import { apiUploadSfx } from './api';

async function ensureSfx(name: string) {
  const S = useStore();
  const a = await apiUploadSfx(S.pid, name);
  if (!S.project.assets.find((x: any) => x.asset_id === a.asset_id)) S.project.assets.push(a);
  return a;
}