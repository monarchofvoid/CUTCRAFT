/* Typed API client for CutCraft backend.
 * Mirrors the FastAPI endpoints in cutcraft/api/app.py.
 * Every call goes through `apiRequest` which adds auth headers,
 * handles errors, and returns typed responses.
 */

export const API_BASE = import.meta.env.VITE_API_BASE || '/api';
const API_VERSION_HEAD = 'X-CutCraft-Version';

interface ApiError extends Error {
  status?: number;
  detail?: any;
}

async function apiRequest<T = any>(
  path: string,
  opts: RequestInit & { json?: any; timeout?: number } = {}
): Promise<T> {
  const headers: Record<string, string> = {
    'Accept': 'application/json',
    ...((opts.headers as Record<string, string>) || {}),
  };

  let body: BodyInit | undefined;
  if (opts.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.json);
  } else if (opts.body) {
    body = opts.body;
  }

  let timeoutId: ReturnType<typeof setTimeout> | undefined;

  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...opts,
      headers,
      body,
    });
    clearTimeout?.(timeoutId);

    if (!res.ok) {
      let detail: any = res.statusText;
      try {
        const d = await res.json();
        detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail);
      } catch { /* keep statusText */ }
      const err = new Error(detail) as ApiError;
      err.status = res.status;
      err.detail = detail;
      throw err;
    }

    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return res.json() as Promise<T>;
    if (ct.includes('text/')) return res.text() as Promise<T>;
    return res as unknown as T;
  } catch (e) {
    clearTimeout?.(timeoutId);
    if (e instanceof Error && e.name === 'AbortError') {
      const err = new Error('Request timed out') as ApiError;
      err.status = 408;
      throw err;
    }
    throw e;
  }
}

// ------------------------------------------------------------------ typed request wrappers

export async function apiSystem() {
  return apiRequest<{
    version: string;
    runtime: string;
    ffmpeg: string | null;
    gpu: string[] | null;
    asr: string;
    llm: string;
    llm_is_mock: boolean;
    token_required: boolean;
    home: string;
    import_dirs: string[];
  }>('/system');
}

export async function apiListProjects() {
  return apiRequest<Array<{
    id: string;
    name: string;
    assets: any[];
    renders: any[];
    jobs: any[];
  }>>('/projects');
}

export async function apiCreateProject(name: string) {
  return apiRequest<{ id: string; name: string }>('/projects', {
    method: 'POST',
    json: { name },
  });
}

export async function apiRenameProject(pid: string, name: string) {
  return apiRequest<any>(`/projects/${pid}`, { method: 'PATCH', json: { name } });
}

export async function apiDuplicateProject(pid: string, name?: string | null) {
  return apiRequest<any>(`/projects/${pid}/duplicate`, { method: 'POST', json: { name: name ?? null } });
}

export async function apiDeleteProject(pid: string) {
  return apiRequest<any>(`/projects/${pid}?confirm=${encodeURIComponent(pid)}`, { method: 'DELETE' });
}

export async function apiImportProject(file: File) {
  const fd = new FormData();
  fd.append('file', file);
  return apiRequest<any>('/projects/import', { method: 'POST', body: fd });
}

export async function apiAnalyze(pid: string, force = false) {
  return apiRequest<{ job: any }>(`/projects/${pid}/analyze?force=${force ? 'true' : 'false'}`, { method: 'POST' });
}

export async function apiGetProject(pid: string) {
  return apiRequest<{
    id: string;
    name: string;
    assets: any[];
    renders: any[];
    jobs: any[];
  }>(`/projects/${pid}`);
}

export async function apiGetAnalysis(pid: string) {
  try {
    return await apiRequest<any>(`/projects/${pid}/analysis`);
  } catch {
    return {};
  }
}

export async function apiGetPlan(pid: string) {
  return apiRequest<{
    plan: any;
    history: any[];
    checkpoints: any[];
    tools: any[];
    markers: any[];
  }>(`/projects/${pid}/plan`);
}

export async function apiApplyOp(pid: string, tool: string, params: any) {
  return apiRequest<{ message: string; warnings: string[]; plan: any }>(
    `/projects/${pid}/ops`,
    { method: 'POST', json: { tool, params } }
  );
}

export async function apiUndo(pid: string) {
  return apiRequest<{ plan: any; history: any[]; checkpoints: any[] }>(
    `/projects/${pid}/undo`,
    { method: 'POST' }
  );
}

