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
      column: item.column !== undefined && item.column !== null ? Number(item.column) : undefined,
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
      `/api/projects/${encodeURIComponent(projectId)}/library/papers/${encodeURIComponent(paperId)}/layout?page=${safePage}`,
    );
    return {
      available: true,
      paper_id: String(data.paper_id || paperId),
      page_number: Number(data.page_number || safePage) || safePage,
      total_pages: data.total_pages ? Number(data.total_pages) : undefined,
      width: data.width ? Number(data.width) : undefined,
      height: data.height ? Number(data.height) : undefined,
      blocks: normalizeBlocks(data.blocks, safePage),
      source: 'layout_engine',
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
  const encodedPath = encodeURIComponent(path);
  if (conversationId) {
    return `/api/conversations/${encodeURIComponent(conversationId)}/files/pdf-safe?path=${encodedPath}`;
  }
  return `/api/files/pdf-safe?path=${encodedPath}`;
}

export function exportCitationsUrl(projectId: string, format: 'bibtex' | 'ris' = 'bibtex'): string {
  if (format === 'bibtex') {
    return `/api/projects/${encodeURIComponent(projectId)}/library/bibtex`;
  }
  return `/api/projects/${encodeURIComponent(projectId)}/library/citations/export?format=${encodeURIComponent(format)}`;
}

