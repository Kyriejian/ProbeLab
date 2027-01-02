import { api, ApiError } from './api';
import type {
  BackgroundJobItem,
  BackgroundJobsResponse,
  CancelJobResponse,
  CitationImportRequest,
  CitationImportResponse,
  ConversationUsageSummary,
  KillAllActivityResponse,
  PdfLayoutBlock,
  PdfPageLayoutResponse,
  PrismaSummaryResponse,
  ProjectBudget,
  R8Capabilities,
  ScreeningStage,
  ScreeningUpdateResponse,
  TokenCostBucket,
  UpdateProjectBudgetRequest,
} from './types/r8Platform';

let cachedR8Caps: R8Capabilities | null = null;
let cachedR8CapsPromise: Promise<R8Capabilities> | null = null;

function isUnavailableStatus(status: number): boolean {
  return status === 404 || status === 405 || status === 501;
}

function isUnavailableError(err: unknown): boolean {
  return err instanceof ApiError && isUnavailableStatus(err.status);
}

function errorMessageOf(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err || '未知错误');
}

function emptyBucket(): TokenCostBucket {
  return {
    provider_tokens: 0,
    estimated_tokens: 0,
    total_tokens: 0,
    estimated_cost_usd: null,
    unknown_price_calls: 0,
    calls: 0,
    measurement: 'unknown',
  };
}

export function resetR8CapabilitiesCache(): void {
  cachedR8Caps = null;
  cachedR8CapsPromise = null;
}

export function probeR8Capabilities(): Promise<R8Capabilities> {
  if (cachedR8Caps) return Promise.resolve(cachedR8Caps);
  if (!cachedR8CapsPromise) {
    cachedR8CapsPromise = api
      .meta()
      .then((m) => {
        const caps = (m && (m as { capabilities?: Record<string, unknown> }).capabilities) || {};
        const hasPlatform = Boolean(caps.r8_platform);
        const resolved: R8Capabilities = {
          pdfLayout: Boolean(hasPlatform || caps.pdf_layout || caps.r8_pdf_layout),
          pdfSafe: Boolean(hasPlatform || caps.pdf_safe || caps.r8_pdf_safe || caps.workspace_pdf_preview),
          citationsIo: Boolean(hasPlatform || caps.citations_io || caps.ris_io || caps.bibtex_import),
          prisma: Boolean(hasPlatform || caps.prisma || caps.screening || caps.prisma_screening),
          jobs: Boolean(hasPlatform || caps.background_jobs || caps.jobs || caps.kill_switch),
          usageLedger: Boolean(hasPlatform || caps.usage_ledger || caps.token_ledger || caps.project_budget),
        };
        cachedR8Caps = resolved;
        return resolved;
      })
      .catch(() => {
        cachedR8CapsPromise = null;
        return {
          pdfLayout: false,
          pdfSafe: false,
          citationsIo: false,
          prisma: false,
          jobs: false,
          usageLedger: false,
        };
      });
  }
  return cachedR8CapsPromise;
}

async function reqR8<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    const txt = await resp.text();
    try {
      const data = JSON.parse(txt) as { detail?: string; error?: string; message?: string };
      msg = data.detail || data.error || data.message || msg;
    } catch {
      if (txt) msg = txt.slice(0, 260);
    }
    throw new ApiError(resp.status, msg);
  }
  return (await resp.json()) as T;
}

function normalizeBlockColumn(raw: unknown): number | undefined {
  if (raw === null || raw === undefined || raw === '') return undefined;
  if (typeof raw === 'number' && Number.isFinite(raw)) return raw;
  const s = String(raw).trim().toLowerCase();
  if (s === 'left' || s === 'single') return 0;
  if (s === 'right') return 1;
  if (s === 'span' || s === 'full') return undefined;
  const num = Number(s);
  return Number.isFinite(num) ? num : undefined;
}

function normalizeJobStatus(raw: unknown): BackgroundJobItem['status'] {
  const s = String(raw || '').trim().toLowerCase();
  if (s === 'pending' || s === 'queued') return 'queued';
  if (s === 'running') return 'running';
  if (s === 'interrupted') return 'interrupted';
  if (s === 'cancelling') return 'cancelling';
  if (s === 'cancelled') return 'cancelled';
  if (s === 'done' || s === 'completed') return 'completed';
  if (s === 'failed') return 'failed';
  return 'failed';
}

