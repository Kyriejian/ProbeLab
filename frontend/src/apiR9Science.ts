import type {
  AdvancedStatsRequest,
  AdvancedStatsResult,
  ExportFigureDpiCheck,
  ExportLineageStatus,
  ExportReadinessCheck,
  ExportReadinessReport,
  R9Capabilities,
  ReproBundleRequest,
} from './types/r9Science';

const EMPTY_R9_CAPS: R9Capabilities = {
  r9_advanced_stats: false,
  r9_repro_bundle: false,
  r9_omml_docx: false,
  r9_export_gate: false,
  r9_library_pagination: false,
};

let cachedR9Caps: R9Capabilities | null = null;
let cachedR9CapsPromise: Promise<R9Capabilities> | null = null;

function isUnavailableStatus(status: number): boolean {
  return status === 404 || status === 405 || status === 501 || status === 502 || status === 503;
}

function normalizePid(projectId?: string): string {
  const clean = String(projectId || '').trim();
  return clean && clean !== 'all' ? clean : 'default';
}

async function readErrorDetail(resp: Response): Promise<string> {
  let detail = `HTTP ${resp.status}`;
  try {
    const raw = await resp.text();
    if (!raw) return detail;
    try {
      const parsed = JSON.parse(raw) as { detail?: string; error?: string; message?: string };
      detail = parsed.detail || parsed.error || parsed.message || detail;
    } catch {
      detail = raw.slice(0, 260);
    }
  } catch {
    // Keep HTTP status fallback
  }
  return detail;
}

function sanitizeZipFilename(rawName: string, fallbackBase: string): string {
  const base = rawName.split(/[\\/]/).pop()?.trim() || '';
  const stripped = base.replace(/^["']+|["']+$/g, '').replace(/\.zip$/i, '');
  const safe = stripped.replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^[._-]+|[._-]+$/g, '');
  const finalBase = (safe || fallbackBase || 'repro_bundle').slice(0, 96);
  return `${finalBase}.zip`;
}

function extractFilenameFromHeaders(headers: Headers, fallbackBase: string): string {
  const cd = headers.get('content-disposition') || '';
  const starMatch = /filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)/i.exec(cd);
  if (starMatch?.[1]) {
    try {
      return sanitizeZipFilename(decodeURIComponent(starMatch[1]), fallbackBase);
    } catch {
      return sanitizeZipFilename(starMatch[1], fallbackBase);
    }
  }
  const plainMatch = /filename\s*=\s*"?([^";\r\n]+)"?/i.exec(cd);
  if (plainMatch?.[1]) {
    return sanitizeZipFilename(plainMatch[1], fallbackBase);
  }
  return sanitizeZipFilename('', fallbackBase);
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1200);
}

export function resetR9CapabilitiesCache(): void {
  cachedR9Caps = null;
  cachedR9CapsPromise = null;
}

/**
 * Probe Round 9 capability flags from `/api/meta`.
 * Transient HTTP/network failures clear the in-flight cache promise without
 * poisoning future probes, and unadvertised capabilities never issue 404 calls.
 */
export function probeR9Capabilities(force = false): Promise<R9Capabilities> {
  if (!force && cachedR9Caps) return Promise.resolve(cachedR9Caps);
  if (!force && cachedR9CapsPromise) return cachedR9CapsPromise;

  const p = fetch('/api/meta', { headers: { Accept: 'application/json' } })
    .then(async (resp) => {
      if (!resp.ok) {
        cachedR9CapsPromise = null;
        return { ...EMPTY_R9_CAPS };
      }
      const data = (await resp.json()) as { capabilities?: Record<string, unknown> };
      const caps =
        data && typeof data.capabilities === 'object' && data.capabilities ? data.capabilities : {};
      const resolved: R9Capabilities = {
        r9_advanced_stats: Boolean(caps.r9_advanced_stats),
        r9_repro_bundle: Boolean(caps.r9_repro_bundle),
        r9_omml_docx: Boolean(caps.r9_omml_docx),
        r9_export_gate: Boolean(caps.r9_export_gate),
        r9_library_pagination: Boolean(caps.r9_library_pagination),
      };
      cachedR9Caps = resolved;
      cachedR9CapsPromise = null;
      return resolved;
    })
    .catch(() => {
      cachedR9CapsPromise = null;
      return { ...EMPTY_R9_CAPS };
    });

  cachedR9CapsPromise = p;
  return p;
}

