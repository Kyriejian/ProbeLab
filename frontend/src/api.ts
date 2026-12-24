import type {
  ArrayInfoResponse,
  BrainstormDirection,
  BrainstormLens,
  BrainstormSession,
  CliAgentPublic,
  ConfigPatchPayload,
  ConversationItem,
  CouncilState,
  DayTestStatus,
  ExplorationBranch,
  ExplorationChangePayload,
  ExplorationSpace,
  HealthResponse,
  ImageJob,
  ImageTemplate,
  MessageItem,
  MetaResponse,
  PptxPreviewData,
  PrivacyAuditEntry,
  PrivacyMode,
  PrivacyPreviewResult,
  PrivacySettings,
  ProjectItem,
  PublicConfig,
  SeedSampleItem,
  SkillImportPreview,
  SkillItem,
  SuggestedSkillDir,
  VenueItem,
  VolumeDataResponse,
  WatchScheduleConfig,
  WatchStatus,
  WorkspaceFileContent,
  WorkspaceFileItem,
} from './types';

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    const txt = await resp.text();
    try {
      const data = JSON.parse(txt);
      msg = data.detail || data.message || msg;
    } catch {
      if (txt) msg = txt.slice(0, 300);
    }
    throw new ApiError(resp.status, msg);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  // ---- Health, Meta & Config ----
  health: () => req<HealthResponse>('/api/health'),

  meta: () => req<MetaResponse>('/api/meta'),

  getConfig: () => req<{ config: PublicConfig; suggested_skill_dirs: SuggestedSkillDir[] }>('/api/config'),

  updateConfig: (patch: ConfigPatchPayload) =>
    req<{ config: PublicConfig }>('/api/config', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),

  listModels: (payload: {
    target: 'chat' | 'image';
    base_url?: string;
    api_key?: string;
    provider_type?: 'openai' | 'anthropic';
  }) =>
    req<{ models: { id: string; owned_by: string; is_image_candidate: boolean }[]; count: number }>('/api/models/list', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  testModel: () => req<{ ok: boolean; model: string; reply: string }>('/api/models/test', { method: 'POST' }),

  testPoolModel: (payload: {
    profile_id?: string;
    provider_type?: 'openai' | 'anthropic';
    base_url?: string;
    api_key?: string;
    model?: string;
  }) =>
    req<{ ok: boolean; model: string; reply: string }>('/api/models/pool/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  previewPrivacy: (payload: { text: string; target_url?: string; privacy?: Partial<PrivacySettings> }) =>
    req<PrivacyPreviewResult>('/api/privacy/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  listPrivacyAudits: (limit = 20) =>
    req<{ mode: PrivacyMode; audits: PrivacyAuditEntry[] }>(`/api/privacy/audits?limit=${limit}`),

  // ---- External CLI Agents & ProbeLab Bridge ----
  listCliAgents: (refresh = false) =>
    req<{ agents: CliAgentPublic[] }>(`/api/cli-agents${refresh ? '?refresh=true' : ''}`),

  refreshCliAgents: () => req<{ agents: CliAgentPublic[] }>('/api/cli-agents/refresh', { method: 'POST' }),

  testCliAgent: (agent_id: string, run_prompt = false) =>
    req<{
      ok: boolean;
      agent_id: string;
      name: string;
      resolved_path?: string;
      version?: string;
      has_api_key?: boolean;
      reply?: string;
      exit_code?: number;
      elapsed_ms?: number;
    }>('/api/cli-agents/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ agent_id, run_prompt }),
    }),

  // ---- Projects, Exploration & Scheduled Watch ----
  listProjects: () => req<{ projects: ProjectItem[] }>('/api/projects'),

  createProject: (name: string, cwd?: string, description?: string) =>
    req<{ project: ProjectItem }>('/api/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, cwd, description }),
    }),

  updateProject: (projectId: string, patch: { name?: string; description?: string }) =>
    req<{ project: ProjectItem }>(`/api/projects/${encodeURIComponent(projectId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),

  dayTest: () => req<{ test: DayTestStatus | null }>('/api/lab/day-test'),

  watch: (project: string, action: 'read' | 'save' | 'refresh' = 'read', config?: WatchScheduleConfig) =>
    req<WatchStatus>(
      `/api/projects/${encodeURIComponent(project)}/watch${action === 'refresh' ? '/refresh' : ''}`,
      action === 'read'
        ? undefined
        : {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: config ? JSON.stringify(config) : undefined,
          },
    ),

  exploration: (project: string, change?: ExplorationChangePayload) =>
    req<ExplorationSpace>(
      `/api/projects/${encodeURIComponent(project)}/exploration`,
      change
        ? {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(change),
          }
        : undefined,
    ),

  // ---- Conversations, Messages, SSE & Research Control ----
  listConversations: (projectId?: string, search?: string) => {
    const p = new URLSearchParams();
    if (projectId) p.set('project_id', projectId);
    if (search) p.set('search', search);
    const qs = p.toString();
    return req<{ conversations: ConversationItem[] }>(qs ? `/api/conversations?${qs}` : '/api/conversations');
  },

  createConversation: (payload: Partial<ConversationItem> & { metadata?: Record<string, unknown> }) =>
    req<{ conversation: ConversationItem }>('/api/conversations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  getConversation: (id: string) =>
    req<{ conversation: ConversationItem; messages: MessageItem[] }>(`/api/conversations/${encodeURIComponent(id)}`),

  updateConversation: (id: string, patch: Partial<ConversationItem>) =>
    req<{ conversation: ConversationItem }>(`/api/conversations/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),

  batchDeleteConversations: (ids: string[]) =>
    req<{ deleted: number }>('/api/conversations/batch-delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids }),
    }),

  sendMessage: (
    id: string,
    payload: {
      text: string;
      mode_params?: Record<string, unknown>;
      attachments?: string[];
      explicit_skills?: string[];
    },
  ) =>
    req<{ user_message: MessageItem | null; assistant_message: MessageItem; run_id: string | null }>(
      `/api/conversations/${encodeURIComponent(id)}/messages`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  decide: (cid: string, part_id: string, allow: boolean) =>
    req<{ ok: boolean }>(`/api/conversations/${encodeURIComponent(cid)}/decision`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ part_id, allow }),
    }),

  stopConversation: (id: string) =>
    req<{ stopped: boolean }>(`/api/conversations/${encodeURIComponent(id)}/stop`, { method: 'POST' }),

  researchControl: (cid: string, run_id: string, action: 'pause' | 'continue' | 'resume', note: string) =>
    req<{ ok: boolean }>(`/api/conversations/${encodeURIComponent(cid)}/research/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ run_id, note }),
    }),

  eventsUrl: (cid: string) => `/api/conversations/${encodeURIComponent(cid)}/events`,

  terminalWsUrl: (cid: string) => {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${proto}//${window.location.host}/api/conversations/${encodeURIComponent(cid)}/terminal/ws`;
  },

  // ---- Workspace Files, 3D Volumes, Arrays & Export ----
  listFiles: (cid: string, path = '') =>
    req<{ cwd: string; items: WorkspaceFileItem[] }>(
      `/api/conversations/${encodeURIComponent(cid)}/files?path=${encodeURIComponent(path)}`,
    ),

  readFile: (cid: string, path: string) =>
    req<WorkspaceFileContent>(
      `/api/conversations/${encodeURIComponent(cid)}/files/read?path=${encodeURIComponent(path)}`,
    ),

  writeFile: (cid: string, path: string, content: string) =>
    req<WorkspaceFileContent>(`/api/conversations/${encodeURIComponent(cid)}/files/write`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path, content }),
    }),

  uploadFile: async (cid: string, file: File, subdir = '') => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('subdir', subdir);
    return req<WorkspaceFileContent>(`/api/conversations/${encodeURIComponent(cid)}/files/upload`, {
      method: 'POST',
      body: fd,
    });
  },

  deleteFile: (cid: string, path: string) =>
    req<{ deleted: string }>(
      `/api/conversations/${encodeURIComponent(cid)}/files?path=${encodeURIComponent(path)}`,
      { method: 'DELETE' },
    ),

  rawFileUrl: (cid: string, path: string, download = false) =>
    `/api/conversations/${encodeURIComponent(cid)}/files/raw?path=${encodeURIComponent(path)}${
      download ? '&download=true' : ''
    }`,

  downloadZipUrl: (cid: string, path = '') =>
    `/api/conversations/${encodeURIComponent(cid)}/files/download-zip${
      path ? `?path=${encodeURIComponent(path)}` : ''
    }`,

  pptxPreview: (cid: string, path: string) =>
    req<PptxPreviewData>(
      `/api/conversations/${encodeURIComponent(cid)}/pptx/preview?path=${encodeURIComponent(path)}`,
    ),

  volumeData: (cid: string, path: string) =>
    req<VolumeDataResponse>(
      `/api/conversations/${encodeURIComponent(cid)}/volume/data?path=${encodeURIComponent(path)}`,
    ),

  arrayInfo: (cid: string, path: string) =>
    req<ArrayInfoResponse>(
      `/api/conversations/${encodeURIComponent(cid)}/array/info?path=${encodeURIComponent(path)}`,
    ),

  seedSamples: (cid: string) =>
    req<{ created: SeedSampleItem[] }>(`/api/conversations/${encodeURIComponent(cid)}/samples/seed`, {
      method: 'POST',
    }),

  exportMarkdown: async (content: string, format: 'docx' | 'md' | 'txt', title: string) => {
    const resp = await fetch('/api/export/markdown', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content, format, title }),
    });
    if (!resp.ok) throw new ApiError(resp.status, `Export failed: HTTP ${resp.status}`);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${title}.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  },

  // ---- Skills Lab ----
  listSkills: (search = '') =>
    req<{ skills: SkillItem[]; count: number; mounted_dirs: string[]; suggested_dirs: SuggestedSkillDir[] }>(
      `/api/skills?search=${encodeURIComponent(search)}`,
    ),

  getSkillDetail: (slug: string) => req<{ skill: SkillItem }>(`/api/skills/${encodeURIComponent(slug)}`),

  toggleSkill: (slug: string, enabled: boolean) =>
    req<{ slug: string; enabled: boolean }>(`/api/skills/${encodeURIComponent(slug)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled }),
    }),

  mountSkillDir: (path: string) =>
    req<{ path: string; skill_count: number; extra_skill_dirs: string[] }>('/api/skills/mount-dir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    }),

  unmountSkillDir: (path: string) =>
    req<{ extra_skill_dirs: string[] }>('/api/skills/unmount-dir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    }),

  githubSkillPreview: (url: string) =>
    req<SkillImportPreview>('/api/skills/import/github/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    }),

  zipSkillPreview: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return req<SkillImportPreview>('/api/skills/import/zip/preview', { method: 'POST', body: fd });
  },

  installSkillPreview: (previewId: string, slugs?: string[]) =>
    req<{ source: string; installed: string[]; skipped: string[] }>('/api/skills/import/install', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preview_id: previewId, slugs }),
    }),

  // ---- Image Studio & SVG Vectorizer ----
  listImages: () => req<{ jobs: ImageJob[]; templates: ImageTemplate[] }>('/api/images'),

  generateImage: (payload: { prompt: string; size: string; count: number; model: string; reference?: File | null }) => {
    const fd = new FormData();
    fd.append('prompt', payload.prompt);
    fd.append('size', payload.size);
    fd.append('count', String(payload.count));
    fd.append('model', payload.model);
    if (payload.reference) fd.append('reference', payload.reference);
    return req<{ job: ImageJob }>('/api/images/generate', { method: 'POST', body: fd });
  },

  vectorizeImage: (file: File, colors = 10, prompt = '矢量图转换') => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('colors', String(colors));
    fd.append('prompt', prompt);
    return req<{ job: ImageJob }>('/api/images/vectorize', { method: 'POST', body: fd });
  },

  updateGallerySvg: (jobId: string, svg: string) =>
    req<{ job: ImageJob }>(`/api/images/${encodeURIComponent(jobId)}/svg`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ svg }),
    }),

  deleteImageJob: (jobId: string) =>
    req<{ deleted: boolean }>(`/api/images/${encodeURIComponent(jobId)}`, { method: 'DELETE' }),

  imageAssetUrl: (filename: string) => `/api/images/asset/${encodeURIComponent(filename)}`,

  // ---- Paper Preparation Studio ----
  listVenues: (discipline = 'All disciplines', query = '') =>
    req<{ disciplines: string[]; venues: VenueItem[] }>(
      `/api/paper/venues?discipline=${encodeURIComponent(discipline)}&query=${encodeURIComponent(query)}`,
    ),

  addVenue: (venue: Partial<VenueItem>) =>
    req<{ venue: VenueItem }>('/api/paper/venues', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(venue),
    }),

  // ---- Scientific Brainstorm Studio ----
  listBrainstorms: (projectId?: string) =>
    req<{ sessions: BrainstormSession[] }>(
      projectId && projectId !== 'all'
        ? `/api/brainstorm?project_id=${encodeURIComponent(projectId)}`
        : '/api/brainstorm',
    ),

  createBrainstorm: (payload: {
    project_id?: string;
    topic: string;
    discipline?: string;
    lens?: BrainstormLens;
    ground_literature?: boolean;
  }) =>
    req<{ session: BrainstormSession; used_model: boolean }>('/api/brainstorm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  getBrainstorm: (sessionId: string) =>
    req<{ session: BrainstormSession }>(`/api/brainstorm/${encodeURIComponent(sessionId)}`),

  deleteBrainstorm: (sessionId: string) =>
    req<{ deleted: boolean }>(`/api/brainstorm/${encodeURIComponent(sessionId)}`, { method: 'DELETE' }),

  selectBrainstormDirection: (sessionId: string, direction_id: string) =>
    req<{ session: BrainstormSession }>(`/api/brainstorm/${encodeURIComponent(sessionId)}/select`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ direction_id }),
    }),

  critiqueBrainstorm: (sessionId: string, payload: { direction_ids?: string[]; ground_literature?: boolean } = {}) =>
    req<{ session: BrainstormSession; used_model: boolean }>(
      `/api/brainstorm/${encodeURIComponent(sessionId)}/critique`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  evolveBrainstorm: (sessionId: string, payload: { direction_ids: string[]; focus?: string }) =>
    req<{ session: BrainstormSession; new_direction: BrainstormDirection; used_model: boolean }>(
      `/api/brainstorm/${encodeURIComponent(sessionId)}/evolve`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  discussBrainstorm: (sessionId: string, payload: { message: string; section?: string }) =>
    req<{ session: BrainstormSession; used_model: boolean }>(
      `/api/brainstorm/${encodeURIComponent(sessionId)}/discuss`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  updateBrainstormDocument: (sessionId: string, payload: { document_md?: string; resync?: boolean }) =>
    req<{ session: BrainstormSession }>(`/api/brainstorm/${encodeURIComponent(sessionId)}/document`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  promoteBrainstormToExploration: (sessionId: string) =>
    req<{ project_id: string; node: ExplorationBranch; revision: number }>(
      `/api/brainstorm/${encodeURIComponent(sessionId)}/promote-exploration`,
      { method: 'POST' },
    ),

  roundtableBrainstorm: (
    sessionId: string,
    payload: {
      profile_ids?: string[];
      question?: string;
      section?: string;
      enable_critique?: boolean;
      synthesizer_id?: string;
      promote_as_direction?: boolean;
    },
  ) =>
    req<{ session: BrainstormSession; roundtable: CouncilState }>(
      `/api/brainstorm/${encodeURIComponent(sessionId)}/roundtable`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),
};