function normalizeJobItem(raw: Record<string, unknown>): BackgroundJobItem {
  const rawStatus = String(raw.status || '').trim().toLowerCase();
  const status = normalizeJobStatus(rawStatus);
  const rawProg = raw.progress;
  let progress: number | null = null;
  if (typeof rawProg === 'number' && Number.isFinite(rawProg)) {
    progress = rawProg >= 0 && rawProg <= 1 ? rawProg * 100 : rawProg;
  }
  return {
    job_id: String(raw.job_id || raw.id || ''),
    kind: String(raw.kind || raw.job_type || 'generic'),
    title: String(raw.title || raw.kind || raw.job_type || '后台任务'),
    status,
    project_id: raw.project_id ? String(raw.project_id) : null,
    conversation_id: raw.conversation_id ? String(raw.conversation_id) : null,
    progress,
    message: raw.message ? String(raw.message) : raw.error ? String(raw.error) : null,
    cancellable:
      typeof raw.cancellable === 'boolean'
        ? raw.cancellable
        : status === 'queued' || status === 'running' || status === 'cancelling',
    created_at: (raw.created_at as string | number | undefined) ?? undefined,
    started_at: (raw.started_at as string | number | null | undefined) ?? null,
    updated_at: (raw.updated_at as string | number | null | undefined) ?? null,
  };
}

function toBackendScreeningStage(stage: ScreeningStage): string {
  switch (stage) {
    case 'identified':
      return 'identification';
    case 'screened':
      return 'screening';
    case 'awaiting':
      return 'eligibility';
    default:
      return stage;
  }
}

function normalizeBlocks(raw: unknown, defaultPage: number): PdfLayoutBlock[] {
  const list = Array.isArray(raw) ? raw : [];
  const out: PdfLayoutBlock[] = [];
  for (let i = 0; i < list.length; i += 1) {
    const item = list[i] as Record<string, unknown> | null;
    if (!item || typeof item !== 'object') continue;
    const text = String(item.text || '').trim();
    if (!text) continue;
    out.push({
      block_id: String(item.block_id || item.id || `p${defaultPage}-b${i + 1}`),
      page_number: Number(item.page_number || defaultPage) || defaultPage,
      column: normalizeBlockColumn(item.column),
      order: item.order !== undefined && item.order !== null ? Number(item.order) : i,
      section: item.section ? String(item.section) : undefined,
      kind: item.kind ? String(item.kind) : undefined,
      text,
      bbox: Array.isArray(item.bbox) && item.bbox.length === 4 ? (item.bbox as [number, number, number, number]) : null,
      source_scope: item.source_scope ? String(item.source_scope) : undefined,
    });
  }
  return out;
}

export async function getPdfPageLayout(
  projectId: string,
  paperId: string,
  page = 1,
  options?: { force?: boolean },
): Promise<PdfPageLayoutResponse> {
  const safePage = page > 0 ? Math.floor(page) : 1;
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.pdfLayout) {
      return {
        available: false,
        paper_id: paperId,
        page_number: safePage,
        blocks: [],
        source: 'unavailable',
      };
    }
  }
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(projectId)}/library/papers/${encodeURIComponent(paperId)}/page-layout?page=${safePage}`,
    );
    const blocks = normalizeBlocks(data.blocks, safePage);
    const totalPagesRaw = data.total_pages ?? data.page_count;
    const coordMode = String(data.coordinate_mode || '');
    return {
      available: true,
      paper_id: String(data.paper_id || paperId),
      page_number: Number(data.page_number || safePage) || safePage,
      total_pages: totalPagesRaw !== undefined && totalPagesRaw !== null && Number(totalPagesRaw) > 0 ? Number(totalPagesRaw) : undefined,
      width: Number(data.width ?? data.page_width) || undefined,
      height: Number(data.height ?? data.page_height) || undefined,
      blocks,
      source: coordMode === 'pdf_blocks' && blocks.length > 0 ? 'layout_engine' : blocks.length > 0 ? 'chunks_fallback' : 'unavailable',
    };
  } catch (err) {
    return {
      available: false,
      paper_id: paperId,
      page_number: safePage,
      blocks: [],
      source: 'unavailable',
      notice: isUnavailableError(err) ? undefined : errorMessageOf(err),
    };
  }
}

export function getPdfSafeUrl(projectId: string, paperId: string, page?: number): string {
  const base = `/api/projects/${encodeURIComponent(projectId)}/library/papers/${encodeURIComponent(paperId)}/pdf-safe`;
  return page && page > 0 ? `${base}#page=${Math.floor(page)}` : base;
}