export async function importCitations(
  projectId: string,
  reqBody: CitationImportRequest,
): Promise<CitationImportResponse> {
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(projectId)}/library/citations/import`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(reqBody),
      },
    );
    return {
      ok: data.ok !== false,
      available: true,
      format: data.format ? String(data.format) : reqBody.format,
      imported: Number(data.imported ?? 0),
      duplicates: Number(data.duplicates ?? 0),
      failed: Number(data.failed ?? 0),
      degraded_fields: Array.isArray(data.degraded_fields)
        ? (data.degraded_fields as CitationImportResponse['degraded_fields'])
        : [],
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
): Promise<ScreeningUpdateResponse> {
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(projectId)}/library/papers/${encodeURIComponent(paperId)}/screening`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ stage, reason: reason?.trim() || undefined }),
      },
    );
    return {
      ok: data.ok !== false,
      available: true,
      paper_id: String(data.paper_id || paperId),
      stage: (data.stage as ScreeningStage) || stage,
      reason: data.reason ? String(data.reason) : reason,
      updated_at: data.updated_at ? String(data.updated_at) : undefined,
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
      `/api/projects/${encodeURIComponent(projectId)}/library/prisma`,
    );
    return {
      available: true,
      project_id: String(data.project_id || projectId),
      identified: Number(data.identified ?? 0),
      duplicates_removed: Number(data.duplicates_removed ?? 0),
      screened: Number(data.screened ?? 0),
      included: Number(data.included ?? 0),
      excluded: Number(data.excluded ?? 0),
      awaiting: Number(data.awaiting ?? 0),
      exclusion_reasons: Array.isArray(data.exclusion_reasons)
        ? (data.exclusion_reasons as PrismaSummaryResponse['exclusion_reasons'])
        : [],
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
  options?: { force?: boolean },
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
    const data = await reqR8<Record<string, unknown>>(`/api/jobs${suffix ? `?${suffix}` : ''}`);
    const jobs = Array.isArray(data.jobs) ? (data.jobs as BackgroundJobItem[]) : [];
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
    return {
      ok: data.ok !== false,
      available: true,
      job_id: jobId,
      status: data.status as CancelJobResponse['status'],
      message: data.message ? String(data.message) : '已发送取消指令',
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
      stopped_conversations: Number(data.stopped_conversations ?? 0),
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

function normalizeBucket(raw: unknown): TokenCostBucket {
  if (!raw || typeof raw !== 'object') return emptyBucket();
  const obj = raw as Record<string, unknown>;
  const providerTokens = Number(obj.provider_tokens ?? 0) || 0;
  const estimatedTokens = Number(obj.estimated_tokens ?? 0) || 0;
  const totalTokens = Number(obj.total_tokens ?? providerTokens + estimatedTokens) || 0;
  const rawCost = obj.estimated_cost_usd;
  const estimatedCost =
    rawCost === null || rawCost === undefined || rawCost === '' ? null : Number(rawCost);
  const rawMeasurement = String(obj.measurement || '').toLowerCase();
  const measurement: TokenCostBucket['measurement'] =
    rawMeasurement === 'provider_reported' ||
    rawMeasurement === 'estimated' ||
    rawMeasurement === 'mixed'
      ? rawMeasurement
      : providerTokens > 0 && estimatedTokens > 0
        ? 'mixed'
        : providerTokens > 0
          ? 'provider_reported'
          : estimatedTokens > 0
            ? 'estimated'
            : 'unknown';
  return {
    provider_tokens: providerTokens,
    estimated_tokens: estimatedTokens,
    total_tokens: totalTokens,
    estimated_cost_usd: estimatedCost !== null && Number.isFinite(estimatedCost) ? estimatedCost : null,
    unknown_price_calls: Number(obj.unknown_price_calls ?? 0) || 0,
    calls: Number(obj.calls ?? 0) || 0,
    measurement,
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
      };
    }
  }
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/conversations/${encodeURIComponent(conversationId)}/usage-summary`,
    );
    return {
      available: true,
      conversation_id: String(data.conversation_id || conversationId),
      session: normalizeBucket(data.session),
      today: normalizeBucket(data.today),
      currency: data.currency ? String(data.currency) : 'USD',
      pricing_note: data.pricing_note ? String(data.pricing_note) : undefined,
      budget_warning: data.budget_warning ? String(data.budget_warning) : null,
    };
  } catch (err) {
    return {
      available: false,
      conversation_id: conversationId,
      session: emptyBucket(),
      today: emptyBucket(),
      message: isUnavailableError(err) ? undefined : errorMessageOf(err),
    };
  }
}

export async function getProjectBudget(
  projectId: string,
  options?: { force?: boolean },
): Promise<ProjectBudget> {
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.usageLedger) {
      return {
        available: false,
        project_id: projectId,
        daily_limit_usd: null,
        monthly_limit_usd: null,
        warn_ratio: 0.8,
        spent_today_usd: null,
        spent_month_usd: null,
        hard_stop: false,
      };
    }
  }
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(projectId)}/budget`,
    );
    return {
      available: true,
      project_id: String(data.project_id || projectId),
      daily_limit_usd:
        data.daily_limit_usd === null || data.daily_limit_usd === undefined
          ? null
          : Number(data.daily_limit_usd),
      monthly_limit_usd:
        data.monthly_limit_usd === null || data.monthly_limit_usd === undefined
          ? null
          : Number(data.monthly_limit_usd),
      warn_ratio: Number(data.warn_ratio ?? 0.8),
      spent_today_usd:
        data.spent_today_usd === null || data.spent_today_usd === undefined
          ? null
          : Number(data.spent_today_usd),
      spent_month_usd:
        data.spent_month_usd === null || data.spent_month_usd === undefined
          ? null
          : Number(data.spent_month_usd),
      hard_stop: Boolean(data.hard_stop),
    };
  } catch (err) {
    return {
      available: false,
      project_id: projectId,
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
): Promise<ProjectBudget> {
  try {
    const data = await reqR8<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(projectId)}/budget`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(reqBody),
      },
    );
    return {
      available: true,
      project_id: String(data.project_id || projectId),
      daily_limit_usd:
        data.daily_limit_usd === null || data.daily_limit_usd === undefined
          ? null
          : Number(data.daily_limit_usd),
      monthly_limit_usd:
        data.monthly_limit_usd === null || data.monthly_limit_usd === undefined
          ? null
          : Number(data.monthly_limit_usd),
      warn_ratio: Number(data.warn_ratio ?? 0.8),
      spent_today_usd:
        data.spent_today_usd === null || data.spent_today_usd === undefined
          ? null
          : Number(data.spent_today_usd),
      spent_month_usd:
        data.spent_month_usd === null || data.spent_month_usd === undefined
          ? null
          : Number(data.spent_month_usd),
      hard_stop: Boolean(data.hard_stop),
    };
  } catch (err) {
    return {
      available: false,
      project_id: projectId,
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
