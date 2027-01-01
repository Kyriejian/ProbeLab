import { api, ApiError } from './api';
import type {
  AuditableLibraryMatrix,
  AuditableMatrixCell,
  BooktabsExportResult,
  BooktabsTableSpec,
  CrystalItem,
  CrystalOpenDetail,
  MatrixPreset,
  R7Capabilities,
} from './types/r7Matrix';
import {
  FALLBACK_MATRIX_PRESETS,
  buildBooktabsLatex,
  buildCsvTable,
  buildMarkdownTable,
} from './utils/booktabsExport';

let cachedR7Caps: R7Capabilities | null = null;
let cachedR7CapsPromise: Promise<R7Capabilities> | null = null;

export function probeR7Capabilities(): Promise<R7Capabilities> {
  if (cachedR7Caps) return Promise.resolve(cachedR7Caps);
  if (!cachedR7CapsPromise) {
    const p = api
      .meta()
      .then((m) => {
        const caps = (m && (m as { capabilities?: Record<string, unknown> }).capabilities) || {};
        const resolved: R7Capabilities = {
          matrixPresets: Boolean(caps.matrix_presets || caps.auditable_matrix || caps.r7_matrix),
          crystals: Boolean(caps.crystals || caps.crystal_vault || caps.research_crystals),
          booktabs: Boolean(caps.stats_booktabs || caps.booktabs_export || caps.booktabs),
        };
        cachedR7Caps = resolved;
        return resolved;
      })
      .catch(() => {
        cachedR7CapsPromise = null;
        return { matrixPresets: false, crystals: false, booktabs: false };
      });
    cachedR7CapsPromise = p;
    return p;
  }
  return cachedR7CapsPromise;
}

function isUnavailableStatus(status: number): boolean {
  return status === 404 || status === 405 || status === 501;
}

async function fetchJsonR7<T>(url: string, init?: RequestInit): Promise<T> {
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

export function normalizePresets(raw: unknown): MatrixPreset[] {
  const list = Array.isArray(raw)
    ? raw
    : raw && typeof raw === 'object' && Array.isArray((raw as { presets?: unknown[] }).presets)
      ? (raw as { presets: unknown[] }).presets
      : [];
  const parsed: MatrixPreset[] = [];
  for (const item of list) {
    if (!item || typeof item !== 'object') continue;
    const obj = item as Record<string, unknown>;
    const cols = Array.isArray(obj.columns)
      ? obj.columns.map((c) => String(c || '').trim()).filter(Boolean)
      : [];
    if (!cols.length) continue;
    parsed.push({
      id: String(obj.id || obj.discipline || obj.label || `preset-${parsed.length}`),
      label: String(obj.label || obj.name || obj.id || '模板'),
      discipline: String(obj.discipline || obj.id || 'general'),
      description: String(obj.description || ''),
      columns: cols,
    });
  }
  return parsed.length ? parsed : FALLBACK_MATRIX_PRESETS;
}

export async function fetchMatrixPresets(options?: {
  force?: boolean;
}): Promise<{ presets: MatrixPreset[]; source: 'server' | 'fallback' }> {
  if (!options?.force) {
    const caps = await probeR7Capabilities();
    if (!caps.matrixPresets) {
      return { presets: FALLBACK_MATRIX_PRESETS, source: 'fallback' };
    }
  }
  try {
    const data = await fetchJsonR7<unknown>('/api/library/matrix-presets');
    return { presets: normalizePresets(data), source: 'server' };
  } catch {
    return { presets: FALLBACK_MATRIX_PRESETS, source: 'fallback' };
  }
}

export interface PatchMatrixCellPayload {
  paper_id: string;
  column: string;
  value: string;
  verified?: boolean;
  note?: string;
}

export async function patchLibraryMatrixCell(
  projectId: string,
  matrixId: string,
  payload: PatchMatrixCellPayload,
): Promise<{
  ok: boolean;
  persisted: 'server' | 'local';
  cell?: AuditableMatrixCell;
  matrix?: AuditableLibraryMatrix;
  message?: string;
}> {
  try {
    const res = await fetchJsonR7<{
      ok?: boolean;
      cell?: AuditableMatrixCell;
      matrix?: AuditableLibraryMatrix;
    }>(
      `/api/projects/${encodeURIComponent(projectId)}/library/matrices/${encodeURIComponent(matrixId)}/cells`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
    return {
      ok: res.ok !== false,
      persisted: 'server',
      cell: res.cell,
      matrix: res.matrix,
    };
  } catch (err) {
    if (err instanceof ApiError && isUnavailableStatus(err.status)) {
      return {
        ok: true,
        persisted: 'local',
        message: '后端核验接口暂未就绪，本次修订与核验已暂存至当前视图。',
      };
    }
    throw err;
  }
}

export async function appendPapersToLibraryMatrix(
  projectId: string,
  matrixId: string,
  paperIds: string[],
): Promise<{
  ok: boolean;
  persisted: 'server' | 'local';
  matrix?: AuditableLibraryMatrix;
  added?: number;
  message?: string;
}> {
  try {
    const res = await fetchJsonR7<{
      ok?: boolean;
      matrix?: AuditableLibraryMatrix;
      added?: number;
      message?: string;
    }>(
      `/api/projects/${encodeURIComponent(projectId)}/library/matrices/${encodeURIComponent(matrixId)}/append-papers`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paper_ids: paperIds }),
      },
    );
    return {
      ok: res.ok !== false,
      persisted: 'server',
      matrix: res.matrix,
      added: res.added,
      message: res.message,
    };
  } catch (err) {
    if (err instanceof ApiError && isUnavailableStatus(err.status)) {
      return {
        ok: false,
        persisted: 'local',
        message: '当前后端版本尚未提供增量添篇接口，已保留现有已核验单元格。',
      };
    }
    throw err;
  }
}