export function getWorkspacePdfPreviewUrl(path: string, conversationId?: string): string {
  const qs = new URLSearchParams({ path });
  if (conversationId) qs.set('conversation_id', conversationId);
  return `/api/files/pdf-preview?${qs.toString()}`;
}

export function exportCitationsUrl(projectId: string, format: 'bibtex' | 'ris' = 'bibtex'): string {
  return `/api/projects/${encodeURIComponent(projectId)}/library/export-citations?format=${encodeURIComponent(format)}`;
}

export async function importCitations(
  projectId: string,
  reqBody: CitationImportRequest,
): Promise<CitationImportResponse> {
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(projectId)}/library/import-citations`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(reqBody),
      },
    );
    const warnings = Array.isArray(data.warnings) ? data.warnings.map((w) => String(w)) : [];
    const degraded = Array.isArray(data.degraded_fields)
      ? (data.degraded_fields as CitationImportResponse['degraded_fields'])
      : warnings.map((reason) => ({ reason }));
    return {
      ok: data.ok !== false,
      available: true,
      format: data.format
        ? String(data.format)
        : data.format_detected
          ? String(data.format_detected)
          : reqBody.format,
      imported: Number(data.imported ?? data.imported_count ?? 0),
      duplicates: Number(data.duplicates ?? data.duplicate_count ?? 0),
      failed: Number(data.failed ?? data.skipped_count ?? 0),
      degraded_fields: degraded,
      errors: Array.isArray(data.errors) ? data.errors.map(String) : [],
      message: data.message ? String(data.message) : undefined,
    };
  } catch (err) {
    if (isUnavailableError(err)) {
      return {
        ok: false,
        available: false,
        imported: 0,
        duplicates: 0,
        failed: 0,
        degraded_fields: [],
        errors: [],
        message: '当前运行的服务尚未启用题录批量导入功能；您仍可使用「自动检索建库」或「上传本地 PDF」。',
      };
    }
    return {
      ok: false,
      available: true,
      imported: 0,
      duplicates: 0,
      failed: 0,
      degraded_fields: [],
      errors: [errorMessageOf(err)],
      message: `题录导入未完成：${errorMessageOf(err)}`,
    };
  }
}

export async function updatePaperScreening(
  projectId: string,
  paperId: string,
  stage: ScreeningStage,
  reason?: string,
  options?: { force?: boolean },
): Promise<ScreeningUpdateResponse> {
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.prisma) {
      return {
        ok: false,
        available: false,
        paper_id: paperId,
        stage,
        reason,
        message: '当前运行的服务尚未启用筛查状态持久化。',
      };
    }
  }
  const pid = projectId && projectId !== 'all' ? projectId : 'default';
  try {
    const backendStage = toBackendScreeningStage(stage);
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(pid)}/library/papers/${encodeURIComponent(paperId)}/screening`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          screening_stage: backendStage,
          exclude_reason: reason?.trim() || undefined,
        }),
      },
    );
    const paperObj = data.paper && typeof data.paper === 'object' ? (data.paper as Record<string, unknown>) : null;
    return {
      ok: data.ok !== false,
      available: true,
      paper_id: String(data.paper_id || paperObj?.id || paperId),
      stage: ((data.stage || paperObj?.screening_stage) as ScreeningStage) || (backendStage as ScreeningStage),
      reason:
        data.reason !== undefined
          ? String(data.reason)
          : paperObj?.exclude_reason !== undefined
            ? String(paperObj.exclude_reason)
            : reason,
      updated_at:
        data.updated_at !== undefined
          ? String(data.updated_at)
          : paperObj?.updated_at !== undefined
            ? String(paperObj.updated_at)
            : undefined,
    };
  } catch (err) {
    if (isUnavailableError(err)) {
      return {
        ok: false,
        available: false,
        paper_id: paperId,
        stage,
        reason,
        message: '当前运行的服务尚未启用筛查状态持久化，已仅在本地视图暂存提示。',
      };
    }
    return {
      ok: false,
      available: true,
      paper_id: paperId,
      stage,
      reason,
      message: `筛查状态更新失败：${errorMessageOf(err)}`,
    };
  }
}

