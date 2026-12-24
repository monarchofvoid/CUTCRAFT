/* Tests for the Pinia store with the API layer mocked. */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { useStore } from './store';
import * as api from './api';

vi.mock('./api', () => ({
  apiListProjects: vi.fn(),
  apiCreateProject: vi.fn(),
  apiGetProject: vi.fn(),
  apiGetPlan: vi.fn(),
  apiApplyOp: vi.fn(),
  apiUndo: vi.fn(),
  apiRedo: vi.fn(),
  apiGenerate: vi.fn(),
  apiRevise: vi.fn(),
  apiRender: vi.fn(),
  apiGetJob: vi.fn(),
  apiGetProjectJobs: vi.fn(),
  apiGetQA: vi.fn(),
  apiGetVersions: vi.fn(),
  apiRestoreVersion: vi.fn(),
  apiGetBrand: vi.fn(),
  apiSetBrand: vi.fn(),
  apiGetTreatments: vi.fn(),
  apiSetTreatment: vi.fn(),
  apiUploadAsset: vi.fn(),
  apiUploadSfx: vi.fn(),
  apiGetWaveform: vi.fn(),
  apiInstruct: vi.fn(),
  apiGetIntent: vi.fn(),
  apiDropRequirement: vi.fn(),
  apiLock: vi.fn(),
  apiRemoveLock: vi.fn(),
  apiRunControl: vi.fn(),
  apiTaskAction: vi.fn(),
  apiRenameProject: vi.fn(),
  apiDuplicateProject: vi.fn(),
  apiDeleteProject: vi.fn(),
  apiImportProject: vi.fn(),
  apiAnalyze: vi.fn(),
  apiGetAnalysis: vi.fn(),
  apiGetProjectRuns: vi.fn(),
  apiGetRun: vi.fn(),
  apiGetRenders: vi.fn(),
  apiGetRender: vi.fn(),
  apiExportProject: vi.fn(),
}));

const S = useStore();

beforeEach(() => {
  S.pid = null;
  S.project = null;
  S.analysis = null;
  S.plan = null;
  S.pd = null;
  S.job = null;
  S.sel = null;
  S.tab = 'media';
  S.pps = 36;
  S.wave = {};
  vi.resetAllMocks();
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  (globalThis as any).fetch = vi.fn().mockResolvedValue(new Response('{}', { status: 200 }));
    vi.mocked(api.apiGetAnalysis).mockResolvedValue({});
});

describe('createProject', () => {
  it('sets pid and loads the project', async () => {
    vi.mocked(api.apiCreateProject).mockResolvedValue({ id: 'p1', name: 'Test' });
    vi.mocked(api.apiGetProject).mockResolvedValue({ id: 'p1', name: 'Test', assets: [], renders: [], jobs: [] });
    vi.mocked(api.apiGetPlan).mockResolvedValue({
      plan: { clips: [], sounds: [], overlays: [], locks: [] },
      history: [],
      checkpoints: [],
      tools: [],
      markers: [],
    });
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (globalThis as any).fetch = vi.fn().mockResolvedValue(new Response('{}', { status: 200 }));
    vi.mocked(api.apiGetAnalysis).mockResolvedValue({});

    await S.createProject('Test');

    expect(S.pid).toBe('p1');
    expect(S.project?.name).toBe('Test');
    expect(vi.mocked(api.apiGetPlan).mock.calls[0][0]).toBe('p1');
  });
});

describe('applyOp', () => {
  it('updates plan and emits bus event', async () => {
    S.pid = 'p1';
    S.plan = { clips: [] };
    S.pd = { project: null, plan: { clips: [] }, history: [], checkpoints: [] };
    vi.mocked(api.apiApplyOp).mockResolvedValue({ message: 'ok', warnings: [], plan: { clips: [{ id: 'c1' }] } });

    await S.applyOp('add_clip', { clip_id: 'c1' });

    expect(S.plan).toEqual({ clips: [{ id: 'c1' }] });
    // Regression: components read pd.plan — it must stay in sync or edits look lost until reload
    expect(S.pd?.plan).toEqual({ clips: [{ id: 'c1' }] });
    expect(vi.mocked(api.apiApplyOp).mock.calls[0]).toEqual(['p1', 'add_clip', { clip_id: 'c1' }]);
  });
});

