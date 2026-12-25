/* Pinia store – single source of truth for the editor UI.
 * Mirrors the backend project/plan/analysis state and keeps UI-local UI state.
 */
import { defineStore } from 'pinia';
import { computed } from 'vue';
import {
  apiListProjects, apiCreateProject, apiGetProject, apiGetPlan,
  apiApplyOp, apiUndo, apiRedo, apiGenerate, apiRevise, apiRender,
  apiGetJob, apiCancelJob, apiGetProjectJobs, apiGetQA, apiGetVersions, apiRestoreVersion,
  apiGetBrand, apiSetBrand, apiGetTreatments, apiSetTreatment,
  apiUploadAsset, apiUploadSfx, apiGetWaveform, apiInstruct,
  apiGetIntent, apiDropRequirement, apiLock, apiRemoveLock,
  apiRunControl, apiTaskAction, apiGetRenders, apiGetRender, apiExportProject,
  apiRenameProject, apiDuplicateProject, apiDeleteProject, apiImportProject, apiAnalyze, apiGetAnalysis,
  apiGetProjectRuns, apiGetRun,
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
    projects: [] as any[],
    pd: null as { project: any; plan: any; history: { entries: any[]; cursor: number } | any[]; checkpoints: any[] } | null,
    system: null as any,
    sfx: [] as any[],
    briefDraft: '' as string,

    // Selection / scope
    sel: null as { type: 'clip' | 'sound' | 'bed' | 'overlay' | 'captions'; id: string } | null,
    // Grease-pencil marks (UI-only until sent as instruct tags)
    marks: [] as any[],

    // Job / repair
    job: null as any,
    loadingProject: false as boolean,
    log: [] as any[],
    tab: 'media' as 'media' | 'transcript' | 'story' | 'sounds',
    pps: 36,        // pixels per second for timeline
    snap: true,
    view: 'live' as 'live' | 'rendered',
    wave: {} as Record<string, any>,
    busyOps: 0,

    // UI flags
    ui: {
      drawerOpen: false as boolean,
      inspectorTab: 'inspector' as 'inspector' | 'direct' | 'queue' | 'treatment' | 'versions',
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
      const sel = state.sel;
      if (!sel || sel.type !== 'clip') return null;
      return state.pd?.plan?.clips.find((c: any) => c.id === sel.id) || null;
    },
    selectedSound: (state) => {
      const sel = state.sel;
      if (!sel || sel.type !== 'sound') return null;
      return state.pd?.plan?.sounds.find((s: any) => s.id === sel.id) || null;
    },
    selectedOverlay: (state) => {
      const sel = state.sel;
      if (!sel || sel.type !== 'overlay') return null;
      return state.pd?.plan?.overlays.find((o: any) => o.id === sel.id) || null;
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
    async renameProject(name: string, id?: string) {
      const target = id || this.pid;
      if (!target) return null;
      const p: any = await apiRenameProject(target, name);
      if (p && target === this.pid) this.project = { ...this.project, ...p };
      await this.listProjects().catch(() => { /* list refresh is best-effort in the editor */ });
      return p;
    },
    async duplicateProject(id: string, name?: string | null) {
      const s: any = await apiDuplicateProject(id, name);
      await this.listProjects();
      return s;
    },
    async deleteProject(id: string) {
      const r: any = await apiDeleteProject(id);
      await this.listProjects();
      if (this.pid === id) {
        this.pid = null;
        this.project = null;
        this.pd = null;
        this.plan = null;
      }
      return r;
    },
    async importProjectFile(file: File) {
      const s: any = await apiImportProject(file);
      await this.listProjects();
      return s;
    },
    async startAnalyze(force = false) {
      if (!this.pid) return null;
      return apiAnalyze(this.pid, force);
    },
    async loadProject(pid?: string) {
      const switching = !!pid && pid !== this.pid;
      if (pid) this.pid = pid;
      if (!this.pid) return;
      const forPid = this.pid;
      if (switching || !this.pd) this.loadingProject = true;
      try {
        const [proj, analysis, plan] = await Promise.all([
          apiGetProject(this.pid!),
          apiGetAnalysis(this.pid!),
          apiGetPlan(this.pid!),
        ]);
        if (this.pid !== forPid) return; // navigated away mid-load
        this.project = proj;
        this.analysis = analysis;
        this.plan = plan.plan || plan;
        this.pd = { project: proj, plan: this.plan, history: plan.history || [], checkpoints: plan.checkpoints || [] };
        return { project: proj, analysis: this.analysis, plan: this.plan };
      } finally {
        if (this.pid === forPid) this.loadingProject = false;
      }
    },

    // Components read the plan through `pd` (plan-data bundle); keep it in sync
    // with `plan` after every mutation or the UI shows stale state until reload.
    _syncPlan(result: any) {
      this.plan = result.plan;
      if (this.pd) {
        this.pd = {
          ...this.pd,
          plan: result.plan,
          history: result.history || this.pd.history,
          checkpoints: result.checkpoints || this.pd.checkpoints,
        };
      }
    },
    async applyOp(tool: string, params: any) {
      if (!this.pid) throw new Error('No project open');
      const result = await apiApplyOp(this.pid, tool, params);
      this._syncPlan(result);
      bus.emit('plan', { tool });
      return result;
    },
    async undo() {
      if (!this.pid) return;
      const result = await apiUndo(this.pid);
      this._syncPlan(result);
      bus.emit('plan', { undo: true });
    },
    async redo() {
      if (!this.pid) return;
      const result = await apiRedo(this.pid);
      this._syncPlan(result);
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

    async startRender(kind: 'preview' | 'final' = 'preview', startMs?: number, endMs?: number, platform?: string | null) {
      if (!this.pid) return;
      const result = await apiRender(this.pid, { kind, platform: platform ?? null, start_ms: startMs, end_ms: endMs });
      return result;
    },

    async getJob(jid: string) {
      return apiGetJob(jid);
    },

    // Poll a job to a terminal state (retrying transient failures), then reload
    // the project so renders/analysis updates are visible. Used by render,
    // analyze, generate and revise alike.
    async trackJob(job: { id: string } | string) {
      const jid = typeof job === 'string' ? job : job?.id;
      const pid = this.pid;
      if (!pid || !jid) return null;
      this.job = { id: jid, status: 'queued', progress: 0, stage: '', message: '' };
      let failures = 0;
      while (this.pid === pid) {
        try {
          const j: any = await apiGetJob(jid);
          failures = 0;
          this.job = j;
          if (['done', 'completed', 'failed', 'interrupted', 'cancelled'].includes(j.status)) {
            this.job = null;
            await this.loadProject();
            return j;
          }
        } catch (e) {
          if (++failures >= 5) {
            this.job = null;
            throw e;
          }
        }
        await new Promise((r) => setTimeout(r, 800 * Math.max(1, failures)));
      }
      return null;
    },

    async getProjectJobs() {
      if (!this.pid) return [];
      return apiGetProjectJobs(this.pid);
    },

    async getProjectRuns() {
      if (!this.pid) return [];
      return apiGetProjectRuns(this.pid);
    },

    async getRun(rid: string) {
      return apiGetRun(rid);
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
    async uploadAsset(file: File, role: 'footage' | 'music' | 'sfx' = 'footage', onProgress?: (frac: number) => void) {
      if (!this.pid) throw new Error('No project open');
      const asset = await apiUploadAsset(this.pid, file, role, onProgress);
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
    // Instruct is async (#11): the endpoint enqueues a worker job and returns its
    // id; intent interpretation (LLM) runs there with progress + cancel. The
    // job's result carries the director's {status, run_id, intent, ...} payload.
    async instruct(text: string, tags: any[] = [], autonomy: 'auto' | 'review_after' | 'review_before' = 'auto', intentId?: string, answers?: Record<string, string>) {
      if (!this.pid) throw new Error('No project open');
      const submitted: any = await apiInstruct(this.pid, { text, tags, autonomy, intent_id: intentId, answers });
      const jobId = typeof submitted?.job === 'string' ? submitted.job : submitted?.job?.id;
      if (!jobId) return submitted; // older backend shape: result inline
      const job: any = await this.trackJob({ id: jobId });
      if (!job) throw new Error('Instruction was interrupted (project changed)');
      if (job.status === 'cancelled') throw new Error('Instruction cancelled');
      if (job.status !== 'done' && job.status !== 'completed') {
        throw new Error(job.message || 'Instruction failed');
      }
      const result = job.result || {};
      if (result.status === 'started') {
        this.briefDraft = '';
      }
      return result;
    },

    async cancelJob(jid: string) {
      if (!jid) return;
      return apiCancelJob(jid);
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
    setTab(tab: 'media' | 'transcript' | 'story' | 'sounds') { this.tab = tab; },
    setPps(v: number) { this.pps = Math.max(6, Math.min(260, v)); },
    setSnap(v: boolean) { this.snap = v; },
    setView(v: 'live' | 'rendered') { this.view = v; },
    setSel(sel: { type: 'clip' | 'sound' | 'bed' | 'overlay' | 'captions'; id: string } | null) { this.sel = sel; },
    addMark(mark: any) {
      const id = mark.id || `mark-${Date.now()}-${this.marks.length}`;
      this.marks = [...this.marks, { ...mark, id }];
      return id;
    },
    removeMark(id: string) { this.marks = this.marks.filter((m: any) => m.id !== id); },
    clearMarks() { this.marks = []; },
    setBusy(b: boolean) { this.busyOps = b ? this.busyOps + 1 : Math.max(0, this.busyOps - 1); },
    setBusyDelta(delta: number) { this.busyOps = Math.max(0, this.busyOps + delta); },
  },
});

export const useStoreWithOut = useStore;