export async function getPrismaSummary(
  projectId: string,
  options?: { force?: boolean },
): Promise<PrismaSummaryResponse> {
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.prisma) {
      return {
        available: false,
        project_id: projectId,
        identified: 0,
        duplicates_removed: 0,
        screened: 0,
        included: 0,
        excluded: 0,
        awaiting: 0,
        exclusion_reasons: [],
      };
    }
  }
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(projectId)}/library/prisma-summary`,
    );
    const stages =
      data.stages && typeof data.stages === 'object'
        ? (data.stages as Record<string, unknown>)
        : {};
    const funnel =
      data.funnel && typeof data.funnel === 'object'
        ? (data.funnel as Record<string, unknown>)
        : {};
    const hasStages = Object.keys(stages).length > 0;
    const awaitingFromStages =
      Number(stages.identification ?? 0) +
      Number(stages.screening ?? 0) +
      Number(stages.eligibility ?? 0);
    const exclusionReasons = Array.isArray(data.exclusion_reasons)
      ? (data.exclusion_reasons as PrismaSummaryResponse['exclusion_reasons'])
      : Array.isArray(data.excluded_reasons)
        ? (data.excluded_reasons as PrismaSummaryResponse['exclusion_reasons'])
        : [];
    return {
      available: true,
      project_id: String(data.project_id || projectId),
      identified: Number(data.identified ?? funnel.identified ?? data.total ?? 0),
      duplicates_removed: Number(data.duplicates_removed ?? 0),
      screened: Number(data.screened ?? funnel.screened ?? 0),
      included: Number(data.included ?? stages.included ?? funnel.included ?? 0),
      excluded: Number(data.excluded ?? stages.excluded ?? funnel.excluded ?? 0),
      awaiting: Number(data.awaiting ?? (hasStages ? awaitingFromStages : 0)),
      exclusion_reasons: exclusionReasons,
      updated_at: data.updated_at ? String(data.updated_at) : undefined,
    };
  } catch (err) {
    return {
      available: false,
      project_id: projectId,
      identified: 0,
      duplicates_removed: 0,
      screened: 0,
      included: 0,
      excluded: 0,
      awaiting: 0,
      exclusion_reasons: [],
      message: isUnavailableError(err) ? undefined : errorMessageOf(err),
    };
  }
}

export async function listBackgroundJobs(
  projectId?: string,
  activeOnly = false,
  options?: { force?: boolean; signal?: AbortSignal },
): Promise<BackgroundJobsResponse> {
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.jobs) {
      return { available: false, jobs: [], active_count: 0 };
    }
  }
  const qs = new URLSearchParams();
  if (projectId && projectId !== 'all') qs.set('project_id', projectId);
  if (activeOnly) qs.set('active_only', 'true');
  const suffix = qs.toString();
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/jobs${suffix ? `?${suffix}` : ''}`,
      options?.signal ? { signal: options.signal } : undefined,
    );
    const rawJobs = Array.isArray(data.jobs) ? data.jobs : [];
    const jobs = rawJobs
      .filter((j): j is Record<string, unknown> => Boolean(j && typeof j === 'object'))
      .map(normalizeJobItem)
      .filter((j) => Boolean(j.job_id));
    const activeCount =
      data.active_count !== undefined
        ? Number(data.active_count)
        : jobs.filter((j) => j.status === 'running' || j.status === 'queued' || j.status === 'cancelling').length;
    return {
      available: true,
      jobs,
      active_count: activeCount,
    };
  } catch (err) {
    return {
      available: false,
      jobs: [],
      active_count: 0,
      message: isUnavailableError(err) ? undefined : errorMessageOf(err),
    };
  }
}

export async function cancelBackgroundJob(jobId: string): Promise<CancelJobResponse> {
  try {
    const data = await reqR8<Record<string, unknown>>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: 'POST',
    });
    const jobObj = data.job && typeof data.job === 'object' ? (data.job as Record<string, unknown>) : null;
    const rawStatus = data.status ?? jobObj?.status;
    return {
      ok: data.ok !== false,
      available: true,
      job_id: String(jobObj?.id || jobId),
      status: rawStatus !== undefined ? normalizeJobStatus(rawStatus) : undefined,
      message: data.message ? String(data.message) : jobObj?.message ? String(jobObj.message) : '已发送取消指令',
    };
  } catch (err) {
    if (isUnavailableError(err)) {
      return { ok: false, available: false, job_id: jobId, message: '当前服务尚未启用后台任务取消接口。' };
    }
    return { ok: false, available: true, job_id: jobId, message: `取消任务失败：${errorMessageOf(err)}` };
  }
}

