import type {
  AnalysisRunRecord,
  PaperQualityGateReport,
  PaperQualityGateSummary,
  QualityGateCheckItem,
  QualityGateIssueItem,
  QualityGateStatus,
  R8Capabilities,
  StaleLineageEdge,
} from './types/r8Integrity';

let cachedR8Caps: R8Capabilities | null = null;
let cachedR8CapsPromise: Promise<R8Capabilities> | null = null;

function isUnavailableStatus(status: number): boolean {
  return status === 404 || status === 405 || status === 501 || status === 502 || status === 503;
}

function hasPathPattern(paths: Record<string, unknown>, matcher: (path: string) => boolean): boolean {
  return Object.keys(paths).some(matcher);
}

/**
 * Probe R8 integrity capabilities via `/api/meta` first, with `/openapi.json`
 * fallback for older servers. Never poisons the cache on transient non-OK responses.
 */
export function probeR8Capabilities(force = false): Promise<R8Capabilities> {
  if (!force && cachedR8Caps) return Promise.resolve(cachedR8Caps);
  if (!force && cachedR8CapsPromise) return cachedR8CapsPromise;

  const fallbackOpenApi = async (): Promise<R8Capabilities> => {
    const resp = await fetch('/openapi.json', { headers: { Accept: 'application/json' } });
    if (!resp.ok) {
      cachedR8CapsPromise = null;
      return { analysisRuns: false, lineage: false, qualityGate: false };
    }
    const data = (await resp.json()) as { paths?: Record<string, unknown> };
    const paths = data && typeof data.paths === 'object' && data.paths ? data.paths : {};
    const resolved: R8Capabilities = {
      analysisRuns: hasPathPattern(paths, (k) => k.includes('/analysis-runs')),
      lineage: hasPathPattern(paths, (k) => k.includes('/lineage/stale') || k.includes('/lineage/')),
      qualityGate: hasPathPattern(paths, (k) => k.includes('/quality-gate')),
    };
    cachedR8Caps = resolved;
    return resolved;
  };

  const p = fetch('/api/meta', { headers: { Accept: 'application/json' } })
    .then(async (resp) => {
      if (!resp.ok) {
        return await fallbackOpenApi();
      }
      const data = (await resp.json()) as { capabilities?: Record<string, unknown> };
      const caps =
        data && typeof data.capabilities === 'object' && data.capabilities ? data.capabilities : {};
      const hasAnyIntegrityKey =
        'r8_integrity' in caps ||
        'analysis_runs' in caps ||
        'entity_lineage' in caps ||
        'quality_gate' in caps;
      if (!hasAnyIntegrityKey) {
        return await fallbackOpenApi();
      }
      const hasIntegrity = Boolean(caps.r8_integrity);
      const resolved: R8Capabilities = {
        analysisRuns: Boolean(hasIntegrity || caps.analysis_runs),
        lineage: Boolean(hasIntegrity || caps.entity_lineage),
        qualityGate: Boolean(hasIntegrity || caps.quality_gate),
      };
      cachedR8Caps = resolved;
      return resolved;
    })
    .catch(() => {
      cachedR8CapsPromise = null;
      return { analysisRuns: false, lineage: false, qualityGate: false };
    });

  cachedR8CapsPromise = p;
  return p;
}

function normalizePid(projectId?: string): string {
  const clean = (projectId || '').trim();
  return clean && clean !== 'all' ? clean : 'default';
}

