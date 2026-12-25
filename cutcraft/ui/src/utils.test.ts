/* Tests for shared UI utilities. */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { fmtT, snapMs, layoutPlan, clipLen, xOf, msOf, esc, clamp, dbToLin, frameTiles, jobStageSteps } from './utils';
import { useStore } from './store';
import { Player } from './player';

// Reset store state before each test so utils reads are deterministic.
const S = useStore();

beforeEach(() => {
  S.pps = 36;
  S.snap = true;
  S.pd = {
    project: null,
    plan: { clips: [], sounds: [], overlays: [], locks: [] },
    history: { entries: [], cursor: 0 },
    checkpoints: [],
  };
  Player.setDuration(0);
});

describe('fmtT', () => {
  it('formats 0 as 00:00.0', () => {
    expect(fmtT(0)).toBe('00:00.0');
  });
  it('formats seconds with decimals', () => {
    expect(fmtT(1500, 1)).toBe('00:01.5');
    expect(fmtT(65000, 0)).toBe('01:05');
  });
});

describe('xOf / msOf', () => {
  it('converts ms to pixels and back', () => {
    expect(xOf(1000)).toBe(36);
    expect(msOf(36)).toBe(1000);
  });
  it('scales with pps', () => {
    S.pps = 100;
    expect(xOf(1000)).toBe(100);
    expect(msOf(100)).toBe(1000);
  });
});

describe('clipLen', () => {
  it('returns duration divided by speed, min 1', () => {
    expect(clipLen({ src_in_ms: 0, src_out_ms: 1000, speed: 1 })).toBe(1000);
    expect(clipLen({ src_in_ms: 0, src_out_ms: 2000, speed: 2 })).toBe(1000);
    expect(clipLen({ src_in_ms: 0, src_out_ms: 500, speed: 4 })).toBe(125);
    expect(clipLen({ src_in_ms: 0, src_out_ms: 10, speed: 100 })).toBe(1);
  });
});

describe('layoutPlan', () => {
  it('places clips back-to-back starting at 0', () => {
    S.pd = {
      project: null,
      plan: {
        clips: [
          { id: 'c1', src_in_ms: 0, src_out_ms: 1000, speed: 1, transition_in: { kind: 'cut', duration_ms: 0 } },
          { id: 'c2', src_in_ms: 1000, src_out_ms: 2000, speed: 1, transition_in: { kind: 'cut', duration_ms: 0 } },
        ],
        sounds: [],
        overlays: [],
        locks: [],
      },
      history: { entries: [], cursor: 0 },
      checkpoints: [],
    };
    const placed = layoutPlan(S.pd.plan);
    expect(placed).toHaveLength(2);
    expect(placed[0].start).toBe(0);
    expect(placed[0].end).toBe(1000);
    expect(placed[1].start).toBe(1000);
    expect(placed[1].end).toBe(2000);
  });
  it('applies transition overlap', () => {
    S.pd = {
      project: null,
      plan: {
        clips: [
          { id: 'c1', src_in_ms: 0, src_out_ms: 1000, speed: 1, transition_in: { kind: 'cut', duration_ms: 0 } },
          { id: 'c2', src_in_ms: 0, src_out_ms: 1000, speed: 1, transition_in: { kind: 'dissolve', duration_ms: 400 } },
        ],
        sounds: [],
        overlays: [],
        locks: [],
      },
      history: { entries: [], cursor: 0 },
      checkpoints: [],
    };
    const placed = layoutPlan(S.pd.plan);
    // overlap = min(400, floor(min(1000,1000)/2)) = 400; start = 1000 - 400 = 600
    expect(placed[1].start).toBe(600);
    expect(placed[1].ov).toBe(400);
  });
});

describe('esc', () => {
  it('escapes HTML entities', () => {
    expect(esc('<script>')).toBe('&lt;script&gt;');
    expect(esc('a&b')).toBe('a&amp;b');
    expect(esc('"x"')).toBe('&quot;x&quot;');
  });
});

describe('clamp / dbToLin', () => {
  it('clamps values', () => {
    expect(clamp(-5, 0, 10)).toBe(0);
    expect(clamp(15, 0, 10)).toBe(10);
    expect(clamp(5, 0, 10)).toBe(5);
  });
  it('converts dB to linear', () => {
    expect(dbToLin(0)).toBeCloseTo(1);
    expect(dbToLin(20)).toBeCloseTo(10);
    expect(dbToLin(-20)).toBeCloseTo(0.1);
  });
});

describe('snapMs', () => {
  it('returns ms unchanged when snap is off', () => {
    S.snap = false;
    expect(snapMs(1234)).toBe(1234);
  });
  it('snaps to nearest sound edge point', () => {
    S.pd!.plan.sounds = [
      { id: 's1', start_ms: 900, duration_ms: 100, src_in_ms: 0 },
    ];
    Player.setDuration(2000);
    Player.setTime(0);
    // 975 is 25ms from 1000, 75ms from 900 → snaps to 1000
    expect(snapMs(975)).toBe(1000);
  });
});