export async function killAllActivity(): Promise<KillAllActivityResponse> {
  try {
    const data = await reqR8<Record<string, unknown>>('/api/jobs/kill-all', {
      method: 'POST',
    });
    return {
      ok: data.ok !== false,
      available: true,
      cancelled_jobs: Number(data.cancelled_jobs ?? 0),
      stopped_conversations: Number(data.stopped_conversations ?? data.cancelled_runs ?? 0),
      message: data.message ? String(data.message) : undefined,
    };
  } catch (err) {
    if (isUnavailableError(err)) {
      return {
        ok: false,
        available: false,
        cancelled_jobs: 0,
        stopped_conversations: 0,
        message: '当前服务尚未启用全局急停接口；可在对话中直接点击「停止生成」。',
      };
    }
    return {
      ok: false,
      available: true,
      cancelled_jobs: 0,
      stopped_conversations: 0,
      message: `急停执行失败：${errorMessageOf(err)}`,
    };
  }
}

function resolveMeasurement(providerTokens: number, estimatedTokens: number, rawMeasurement?: unknown): TokenCostBucket['measurement'] {
  const s = String(rawMeasurement || '').toLowerCase();
  if (s === 'provider_reported' || s === 'estimated' || s === 'mixed') return s;
  if (providerTokens > 0 && estimatedTokens > 0) return 'mixed';
  if (providerTokens > 0) return 'provider_reported';
  if (estimatedTokens > 0) return 'estimated';
  return 'unknown';
}

function normalizeAggregateBucket(
  obj: Record<string, unknown>,
  byModelRaw?: unknown,
  recentRaw?: unknown,
): TokenCostBucket {
  const totalCalls = Number(obj.total_calls ?? obj.calls ?? 0) || 0;
  const unknownCalls =
    Number(obj.unpriced_calls ?? obj.unknown_price_calls ?? obj.unknown_pricing_calls ?? 0) || 0;
  const totalTokens = Number(obj.total_tokens ?? 0) || 0;
  const estCalls = Number(obj.estimated_calls ?? 0) || 0;
  const provCalls = Number(obj.provider_reported_calls ?? 0) || 0;
  const costStatus = String(obj.cost_status || '').toLowerCase();
  const rawCost = obj.estimated_cost_usd;
  const numCost = rawCost === null || rawCost === undefined || rawCost === '' ? null : Number(rawCost);
  const estimatedCost =
    costStatus === 'unknown_model_pricing' && (!numCost || numCost === 0)
      ? null
      : numCost !== null && Number.isFinite(numCost)
        ? numCost
        : null;

  let providerTokens = 0;
  let estimatedTokens = 0;
  const hasExplicitSplit =
    obj.provider_tokens !== undefined || obj.estimated_tokens !== undefined;
  if (hasExplicitSplit) {
    providerTokens = Number(obj.provider_tokens ?? 0) || 0;
    estimatedTokens = Number(obj.estimated_tokens ?? 0) || 0;
  } else if (estCalls === 0 && provCalls > 0) {
    providerTokens = totalTokens;
  } else if (provCalls === 0 && estCalls > 0) {
    estimatedTokens = totalTokens;
  } else {
    const recent = Array.isArray(recentRaw)
      ? recentRaw.filter((r): r is Record<string, unknown> => Boolean(r && typeof r === 'object'))
      : [];
    if (recent.length > 0 && recent.length >= totalCalls) {
      for (const r of recent) {
        const tt = Number(r.total_tokens ?? 0) || 0;
        if (r.usage_estimated) estimatedTokens += tt;
        else providerTokens += tt;
      }
    } else if (totalTokens > 0) {
      const byModel = Array.isArray(byModelRaw)
        ? byModelRaw.filter((m): m is Record<string, unknown> => Boolean(m && typeof m === 'object'))
        : [];
      let knownProv = 0;
      let knownEst = 0;
      for (const m of byModel) {
        const mt = Number(m.total_tokens ?? 0) || 0;
        const mp = Number(m.provider_reported_calls ?? 0) || 0;
        const me = Number(m.estimated_calls ?? 0) || 0;
        if (mp > 0 && me === 0) knownProv += mt;
        else if (me > 0 && mp === 0) knownEst += mt;
      }
      const remaining = Math.max(0, totalTokens - knownProv - knownEst);
      const totalAttributedCalls = provCalls + estCalls;
      if (remaining > 0 && totalAttributedCalls > 0) {
        const addProv = Math.round((remaining * provCalls) / totalAttributedCalls);
        providerTokens = knownProv + addProv;
        estimatedTokens = knownEst + (remaining - addProv);
      } else {
        providerTokens = knownProv;
        estimatedTokens = knownEst;
      }
    }
  }

  const resolvedTotal =
    totalTokens > 0 ? totalTokens : providerTokens + estimatedTokens;
  return {
    provider_tokens: providerTokens,
    estimated_tokens: estimatedTokens,
    total_tokens: resolvedTotal,
    estimated_cost_usd: estimatedCost,
    unknown_price_calls: unknownCalls,
    calls: totalCalls,
    measurement: resolveMeasurement(providerTokens, estimatedTokens, obj.measurement),
  };
}