export async function apiRedo(pid: string) {
  return apiRequest<{ plan: any; history: any[]; checkpoints: any[] }>(
    `/projects/${pid}/redo`,
    { method: 'POST' }
  );
}

export async function apiGenerate(pid: string, body: { brief: string; target_duration_s?: number; aspect?: string }) {
  return apiRequest<{ job: any }>(`/projects/${pid}/generate`, {
    method: 'POST',
    json: body,
  });
}

export async function apiRevise(pid: string, body: { feedback: string }) {
  return apiRequest<{ job: any }>(`/projects/${pid}/revise`, {
    method: 'POST',
    json: body,
  });
}

export async function apiRender(pid: string, body: { kind: 'preview' | 'final'; platform?: string | null; start_ms?: number; end_ms?: number }) {
  return apiRequest<{ job: any }>(`/projects/${pid}/render`, {
    method: 'POST',
    json: body,
  });
}

export async function apiGetJob(jid: string) {
  return apiRequest<{ id: string; status: string; [key: string]: any }>(`/jobs/${jid}`);
}

export async function apiCancelJob(jid: string) {
  return apiRequest<any>(`/jobs/${jid}/cancel`, { method: 'POST' });
}

export async function apiGetProjectJobs(pid: string) {
  return apiRequest<Array<{ id: string; status: string; template?: string; autonomy?: string; verdict?: string; created?: string; updated?: string; base_revision?: number; result_revision?: number }>>(
    `/projects/${pid}/jobs`
  );
}

export async function apiGetQA(pid: string) {
  return apiRequest<any>(`/projects/${pid}/qa`);
}

export async function apiGetVersions(pid: string) {
  return apiRequest<Array<{
    id: string;
    rev: number;
    label: string;
    actor: string;
    agent?: string;
    duration_ms: number;
    clips: number;
    qa?: any;
    current: boolean;
  }>>(`/projects/${pid}/versions`);
}

export async function apiRestoreVersion(pid: string, rev: number) {
  return apiRequest<{ revision: number; restored_from: number }>(
    `/projects/${pid}/versions/${rev}/restore`,
    { method: 'POST' }
  );
}

export async function apiGetBrand(pid: string) {
  return apiRequest<{
    name: string;
    font: string;
    primary: string;
    secondary: string;
    title_size: number;
    lower_third_size: number;
    logo_asset_id?: string | null;
    sticker_asset_id?: string | null;
    end_card_asset_id?: string | null;
  }>(`/projects/${pid}/brand`);
}

export async function apiSetBrand(pid: string, body: any) {
  return apiRequest<any>(`/projects/${pid}/brand`, {
    method: 'PUT',
    json: body,
  });
}

export async function apiGetTreatments(pid: string) {
  return apiRequest<any>(`/projects/${pid}/treatment`);
}

export async function apiSetTreatment(pid: string, body: any) {
  return apiRequest<any>(`/projects/${pid}/treatment`, {
    method: 'PUT',
    json: body,
  });
}