describe('marksToTags', () => {
  it('converts grease-pencil marks to ScopeRef tags and drops invalid ones', async () => {
    const { marksToTags } = await import('./utils');
    expect(marksToTags([
      { kind: 'time_range', start_ms: 12000.4, end_ms: 19000.6 },
      { kind: 'clip', clip_id: 'c1' },
      { kind: 'element', element_type: 'sound', element_id: 's1' },
      { kind: 'track', track: 'captions' },
      { kind: 'clip' },
      { kind: 'nonsense' },
    ])).toEqual([
      { kind: 'time_range', start_ms: 12000, end_ms: 19001 },
      { kind: 'clip', clip_ids: ['c1'] },
      { kind: 'element', element_type: 'sound', element_id: 's1' },
      { kind: 'track', track: 'captions' },
    ]);
    expect(marksToTags([])).toEqual([]);
  });
});

describe('wordTimelineRange', () => {
  it('maps a word range through speed and clamps to clip bounds', async () => {
    const { wordTimelineRange } = await import('./utils');
    const placed = [{ clip: { asset_id: 'a1', src_in_ms: 1000, src_out_ms: 5000, speed: 2 }, i: 0, start: 2000, end: 4000, ov: 0 }];
    expect(wordTimelineRange(placed, 'a1', 2000, 3000)).toEqual({ s: 2500, e: 3000 });
    expect(wordTimelineRange(placed, 'a1', 4500, 9000)).toEqual({ s: 3750, e: 4000 });
    expect(wordTimelineRange(placed, 'a1', 9000, 9500)).toBeNull();
  });
});

describe('captionGroupsFor', () => {
  it('groups words by max_words and gaps, mapped through speed', async () => {
    const { captionGroupsFor } = await import('./utils');
    const placed = [{ clip: { asset_id: 'a1', src_in_ms: 1000, src_out_ms: 6000, speed: 2 }, i: 0, start: 0, end: 2500, ov: 0 }];
    const transcripts = { a1: { words: [
      { text: 'one', start_ms: 1000, end_ms: 1400 },
      { text: 'two', start_ms: 1400, end_ms: 1800 },
      { text: 'three', start_ms: 1800, end_ms: 2200 },
      { text: 'four', start_ms: 3000, end_ms: 3400 },
    ] } };
    const groups = captionGroupsFor(placed, transcripts, 2);
    expect(groups).toHaveLength(2);
    expect(groups[0].words.map((w: any) => w.text)).toEqual(['one', 'two']);
    expect(groups[0].s).toBe(0);
    expect(groups[0].e).toBe(400); // (1800-1000)/2
    // 'four' is 400ms after 'three' on the timeline (<=450ms), so it joins group 2
    expect(groups[1].words.map((w: any) => w.text)).toEqual(['three', 'four']);
    expect(groups[1].e).toBe(1200); // (3400-1000)/2
  });
});

describe('frameTiles', () => {
  it('tiles a short clip every second from src_in', () => {
    const { stepSec, timesMs } = frameTiles({ src_in_ms: 2000, src_out_ms: 6500 });
    expect(stepSec).toBe(1);
    expect(timesMs).toEqual([2000, 3000, 4000, 5000, 6000]);
  });
  it('widens the step on long clips and caps the tile count', () => {
    const { stepSec, timesMs } = frameTiles({ src_in_ms: 0, src_out_ms: 600_000 });
    expect(stepSec).toBe(15);
    expect(timesMs.length).toBe(40);
    expect(timesMs[timesMs.length - 1]).toBe(585_000);
  });
  it('handles empty/invalid ranges', () => {
    expect(frameTiles({ src_in_ms: 5000, src_out_ms: 5000 }).timesMs).toEqual([]);
    expect(frameTiles(null).timesMs).toEqual([]);
  });
});

describe('jobStageSteps', () => {
  it('maps analyze stages to friendly steps with done/current', () => {
    const steps = jobStageSteps('analyze', 'colour');
    expect(steps.map((s) => s.label)).toEqual(['Intake', 'Transcript', 'Scenes', 'Colour & speakers', 'Candidates']);
    expect(steps.map((s) => s.state)).toEqual(['done', 'done', 'done', 'on', 'todo']);
  });
  it('maps render qc stage', () => {
    expect(jobStageSteps('render', 'qc').map((s) => s.state)).toEqual(['done', 'on']);
  });
  it('unknown kind or unrecognised stage yields no false progress', () => {
    expect(jobStageSteps('mystery', 'whatever')).toEqual([]);
    expect(jobStageSteps('analyze', 'zzz').every((s) => s.state === 'todo')).toBe(true);
  });
});

describe('wordTimelineMs', () => {
  const placed = [
    { clip: { asset_id: 'a1', src_in_ms: 1000, src_out_ms: 5000, speed: 2 }, i: 0, start: 2000, end: 4000, ov: 0 },
    { clip: { asset_id: 'a1', src_in_ms: 6000, src_out_ms: 8000, speed: 1 }, i: 1, start: 4000, end: 6000, ov: 0 },
  ];
  it('maps source time through speed', async () => {
    const { wordTimelineMs } = await import('./utils');
    expect(wordTimelineMs(placed, 'a1', 3000)).toBe(3000); // 2000 + (3000-1000)/2
    expect(wordTimelineMs(placed, 'a1', 7000)).toBe(5000); // second clip 1x
  });
  it('returns null outside any placed clip', async () => {
    const { wordTimelineMs } = await import('./utils');
    expect(wordTimelineMs(placed, 'a1', 500)).toBeNull();
    expect(wordTimelineMs(placed, 'other', 3000)).toBeNull();
  });
});