export async function getConversationUsageSummary(
  conversationId: string,
  options?: { force?: boolean },
): Promise<ConversationUsageSummary> {
  if (!conversationId) {
    return {
      available: false,
      conversation_id: '',
      session: emptyBucket(),
      today: emptyBucket(),
      today_scope: 'session',
    };
  }
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.usageLedger) {
      return {
        available: false,
        conversation_id: conversationId,
        session: emptyBucket(),
        today: emptyBucket(),
        today_scope: 'session',
      };
    }
  }
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/conversations/${encodeURIComponent(conversationId)}/usage-summary`,
    );

    const recent = Array.isArray(data.recent)
      ? (data.recent.filter((r) => Boolean(r && typeof r === 'object')) as Array<Record<string, unknown>>)
      : [];

    const sessionObj =
      data.session && typeof data.session === 'object'
        ? (data.session as Record<string, unknown>)
        : data;
    const sessionBucket = normalizeAggregateBucket(sessionObj, data.by_model, recent);

    let todayBucket: TokenCostBucket;
    let todayScope: 'global' | 'session' = 'session';
    const backendTodayGlobal =
      data.today_global && typeof data.today_global === 'object'
        ? (data.today_global as Record<string, unknown>)
        : null;

    if (backendTodayGlobal) {
      todayBucket = normalizeAggregateBucket(backendTodayGlobal);
      todayScope = 'global';
    } else {
      const infraUsage = await reqR8<Record<string, unknown>>('/api/infra/usage?days=1').catch(() => null);
      if (
        infraUsage &&
        typeof infraUsage === 'object' &&
        ((infraUsage.today && typeof infraUsage.today === 'object') ||
          (infraUsage.summary && typeof infraUsage.summary === 'object'))
      ) {
        const globalRaw = (
          infraUsage.today && typeof infraUsage.today === 'object'
            ? infraUsage.today
            : infraUsage.summary
        ) as Record<string, unknown>;
        todayBucket = normalizeAggregateBucket(globalRaw, infraUsage.by_model, infraUsage.recent);
        todayScope = 'global';
      } else if (data.today && typeof data.today === 'object') {
        todayBucket = normalizeAggregateBucket(data.today as Record<string, unknown>);
        todayScope = 'session';
      } else {
        const startOfDaySec = new Date().setHours(0, 0, 0, 0) / 1000;
        const todayRows = recent.filter((r) => Number(r.created_at ?? 0) >= startOfDaySec);
        let tProv = 0;
        let tEst = 0;
        let tCost = 0;
        let tUnknown = 0;
        for (const r of todayRows) {
          const tt = Number(r.total_tokens ?? 0) || 0;
          if (r.usage_estimated) tEst += tt;
          else tProv += tt;
          const rc = Number(r.estimated_cost_usd ?? 0) || 0;
          if (rc > 0) tCost += rc;
          else if (!r.is_local && tt > 0) tUnknown += 1;
        }
        todayBucket = {
          provider_tokens: tProv,
          estimated_tokens: tEst,
          total_tokens: tProv + tEst,
          estimated_cost_usd: tUnknown > 0 && tCost === 0 ? null : tCost,
          unknown_price_calls: tUnknown,
          calls: todayRows.length,
          measurement: resolveMeasurement(tProv, tEst),
        };
        todayScope = 'session';
      }
    }

    const budgetObj =
      data.budget && typeof data.budget === 'object' ? (data.budget as Record<string, unknown>) : null;
    const budgetWarning = data.budget_warning
      ? String(data.budget_warning)
      : budgetObj?.warning
        ? String(budgetObj.warning)
        : null;
    return {
      available: true,
      conversation_id: String(data.conversation_id || conversationId),
      session: sessionBucket,
      today: todayBucket,
      today_scope: todayScope,
      currency: data.currency ? String(data.currency) : 'USD',
      pricing_note: data.pricing_note
        ? String(data.pricing_note)
        : data.cost_note
          ? String(data.cost_note)
          : undefined,
      budget_warning: budgetWarning,
    };
  } catch (err) {
    return {
      available: false,
      conversation_id: conversationId,
      session: emptyBucket(),
      today: emptyBucket(),
      today_scope: 'session',
      message: isUnavailableError(err) ? undefined : errorMessageOf(err),
    };
  }
}

export async function getProjectBudget(
  projectId: string,
  options?: { force?: boolean; period?: string },
): Promise<ProjectBudget> {
  const pid = projectId && projectId !== 'all' ? projectId : 'default';
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.usageLedger) {
      return {
        available: false,
        project_id: pid,
        daily_limit_usd: null,
        monthly_limit_usd: null,
        warn_ratio: 0.8,
        spent_today_usd: null,
        spent_month_usd: null,
        hard_stop: false,
      };
    }
  }
  const periodParam = options?.period ? `?period=${encodeURIComponent(options.period)}` : '';
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(pid)}/budget${periodParam}`,
    );
    const period = String(data.period || options?.period || 'monthly').toLowerCase();
    const hardUsd = Number(data.hard_usd ?? 0) || 0;
    const softUsd = Number(data.soft_usd ?? 0) || 0;
    const spentUsd =
      data.spent_usd === null || data.spent_usd === undefined ? null : Number(data.spent_usd);
    const limitFromBackend = hardUsd > 0 ? hardUsd : softUsd > 0 ? softUsd : null;
    return {
      available: true,
      project_id: String(data.project_id || pid),
      daily_limit_usd:
        data.daily_limit_usd !== undefined && data.daily_limit_usd !== null
          ? Number(data.daily_limit_usd)
          : period === 'daily'
            ? limitFromBackend
            : null,
      monthly_limit_usd:
        data.monthly_limit_usd !== undefined && data.monthly_limit_usd !== null
          ? Number(data.monthly_limit_usd)
          : period === 'monthly'
            ? limitFromBackend
            : null,
      warn_ratio:
        data.warn_ratio !== undefined
          ? Number(data.warn_ratio)
          : hardUsd > 0 && softUsd > 0
            ? Math.min(1, softUsd / hardUsd)
            : 0.8,
      spent_today_usd:
        data.spent_today_usd !== undefined && data.spent_today_usd !== null
          ? Number(data.spent_today_usd)
          : period === 'daily'
            ? spentUsd
            : null,
      spent_month_usd:
        data.spent_month_usd !== undefined && data.spent_month_usd !== null
          ? Number(data.spent_month_usd)
          : period === 'monthly'
            ? spentUsd
            : null,
      hard_stop: Boolean(data.hard_stop ?? data.hard_exceeded ?? (hardUsd > 0)),
      period,
      configured: Boolean(data.configured ?? (softUsd > 0 || hardUsd > 0)),
      soft_usd: softUsd,
      hard_usd: hardUsd,
      spent_usd: spentUsd,
      soft_exceeded: Boolean(data.soft_exceeded),
      hard_exceeded: Boolean(data.hard_exceeded),
      allowed: data.allowed !== false,
      status: data.status ? String(data.status) : undefined,
      warning: data.warning ? String(data.warning) : undefined,
    };
  } catch (err) {
    return {
      available: false,
      project_id: pid,
      daily_limit_usd: null,
      monthly_limit_usd: null,
      warn_ratio: 0.8,
      spent_today_usd: null,
      spent_month_usd: null,
      hard_stop: false,
      message: isUnavailableError(err) ? undefined : errorMessageOf(err),
    };
  }
}