function normalizeRuns(raw: unknown, projectId: string): AnalysisRunRecord[] {
  const list = Array.isArray(raw)
    ? raw
    : raw && typeof raw === 'object'
      ? ((raw as { runs?: unknown; items?: unknown; analysis_runs?: unknown }).runs ??
          (raw as { items?: unknown }).items ??
          (raw as { analysis_runs?: unknown }).analysis_runs ??
          [])
      : [];
  if (!Array.isArray(list)) return [];
  return list
    .filter((row): row is Record<string, unknown> => Boolean(row && typeof row === 'object'))
    .map((row) => {
      const inputSnapshot =
        row.input_snapshot && typeof row.input_snapshot === 'object'
          ? (row.input_snapshot as Record<string, unknown>)
          : undefined;
      const resolvedData =
        row.data && typeof row.data === 'object'
          ? (row.data as Record<string, unknown>)
          : inputSnapshot && inputSnapshot.data && typeof inputSnapshot.data === 'object'
            ? (inputSnapshot.data as Record<string, unknown>)
            : inputSnapshot && (Array.isArray(inputSnapshot.x) || Array.isArray(inputSnapshot.X))
              ? inputSnapshot
              : undefined;
      const resolvedOptions =
        row.options && typeof row.options === 'object'
          ? (row.options as Record<string, unknown>)
          : row.params && typeof row.params === 'object'
            ? (row.params as Record<string, unknown>)
            : inputSnapshot && inputSnapshot.options && typeof inputSnapshot.options === 'object'
              ? (inputSnapshot.options as Record<string, unknown>)
              : undefined;
      const resolvedKind = String(row.kind || row.run_kind || (row.model_type ? 'curve_fit' : 'stats_test'));
      return {
        id: String(row.id || row.run_id || ''),
        project_id: String(row.project_id || projectId),
        kind: resolvedKind,
        test_type: typeof row.test_type === 'string' ? row.test_type : undefined,
        model_type:
          typeof row.model_type === 'string'
            ? row.model_type
            : resolvedKind === 'curve_fit' && typeof row.test_type === 'string'
              ? row.test_type
              : undefined,
        method: typeof row.method === 'string' ? row.method : undefined,
        dataset_label: typeof row.dataset_label === 'string' ? row.dataset_label : undefined,
        dataset_sha256:
          typeof row.dataset_sha256 === 'string'
            ? row.dataset_sha256
            : typeof row.data_sha256 === 'string'
              ? row.data_sha256
              : undefined,
        title: typeof row.title === 'string' ? row.title : undefined,
        summary:
          typeof row.summary === 'string'
            ? row.summary
            : typeof row.summary_text === 'string'
              ? row.summary_text
              : undefined,
        inputs:
          row.inputs && typeof row.inputs === 'object'
            ? (row.inputs as Record<string, unknown>)
            : inputSnapshot,
        data: resolvedData,
        options: resolvedOptions,
        result:
          row.result && typeof row.result === 'object'
            ? (row.result as Record<string, unknown>)
            : undefined,
        reproduce_python:
          typeof row.reproduce_python === 'string'
            ? row.reproduce_python
            : typeof row.repro_code === 'string'
              ? row.repro_code
              : undefined,
        warnings: Array.isArray(row.warnings)
          ? row.warnings.map((w) => String(w))
          : undefined,
        created_at: typeof row.created_at === 'number' ? row.created_at : undefined,
        updated_at: typeof row.updated_at === 'number' ? row.updated_at : undefined,
      };
    })
    .filter((r) => Boolean(r.id));
}

function normalizeStaleEdges(raw: unknown, projectId: string): StaleLineageEdge[] {
  const list = Array.isArray(raw)
    ? raw
    : raw && typeof raw === 'object'
      ? ((raw as { edges?: unknown; stale?: unknown; items?: unknown }).edges ??
          (raw as { stale?: unknown }).stale ??
          (raw as { items?: unknown }).items ??
          [])
      : [];
  if (!Array.isArray(list)) return [];
  return list
    .filter((row): row is Record<string, unknown> => Boolean(row && typeof row === 'object'))
    .map((row) => ({
      id: String(row.id || row.edge_id || ''),
      project_id: String(row.project_id || projectId),
      source_kind: String(row.source_kind || row.upstream_kind || 'upstream'),
      source_id: String(row.source_id || row.upstream_id || ''),
      source_label:
        typeof row.source_label === 'string'
          ? row.source_label
          : typeof row.upstream_label === 'string'
            ? row.upstream_label
            : undefined,
      target_kind: String(row.target_kind || row.downstream_kind || 'downstream'),
      target_id: String(row.target_id || row.downstream_id || ''),
      target_label:
        typeof row.target_label === 'string'
          ? row.target_label
          : typeof row.downstream_label === 'string'
            ? row.downstream_label
            : undefined,
      reason: typeof row.reason === 'string' ? row.reason : undefined,
      status:
        typeof row.status === 'string'
          ? row.status
          : row.stale === false
            ? 'acked'
            : 'stale',
      detected_at: typeof row.detected_at === 'number' ? row.detected_at : undefined,
      updated_at: typeof row.updated_at === 'number' ? row.updated_at : undefined,
      acked_at:
        typeof row.acked_at === 'number'
          ? row.acked_at
          : typeof row.confirmed_at === 'number' && row.confirmed_at > 0
            ? row.confirmed_at
            : null,
    }))
    .filter((e) => Boolean(e.id));
}

