/* Tests for the playback controller. */
import { describe, it, expect } from 'vitest';
import { Player } from './player';

describe('Player', () => {
  beforeEach(() => {
    Player.setDuration(0);
    Player.setTime(0);
    Player.setView('live');
  });

  it('toggles play/pause', () => {
    expect(Player.playing).toBe(false);
    Player.toggle();
    expect(Player.playing).toBe(true);
    Player.toggle();
    expect(Player.playing).toBe(false);
  });

  it('seeks and clamps to [0, duration]', () => {
    Player.setDuration(10000);
    Player.seek(3000);
    expect(Player.t).toBe(3000);
    Player.seek(-100);
    expect(Player.t).toBe(0);
    Player.seek(99999);
    expect(Player.t).toBe(10000);
  });

  it('exposes groups', () => {
    expect(Player.groups).toEqual([]);
    Player.setGroups([{ s: 0, e: 1000, words: [] }]);
    expect(Player.groups).toHaveLength(1);
  });

  it('switches view', () => {
    expect(Player.view).toBe('live');
    Player.setView('rendered');
    expect(Player.view).toBe('rendered');
    Player.setView('live');
    expect(Player.view).toBe('live');
  });
});