export function apiUploadAsset(
  pid: string,
  file: File,
  role: 'footage' | 'music' | 'sfx' = 'footage',
  onProgress?: (frac: number) => void,
): Promise<any> {
  // XHR (not fetch): uploads can be hundreds of MB and fetch cannot report
  // progress — a blind spinner reads as a hang (#18).
  const fd = new FormData();
  fd.append('file', file);
  const url = `${API_BASE}/projects/${pid}/assets?role=${encodeURIComponent(role)}`;
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    xhr.setRequestHeader('Accept', 'application/json');
    if (onProgress) {
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && e.total > 0) onProgress(e.loaded / e.total);
      };
    }
    xhr.onload = () => {
      let data: any = null;
      try { data = xhr.responseText ? JSON.parse(xhr.responseText) : null; } catch { /* non-JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data);
      } else {
        const detail = typeof data?.detail === 'string' ? data.detail : data?.detail ? JSON.stringify(data.detail) : xhr.statusText;
        const err = new Error(detail) as ApiError;
        err.status = xhr.status;
        err.detail = detail;
        reject(err);
      }
    };
    xhr.onerror = () => reject(new Error('Upload failed (network error)'));
    xhr.onabort = () => reject(new Error('Upload aborted'));
    xhr.send(fd);
  });
}

export async function apiUploadSfx(pid: string, name: string) {
  return apiRequest<any>(`/projects/${pid}/sfx`, {
    method: 'POST',
    json: { name },
  });
}

/** Filmstrip tile URL: one cached JPEG frame at source time tMs (server caches per second/width). */
export function apiFrameUrl(pid: string, aid: string, tMs: number, w = 160) {
  return `${API_BASE}/projects/${pid}/assets/${aid}/frame?t_ms=${Math.max(0, Math.round(tMs))}&w=${w}`;
}

export async function apiGetWaveform(pid: string, aid: string) {
  return apiRequest<{ step_ms: number; peaks: number[] }>(`/projects/${pid}/waveform/${aid}`);
}

export async function apiInstruct(pid: string, body: {
  text: string;
  tags: any[];
  autonomy?: 'auto' | 'review_after' | 'review_before';
  intent_id?: string;
  answers?: Record<string, string>;
  render_kind?: 'preview' | 'final';
}) {
  return apiRequest<any>(`/projects/${pid}/instruct`, {
    method: 'POST',
    json: body,
  });
}

export async function apiGetIntent(pid: string) {
  return apiRequest<{
    intent: any;
    ledger: any[];
  }>(`/projects/${pid}/intent`);
}

export async function apiDropRequirement(pid: string, req_id: string) {
  return apiRequest<{ removed: string }>(
    `/projects/${pid}/ledger/${encodeURIComponent(req_id)}`,
    { method: 'DELETE' }
  );
}

export async function apiLock(pid: string, scope: any, reason: string) {
  return apiRequest<any>(`/projects/${pid}/locks`, {
    method: 'POST',
    json: { scope, reason },
  });
}

export async function apiRemoveLock(pid: string, lid: string) {
  return apiRequest<any>(`/projects/${pid}/locks/${lid}`, {
    method: 'DELETE',
  });
}

export async function apiGetProjectRuns(pid: string) {
  return apiRequest<any[]>(`/projects/${pid}/runs`);
}

export async function apiGetRun(rid: string) {
  return apiRequest<any>(`/runs/${rid}`);
}

export async function apiRunControl(rid: string, action: 'pause' | 'resume' | 'cancel') {
  return apiRequest<{ ok: boolean; result?: any }>(
    `/runs/${rid}/${action}`,
    { method: 'POST' }
  );
}

export async function apiTaskAction(rid: string, tid: string, action: 'skip' | 'retry' | 'approve' | 'reject' | 'revert') {
  return apiRequest<{ ok: boolean; result?: any }>(
    `/runs/${rid}/tasks/${tid}/${action}`,
    { method: 'POST' }
  );
}

export interface RenderManifest {
  render_id: string;
  provider: string;
  project_id: string;
  plan_revision: number;
  fps: number;
  width: number;
  height: number;
  duration_ms: number;
  segments: Array<{
    clip_id: string;
    asset_id: string;
    role: string;
    src_in_ms: number;
    src_out_ms: number;
    source_ms: number;
    speed: number;
    tl_start_ms: number;
    tl_end_ms: number;
  }>;
  transitions_flattened: Array<{
    clip_id: string;
    kind: string;
    duration_ms: number;
  }>;
  omitted: string[];
  formats: Record<string, { path: string; sha256: string }>;
  report_path: string;
  error?: string;
}

export async function apiExportTimeline(pid: string, manifest: any) {
  return apiRequest<RenderManifest>(`/projects/${pid}/render`, {
    method: 'POST',
    json: manifest,
  });
}

export async function apiGetRender(pid: string, rid: string) {
  return apiRequest<RenderManifest>(`/projects/${pid}/renders/${rid}`);
}

export async function apiGetRenders(pid: string) {
  return apiRequest<Array<{
    id: string;
    status: string;
    template?: string;
    autonomy?: string;
    verdict?: string;
    created?: string;
    updated?: string;
    base_revision?: number;
    result_revision?: number;
  }>>(`/projects/${pid}/renders`);
}

export async function apiEventsStream(rid: string, after: number = 0) {
  const res = await fetch(`${API_BASE}/runs/${rid}/events?after=${after}`, {
    headers: { Accept: 'text/event-stream' },
  });
  if (!res.ok) throw new Error(`SSE failed: ${res.status}`);
  return res.body;
}

export interface Waveform {
  step_ms: number;
  peaks: number[];
}

export async function apiExportProject(pid: string) {
  return apiRequest<{ render_id: string }>(`/projects/${pid}/bundle`, {
    method: 'GET',
  });
}