export async function exportLibraryMatrixFormat(
  projectId: string,
  matrixId: string,
  format: 'latex' | 'markdown' | 'csv',
  fallbackSpec: BooktabsTableSpec,
): Promise<{ content: string; source: 'server' | 'local' }> {
  const localContent =
    format === 'latex'
      ? buildBooktabsLatex(fallbackSpec)
      : format === 'markdown'
        ? buildMarkdownTable(fallbackSpec)
        : buildCsvTable(fallbackSpec);

  const caps = await probeR7Capabilities();
  if (!caps.matrixPresets && !caps.booktabs) {
    return { content: localContent, source: 'local' };
  }

  try {
    const resp = await fetch(
      `/api/projects/${encodeURIComponent(projectId)}/library/matrices/${encodeURIComponent(matrixId)}/export?format=${encodeURIComponent(format)}`,
    );
    if (!resp.ok) {
      return { content: localContent, source: 'local' };
    }
    const ct = resp.headers.get('content-type') || '';
    if (ct.includes('application/json')) {
      const json = (await resp.json()) as {
        content?: string;
        latex?: string;
        markdown?: string;
        csv?: string;
      };
      const picked =
        (format === 'latex' ? json.latex : format === 'markdown' ? json.markdown : json.csv) ||
        json.content;
      if (picked && picked.trim()) {
        return { content: picked, source: 'server' };
      }
    } else {
      const text = await resp.text();
      if (text.trim()) {
        return { content: text, source: 'server' };
      }
    }
  } catch {
    // Seamless offline fallback
  }
  return { content: localContent, source: 'local' };
}

function normalizeCrystalList(raw: unknown): CrystalItem[] {
  const arr = Array.isArray(raw)
    ? raw
    : raw && typeof raw === 'object'
      ? Array.isArray((raw as { crystals?: unknown[] }).crystals)
        ? (raw as { crystals: unknown[] }).crystals
        : Array.isArray((raw as { items?: unknown[] }).items)
          ? (raw as { items: unknown[] }).items
          : []
      : [];

  return arr
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((obj, idx) => {
      const citationKey = String(obj.citation_key || obj.cite_key || '').trim();
      const rawOrigin = String(obj.origin_type || obj.source_scope || '').toLowerCase();
      const isLit =
        rawOrigin === 'literature' ||
        rawOrigin === 'paper' ||
        Boolean(citationKey) ||
        Boolean(obj.doi) ||
        Boolean(obj.paper_id);
      return {
        id: String(obj.id || `crystal-${idx}`),
        project_id: String(obj.project_id || 'default'),
        title: String(obj.title || obj.label || '未命名结晶'),
        content: String(obj.content || obj.summary || obj.body || ''),
        summary: obj.summary ? String(obj.summary) : undefined,
        origin_type: isLit ? 'literature' : 'internal',
        source_kind: obj.source_kind ? String(obj.source_kind) : undefined,
        source_quote: obj.source_quote || obj.exact_quote ? String(obj.source_quote || obj.exact_quote) : undefined,
        page_number:
          obj.page_number !== undefined && obj.page_number !== null ? Number(obj.page_number) : null,
        paper_id: obj.paper_id ? String(obj.paper_id) : undefined,
        doi: obj.doi ? String(obj.doi) : undefined,
        citation_key: citationKey || undefined,
        status: String(obj.status || 'verified'),
        pinned: Boolean(obj.pinned),
        tags: Array.isArray(obj.tags) ? obj.tags.map((t) => String(t)) : undefined,
        created_at: obj.created_at as string | number | undefined,
        updated_at: obj.updated_at as string | number | undefined,
      };
    });
}