describe('undo / redo', () => {
  it('reverts plan on undo', async () => {
    S.pid = 'p1';
    vi.mocked(api.apiUndo).mockResolvedValue({ plan: { clips: [] }, history: [], checkpoints: [] });
    await S.undo();
    expect(S.plan).toEqual({ clips: [] });
  });

  it('re-applies plan on redo', async () => {
    S.pid = 'p1';
    vi.mocked(api.apiRedo).mockResolvedValue({ plan: { clips: [{ id: 'c2' }] }, history: [], checkpoints: [] });
    await S.redo();
    expect(S.plan).toEqual({ clips: [{ id: 'c2' }] });
  });
});

describe('startRender', () => {
  it('calls apiRender with kind', async () => {
    S.pid = 'p1';
    vi.mocked(api.apiRender).mockResolvedValue({ job: { id: 'j1' } });
    const res = await S.startRender('preview');
    expect(res).toEqual({ job: { id: 'j1' } });
    expect(vi.mocked(api.apiRender).mock.calls[0]).toEqual(['p1', { kind: 'preview', platform: null, start_ms: undefined, end_ms: undefined }]);
  });
});

describe('trackJob', () => {
  it('polls to done, reloads the project and clears the active job', async () => {
    S.pid = 'p1';
    vi.mocked(api.apiGetJob)
      .mockResolvedValueOnce({ id: 'j1', status: 'running', stage: 'render', progress: 0.5 })
      .mockResolvedValueOnce({ id: 'j1', status: 'done', stage: 'done', progress: 1, kind: 'render', result: { render: { kind: 'final' } } });
    vi.mocked(api.apiGetProject).mockResolvedValue({ id: 'p1', name: 'T', assets: [], renders: [], jobs: [] });
    vi.mocked(api.apiGetPlan).mockResolvedValue({
      plan: { clips: [{ id: 'c9' }], sounds: [], overlays: [], locks: [] },
      history: [],
      checkpoints: [],
      tools: [],
      markers: [],
    });

    const j: any = await S.trackJob({ id: 'j1' });

    expect(j.status).toBe('done');
    expect(S.job).toBeNull();
    expect(S.pd?.plan?.clips?.[0]?.id).toBe('c9');
  });
});

describe('uploadSfx', () => {
  it('uploads an sfx asset by name', async () => {
    S.pid = 'p1';
    vi.mocked(api.apiUploadSfx).mockResolvedValue({ asset_id: 'a1', original_filename: 'ding.wav' });
    vi.mocked(api.apiGetPlan).mockResolvedValue({
      plan: { clips: [], sounds: [], overlays: [], locks: [] },
      history: [],
      checkpoints: [],
      tools: [],
      markers: [],
    });
    const asset = await S.uploadSfx('ding');
    expect(asset.asset_id).toBe('a1');
    expect(vi.mocked(api.apiUploadSfx).mock.calls[0]).toEqual(['p1', 'ding']);
  });
});

describe('getters', () => {
  it('selectedClip returns the matching clip', () => {
    S.pd = {
      project: null,
      plan: { clips: [{ id: 'c1', role: 'dialogue' }] },
      history: { entries: [], cursor: 0 },
      checkpoints: [],
    };
    S.sel = { type: 'clip', id: 'c1' };
    expect(S.selectedClip?.id).toBe('c1');
    expect(S.selectedClip?.role).toBe('dialogue');
  });

  it('selectedClip returns null when nothing selected', () => {
    S.sel = null;
    expect(S.selectedClip).toBeNull();
  });

  it('isBusy is true when a job is running', () => {
    S.job = { id: 'j1', status: 'render' };
    expect(S.isBusy).toBe(true);
    S.job = null;
    expect(S.isBusy).toBe(false);
  });
});
