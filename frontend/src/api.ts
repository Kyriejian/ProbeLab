import type {
  ArrayInfoResponse,
  BibVerificationReport,
  BoardCardItem,
  BoardColumnStatus,
  BrainstormDirection,
  BrainstormLens,
  BrainstormSession,
  CliAgentPublic,
  ConfigPatchPayload,
  ContextUsageInfo,
  ConversationItem,
  CouncilState,
  DayTestStatus,
  DispatchSnapshot,
  ExplorationBranch,
  ExplorationChangePayload,
  ExplorationSpace,
  HandoffResponse,
  HealthResponse,
  HookEventMeta,
  ImageJob,
  ImageTemplate,
  KnowledgeCard,
  KnowledgeCardStatus,
  KnowledgeCardType,
  KnowledgeContextPreview,
  KnowledgeMetabolizeStats,
  LeadStatusResponse,
  LibraryChunksResponse,
  LibraryCollectResponse,
  LibraryHypothesesGenerateResponse,
  LibraryHypothesesListResponse,
  LibraryHypothesisDeleteResponse,
  LibraryHypothesisHandoffResponse,
  LibraryHypothesisPatchResponse,
  LibraryImportZoteroResponse,
  LibraryListResponse,
  LibraryMatricesResponse,
  LibraryMatrixResponse,
  LibraryPairwiseReviewResponse,
  LibraryPaper,
  LibraryPrecedentCheckResponse,
  LibraryPrecedentChecksListResponse,
  LibraryQueryResponse,
  LibraryUploadResponse,
  LifecycleHookItem,
  McpPresetItem,
  McpServerItem,
  MessageItem,
  MetaResponse,
  PaperBibImportLibraryResponse,
  PaperBibSearchHit,
  PaperCompileResult,
  PaperFigure,
  PaperProject,
  PaperReviewReport,
  PaperSubfigure,
  PaperVisionAnalysis,
  PptxPreviewData,
  PrivacyAuditEntry,
  PrivacyMode,
  PrivacyPreviewResult,
  PrivacySettings,
  ProjectItem,
  ProjectPipelineState,
  PublicConfig,
  ReferenceItem,
  ReferenceKind,
  ReplicationCacheStatus,
  ReplicationCompareResponse,
  ReplicationRunItem,
  ResearchEvidenceDetail,
  ResearchHypothesis,
  ResearchRunCompareResponse,
  ResearchRunSummary,
  ResearchBoardItem,
  ResearchMission,
  ResearchPlan,
  SecretMetaItem,
  SeedSampleItem,
  SideChatReply,
  SkillImportPreview,
  SkillItem,
  SprintContract,
  SprintCriterion,
  SprintEvaluation,
  SuggestedSkillDir,
  UsageDashboardData,
  VenueItem,
  VolumeDataResponse,
  WatchScheduleConfig,
  WatchStatus,
  WorkspaceChangesResponse,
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

  // ---- Paper Studio 2.0: Persistent Manuscripts, Figure Manager, Vision FDV, Audit & BibTeX ----
  listPapers: (projectId?: string, signal?: AbortSignal) =>
    req<{ papers: PaperProject[] }>(
      projectId && projectId !== 'all' ? `/api/papers?project_id=${encodeURIComponent(projectId)}` : '/api/papers',
      signal ? { signal } : undefined,
    ),

  createPaper: (payload: {
    project_id?: string;
    title: string;
    venue_id?: string;
    authors?: string;
    abstract_notes?: string;
    action?: 'draft' | 'adapt';
    two_column?: boolean;
    references_bib?: string;
  }) =>
    req<{ paper: PaperProject }>('/api/papers', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  getPaper: (paperId: string, signal?: AbortSignal) =>
    req<{ paper: PaperProject }>(`/api/papers/${encodeURIComponent(paperId)}`, signal ? { signal } : undefined),

  updatePaper: (
    paperId: string,
    payload: Partial<{
      title: string;
      venue_id: string;
      authors: string;
      abstract_notes: string;
      action: 'draft' | 'adapt';
      two_column: boolean;
      manuscript_tex: string;
      references_bib: string;
      linked_conversation_id: string;
    }>,
  ) =>
    req<{ paper: PaperProject }>(`/api/papers/${encodeURIComponent(paperId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deletePaper: (paperId: string) =>
    req<{ deleted: boolean }>(`/api/papers/${encodeURIComponent(paperId)}`, { method: 'DELETE' }),

  uploadPaperFigure: (paperId: string, file: File, opts?: { title?: string; caption?: string; layout_span?: 'single' | 'double' }) => {
    const fd = new FormData();
    fd.append('file', file);
    if (opts?.title) fd.append('title', opts.title);
    if (opts?.caption) fd.append('caption', opts.caption);
    if (opts?.layout_span) fd.append('layout_span', opts.layout_span);
    return req<{ figure: PaperFigure; paper: PaperProject }>(`/api/papers/${encodeURIComponent(paperId)}/figures`, {
      method: 'POST',
      body: fd,
    });
  },

  paperFigureAssetUrl: (paperId: string, figureId: string, preview = true) =>
    `/api/papers/${encodeURIComponent(paperId)}/figures/${encodeURIComponent(figureId)}/asset?preview=${preview ? 'true' : 'false'}`,

  updatePaperFigure: (
    paperId: string,
    figureId: string,
    payload: Partial<{
      label: string;
      title: string;
      layout_span: 'single' | 'double';
      width_spec: string;
      subfigures: PaperSubfigure[];
      caption: string;
      key_findings: string[];
    }>,
  ) =>
    req<{ figure: PaperFigure; paper: PaperProject }>(
      `/api/papers/${encodeURIComponent(paperId)}/figures/${encodeURIComponent(figureId)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  deletePaperFigure: (paperId: string, figureId: string) =>
    req<{ deleted: boolean; paper: PaperProject | null }>(
      `/api/papers/${encodeURIComponent(paperId)}/figures/${encodeURIComponent(figureId)}`,
      { method: 'DELETE' },
    ),

  reorderPaperFigures: (paperId: string, orderedIds: string[]) =>
    req<{ paper: PaperProject }>(`/api/papers/${encodeURIComponent(paperId)}/figures/reorder`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ordered_ids: orderedIds }),
    }),

  attachPaperFigureData: (paperId: string, figureId: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return req<{ figure: PaperFigure; paper: PaperProject }>(
      `/api/papers/${encodeURIComponent(paperId)}/figures/${encodeURIComponent(figureId)}/data`,
      { method: 'POST', body: fd },
    );
  },

  analyzePaperFigure: (
    paperId: string,
    figureId: string,
    payload: { model_profile_id?: string; custom_prompt?: string; apply_suggestions?: boolean } = {},
  ) =>
    req<{ analysis: PaperVisionAnalysis; figure: PaperFigure; paper: PaperProject }>(
      `/api/papers/${encodeURIComponent(paperId)}/figures/${encodeURIComponent(figureId)}/analyze`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  draftPaper: (
    paperId: string,
    payload: { mode?: 'results_discussion' | 'full' | 'adapt'; instructions?: string; model_profile_id?: string },
  ) =>
    req<{ manuscript_tex: string; generated_snippet: string; mode: string; model: string; note?: string; paper: PaperProject }>(
      `/api/papers/${encodeURIComponent(paperId)}/draft`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  handoffPaperConversation: (paperId: string) =>
    req<{ conversation: ConversationItem; paper: PaperProject; copied_files: string[] }>(
      `/api/papers/${encodeURIComponent(paperId)}/handoff-conversation`,
      { method: 'POST' },
    ),

  reviewPaper: (paperId: string, payload: { reviewer_model_id?: string } = {}) =>
    req<{ report: PaperReviewReport; paper: PaperProject }>(`/api/papers/${encodeURIComponent(paperId)}/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  verifyPaperBib: (paperId: string, payload: { references_bib?: string } = {}) =>
    req<{ report: BibVerificationReport; paper: PaperProject }>(
      `/api/papers/${encodeURIComponent(paperId)}/verify-bib`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  searchPaperBib: (paperId: string, query: string, limit = 6) =>
    req<{ papers: PaperBibSearchHit[] }>(`/api/papers/${encodeURIComponent(paperId)}/bib/search`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, limit }),
    }),

  importPaperBibFromLibrary: (paperId: string, payload: { paper_ids?: string[] } = {}) =>
    req<PaperBibImportLibraryResponse>(`/api/papers/${encodeURIComponent(paperId)}/bib/import-library`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  compilePaperLatex: (paperId: string) =>
    req<PaperCompileResult>(`/api/papers/${encodeURIComponent(paperId)}/compile`, { method: 'POST' }),

  paperExportZipUrl: (paperId: string) => `/api/papers/${encodeURIComponent(paperId)}/export-zip`,

  exportPaperDocx: async (paperId: string, fallbackTitle = 'manuscript'): Promise<{ ok: boolean; filename: string }> => {
    const resp = await fetch(`/api/papers/${encodeURIComponent(paperId)}/export-docx`, {
      method: 'POST',
    });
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
    const blob = await resp.blob();
    const cd = resp.headers.get('content-disposition') || '';
    const match = cd.match(/filename\*?=(?:UTF-8''|")?([^";\r\n"]+)/i);
    const filename = match ? decodeURIComponent(match[1]) : `${fallbackTitle}.docx`;
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename.endsWith('.docx') ? filename : `${filename}.docx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
    return { ok: true, filename: a.download };
  },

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

  // ---- Round 4: Project Pipeline & Continuous Knowledge Metabolism ----
  getProjectPipeline: (projectId: string) =>
    req<{ pipeline: ProjectPipelineState }>(`/api/projects/${encodeURIComponent(projectId)}/pipeline`),

  updateProjectPipeline: (
    projectId: string,
    payload: Partial<{
      goal: string;
      target_venue_id: string;
      auto_inject_knowledge: boolean;
      stage_overrides: Record<string, { status?: string; note?: string }>;
      checklist: { id: string; checked?: boolean; note?: string; reset?: boolean }[];
    }>,
  ) =>
    req<{ pipeline: ProjectPipelineState }>(`/api/projects/${encodeURIComponent(projectId)}/pipeline`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  previewKnowledgeContext: (
    projectId: string,
    target: 'chat' | 'brainstorm' | 'paper' = 'chat',
    maxChars = 2400,
  ) =>
    req<KnowledgeContextPreview>(
      `/api/projects/${encodeURIComponent(projectId)}/knowledge/context?target=${encodeURIComponent(target)}&max_chars=${maxChars}`,
    ),

  listProjectKnowledge: (
    projectId: string,
    params?: { card_type?: KnowledgeCardType | 'all'; status?: KnowledgeCardStatus | 'all'; query?: string },
  ) => {
    const qs = new URLSearchParams();
    if (params?.card_type) qs.set('card_type', params.card_type);
    if (params?.status) qs.set('status', params.status);
    if (params?.query) qs.set('query', params.query);
    const tail = qs.toString() ? `?${qs.toString()}` : '';
    return req<{ cards: KnowledgeCard[]; count: number }>(
      `/api/projects/${encodeURIComponent(projectId)}/knowledge${tail}`,
    );
  },

  createProjectKnowledge: (
    projectId: string,
    payload: {
      card_type: KnowledgeCardType;
      title: string;
      summary?: string;
      evidence?: string;
      avoid_rule?: string;
      doi_or_ref?: string;
      confidence?: number;
      pinned?: boolean;
      tags?: string[];
      metrics?: number[];
    },
  ) =>
    req<{ card: KnowledgeCard; pipeline: ProjectPipelineState }>(
      `/api/projects/${encodeURIComponent(projectId)}/knowledge`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  updateProjectKnowledge: (
    projectId: string,
    cardId: string,
    payload: Partial<{
      card_type: KnowledgeCardType;
      title: string;
      summary: string;
      evidence: string;
      avoid_rule: string;
      doi_or_ref: string;
      confidence: number;
      status: KnowledgeCardStatus;
      pinned: boolean;
      tags: string[];
      expected_revision: number;
    }>,
  ) =>
    req<{ card: KnowledgeCard; pipeline: ProjectPipelineState }>(
      `/api/projects/${encodeURIComponent(projectId)}/knowledge/${encodeURIComponent(cardId)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  reviewProjectKnowledge: (
    projectId: string,
    cardId: string,
    payload: {
      decision: 'confirm' | 'reject';
      reason: string;
      evidence_note?: string;
      expected_revision?: number;
      expected_status?: KnowledgeCardStatus;
    },
  ) =>
    req<{ card: KnowledgeCard; pipeline: ProjectPipelineState }>(
      `/api/projects/${encodeURIComponent(projectId)}/knowledge/${encodeURIComponent(cardId)}/review`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  deleteProjectKnowledge: (projectId: string, cardId: string) =>
    req<{ deleted: boolean; pipeline: ProjectPipelineState }>(
      `/api/projects/${encodeURIComponent(projectId)}/knowledge/${encodeURIComponent(cardId)}`,
      { method: 'DELETE' },
    ),

  metabolizeProject: (projectId: string) =>
    req<{ stats: KnowledgeMetabolizeStats; pipeline: ProjectPipelineState }>(
      `/api/projects/${encodeURIComponent(projectId)}/knowledge/metabolize`,
      { method: 'POST' },
    ),

  distillProjectKnowledge: (projectId: string, modelProfileId = '') =>
    req<{ stats: KnowledgeMetabolizeStats; pipeline: ProjectPipelineState }>(
      `/api/projects/${encodeURIComponent(projectId)}/knowledge/distill`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model_profile_id: modelProfileId }),
      },
    ),

  projectKnowledgeLedgerUrl: (projectId: string) =>
    `/api/projects/${encodeURIComponent(projectId)}/knowledge/ledger`,

  // ---- Round 5A: Scientific Harness APIs ----
  getHarnessDispatch: () => req<DispatchSnapshot>('/api/harness/dispatch'),

  searchReferences: (params: {
    projectId?: string;
    conversationId?: string;
    query?: string;
    kind?: ReferenceKind | 'all';
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params.projectId) qs.set('project_id', params.projectId);
    if (params.conversationId) qs.set('conversation_id', params.conversationId);
    if (params.query) qs.set('query', params.query);
    if (params.kind) qs.set('kind', params.kind);
    if (params.limit) qs.set('limit', String(params.limit));
    return req<{ items: ReferenceItem[]; count: number }>(`/api/references/search?${qs.toString()}`);
  },

  resolveReferences: (uris: string[], full = false) =>
    req<{ items: { uri: string; kind: string; label: string; summary: string; content: string; path?: string }[]; count: number }>(
      '/api/references/resolve',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ uris, full }),
      },
    ),

  getContextUsage: (cid: string) =>
    req<ContextUsageInfo>(`/api/conversations/${encodeURIComponent(cid)}/context-usage`),

  steerConversation: (cid: string, text: string) =>
    req<{ ok: boolean }>(`/api/conversations/${encodeURIComponent(cid)}/steer`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    }),

  sideChat: (cid: string, payload: { question: string; history?: { role: string; content: string }[]; model_profile_id?: string }) =>
    req<SideChatReply>(`/api/conversations/${encodeURIComponent(cid)}/side-chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  getWorkspaceChanges: (cid: string) =>
    req<WorkspaceChangesResponse>(`/api/conversations/${encodeURIComponent(cid)}/changes`),

  // ---- Round 5B: Lead Orchestrator, Blind-Review, Research Boards & Handoff ----
  toggleLeadMode: (cid: string, payload: { enabled?: boolean; goal?: string }) =>
    req<{ conversation: ConversationItem; lead: LeadStatusResponse }>(
      `/api/conversations/${encodeURIComponent(cid)}/lead`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  getLeadStatus: (cid: string) =>
    req<LeadStatusResponse>(`/api/conversations/${encodeURIComponent(cid)}/lead`),

  spawnLeadChild: (
    cid: string,
    payload: {
      title: string;
      brief: string;
      runtime_kind?: 'native' | 'cli';
      engine_id?: string;
      model?: string;
      effort?: 'low' | 'medium' | 'high' | 'max';
      permission_mode?: string;
      isolated?: boolean;
      auto_run?: boolean;
    },
  ) =>
    req<{ child: ConversationItem; run_id: string | null; lead: LeadStatusResponse }>(
      `/api/conversations/${encodeURIComponent(cid)}/lead/spawn`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  handoffConversation: (
    cid: string,
    payload: {
      target_runtime_kind: 'native' | 'cli';
      target_engine_id: string;
      target_model?: string;
      target_effort?: 'low' | 'medium' | 'high' | 'max';
      permission_mode?: string;
      note?: string;
      isolated?: boolean;
      auto_run?: boolean;
    },
  ) =>
    req<HandoffResponse>(`/api/conversations/${encodeURIComponent(cid)}/handoff`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  listBoards: (projectId?: string) =>
    req<{ boards: ResearchBoardItem[] }>(
      projectId && projectId !== 'all' ? `/api/boards?project_id=${encodeURIComponent(projectId)}` : '/api/boards',
    ),

  createBoard: (payload: {
    project_id?: string;
    title: string;
    description?: string;
    default_runtime_kind?: 'native' | 'cli';
    default_engine_id?: string;
  }) =>
    req<{ board: ResearchBoardItem }>('/api/boards', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  getBoard: (boardId: string) => req<{ board: ResearchBoardItem }>(`/api/boards/${encodeURIComponent(boardId)}`),

  deleteBoard: (boardId: string) =>
    req<{ deleted: boolean }>(`/api/boards/${encodeURIComponent(boardId)}`, { method: 'DELETE' }),

  createBoardCard: (
    boardId: string,
    payload: {
      title: string;
      brief?: string;
      column_status?: BoardColumnStatus;
      runtime_kind?: 'native' | 'cli';
      engine_id?: string;
      model?: string;
      effort?: 'low' | 'medium' | 'high' | 'max';
      isolated?: boolean;
    },
  ) =>
    req<{ card: BoardCardItem; board: ResearchBoardItem }>(`/api/boards/${encodeURIComponent(boardId)}/cards`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  updateBoardCard: (
    cardId: string,
    payload: Partial<{
      title: string;
      brief: string;
      column_status: BoardColumnStatus;
      runtime_kind: 'native' | 'cli';
      engine_id: string;
      isolated: boolean;
      last_summary: string;
    }>,
  ) =>
    req<{ card: BoardCardItem; board: ResearchBoardItem }>(`/api/boards/cards/${encodeURIComponent(cardId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deleteBoardCard: (cardId: string) =>
    req<{ deleted: boolean; board: ResearchBoardItem }>(`/api/boards/cards/${encodeURIComponent(cardId)}`, {
      method: 'DELETE',
    }),

  runBoardCard: (cardId: string, payload: { extra_note?: string; permission_mode?: string } = {}) =>
    req<{ card: BoardCardItem; board: ResearchBoardItem; plan?: ResearchPlan; run_id: string | null; conversation_id: string }>(
      `/api/boards/cards/${encodeURIComponent(cardId)}/run`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  reviewBoardCard: (cardId: string, payload: { passed: boolean; notes?: string }) =>
    req<{ card: BoardCardItem; board: ResearchBoardItem; plan?: ResearchPlan }>(
      `/api/boards/cards/${encodeURIComponent(cardId)}/review`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  sendBoardCardFeedback: (cardId: string, feedback: string) =>
    req<{ card: BoardCardItem; board: ResearchBoardItem; run_id: string | null }>(
      `/api/boards/cards/${encodeURIComponent(cardId)}/send`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ feedback }),
      },
    ),

  previewReadyBoardCards: (boardId: string) =>
    req<import('./types').ReadyPreviewResponse>(
      `/api/boards/${encodeURIComponent(boardId)}/ready-preview`,
    ),

  runReadyBoardCards: (
    boardId: string,
    payload: { card_ids: string[]; confirmed: boolean; permission_mode?: string },
  ) =>
    req<import('./types').RunReadyResponse>(
      `/api/boards/${encodeURIComponent(boardId)}/run-ready`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  gatherBoardThreads: (boardId: string) =>
    req<{ added_count: number; board: ResearchBoardItem }>(
      `/api/boards/${encodeURIComponent(boardId)}/gather`,
      { method: 'POST' },
    ),

  // ---- Round 5C: Scientific Missions & Plan Weave ----
  listMissions: (projectId?: string) =>
    req<{ missions: ResearchMission[] }>(
      projectId && projectId !== 'all'
        ? `/api/missions?project_id=${encodeURIComponent(projectId)}`
        : '/api/missions',
    ),

  createMission: (payload: {
    project_id?: string;
    title: string;
    objective?: string;
    template?: 'full_research' | 'repro_ablation' | 'custom';
    generator_runtime_kind?: 'native' | 'cli';
    generator_engine_id?: string;
    evaluator_runtime_kind?: 'native' | 'cli';
    evaluator_engine_id?: string;
  }) =>
    req<{ mission: ResearchMission }>('/api/missions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  getMission: (missionId: string) =>
    req<{ mission: ResearchMission }>(`/api/missions/${encodeURIComponent(missionId)}`),

  updateMission: (
    missionId: string,
    payload: Partial<{
      title: string;
      objective: string;
      status: 'active' | 'completed' | 'paused';
      generator_runtime_kind: 'native' | 'cli';
      generator_engine_id: string;
      evaluator_runtime_kind: 'native' | 'cli';
      evaluator_engine_id: string;
    }>,
  ) =>
    req<{ mission: ResearchMission }>(`/api/missions/${encodeURIComponent(missionId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deleteMission: (missionId: string) =>
    req<{ deleted: boolean }>(`/api/missions/${encodeURIComponent(missionId)}`, { method: 'DELETE' }),

  createMissionSprint: (
    missionId: string,
    payload: { title: string; description?: string; max_attempts?: number; criteria?: SprintCriterion[] },
  ) =>
    req<{ mission: ResearchMission }>(`/api/missions/${encodeURIComponent(missionId)}/sprints`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  saveSprintContract: (
    sprintId: string,
    payload: { criteria: SprintCriterion[]; status?: 'draft' | 'agreed' | 'revised'; note?: string; bump_version?: boolean },
  ) =>
    req<{ contract: SprintContract; mission: ResearchMission }>(
      `/api/missions/sprints/${encodeURIComponent(sprintId)}/contract`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  runMissionSprint: (sprintId: string, payload: { extra_instruction?: string; permission_mode?: string } = {}) =>
    req<{
      mission: ResearchMission;
      sprint_id: string;
      attempt?: import('./types').SprintAttempt | null;
      conversation_id: string;
      run_id: string | null;
    }>(`/api/missions/sprints/${encodeURIComponent(sprintId)}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  evaluateMissionSprint: (
    sprintId: string,
    payload: {
      evaluator_model_id?: string;
      manual_note?: string;
      force_verdict?: '' | 'pass' | 'rework';
      mode?: '' | 'auto' | 'offline_precheck';
      expected_contract_id?: string;
      expected_contract_revision?: number;
      expected_attempt_id?: string;
    } = {},
  ) =>
    req<{ evaluation: SprintEvaluation; mission: ResearchMission }>(
      `/api/missions/sprints/${encodeURIComponent(sprintId)}/evaluate`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  listPlans: (projectId?: string) =>
    req<{ plans: ResearchPlan[] }>(
      projectId && projectId !== 'all' ? `/api/plans?project_id=${encodeURIComponent(projectId)}` : '/api/plans',
    ),

  createPlan: (payload: {
    project_id?: string;
    conversation_id?: string;
    title: string;
    goal?: string;
    plan_md?: string;
  }) =>
    req<{ plan: ResearchPlan }>('/api/plans', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  getPlan: (planId: string) => req<{ plan: ResearchPlan }>(`/api/plans/${encodeURIComponent(planId)}`),

  updatePlan: (
    planId: string,
    payload: Partial<{ title: string; goal: string; status: string; plan_md: string }>,
  ) =>
    req<{ plan: ResearchPlan }>(`/api/plans/${encodeURIComponent(planId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deletePlan: (planId: string) =>
    req<{ deleted: boolean }>(`/api/plans/${encodeURIComponent(planId)}`, { method: 'DELETE' }),

  addPlanAnnotation: (
    planId: string,
    payload: { line_number: number; comment: string; quote?: string; severity?: 'must_fix' | 'suggestion' | 'question' },
  ) =>
    req<{ plan: ResearchPlan }>(`/api/plans/${encodeURIComponent(planId)}/annotations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  updatePlanAnnotation: (
    planId: string,
    annotationId: string,
    payload: { status?: 'open' | 'resolved'; comment?: string },
  ) =>
    req<{ plan: ResearchPlan }>(
      `/api/plans/${encodeURIComponent(planId)}/annotations/${encodeURIComponent(annotationId)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  deletePlanAnnotation: (planId: string, annotationId: string) =>
    req<{ plan: ResearchPlan }>(
      `/api/plans/${encodeURIComponent(planId)}/annotations/${encodeURIComponent(annotationId)}`,
      { method: 'DELETE' },
    ),

  revisePlan: (planId: string, payload: { model_profile_id?: string; extra_note?: string } = {}) =>
    req<{ plan: ResearchPlan; used_model: boolean; addressed_count: number }>(
      `/api/plans/${encodeURIComponent(planId)}/revise`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  addPlanBlock: (
    planId: string,
    payload: {
      title: string;
      brief?: string;
      kind?: 'implementation' | 'review';
      depends_on?: string[];
      acceptance_criteria?: string[];
      runtime_kind?: 'native' | 'cli';
      engine_id?: string;
    },
  ) =>
    req<{ plan: ResearchPlan }>(`/api/plans/${encodeURIComponent(planId)}/blocks`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  executePlanBlock: (planId: string, blockId: string, permission_mode = 'workspace') =>
    req<{ plan: ResearchPlan; conversation_id: string; run_id: string | null }>(
      `/api/plans/${encodeURIComponent(planId)}/blocks/${encodeURIComponent(blockId)}/execute`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ permission_mode }),
      },
    ),

  reviewPlanBlock: (planId: string, blockId: string, payload: { passed: boolean; notes?: string }) =>
    req<{ plan: ResearchPlan }>(
      `/api/plans/${encodeURIComponent(planId)}/blocks/${encodeURIComponent(blockId)}/review`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  exportPlanToBoard: (planId: string) =>
    req<{ board: ResearchBoardItem; reused?: boolean; created_cards?: number; updated_cards?: number }>(
      `/api/plans/${encodeURIComponent(planId)}/export-board`,
      { method: 'POST' },
    ),

  // ---- Round 5D: Harness Infrastructure (MCP, Write-Only Secrets, Usage, Lifecycle Hooks) ----
  listMcpServers: () => req<{ servers: McpServerItem[]; presets: McpPresetItem[] }>('/api/infra/mcp'),

  createMcpServer: (payload: {
    name: string;
    description?: string;
    transport: 'stdio' | 'http' | 'sse';
    command?: string;
    args?: string[];
    url?: string;
    headers?: Record<string, string>;
    env?: Record<string, string>;
    enabled?: boolean;
  }) =>
    req<{ server: McpServerItem }>('/api/infra/mcp', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  updateMcpServer: (
    serverId: string,
    payload: Partial<{ name: string; description: string; enabled: boolean; command: string; args: string[]; url: string }>,
  ) =>
    req<{ server: McpServerItem }>(`/api/infra/mcp/${encodeURIComponent(serverId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deleteMcpServer: (serverId: string) =>
    req<{ deleted: boolean }>(`/api/infra/mcp/${encodeURIComponent(serverId)}`, { method: 'DELETE' }),

  discoverMcpTools: (serverId: string) =>
    req<{ ok: boolean; server: McpServerItem; tool_count: number; error?: string }>(
      `/api/infra/mcp/${encodeURIComponent(serverId)}/discover`,
      { method: 'POST' },
    ),

  listSecrets: () => req<{ secrets: SecretMetaItem[] }>('/api/infra/secrets'),

  saveSecret: (payload: {
    name: string;
    value: string;
    note?: string;
    inject_env?: boolean;
    scope?: 'all' | 'mcp' | 'hooks' | 'tools';
  }) =>
    req<{ secret: SecretMetaItem }>('/api/infra/secrets', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deleteSecret: (name: string) =>
    req<{ deleted: boolean }>(`/api/infra/secrets/${encodeURIComponent(name)}`, { method: 'DELETE' }),

  getUsageDashboard: (days = 30) => req<UsageDashboardData>(`/api/infra/usage?days=${days}`),

  clearUsageLogs: () => req<{ deleted: number }>('/api/infra/usage', { method: 'DELETE' }),

  listHooks: () => req<{ hooks: LifecycleHookItem[]; events: HookEventMeta[] }>('/api/infra/hooks'),

  createHook: (payload: {
    name: string;
    event: LifecycleHookItem['event'];
    command: string;
    matcher?: string;
    timeout_sec?: number;
    enabled?: boolean;
    fail_open?: boolean;
  }) =>
    req<{ hook: LifecycleHookItem }>('/api/infra/hooks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  updateHook: (
    hookId: string,
    payload: Partial<{ name: string; command: string; matcher: string; enabled: boolean; fail_open: boolean; timeout_sec: number }>,
  ) =>
    req<{ hook: LifecycleHookItem }>(`/api/infra/hooks/${encodeURIComponent(hookId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deleteHook: (hookId: string) =>
    req<{ deleted: boolean }>(`/api/infra/hooks/${encodeURIComponent(hookId)}`, { method: 'DELETE' }),

  testHook: (hookId: string) =>
    req<{
      result: { hook_id: string; name: string; ok: boolean; exit_code: number; elapsed_ms: number; output: string };
      hook: LifecycleHookItem;
    }>(`/api/infra/hooks/${encodeURIComponent(hookId)}/test`, { method: 'POST' }),

  // ---- Batch D: Literature Replication Traceability, Comparison & Offline Audit Pack ----
  getReplicationCacheStatus: () => req<ReplicationCacheStatus>('/api/replication/cache-status'),

  importReplicationCache: async (paperPdf: File, penguinsCsv: File): Promise<ReplicationCacheStatus> => {
    const form = new FormData();
    form.append('paper_pdf', paperPdf);
    form.append('penguins_csv', penguinsCsv);
    const res = await fetch('/api/replication/cache/import', {
      method: 'POST',
      body: form,
    });
    if (!res.ok) {
      let detail = `导入失败（HTTP ${res.status}）`;
      try {
        const body = await res.json();
        if (body?.detail) detail = String(body.detail);
      } catch {
        // fallback detail
      }
      throw new ApiError(res.status, detail);
    }
    return res.json();
  },

  listProjectReplications: (projectId: string) =>
    req<{ runs: ReplicationRunItem[] }>(`/api/projects/${encodeURIComponent(projectId)}/replications`),

  getProjectReplication: (projectId: string, runId: string) =>
    req<{ run: ReplicationRunItem }>(
      `/api/projects/${encodeURIComponent(projectId)}/replications/${encodeURIComponent(runId)}`,
    ),

  runProjectReplication: (
    projectId: string,
    payload: { method?: string; offline_cache?: boolean; sensitivity?: boolean; cloud?: boolean; ocr?: string; title?: string },
  ) =>
    req<{ run: ReplicationRunItem; conversation_id: string }>(
      `/api/projects/${encodeURIComponent(projectId)}/replications/run`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  compareProjectReplications: (projectId: string, runIdA: string, runIdB: string) =>
    req<ReplicationCompareResponse>(`/api/projects/${encodeURIComponent(projectId)}/replications/compare`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ run_id_a: runIdA, run_id_b: runIdB }),
    }),

  replicationAuditPackUrl: (projectId: string, runId: string) =>
    `/api/projects/${encodeURIComponent(projectId)}/replications/${encodeURIComponent(runId)}/audit-pack`,

  launchReplicationResearchLoop: (
    projectId: string,
    runId: string,
    payload: { question?: string; max_rounds?: number; max_calls?: number; parallelism?: number } = {},
  ) =>
    req<{
      conversation_id: string;
      run_id: string;
      source_replication_run_id: string;
      candidate_id: string;
      staged_evidence: string[];
    }>(
      `/api/projects/${encodeURIComponent(projectId)}/replications/${encodeURIComponent(runId)}/research-loop`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  listProjectResearchRuns: (projectId: string, sourceReplicationRunId = '') => {
    const qs = sourceReplicationRunId
      ? `?source_replication_run_id=${encodeURIComponent(sourceReplicationRunId)}`
      : '';
    return req<{ project_id: string; runs: ResearchRunSummary[] }>(
      `/api/projects/${encodeURIComponent(projectId)}/research-runs${qs}`,
    );
  },

  getProjectResearchRun: (projectId: string, conversationId: string, runId = '') => {
    const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : '';
    return req<{ run: ResearchRunSummary }>(
      `/api/projects/${encodeURIComponent(projectId)}/research-runs/${encodeURIComponent(conversationId)}${qs}`,
    );
  },

  compareProjectResearchRuns: (projectId: string, conversationIdA: string, conversationIdB: string) =>
    req<ResearchRunCompareResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/research-runs/compare`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ conversation_id_a: conversationIdA, conversation_id_b: conversationIdB }),
      },
    ),

  inspectResearchEvidence: (projectId: string, conversationId: string, evidenceId: string, runId = '') => {
    const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : '';
    return req<{ evidence: ResearchEvidenceDetail }>(
      `/api/projects/${encodeURIComponent(projectId)}/research-runs/${encodeURIComponent(conversationId)}/evidence/${encodeURIComponent(evidenceId)}${qs}`,
    );
  },

  researchVerificationSummaryUrl: (projectId: string, conversationId: string, format: 'md' | 'json' = 'md', runId = '') => {
    const params = new URLSearchParams({ format });
    if (runId) params.set('run_id', runId);
    return `/api/projects/${encodeURIComponent(projectId)}/research-runs/${encodeURIComponent(conversationId)}/verification-summary?${params.toString()}`;
  },

  // ---- Round 2 Track 2C: Project Literature Library & Page-Level Provenance ----
  libraryBase: (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}/library`,

  listLibraryPapers: (projectId: string, signal?: AbortSignal) =>
    req<LibraryListResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/papers`,
      signal ? { signal } : undefined,
    ),

  collectLibrary: (
    projectId: string,
    payload: { query: string; sources?: string[]; limit?: number; auto_fetch_pdf?: boolean; max_pdfs?: number },
  ) =>
    req<LibraryCollectResponse>(`/api/projects/${encodeURIComponent(projectId)}/library/collect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  uploadLibraryPdf: (projectId: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return req<LibraryUploadResponse>(`/api/projects/${encodeURIComponent(projectId)}/library/upload-pdf`, {
      method: 'POST',
      body: form,
    });
  },

  importLibraryZotero: (projectId: string) =>
    req<LibraryImportZoteroResponse>(`/api/projects/${encodeURIComponent(projectId)}/library/import-zotero`, {
      method: 'POST',
    }),

  fetchLibraryFulltext: (projectId: string, paperId: string) =>
    req<{ ok?: boolean; paper?: LibraryPaper; pages?: number; message?: string }>(
      `/api/projects/${encodeURIComponent(projectId)}/library/papers/${encodeURIComponent(paperId)}/fetch-fulltext`,
      { method: 'POST' },
    ),

  getLibraryChunks: (projectId: string, paperId: string, page?: number) => {
    const qs = page && page > 0 ? `?page=${encodeURIComponent(String(page))}` : '';
    return req<LibraryChunksResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/papers/${encodeURIComponent(paperId)}/chunks${qs}`,
    );
  },

  libraryPdfUrl: (projectId: string, paperId: string, page?: number) =>
    `/api/projects/${encodeURIComponent(projectId)}/library/papers/${encodeURIComponent(paperId)}/pdf${
      page && page > 0 ? `#page=${page}` : ''
    }`,

  deleteLibraryPaper: (projectId: string, paperId: string) =>
    req<{ ok?: boolean }>(
      `/api/projects/${encodeURIComponent(projectId)}/library/papers/${encodeURIComponent(paperId)}`,
      { method: 'DELETE' },
    ),

  queryLibrary: (
    projectId: string,
    payload: { question: string; top_k?: number; use_rcs?: boolean; paper_ids?: string[] },
    signal?: AbortSignal,
  ) =>
    req<LibraryQueryResponse>(`/api/projects/${encodeURIComponent(projectId)}/library/query`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    }),

  listLibraryMatrices: (projectId: string) =>
    req<LibraryMatricesResponse>(`/api/projects/${encodeURIComponent(projectId)}/library/matrices`),

  generateLibraryMatrix: (
    projectId: string,
    payload: { title?: string; paper_ids?: string[]; columns?: string[] },
  ) =>
    req<LibraryMatrixResponse>(`/api/projects/${encodeURIComponent(projectId)}/library/matrices/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  libraryBibtexUrl: (projectId: string) =>
    `/api/projects/${encodeURIComponent(projectId)}/library/bibtex`,

  // ---- Round 3 Track 3C: Research Gap Discovery, Precedent Check & Falsifiable Hypotheses ----
  listLibraryHypotheses: (projectId: string) =>
    req<LibraryHypothesesListResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/hypotheses`,
    ),

  generateLibraryHypotheses: (
    projectId: string,
    payload: {
      topic?: string;
      focus?: string;
      paper_ids?: string[];
      count?: number;
      run_precedent_check?: boolean;
    },
  ) =>
    req<LibraryHypothesesGenerateResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/hypotheses/generate`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  updateLibraryHypothesis: (
    projectId: string,
    hypothesisId: string,
    patch: Partial<
      Pick<
        ResearchHypothesis,
        | 'title'
        | 'gap_summary'
        | 'hypothesis_statement'
        | 'mechanism_rationale'
        | 'status'
        | 'feasibility'
        | 'falsification_test'
      >
    >,
  ) =>
    req<LibraryHypothesisPatchResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/hypotheses/${encodeURIComponent(hypothesisId)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      },
    ),

  deleteLibraryHypothesis: (projectId: string, hypothesisId: string) =>
    req<LibraryHypothesisDeleteResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/hypotheses/${encodeURIComponent(hypothesisId)}`,
      { method: 'DELETE' },
    ),

  runLibraryPrecedentCheck: (
    projectId: string,
    payload: {
      idea_text: string;
      title?: string;
      hypothesis_id?: string;
      sources?: string[];
      limit?: number;
    },
  ) =>
    req<LibraryPrecedentCheckResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/precedent-check`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  listLibraryPrecedentChecks: (projectId: string) =>
    req<LibraryPrecedentChecksListResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/precedent-checks`,
    ),

  runLibraryPairwiseReview: (
    projectId: string,
    payload: { hypothesis_ids: string[]; profile_ids?: string[] },
  ) =>
    req<LibraryPairwiseReviewResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/hypotheses/pairwise-review`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  getLibraryHypothesisHandoffPrompt: (projectId: string, hypothesisId: string) =>
    req<LibraryHypothesisHandoffResponse>(
      `/api/projects/${encodeURIComponent(projectId)}/library/hypotheses/${encodeURIComponent(hypothesisId)}/handoff-prompt`,
      { method: 'POST' },
    ),
};