export async function runAdvancedStats(
  reqBody: AdvancedStatsRequest,
  options?: { signal?: AbortSignal; force?: boolean },
): Promise<{ available: boolean; result: AdvancedStatsResult | null; error?: string }> {
  if (!options?.force) {
    const caps = await probeR9Capabilities();
    if (options?.signal?.aborted) {
      return { available: caps.r9_advanced_stats, result: null };
    }
    if (!caps.r9_advanced_stats) {
      return {
        available: false,
        result: null,
        error: '当前运行的服务尚未启用高级科研统计接口（POST /api/stats/advanced）。',
      };
    }
  }

  try {
    const resp = await fetch('/api/stats/advanced', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({
        method: reqBody.method,
        data: reqBody.data,
        options: reqBody.options ?? {},
        project_id: reqBody.project_id ? normalizePid(reqBody.project_id) : '',
        dataset_label: (reqBody.dataset_label || '').trim(),
      }),
      signal: options?.signal,
    });
    if (!resp.ok) {
      if (isUnavailableStatus(resp.status)) {
        return {
          available: false,
          result: null,
          error: '当前运行的服务尚未启用高级科研统计接口（POST /api/stats/advanced）。',
        };
      }
      return {
        available: true,
        result: null,
        error: await readErrorDetail(resp),
      };
    }
    const json = (await resp.json()) as AdvancedStatsResult;
    return { available: true, result: json };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      return { available: true, result: null };
    }
    return {
      available: false,
      result: null,
      error: err instanceof Error ? err.message : '高级统计接口暂时不可达',
    };
  }
}

export async function downloadReproBundle(
  reqBody: ReproBundleRequest,
  options?: { signal?: AbortSignal; force?: boolean },
): Promise<{ ok: boolean; available: boolean; filename?: string; error?: string }> {
  if (!options?.force) {
    const caps = await probeR9Capabilities();
    if (options?.signal?.aborted) {
      return { ok: false, available: caps.r9_repro_bundle };
    }
    if (!caps.r9_repro_bundle) {
      return {
        ok: false,
        available: false,
        error: '当前运行的服务尚未启用可复现数据包导出接口（POST /api/stats/repro-bundle）。',
      };
    }
  }

  const fallbackBase = `repro_${String(reqBody.method || 'analysis').trim() || 'analysis'}`;
  try {
    const resp = await fetch('/api/stats/repro-bundle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/zip, application/json' },
      body: JSON.stringify({
        method: reqBody.method ?? '',
        kind: reqBody.kind ?? '',
        data: reqBody.data ?? null,
        options: reqBody.options ?? null,
        result: reqBody.result ?? null,
        run_id: reqBody.run_id ?? '',
        dataset_label: reqBody.dataset_label ?? '',
        filename: reqBody.filename ?? '',
        sanitize_csv: reqBody.sanitize_csv ?? true,
      }),
      signal: options?.signal,
    });
    if (!resp.ok) {
      if (isUnavailableStatus(resp.status)) {
        return {
          ok: false,
          available: false,
          error: '当前运行的服务尚未启用可复现数据包导出接口（POST /api/stats/repro-bundle）。',
        };
      }
      return {
        ok: false,
        available: true,
        error: await readErrorDetail(resp),
      };
    }
    const blob = await resp.blob();
    if (!blob || blob.size === 0) {
      return { ok: false, available: true, error: '服务端返回了空的 ZIP 文件。' };
    }
    const filename = extractFilenameFromHeaders(resp.headers, fallbackBase);
    triggerBlobDownload(blob, filename);
    return { ok: true, available: true, filename };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      return { ok: false, available: true };
    }
    return {
      ok: false,
      available: false,
      error: err instanceof Error ? err.message : '可复现包导出接口暂时不可达',
    };
  }
}

