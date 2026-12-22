/* Pinia store – single source of truth for the editor UI.
 * Mirrors the backend project/plan/analysis state and keeps UI-local UI state.
 */
import { defineStore } from 'pinia';
import { computed } from 'vue';
import {
  apiListProjects, apiCreateProject, apiGetProject, apiGetPlan,
  apiApplyOp, apiUndo, apiRedo, apiGenerate, apiRevise, apiRender,
  apiGetJob, apiGetProjectJobs, apiGetQA, apiGetVersions, apiRestoreVersion,
  apiGetBrand, apiSetBrand, apiGetTreatments, apiSetTreatment,
  apiUploadAsset, apiUploadSfx, apiGetWaveform, apiInstruct,
  apiGetIntent, apiDropRequirement, apiLock, apiRemoveLock,
  apiRunControl, apiTaskAction, apiGetRenders, apiGetRender, apiExportProject,
  apiGetWaveform,
  type RenderManifest,
} from './api';
import { bus } from './bus';

export const useStore = defineStore('cutcraft', {
  state: () => ({
    // Project / session
    pid: null as string | null,
    project: null as any,
    analysis: null as any,
    plan: null as any,
    system: null as any,
    sfx: [] as any[],
    briefDraft: '' as string,

    // Selection / scope
    sel: null as { type: 'clip' | 'sound' | 'bed' | 'overlay' | 'captions'; id: string } | null,

    // Job / repair
    job: null as any,
    log: [] as any[],
    tab: 'media' as 'media' | 'transcript' | 'story' | 'sounds' | 'ai',
    pps: 36,        // pixels per second for timeline
    snap: true,
    view: 'live' as 'live' | 'rendered',
    wave: {} as Record<string, any>,
    busyOps: 0,

    // UI flags
    ui: {
      drawerOpen: false as boolean,
      inspectorTab: 'inspector' as 'inspector' | 'direct' | 'queue',
      theme: 'dark' as 'dark' | 'light',
    },
  }),

  getters: {
    currentPlan: (state) => state.pd?.plan || null,
    currentProject: (state) => state.project,
    currentAssets: (state) => state.project?.assets || [],
    currentClips: (state) => state.pd?.plan?.clips || [],
    currentTranscripts: (state) => state.analysis?.transcripts || {},
    isBusy: (state) => !!state.job || state.busyOps > 0,
    selectedClip: (state) => {
      if (!state.sel || state.sel.type !== 'clip') return null;
      return state.pd?.plan?.clips.find((c: any) => c.id === state.sel.id) || null;
    },
    selectedSound: (state) => {
      if (!state.sel || state.sel.type !== 'sound') return null;
      return state.pd?.plan?.sounds.find((s: any) => s.id === state.sel.id) || null;
    },
    selectedOverlay: (state) => {
      if (!state.sel || state.sel.type !== 'overlay') return null;
      return state.pd?.plan?.overlays.find((o: any) => o.id === state.sel.id) || null;
    },
  },

  actions: {
    // ----- project lifecycle
    async listProjects() {
      this.projects = await apiListProjects();
    },
    async createProject(name: string) {
      const created = await apiCreateProject(name);
      this.pid = created.id;
      await this.loadProject();
      return created;
    },
    async loadProject(pid?: string) {
      if (pid) this.pid = pid;
      if (!this.pid) return;

      const [proj, analysis, plan] = await Promise.all([
        apiGetProject(this.pid!),
        (async () => {
          const res = await fetch(`${import.meta.env.VITE_API_BASE || '/api'}/projects/${this.pid}/analysis`);
          if (analysisRes.ok) {
            return analysisRes.json();
          }
          return {};
        })(),
        apiGetPlan(this.pid!),
      ]);

      this.project = proj;
      this.analysis = analysis;
      this.plan = plan;
      return { project: proj, analysis: this.analysis, plan: this.plan };
    },

    async applyOp(tool: string, params: any) {
      if (!this.pid) throw new Error('No project open');
      const result = await apiApplyOp(this.pid, tool, params);
      this.plan = result.plan;
      bus.emit('plan', { tool });
      return result;
    },
    async undo() {
      if (!this.pid) return;
      const result = await apiUndo(this.pid);
      this.plan = result.plan;
      bus.emit('plan', { undo: true });
    },
    async redo() {
      if (!this.pid) return;
      const result = await apiRedo(this.pid);
      this.plan = result.plan;
      bus.emit('plan', { redo: true });
    },

    async startGenerate(brief: string, targetDurationS?: number, aspect?: string) {
      if (!this.pid) return;
      const result = await apiGenerate(this.pid, { brief, target_duration_s: targetDurationS, aspect });
      return result;
    },

    async startRevise(feedback: string) {
      if (!this.pid) return;
      const result = await apiRevise(this.pid, { feedback });
      return result;
    },

    async startRender(kind: 'preview' | 'final' = 'preview', startMs?: number, endMs?: number) {
      if (!this.pid) return;
      const result = await apiRender(this.pid, { kind, start_ms: startMs, end_ms: endMs });
      return result;
    },

    async getJob(jid: string) {
      return apiGetJob(jid);
    },

    async getProjectJobs() {
      if (!this.pid) return [];
      return apiGetProjectJobs(this.pid);
    },

    async getQA() {
      if (!this.pid) return null;
      return apiGetQA(this.pid);
    },

    async getVersions() {
      if (!this.pid) return [];
      return apiGetVersions(this.pid);
    },

    async restoreVersion(rev: number) {
      if (!this.pid) return;
      const result = await apiRestoreVersion(this.pid, rev);
      await this.loadProject();
      return result;
    },

    // ----- brand / captions
    async getBrand() {
      if (!this.pid) return null;
      return apiGetBrand(this.pid);
    },
    async setBrand(body: any) {
      if (!this.pid) return;
      return apiSetBrand(this.pid, body);
    },
    async getTreatments() {
      if (!this.pid) return null;
      return apiGetTreatments(this.pid);
    },
    async setTreatment(body: any) {
      if (!this.pid) return null;
      return apiSetTreatment(this.pid, body);
    },

    // ----- assets
    async uploadAsset(file: File, role: 'footage' | 'music' | 'sfx' = 'footage') {
      if (!this.pid) throw new Error('No project open');
      const asset = await apiUploadAsset(this.pid, file, role);
      await this.loadProject();
      return asset;
    },
    async uploadSfx(name: string) {
      if (!this.pid) throw new Error('No project open');
      const asset = await apiUploadSfx(this.pid, name);
      await this.loadProject();
      return asset;
    },
    async getWaveform(aid: string) {
      if (!this.pid) return null;
      const w = await apiGetWaveform(this.pid, aid);
      this.wave[aid] = w;
      return w;
    },

    // ----- intent / instruct
    async instruct(text: string, tags: any[] = [], autonomy: string = 'auto') {
      if (!this.pid) throw new Error('No project open');
      const result = await apiInstruct(this.pid, { text, tags, autonomy });
      if (result.status === 'started') {
        this.tags = [];
        this.briefDraft = '';
      }
      return result;
    },

    async getIntent() {
      if (!this.pid) return null;
      return apiGetIntent(this.pid);
    },

    async dropRequirement(req_id: string) {
      if (!this.pid) return;
      return apiDropRequirement(this.pid, req_id);
    },

    // ----- locks
    async lock(scope: any, reason: string) {
      if (!this.pid) return;
      return apiLock(this.pid, scope, reason);
    },
    async unlock(lid: string) {
      if (!this.pid) return;
      return apiRemoveLock(this.pid, lid);
    },

    // ----- run control
    async runControl(rid: string, action: 'pause' | 'resume' | 'cancel') {
      return apiRunControl(rid, action);
    },
    async taskAction(rid: string, tid: string, action: 'skip' | 'retry' | 'approve' | 'reject' | 'revert') {
      return apiTaskAction(rid, tid, action);
    },

    // ----- renders
    async getRenders() {
      if (!this.pid) return [];
      return apiGetRenders(this.pid);
    },
    async getRender(rid: string) {
      if (!this.pid) return null;
      return apiGetRender(this.pid, rid);
    },

    async exportProject() {
      if (!this.pid) return;
      return apiExportProject(this.pid);
    },

    // ----- helpers
    setTab(tab: string) { this.tab = tab; },
    setPps(v: number) { this.pps = Math.max(6, Math.min(260, v)); },
    setSnap(v: boolean) { this.snap = v; },
    setView(v: 'live' | 'rendered') { this.view = v; },
    setSel(sel: { type: string; id: string } | null) { this.sel = sel; },
    setBusy(b: boolean) { this.busyOps = b ? this.busyOps + 1 : Math.max(0, this.busyOps - 1); },
    setBusyDelta(delta: number) { this.busyOps = Math.max(0, this.busyOps + delta); },
  },
});

export const useStoreWithOut = useStore;
