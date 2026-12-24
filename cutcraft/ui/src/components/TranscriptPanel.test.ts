/* Mount tests for TranscriptPanel.vue with the real API transcript shape:
 * analysis.transcripts is { [asset_id]: { words: [...] } }, not word arrays. */
import { describe, it, expect, beforeEach } from 'vitest';
import { mount } from '@vue/test-utils';
import TranscriptPanel from './TranscriptPanel.vue';
import { useStore } from '../store';
import { Player } from '../player';

const store = useStore();

beforeEach(() => {
  store.pid = 'p1';
  store.project = {
    id: 'p1',
    name: 'Test',
    assets: [{ asset_id: 'a1', original_filename: 'clip.mp4', role: 'footage', duration_ms: 8000, width: 640, height: 360 }],
    renders: [],
    jobs: [],
  };
  store.analysis = {
    transcripts: {
      a1: {
        asset_id: 'a1',
        language: 'en',
        model: 'test',
        is_placeholder: false,
        words: [
          { text: 'Hello', start_ms: 1000, end_ms: 1400, prob: 0.99, speaker: 'S1' },
          { text: 'world', start_ms: 1400, end_ms: 1800, prob: 0.4, speaker: 'S1' },
          { text: 'again', start_ms: 2000, end_ms: 2400, prob: 0.9, speaker: 'S2' },
        ],
      },
    },
  };
  store.pd = {
    project: null,
    plan: {
      clips: [{ id: 'c1', asset_id: 'a1', src_in_ms: 0, src_out_ms: 8000, speed: 1, role: 'body' }],
      sounds: [],
      overlays: [],
      locks: [],
    },
    history: { entries: [], cursor: 0 },
    checkpoints: [],
  };
  Player.setDuration(8000);
  Player.setTime(0);
});

it('renders words from the Transcript object shape', () => {
  const wrapper = mount(TranscriptPanel);
  expect(wrapper.text()).toContain('Hello');
  expect(wrapper.text()).toContain('world');
  expect(wrapper.findAll('.tword')).toHaveLength(3);
  wrapper.unmount();
});

it('clicking a word seeks the playhead to its timeline position', async () => {
  const wrapper = mount(TranscriptPanel);
  const words = wrapper.findAll('.tword');
  await words[1].trigger('click');
  expect(Player.t).toBe(1400);
  wrapper.unmount();
});

it('marks words outside placed clips as cut', () => {
  store.pd!.plan.clips[0].src_in_ms = 1500;
  const wrapper = mount(TranscriptPanel);
  const words = wrapper.findAll('.tword');
  expect(words[0].classes()).toContain('cut'); // 1000 < src_in 1500
  expect(words[2].classes()).not.toContain('cut');
  wrapper.unmount();
});