export async function updateProjectBudget(
  projectId: string,
  reqBody: UpdateProjectBudgetRequest,
  options?: { force?: boolean },
): Promise<ProjectBudget> {
  const pid = projectId && projectId !== 'all' ? projectId : 'default';
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.usageLedger) {
      return {
        available: false,
        project_id: pid,
        daily_limit_usd: reqBody.daily_limit_usd ?? null,
        monthly_limit_usd: reqBody.monthly_limit_usd ?? null,
        warn_ratio: reqBody.warn_ratio ?? 0.8,
        spent_today_usd: null,
        spent_month_usd: null,
        hard_stop: Boolean(reqBody.hard_stop),
        message: '当前运行的服务尚未启用项目预算接口。',
      };
    }
  }
  try {
    const period =
      reqBody.period ||
      (reqBody.monthly_limit_usd !== undefined && reqBody.monthly_limit_usd !== null
        ? 'monthly'
        : reqBody.daily_limit_usd !== undefined && reqBody.daily_limit_usd !== null
          ? 'daily'
          : 'monthly');
    const explicitSoftHard = reqBody.soft_usd !== undefined || reqBody.hard_usd !== undefined;
    const hardUsd = explicitSoftHard
      ? Math.max(0, Number(reqBody.hard_usd ?? 0) || 0)
      : period === 'daily'
        ? Number(reqBody.daily_limit_usd ?? 0) || 0
        : Number(reqBody.monthly_limit_usd ?? 0) || 0;
    const warnRatio = Number(reqBody.warn_ratio ?? 0.8);
    const softUsd = explicitSoftHard
      ? Math.max(0, Number(reqBody.soft_usd ?? 0) || 0)
      : hardUsd > 0
        ? Math.max(0, hardUsd * Math.min(1, warnRatio))
        : 0;
    const effectiveHard = !explicitSoftHard && reqBody.hard_stop === false ? 0 : hardUsd;
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(pid)}/budget`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          period,
          soft_usd: softUsd,
          hard_usd: effectiveHard,
        }),
      },
    );
    const spentUsd =
      data.spent_usd === null || data.spent_usd === undefined ? null : Number(data.spent_usd);
    const resHard = Number(data.hard_usd ?? effectiveHard) || 0;
    const resSoft = Number(data.soft_usd ?? softUsd) || 0;
    return {
      available: true,
      project_id: String(data.project_id || pid),
      daily_limit_usd:
        data.daily_limit_usd !== undefined && data.daily_limit_usd !== null
          ? Number(data.daily_limit_usd)
          : period === 'daily'
            ? resHard || resSoft || null
            : null,
      monthly_limit_usd:
        data.monthly_limit_usd !== undefined && data.monthly_limit_usd !== null
          ? Number(data.monthly_limit_usd)
          : period === 'monthly'
            ? resHard || resSoft || null
            : null,
      warn_ratio: resHard > 0 && resSoft > 0 ? Math.min(1, resSoft / resHard) : warnRatio,
      spent_today_usd:
        data.spent_today_usd !== undefined && data.spent_today_usd !== null
          ? Number(data.spent_today_usd)
          : period === 'daily'
            ? spentUsd
            : null,
      spent_month_usd:
        data.spent_month_usd !== undefined && data.spent_month_usd !== null
          ? Number(data.spent_month_usd)
          : period === 'monthly'
            ? spentUsd
            : null,
      hard_stop: Boolean(data.hard_stop ?? data.hard_exceeded ?? (resHard > 0)),
      period: String(data.period || period),
      configured: Boolean(data.configured ?? (resSoft > 0 || resHard > 0)),
      soft_usd: resSoft,
      hard_usd: resHard,
      spent_usd: spentUsd,
      soft_exceeded: Boolean(data.soft_exceeded),
      hard_exceeded: Boolean(data.hard_exceeded),
      allowed: data.allowed !== false,
      status: data.status ? String(data.status) : undefined,
      warning: data.warning ? String(data.warning) : undefined,
    };
  } catch (err) {
    return {
      available: false,
      project_id: pid,
      daily_limit_usd: reqBody.daily_limit_usd ?? null,
      monthly_limit_usd: reqBody.monthly_limit_usd ?? null,
      warn_ratio: reqBody.warn_ratio ?? 0.8,
      spent_today_usd: null,
      spent_month_usd: null,
      hard_stop: Boolean(reqBody.hard_stop),
      message: isUnavailableError(err)
        ? '当前运行的服务尚未启用项目预算接口。'
        : `预算更新失败：${errorMessageOf(err)}`,
    };
  }
}