function normalizeGateStatus(raw: unknown): QualityGateStatus {
  const s = String(raw || '').trim().toLowerCase();
  if (s === 'pass' || s === 'passed' || s === 'ok') return 'pass';
  if (s === 'warn' || s === 'warning') return 'warn';
  if (s === 'block' || s === 'blocked' || s === 'fail' || s === 'failed' || s === 'error') {
    return 'block';
  }
  return 'info';
}

function normalizeQualityGateReport(
  raw: unknown,
  paperId: string,
  projectId?: string,
): PaperQualityGateReport {
  const obj = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const payload =
    obj.report && typeof obj.report === 'object' ? (obj.report as Record<string, unknown>) : obj;
  const rawChecks = Array.isArray(payload.checks)
    ? payload.checks
    : Array.isArray(payload.items)
      ? payload.items
      : [];
  const checks: QualityGateCheckItem[] = rawChecks
    .filter((c): c is Record<string, unknown> => Boolean(c && typeof c === 'object'))
    .map((c, idx) => {
      const subItems = Array.isArray(c.items) ? c.items : [];
      const extractedLines: number[] = [];
      const normalizedItems: QualityGateIssueItem[] = [];
      for (const sub of subItems) {
        if (!sub || typeof sub !== 'object') continue;
        const sObj = sub as Record<string, unknown>;
        const itemLines: number[] = [];
        if (typeof sObj.line_no === 'number' && Number.isFinite(sObj.line_no)) {
          extractedLines.push(sObj.line_no);
        }
        if (Array.isArray(sObj.lines)) {
          for (const ln of sObj.lines) {
            if (typeof ln === 'number' && Number.isFinite(ln)) {
              extractedLines.push(ln);
              itemLines.push(ln);
            }
          }
        }
        normalizedItems.push({
          bib_key: typeof sObj.bib_key === 'string' ? sObj.bib_key : undefined,
          ref: typeof sObj.ref === 'string' ? sObj.ref : undefined,
          crystal_id: typeof sObj.crystal_id === 'string' ? sObj.crystal_id : undefined,
          title: typeof sObj.title === 'string' ? sObj.title : undefined,
          status: typeof sObj.status === 'string' ? sObj.status : undefined,
          reason: typeof sObj.reason === 'string' ? sObj.reason : undefined,
          field: typeof sObj.field === 'string' ? sObj.field : undefined,
          leak_type: typeof sObj.leak_type === 'string' ? sObj.leak_type : undefined,
          preview: typeof sObj.preview === 'string' ? sObj.preview : undefined,
          missing_fields: Array.isArray(sObj.missing_fields)
            ? sObj.missing_fields.map((f) => String(f))
            : undefined,
          completeness: typeof sObj.completeness === 'string' ? sObj.completeness : undefined,
          source_label: typeof sObj.source_label === 'string' ? sObj.source_label : undefined,
          target_label: typeof sObj.target_label === 'string' ? sObj.target_label : undefined,
          edge_id: typeof sObj.edge_id === 'string' ? sObj.edge_id : undefined,
          line_no:
            typeof sObj.line_no === 'number' && Number.isFinite(sObj.line_no)
              ? sObj.line_no
              : undefined,
          lines: itemLines.length > 0 ? itemLines : undefined,
          verification_invalidated:
            typeof sObj.verification_invalidated === 'boolean'
              ? sObj.verification_invalidated
              : undefined,
          verification_invalidated_reason:
            typeof sObj.verification_invalidated_reason === 'string'
              ? sObj.verification_invalidated_reason
              : undefined,
        });
      }
      const lineNumbers = Array.isArray(c.line_numbers)
        ? c.line_numbers.filter((n): n is number => typeof n === 'number' && Number.isFinite(n))
        : extractedLines.length > 0
          ? Array.from(new Set(extractedLines)).sort((a, b) => a - b)
          : undefined;
      return {
        id: String(c.id || c.key || c.code || `check-${idx}`),
        category: typeof c.category === 'string' ? c.category : undefined,
        label: String(c.label || c.title || c.name || c.id || c.code || `检查项 ${idx + 1}`),
        status: normalizeGateStatus(c.status || c.severity || c.level),
        detail:
          typeof c.detail === 'string'
            ? c.detail
            : typeof c.message === 'string'
              ? c.message
              : undefined,
        suggestion:
          typeof c.suggestion === 'string'
            ? c.suggestion
            : typeof c.hint === 'string'
              ? c.hint
              : undefined,
        count:
          typeof c.count === 'number'
            ? c.count
            : subItems.length > 0
              ? subItems.length
              : undefined,
        line_numbers: lineNumbers,
        items: normalizedItems.length > 0 ? normalizedItems : undefined,
        blocking:
          typeof c.blocking === 'boolean'
            ? c.blocking
            : normalizeGateStatus(c.status || c.severity || c.level) === 'block',
      };
    });

  const rawSummary =
    payload.summary && typeof payload.summary === 'object'
      ? (payload.summary as Record<string, unknown>)
      : {};
  const passCount =
    typeof rawSummary.pass === 'number'
      ? rawSummary.pass
      : typeof rawSummary.passed === 'number'
        ? rawSummary.passed
        : checks.filter((c) => c.status === 'pass').length;
  const warnCount =
    typeof rawSummary.warn === 'number'
      ? rawSummary.warn
      : typeof rawSummary.warnings === 'number'
        ? rawSummary.warnings
        : checks.filter((c) => c.status === 'warn').length;
  const blockCount =
    typeof rawSummary.block === 'number'
      ? rawSummary.block
      : typeof rawSummary.blockers === 'number'
        ? rawSummary.blockers
        : checks.filter((c) => c.status === 'block').length;
  const summary: PaperQualityGateSummary = {
    total: typeof rawSummary.total === 'number' ? rawSummary.total : checks.length,
    pass: passCount,
    warn: warnCount,
    block: blockCount,
  };

  const inferredOverall: QualityGateStatus =
    blockCount > 0 ? 'block' : warnCount > 0 ? 'warn' : 'pass';
  const overallStatus = payload.overall_status
    ? normalizeGateStatus(payload.overall_status)
    : payload.verdict
      ? normalizeGateStatus(payload.verdict)
      : payload.status
        ? normalizeGateStatus(payload.status)
        : inferredOverall;

  return {
    paper_id: String(payload.paper_id || paperId),
    project_id: typeof payload.project_id === 'string' ? payload.project_id : projectId,
    overall_status: overallStatus,
    passed: typeof payload.passed === 'boolean' ? payload.passed : overallStatus !== 'block',
    score: typeof payload.score === 'number' && Number.isFinite(payload.score) ? payload.score : null,
    summary,
    checks,
    checked_at: typeof payload.checked_at === 'number' ? payload.checked_at : undefined,
    mode: typeof payload.mode === 'string' ? payload.mode : 'deterministic_local',
    export_allowed: typeof payload.export_allowed === 'boolean' ? payload.export_allowed : true,
  };
}