export async function downloadSavedRunReproBundle(
  projectId: string,
  runId: string,
  options?: {
    sanitizeCsv?: boolean;
    fallbackMethod?: string;
    signal?: AbortSignal;
    force?: boolean;
  },
): Promise<{ ok: boolean; available: boolean; filename?: string; error?: string }> {
  const pid = normalizePid(projectId);
  const rid = String(runId || '').trim();
  if (!rid) {
    return { ok: false, available: false, error: '缺少分析记录 ID。' };
  }

  if (!options?.force) {
    const caps = await probeR9Capabilities();
    if (options?.signal?.aborted) {
      return { ok: false, available: caps.r9_repro_bundle };
    }
    if (!caps.r9_repro_bundle) {
      return {
        ok: false,
        available: false,
        error: '当前运行的服务尚未启用已保存分析记录的可复现包导出接口。',
      };
    }
  }

  const qs = new URLSearchParams();
  qs.set('sanitize_csv', String(options?.sanitizeCsv ?? true));
  const fallbackBase = `repro_${String(options?.fallbackMethod || 'analysis').trim()}_${rid.slice(0, 12)}`;

  try {
    const resp = await fetch(
      `/api/projects/${encodeURIComponent(pid)}/analysis-runs/${encodeURIComponent(rid)}/repro-bundle?${qs.toString()}`,
      {
        method: 'GET',
        headers: { Accept: 'application/zip, application/json' },
        signal: options?.signal,
      },
    );
    if (!resp.ok) {
      if (isUnavailableStatus(resp.status)) {
        return {
          ok: false,
          available: false,
          error: '当前运行的服务尚未启用已保存分析记录的可复现包导出接口。',
        };
      }
      return {
        ok: false,
        available: true,
        error: await readErrorDetail(resp),
      };
    }
    const blob = await resp.blob();
    if (!blob || blob.size === 0) {
      return { ok: false, available: true, error: '服务端返回了空的 ZIP 文件。' };
    }
    const filename = extractFilenameFromHeaders(resp.headers, fallbackBase);
    triggerBlobDownload(blob, filename);
    return { ok: true, available: true, filename };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      return { ok: false, available: true };
    }
    return {
      ok: false,
      available: false,
      error: err instanceof Error ? err.message : '可复现包导出接口暂时不可达',
    };
  }
}

function normalizeExportReadinessReport(
  raw: unknown,
  paperId: string,
  projectId?: string,
): ExportReadinessReport {
  const obj = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const rawSummary =
    obj.summary && typeof obj.summary === 'object' ? (obj.summary as Record<string, unknown>) : {};
  const rawChecks = Array.isArray(obj.checks) ? obj.checks : [];
  const checks: ExportReadinessCheck[] = rawChecks
    .filter((c): c is Record<string, unknown> => Boolean(c && typeof c === 'object'))
    .map((c, idx) => ({
      code: String(c.code || `check_${idx}`),
      category: String(c.category || 'general'),
      severity: String(c.severity || c.status || 'info').toLowerCase(),
      title: String(c.title || c.label || c.code || `检查项 ${idx + 1}`),
      detail: String(c.detail || c.message || ''),
      items: Array.isArray(c.items)
        ? c.items.filter((it): it is Record<string, unknown> => Boolean(it && typeof it === 'object'))
        : undefined,
    }));

  const rawFigures = Array.isArray(obj.figure_dpi_checks) ? obj.figure_dpi_checks : [];
  const figureDpiChecks: ExportFigureDpiCheck[] = rawFigures
    .filter((f): f is Record<string, unknown> => Boolean(f && typeof f === 'object'))
    .map((f) => ({
      figure_id: String(f.figure_id || ''),
      label: String(f.label || f.file_path || f.figure_id || ''),
      file_path: String(f.file_path || ''),
      file_kind: String(f.file_kind || ''),
      layout_span: String(f.layout_span || 'single'),
      target_width_mm: Number(f.target_width_mm ?? 85),
      min_required_dpi: Number(f.min_required_dpi ?? 300),
      required_min_width_px: Number(f.required_min_width_px ?? 0),
      exists: Boolean(f.exists),
      is_vector: Boolean(f.is_vector),
      width_px: Number(f.width_px ?? 0),
      height_px: Number(f.height_px ?? 0),
      metadata_dpi: typeof f.metadata_dpi === 'number' ? f.metadata_dpi : null,
      metadata_dpi_x: typeof f.metadata_dpi_x === 'number' ? f.metadata_dpi_x : null,
      metadata_dpi_y: typeof f.metadata_dpi_y === 'number' ? f.metadata_dpi_y : null,
      metadata_dpi_source: String(f.metadata_dpi_source || 'unavailable'),
      effective_dpi: typeof f.effective_dpi === 'number' ? f.effective_dpi : null,
      effective_dpi_85mm: typeof f.effective_dpi_85mm === 'number' ? f.effective_dpi_85mm : null,
      effective_dpi_170mm: typeof f.effective_dpi_170mm === 'number' ? f.effective_dpi_170mm : null,
      sha256: String(f.sha256 || ''),
      status: String(f.status || 'missing'),
      warnings: Array.isArray(f.warnings) ? f.warnings.map(String) : [],
      notes: Array.isArray(f.notes) ? f.notes.map(String) : [],
    }));

  const rawLineage =
    obj.lineage_status && typeof obj.lineage_status === 'object'
      ? (obj.lineage_status as Record<string, unknown>)
      : {};
  const rawEdges = Array.isArray(rawLineage.stale_edges) ? rawLineage.stale_edges : [];
  const lineageStatus: ExportLineageStatus = {
    status: String(rawLineage.status || 'clean'),
    paper_edge_count: Number(rawLineage.paper_edge_count ?? 0),
    stale_count: Number(rawLineage.stale_count ?? rawEdges.length),
    paper_stale_count: Number(rawLineage.paper_stale_count ?? 0),
    stale_edges: rawEdges
      .filter((e): e is Record<string, unknown> => Boolean(e && typeof e === 'object'))
      .map((e) => ({
        edge_id: String(e.edge_id || ''),
        source_kind: String(e.source_kind || ''),
        source_id: String(e.source_id || ''),
        source_label: String(e.source_label || ''),
        target_kind: String(e.target_kind || ''),
        target_id: String(e.target_id || ''),
        target_label: String(e.target_label || ''),
        reason: String(e.reason || ''),
        recorded_source_sha256: String(e.recorded_source_sha256 || ''),
        current_source_sha256: String(e.current_source_sha256 || ''),
        affects_this_paper: Boolean(e.affects_this_paper),
      })),
  };

  const passed = Number(
    rawSummary.passed ?? checks.filter((c) => c.severity === 'pass').length,
  );
  const warnings = Number(
    rawSummary.warnings ?? checks.filter((c) => c.severity === 'warn').length,
  );
  const blockers = Number(
    rawSummary.blockers ?? checks.filter((c) => c.severity === 'block').length,
  );
  const verdict = String(
    obj.verdict || (blockers > 0 ? 'block' : warnings > 0 ? 'warn' : 'pass'),
  ).toLowerCase();

  return {
    paper_id: String(obj.paper_id || paperId),
    project_id: String(obj.project_id || projectId || 'default'),
    export_format: String(obj.export_format || 'docx'),
    verdict,
    ready_for_export: typeof obj.ready_for_export === 'boolean' ? obj.ready_for_export : verdict !== 'block',
    summary: { passed, warnings, blockers },
    checks,
    figure_dpi_checks: figureDpiChecks,
    lineage_status: lineageStatus,
    quality_gate:
      obj.quality_gate && typeof obj.quality_gate === 'object'
        ? (obj.quality_gate as Record<string, unknown>)
        : undefined,
    export_audit_manifest:
      obj.export_audit_manifest && typeof obj.export_audit_manifest === 'object'
        ? (obj.export_audit_manifest as Record<string, unknown>)
        : undefined,
    export_audit_manifest_json:
      typeof obj.export_audit_manifest_json === 'string' ? obj.export_audit_manifest_json : undefined,
  };
}