export async function fetchVerifiedCrystals(
  projectId: string,
  query = '',
  options?: { allowNetworkWhenUnadvertised?: boolean },
): Promise<{ crystals: CrystalItem[]; available: boolean; source: 'server' | 'unavailable' }> {
  if (!options?.allowNetworkWhenUnadvertised) {
    const caps = await probeR7Capabilities();
    if (!caps.crystals) {
      return { crystals: [], available: false, source: 'unavailable' };
    }
  }
  const pid = projectId && projectId !== 'all' ? projectId : 'default';
  const q = query.trim();

  // Primary: /api/crystals/recall when searching; secondary: /api/crystals?status=verified
  const urls = q
    ? [
        `/api/crystals/recall?project_id=${encodeURIComponent(pid)}&q=${encodeURIComponent(q)}&status=verified`,
        `/api/crystals?project_id=${encodeURIComponent(pid)}&status=verified&q=${encodeURIComponent(q)}`,
      ]
    : [
        `/api/crystals?project_id=${encodeURIComponent(pid)}&status=verified`,
        `/api/crystals/recall?project_id=${encodeURIComponent(pid)}&status=verified`,
      ];

  for (const url of urls) {
    try {
      const data = await fetchJsonR7<unknown>(url);
      return { crystals: normalizeCrystalList(data), available: true, source: 'server' };
    } catch (err) {
      if (err instanceof ApiError && isUnavailableStatus(err.status)) {
        continue;
      }
      return { crystals: [], available: false, source: 'unavailable' };
    }
  }
  return { crystals: [], available: false, source: 'unavailable' };
}

export function dispatchOpenCrystalsEvent(detail: CrystalOpenDetail): void {
  try {
    window.dispatchEvent(new CustomEvent<CrystalOpenDetail>('probelab:open-crystals', { detail }));
  } catch {
    // ignore dispatch errors in non-DOM environments
  }
}

export async function createCrystalFromPayload(
  payload: CrystalOpenDetail,
): Promise<{ ok: boolean; persisted: 'server' | 'event'; crystal?: CrystalItem; message: string }> {
  try {
    const res = await fetchJsonR7<{ ok?: boolean; crystal?: CrystalItem }>('/api/crystals', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        project_id: payload.project_id || 'default',
        title: payload.title,
        content: payload.content,
        origin_type: payload.origin_type,
        source_kind: payload.source_kind || 'library_matrix',
        source_quote: payload.source_quote,
        page_number: payload.page_number,
        paper_id: payload.paper_id,
        doi: payload.doi,
        citation_key: payload.citation_key,
        status: 'verified',
      }),
    });
    return {
      ok: res.ok !== false,
      persisted: 'server',
      crystal: res.crystal,
      message: '已沉淀至结晶区',
    };
  } catch (err) {
    if (err instanceof ApiError && isUnavailableStatus(err.status)) {
      dispatchOpenCrystalsEvent(payload);
      return {
        ok: true,
        persisted: 'event',
        message: '已预填结晶内容并通知结晶区面板（后端接口未就绪）',
      };
    }
    throw err;
  }
}

export async function promoteKnowledgeCardToCrystal(
  cardId: string,
  fallbackDetail?: CrystalOpenDetail,
): Promise<{ ok: boolean; persisted: 'server' | 'event'; message: string }> {
  try {
    const res = await fetchJsonR7<{ ok?: boolean; message?: string }>(
      `/api/crystals/from-knowledge/${encodeURIComponent(cardId)}`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' },
    );
    return {
      ok: res.ok !== false,
      persisted: 'server',
      message: res.message || '已沉淀至结晶区',
    };
  } catch (err) {
    if (err instanceof ApiError && isUnavailableStatus(err.status)) {
      if (fallbackDetail) dispatchOpenCrystalsEvent(fallbackDetail);
      return {
        ok: true,
        persisted: 'event',
        message: '已预填至结晶区（后端接口暂未启用）',
      };
    }
    throw err;
  }
}

export async function generateBooktabsViaApiOrLocal(
  spec: BooktabsTableSpec,
  options?: { forceServer?: boolean },
): Promise<BooktabsExportResult> {
  const localResult: BooktabsExportResult = {
    latex: buildBooktabsLatex(spec),
    markdown: buildMarkdownTable(spec),
    csv: buildCsvTable(spec),
    mode: 'local',
  };

  if (!options?.forceServer) {
    const caps = await probeR7Capabilities();
    if (!caps.booktabs) return localResult;
  }

  try {
    const res = await fetchJsonR7<{
      latex?: string;
      markdown?: string;
      csv?: string;
      booktabs?: string;
    }>('/api/stats/booktabs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(spec),
    });
    const latex = res.latex || res.booktabs || localResult.latex;
    return {
      latex,
      markdown: res.markdown || localResult.markdown,
      csv: res.csv || localResult.csv,
      mode: 'server',
    };
  } catch {
    return localResult;
  }
}