export async function listAnalysisRuns(
  projectId: string,
  options?: { limit?: number; signal?: AbortSignal; force?: boolean },
): Promise<{ available: boolean; runs: AnalysisRunRecord[] }> {
  const pid = normalizePid(projectId);
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.analysisRuns) {
      return { available: false, runs: [] };
    }
  }
  const qs = new URLSearchParams();
  if (typeof options?.limit === 'number') qs.set('limit', String(options.limit));
  const suffix = qs.toString();
  try {
    const resp = await fetch(
      `/api/projects/${encodeURIComponent(pid)}/analysis-runs${suffix ? `?${suffix}` : ''}`,
      { signal: options?.signal },
    );
    if (!resp.ok) {
      if (isUnavailableStatus(resp.status)) {
        return { available: false, runs: [] };
      }
      return { available: true, runs: [] };
    }
    const json = (await resp.json()) as unknown;
    return { available: true, runs: normalizeRuns(json, pid) };
  } catch {
    return { available: false, runs: [] };
  }
}

export async function getAnalysisRun(
  projectId: string,
  runId: string,
  options?: { signal?: AbortSignal; force?: boolean },
): Promise<{ available: boolean; run: AnalysisRunRecord | null }> {
  const pid = normalizePid(projectId);
  const rid = (runId || '').trim();
  if (!rid) return { available: false, run: null };
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.analysisRuns) {
      return { available: false, run: null };
    }
  }
  try {
    const resp = await fetch(
      `/api/projects/${encodeURIComponent(pid)}/analysis-runs/${encodeURIComponent(rid)}`,
      { signal: options?.signal },
    );
    if (!resp.ok) {
      return { available: !isUnavailableStatus(resp.status), run: null };
    }
    const json = (await resp.json()) as Record<string, unknown>;
    const rawRun =
      json && typeof json === 'object'
        ? (json.item ?? json.run ?? json)
        : json;
    const normalized = normalizeRuns([rawRun], pid);
    return { available: true, run: normalized[0] ?? null };
  } catch {
    return { available: false, run: null };
  }
}