export async function getPaperExportReadiness(
  paperId: string,
  options?: {
    projectId?: string;
    exportFormat?: 'docx' | 'latex' | 'zip';
    minDpi?: number;
    strictDpi?: boolean;
    strictLineage?: boolean;
    signal?: AbortSignal;
    force?: boolean;
  },
): Promise<{ available: boolean; report: ExportReadinessReport | null; error?: string }> {
  const id = String(paperId || '').trim();
  if (!id) return { available: false, report: null, error: '缺少稿件 ID' };

  if (!options?.force) {
    const caps = await probeR9Capabilities();
    if (options?.signal?.aborted) {
      return { available: caps.r9_export_gate, report: null };
    }
    if (!caps.r9_export_gate) {
      return { available: false, report: null };
    }
  }

  const qs = new URLSearchParams();
  if (options?.projectId && options.projectId !== 'all') {
    qs.set('project_id', normalizePid(options.projectId));
  }
  if (options?.exportFormat) qs.set('export_format', options.exportFormat);
  if (typeof options?.minDpi === 'number' && Number.isFinite(options.minDpi)) {
    qs.set('min_dpi', String(Math.round(options.minDpi)));
  }
  if (options?.strictDpi !== undefined) qs.set('strict_dpi', String(options.strictDpi));
  if (options?.strictLineage !== undefined) qs.set('strict_lineage', String(options.strictLineage));
  const suffix = qs.toString();

  try {
    const resp = await fetch(
      `/api/papers/${encodeURIComponent(id)}/export-readiness${suffix ? `?${suffix}` : ''}`,
      {
        method: 'GET',
        headers: { Accept: 'application/json' },
        signal: options?.signal,
      },
    );
    if (!resp.ok) {
      if (isUnavailableStatus(resp.status)) {
        return { available: false, report: null };
      }
      return {
        available: true,
        report: null,
        error: await readErrorDetail(resp),
      };
    }
    const json = (await resp.json()) as unknown;
    return {
      available: true,
      report: normalizeExportReadinessReport(json, id, options?.projectId),
    };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      return { available: true, report: null };
    }
    return {
      available: false,
      report: null,
      error: err instanceof Error ? err.message : '导出就绪闸门接口暂时不可达',
    };
  }
}