export async function listStaleLineage(
  projectId: string,
  options?: { signal?: AbortSignal; force?: boolean },
): Promise<{ available: boolean; edges: StaleLineageEdge[]; count: number }> {
  const pid = normalizePid(projectId);
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.lineage) {
      return { available: false, edges: [], count: 0 };
    }
  }
  try {
    const resp = await fetch(
      `/api/projects/${encodeURIComponent(pid)}/lineage/stale`,
      { signal: options?.signal },
    );
    if (!resp.ok) {
      return { available: !isUnavailableStatus(resp.status), edges: [], count: 0 };
    }
    const json = (await resp.json()) as unknown;
    const edges = normalizeStaleEdges(json, pid);
    return { available: true, edges, count: edges.length };
  } catch {
    return { available: false, edges: [], count: 0 };
  }
}

export async function ackLineageEdge(
  projectId: string,
  edgeId: string,
  options?: { force?: boolean },
): Promise<{ ok: boolean; available: boolean; edge?: StaleLineageEdge | null; error?: string }> {
  const pid = normalizePid(projectId);
  const eid = (edgeId || '').trim();
  if (!eid) return { ok: false, available: false, error: '缺少血缘边 ID' };
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.lineage) {
      return { ok: false, available: false, error: '当前后端暂未启用血缘跟踪接口' };
    }
  }
  try {
    const resp = await fetch(
      `/api/projects/${encodeURIComponent(pid)}/lineage/${encodeURIComponent(eid)}/ack`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' } },
    );
    if (!resp.ok) {
      if (isUnavailableStatus(resp.status)) {
        return { ok: false, available: false, error: '当前后端暂未启用血缘跟踪接口' };
      }
      let detail = `HTTP ${resp.status}`;
      try {
        const parsed = (await resp.json()) as { detail?: string; message?: string };
        detail = parsed.detail || parsed.message || detail;
      } catch {
        // Keep HTTP status message.
      }
      return { ok: false, available: true, error: detail };
    }
    const json = (await resp.json()) as Record<string, unknown>;
    const rawEdge = json && typeof json === 'object' && json.edge ? json.edge : null;
    const edges = rawEdge ? normalizeStaleEdges([rawEdge], pid) : [];
    return { ok: true, available: true, edge: edges[0] ?? null };
  } catch {
    return { ok: false, available: false, error: '网络不可用，确认未生效' };
  }
}

export async function runPaperQualityGate(
  paperId: string,
  projectId?: string,
  options?: { force?: boolean; signal?: AbortSignal },
): Promise<{ available: boolean; report: PaperQualityGateReport | null; error?: string }> {
  const id = (paperId || '').trim();
  if (!id) return { available: false, report: null, error: '缺少稿件 ID' };
  if (!options?.force) {
    const caps = await probeR8Capabilities();
    if (!caps.qualityGate) {
      return { available: false, report: null };
    }
  }
  try {
    const resp = await fetch(`/api/papers/${encodeURIComponent(id)}/quality-gate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(projectId ? { project_id: normalizePid(projectId) } : {}),
      signal: options?.signal,
    });
    if (!resp.ok) {
      if (isUnavailableStatus(resp.status)) {
        return { available: false, report: null };
      }
      let detail = `HTTP ${resp.status}`;
      try {
        const parsed = (await resp.json()) as { detail?: string; message?: string };
        detail = parsed.detail || parsed.message || detail;
      } catch {
        // Keep HTTP status message.
      }
      return { available: true, report: null, error: detail };
    }
    const json = (await resp.json()) as unknown;
    return {
      available: true,
      report: normalizeQualityGateReport(json, id, projectId ? normalizePid(projectId) : undefined),
    };
  } catch {
    return { available: false, report: null, error: '质检接口暂时不可达' };
  }
}
