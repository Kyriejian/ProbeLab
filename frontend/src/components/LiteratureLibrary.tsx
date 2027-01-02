import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  BookMarked,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  ExternalLink,
  FileSearch,
  FileText,
  Gem,
  Lightbulb,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Table2,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { api, ApiError } from '../api';
import {
  exportCitationsUrl,
  probeR8Capabilities,
  resetR8CapabilitiesCache,
  updatePaperScreening,
} from '../apiR8Platform';
import {
  appendPapersToLibraryMatrix,
  createCrystalFromPayload,
  exportLibraryMatrixFormat,
  fetchMatrixPresets,
  patchLibraryMatrixCell,
} from '../apiMatrixR7';
import type {
  LibraryChunk,
  LibraryMatrixCell,
  LibraryMatrixRow,
  LibraryPaper,
  LibraryQueryCitation,
  LibraryQueryHit,
  LibraryStats,
} from '../types';
import type {
  AuditableLibraryMatrix,
  AuditableMatrixCell,
  AuditableMatrixRow,
  MatrixPreset,
} from '../types/r7Matrix';
import type { MatchMode, ScreeningStage } from '../types/r8Platform';
import {
  FALLBACK_MATRIX_PRESETS,
  copyPlainText,
  downloadTextFile,
  matrixToBooktabsSpec,
} from '../utils/booktabsExport';
import { Badge, EmptyState, SegmentedControl, WorkspaceHeaderSlot } from './ui';
import { HypothesisWorkbench } from './HypothesisWorkbench';
import { EvidencePeekDrawer } from './pdf/EvidencePeekDrawer';
import { CitationImportModal } from './library/CitationImportModal';
import { PrismaScreeningStrip } from './library/PrismaScreeningStrip';

export type LibrarySubView = 'papers' | 'matrix' | 'query' | 'gaps';
type SubView = LibrarySubView;
type SourceStatus = 'fulltext' | 'abstract' | 'unverified';
type SortKey = 'updated' | 'year' | 'citations' | 'fulltext';

export interface ProvenanceTarget {
  paperId: string;
  title: string;
  year?: number | string | null;
  doi?: string;
  pageNumber?: number | null;
  exactQuote?: string;
  sourceScope?: string;
  status?: SourceStatus;
}

interface Props {
  projectId: string;
  projectName?: string;
  hasModelKey: boolean;
  initialSubView?: LibrarySubView | null;
  onConsumeInitialSubView?: () => void;
  onStartConversationWithPrompt?: (prompt: string, mode?: string) => void;
  onOpenSettings?: (tab?: string) => void;
  onShowToast?: (msg: string) => void;
}

const DEFAULT_COLUMNS = [
  '研究体系/对象',
  '核心方法/模型',
  '表征/数据集',
  '关键性能指标',
  '主要局限性',
];

const COLLECT_LIMITS = [10, 20, 30];

interface CapabilityCache {
  libraryReady: boolean;
  hypothesisReady: boolean;
  precedentReady: boolean;
}

// Cache /api/meta capability probe across mounts to avoid repeated blocking waterfalls.
let cachedCapabilities: CapabilityCache | null = null;
let cachedCapabilitiesPromise: Promise<CapabilityCache> | null = null;

function probeCapabilities(): Promise<CapabilityCache> {
  if (cachedCapabilities) return Promise.resolve(cachedCapabilities);
  if (!cachedCapabilitiesPromise) {
    cachedCapabilitiesPromise = api
      .meta()
      .then((m) => {
        const caps = (m && (m as { capabilities?: Record<string, unknown> }).capabilities) || {};
        const keys = Object.keys(caps);
        const advertised = keys.length
          ? keys.some((k) => /librar|zotero/i.test(k))
          : /librar|zotero/i.test(JSON.stringify(m || {}));
        const resolved: CapabilityCache = {
          libraryReady: advertised,
          hypothesisReady: Boolean(caps.hypothesis_engine),
          precedentReady: Boolean(caps.precedent_check),
        };
        cachedCapabilities = resolved;
        return resolved;
      })
      .catch(() => {
        cachedCapabilitiesPromise = null;
        return { libraryReady: false, hypothesisReady: false, precedentReady: false };
      });
  }
  return cachedCapabilitiesPromise;
}

function isMissingEndpoint(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 405 || err.status === 501);
}

function messageOf(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err || '');
}

function formatAuthors(paper: LibraryPaper): string {
  const a = paper.authors;
  if (Array.isArray(a)) {
    const clean = a.map((x) => String(x || '').trim()).filter(Boolean);
    if (!clean.length) return '作者未收录';
    return clean.slice(0, 3).join(', ') + (clean.length > 3 ? ' 等' : '');
  }
  if (typeof a === 'string' && a.trim()) return a.trim();
  return '作者未收录';
}

function explicitFulltextPages(paper: LibraryPaper): number {
  const fp = Number(paper.fulltext_pages ?? 0);
  if (Number.isFinite(fp) && fp > 0) return fp;
  const pc = Number(paper.page_count ?? 0);
  if (Number.isFinite(pc) && pc > 0) return pc;
  return 0;
}

function indexedChunkCount(paper: LibraryPaper): number {
  const cc = Number(paper.chunk_count ?? 0);
  return Number.isFinite(cc) && cc > 0 ? cc : 0;
}

function isPaperFulltextIndexed(paper: LibraryPaper): boolean {
  return (
    explicitFulltextPages(paper) > 0 ||
    indexedChunkCount(paper) > 0 ||
    paper.fulltext_status === 'indexed' ||
    paper.fulltext_status === 'fulltext'
  );
}

function hasLocalPdf(paper: LibraryPaper): boolean {
  return Boolean(paper.local_pdf_path || paper.pdf_path || paper.has_pdf);
}

function fulltextBadge(paper: LibraryPaper): { label: string; tone: 'ok' | 'muted' | 'warn' } {
  const pages = explicitFulltextPages(paper);
  const chunks = indexedChunkCount(paper);
  if (pages > 0) {
    return { label: `已索引全文 ${pages} 页`, tone: 'ok' };
  }
  if (chunks > 0) {
    return { label: `已索引分块 ${chunks} 段`, tone: 'ok' };
  }
  if (paper.fulltext_status === 'indexed' || paper.fulltext_status === 'fulltext') {
    return { label: '已索引全文', tone: 'ok' };
  }
  if ((paper.abstract || '').trim()) return { label: '仅摘要', tone: 'muted' };
  return { label: '无摘要', tone: 'warn' };
}

function parseTimestamp(raw: unknown): number {
  if (typeof raw === 'number' && Number.isFinite(raw)) return raw;
  if (typeof raw === 'string' && raw.trim()) {
    const t = Date.parse(raw);
    if (!Number.isNaN(t)) return t;
  }
  return 0;
}

function paperCitationCount(paper: LibraryPaper): number {
  const v = paper.citation_count ?? paper.cited_by_count;
  const n = Number(v);
  return Number.isFinite(n) ? n : -1;
}

function buildBibtexForPapers(items: LibraryPaper[]): string {
  return items
    .map((paper, idx) => {
      const authorsArr = Array.isArray(paper.authors)
        ? paper.authors.map((a) => String(a || '').trim()).filter(Boolean)
        : typeof paper.authors === 'string' && paper.authors.trim()
          ? [paper.authors.trim()]
          : [];
      const firstLast = (authorsArr[0] || 'paper')
        .split(/[\s,]+/)
        .filter(Boolean)
        .slice(-1)[0]
        ?.replace(/[^A-Za-z0-9]/g, '')
        .toLowerCase() || `ref${idx + 1}`;
      const yr = String(paper.year || '').replace(/[^0-9]/g, '') || 'nd';
      const titleSlug = (paper.title || '')
        .split(/\s+/)
        .find((w) => w.replace(/[^A-Za-z0-9]/g, '').length >= 3)
        ?.replace(/[^A-Za-z0-9]/g, '')
        .toLowerCase() || `item${idx + 1}`;
      const key = `${firstLast}${yr}${titleSlug}`;
      const venue = paper.journal || paper.venue || '';
      const lines = [
        `@article{${key},`,
        `  title = {{${(paper.title || 'Untitled').replace(/[{}]/g, '')}}},`,
      ];
      if (authorsArr.length) lines.push(`  author = {${authorsArr.join(' and ')}},`);
      if (paper.year) lines.push(`  year = {${paper.year}},`);
      if (venue) lines.push(`  journal = {${venue.replace(/[{}]/g, '')}},`);
      if (paper.doi) lines.push(`  doi = {${paper.doi}},`);
      lines.push('}');
      return lines.join('\n');
    })
    .join('\n\n');
}

function sanitizeAnswerText(
  raw: string,
  citations: LibraryQueryCitation[],
  papersById: Map<string, LibraryPaper>,
): string {
  if (!raw) return '';
  const citeByPaperId = new Map<string, LibraryQueryCitation>();
  citations.forEach((c) => {
    if (c.paper_id && !citeByPaperId.has(c.paper_id)) citeByPaperId.set(c.paper_id, c);
  });

  // Replace bracketed hex IDs like [a1b2c3d4e5f67890] or bare 16+ hex IDs with human-readable citations.
  const replaceId = (hex: string, bracketed: boolean): string => {
    const matchedCitation = citeByPaperId.get(hex);
    if (matchedCitation) {
      return `[${matchedCitation.index}]`;
    }
    const matchedPaper = papersById.get(hex);
    if (matchedPaper) {
      const shortTitle =
        matchedPaper.title.length > 26 ? `${matchedPaper.title.slice(0, 26)}…` : matchedPaper.title;
      return bracketed ? `《${shortTitle}》` : `《${shortTitle}》`;
    }
    // Strip unknown bare 16-char hex IDs so internal DB hashes never leak to UI.
    return '';
  };

  return raw
    .replace(/\[([0-9a-f]{12,32})(?:[^\]]*)\]/gi, (_m, hex: string) => replaceId(hex, true))
    .replace(/\b(?:paper[_:-]?)?([0-9a-f]{16,32})\b/gi, (_m, hex: string) => replaceId(hex, false))
    .replace(/\s{2,}/g, ' ')
    .replace(/\s+([，。；、,.])/g, '$1')
    .trim();
}

type MatrixCellWithR8 = AuditableMatrixCell & {
  human_verified?: boolean;
  match_mode?: MatchMode;
  match_reason?: string;
};

function isCellHumanVerified(cell?: AuditableMatrixCell | LibraryMatrixCell): boolean {
  if (!cell) return false;
  return (cell as MatrixCellWithR8).human_verified === true;
}

function cellMatchKind(
  cell?: AuditableMatrixCell | LibraryMatrixCell,
): 'human_verified' | 'exact_match' | 'token_approx' | 'unverified' {
  if (!cell) return 'unverified';
  const ext = cell as MatrixCellWithR8;
  if (ext.human_verified === true) return 'human_verified';
  if (ext.match_mode === 'token_approx') return 'token_approx';
  if (cell.quote_verified === true && ext.source_scope !== 'unverified') return 'exact_match';
  return 'unverified';
}

function cellStatus(cell?: AuditableMatrixCell | LibraryMatrixCell): SourceStatus {
  if (!cell) return 'unverified';
  const aud = cell as MatrixCellWithR8;
  if (aud.human_verified === true) return 'fulltext';
  if (aud.match_mode === 'token_approx') return 'unverified';
  if (cell.quote_verified === false || cell.source_scope === 'unverified') return 'unverified';
  if (cell.quote_verified === true) {
    return cell.source_scope === 'abstract' || cell.source_scope === '摘要' ? 'abstract' : 'fulltext';
  }
  return cell.source_scope === 'abstract' || cell.source_scope === '摘要' ? 'abstract' : 'unverified';
}

function statusBadge(status: SourceStatus, page?: number | null, compact = false): React.ReactNode {
  if (status === 'fulltext') {
    return (
      <span
        data-testid="provenance-status-fulltext"
        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] font-medium shrink-0 dl-status-ok"
      >
        {compact ? (
          <>{page ? `p.${page} ✓` : '全文 ✓'}</>
        ) : (
          <>
            <Check className="h-3 w-3" /> {page ? `p.${page} · 原文核验` : '原文核验'}
          </>
        )}
      </span>
    );
  }
  if (status === 'abstract') {
    return (
      <span
        data-testid="provenance-status-abstract"
        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] font-medium shrink-0"
        style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}
      >
        摘要
      </span>
    );
  }
  return (
    <span
      data-testid="provenance-status-unverified"
      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] font-medium shrink-0 dl-status-warn"
    >
      {!compact && <AlertTriangle className="h-3 w-3" />}
      待核查
    </span>
  );
}

export const LiteratureLibrary: React.FC<Props> = ({
  projectId,
  projectName,
  hasModelKey,
  initialSubView,
  onConsumeInitialSubView,
  onStartConversationWithPrompt,
  onOpenSettings,
  onShowToast,
}) => {
  const [subView, setSubView] = useState<SubView>(() => {
    if (initialSubView) return initialSubView;
    try {
      const pending = window.sessionStorage.getItem('probelab_library_pending_subview');
      if (pending === 'papers' || pending === 'matrix' || pending === 'query' || pending === 'gaps') {
        window.sessionStorage.removeItem('probelab_library_pending_subview');
        return pending;
      }
    } catch {
      // ignore storage access issues
    }
    return 'papers';
  });
  const [papers, setPapers] = useState<LibraryPaper[]>([]);
  const [stats, setStats] = useState<LibraryStats | null>(null);
  const [listLoading, setListLoading] = useState(false);
  const [apiUnavailable, setApiUnavailable] = useState(false);

  // In-library filter, sort, selection & row expansion
  const [paperSearch, setPaperSearch] = useState('');
  const [sortBy, setSortBy] = useState<SortKey>('updated');
  const [selectedPaperIds, setSelectedPaperIds] = useState<string[]>([]);
  const [expandedPaperId, setExpandedPaperId] = useState<string | null>(null);
  const [previewChunksByPaper, setPreviewChunksByPaper] = useState<Record<string, LibraryChunk[]>>({});
  const [previewLoadingId, setPreviewLoadingId] = useState<string>('');

  const [collectQuery, setCollectQuery] = useState('');
  const [collectLimit, setCollectLimit] = useState(20);
  const [autoFetchPdf, setAutoFetchPdf] = useState(true);
  const [collecting, setCollecting] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'warn' | 'info' | 'ok'; text: string } | null>(null);

  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [importingZotero, setImportingZotero] = useState(false);
  const [fetchingId, setFetchingId] = useState('');
  const [deletingId, setDeletingId] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [columns, setColumns] = useState<string[]>(DEFAULT_COLUMNS);
  const [newColumn, setNewColumn] = useState('');
  const [columnEditorOpen, setColumnEditorOpen] = useState(false);
  const [matrixPresets, setMatrixPresets] = useState<MatrixPreset[]>(FALLBACK_MATRIX_PRESETS);
  const [activePresetId, setActivePresetId] = useState<string>('general');
  const [matrix, setMatrix] = useState<AuditableLibraryMatrix | null>(null);
  const [matrixLoading, setMatrixLoading] = useState(false);
  const [matrixNotice, setMatrixNotice] = useState('');
  const [activeCellKey, setActiveCellKey] = useState<string | null>(null);
  const [appendOpen, setAppendOpen] = useState(false);
  const [appendSelection, setAppendSelection] = useState<string[]>([]);
  const [appending, setAppending] = useState(false);
  const [exportCopied, setExportCopied] = useState<'latex' | 'markdown' | ''>('');
  const exportCopyTimerRef = useRef<number | null>(null);
  const focusTimerRef = useRef<number | null>(null);
  const [focusedPaperId, setFocusedPaperId] = useState<string | null>(null);
  const [focusedHypothesisId, setFocusedHypothesisId] = useState<string | null>(null);
  const paperRowRefs = useRef<Map<string, HTMLTableRowElement>>(new Map());
  const [cellEditing, setCellEditing] = useState(false);
  const [cellDraftValue, setCellDraftValue] = useState('');
  const [cellDraftNote, setCellDraftNote] = useState('');
  const [cellSaving, setCellSaving] = useState(false);
  const [crystallizingKey, setCrystallizingKey] = useState<string>('');
  const [crystallizedKeys, setCrystallizedKeys] = useState<Record<string, boolean>>({});
  const [citationImportOpen, setCitationImportOpen] = useState(false);
  const [prismaOpen, setPrismaOpen] = useState(false);
  const [prismaRefresh, setPrismaRefresh] = useState(0);
  const [libraryTotalCount, setLibraryTotalCount] = useState<number | null>(null);
  const [screeningBusyId, setScreeningBusyId] = useState<string>('');
  const [excludeReasonDrafts, setExcludeReasonDrafts] = useState<Record<string, string>>({});
  const [matrixExportMenuOpen, setMatrixExportMenuOpen] = useState(false);
  const matrixExportMenuRef = useRef<HTMLDivElement>(null);
  const [citationsIoReady, setCitationsIoReady] = useState(false);

  const [question, setQuestion] = useState('');
  const [queryLoading, setQueryLoading] = useState(false);
  const [queryResult, setQueryResult] = useState<{
    mode: string;
    warning?: string;
    hits: LibraryQueryHit[];
    answer?: string;
    citations: LibraryQueryCitation[];
  } | null>(null);
  const [queryNotice, setQueryNotice] = useState('');

  const [source, setSource] = useState<ProvenanceTarget | null>(null);
  const [sourceChunks, setSourceChunks] = useState<LibraryChunk[]>([]);
  const reloadPapersSeqRef = useRef(0);
  const reloadPapersAbortRef = useRef<AbortController | null>(null);
  const querySeqRef = useRef(0);
  const queryAbortRef = useRef<AbortController | null>(null);
  const [sourceLoading, setSourceLoading] = useState(false);
  const [sourceNotice, setSourceNotice] = useState('');
  const [pdfView, setPdfView] = useState(false);

  const showToast = useCallback((msg: string) => onShowToast?.(msg), [onShowToast]);

  const [libraryReady, setLibraryReady] = useState<boolean | null>(() => cachedCapabilities?.libraryReady ?? null);
  const [hypothesisReady, setHypothesisReady] = useState<boolean | null>(() => cachedCapabilities?.hypothesisReady ?? null);
  const [precedentReady, setPrecedentReady] = useState<boolean | null>(() => cachedCapabilities?.precedentReady ?? null);

  useEffect(() => {
    if (!initialSubView) return;
    setSubView(initialSubView);
    onConsumeInitialSubView?.();
  }, [initialSubView, onConsumeInitialSubView]);

  useEffect(() => {
    return () => {
      if (exportCopyTimerRef.current) window.clearTimeout(exportCopyTimerRef.current);
      if (focusTimerRef.current) window.clearTimeout(focusTimerRef.current);
    };
  }, []);

  useEffect(() => {
    const onFocusPaper = (event: Event) => {
      const detail = (event as CustomEvent<{ projectId?: string; paperId?: string; q?: string }>).detail;
      const targetId = detail?.paperId;
      if (!targetId) return;
      setSubView('papers');
      setPaperSearch('');
      setExpandedPaperId(targetId);
      setFocusedPaperId(targetId);
      if (focusTimerRef.current) window.clearTimeout(focusTimerRef.current);
      focusTimerRef.current = window.setTimeout(() => {
        setFocusedPaperId((cur) => (cur === targetId ? null : cur));
      }, 2600);
    };
    const onFocusHypothesis = (event: Event) => {
      const detail = (event as CustomEvent<{ projectId?: string; hypothesisId?: string }>).detail;
      const targetId = detail?.hypothesisId;
      if (!targetId) return;
      setSubView('gaps');
      setFocusedHypothesisId(targetId);
    };
    window.addEventListener('probelab:focus-paper', onFocusPaper);
    window.addEventListener('probelab:focus-hypothesis', onFocusHypothesis);
    return () => {
      window.removeEventListener('probelab:focus-paper', onFocusPaper);
      window.removeEventListener('probelab:focus-hypothesis', onFocusHypothesis);
    };
  }, []);

  useEffect(() => {
    if (cachedCapabilities) {
      setLibraryReady(cachedCapabilities.libraryReady);
      setHypothesisReady(cachedCapabilities.hypothesisReady);
      setPrecedentReady(cachedCapabilities.precedentReady);
      return;
    }
    let disposed = false;
    void probeCapabilities().then((caps) => {
      if (disposed) return;
      setLibraryReady(caps.libraryReady);
      setHypothesisReady(caps.hypothesisReady);
      setPrecedentReady(caps.precedentReady);
    });
    return () => {
      disposed = true;
    };
  }, []);

  const reloadPapers = useCallback(async () => {
    if (libraryReady === false) {
      setApiUnavailable(true);
      return;
    }
    reloadPapersAbortRef.current?.abort();
    const controller = new AbortController();
    reloadPapersAbortRef.current = controller;
    const seq = ++reloadPapersSeqRef.current;
    setListLoading(true);
    try {
      const res = await api.listLibraryPapers(projectId, controller.signal);
      if (controller.signal.aborted || reloadPapersSeqRef.current !== seq) return;
      const list = Array.isArray(res?.papers) ? res.papers : [];
      const reportedTotal = Number(res?.stats?.total ?? res?.total ?? list.length);
      setPapers(list);
      setStats(res?.stats || null);
      setLibraryTotalCount(Number.isFinite(reportedTotal) ? reportedTotal : list.length);
      setApiUnavailable(false);
      setSelectedPaperIds((prev) => prev.filter((id) => list.some((p) => p.id === id)));
    } catch (err) {
      if (controller.signal.aborted || reloadPapersSeqRef.current !== seq) return;
      if (isMissingEndpoint(err)) {
        setApiUnavailable(true);
        setPapers([]);
        setStats(null);
      } else {
        setNotice({ tone: 'warn', text: `文献库读取失败：${messageOf(err)}` });
      }
    } finally {
      if (!controller.signal.aborted && reloadPapersSeqRef.current === seq) {
        setListLoading(false);
      }
    }
  }, [projectId, libraryReady]);

  useEffect(() => {
    if (libraryReady === null) return;
    let disposed = false;
    void reloadPapers();
    setMatrix(null);
    setMatrixNotice('');
    setQueryResult(null);
    setQueryNotice('');
    setSource(null);
    setActiveCellKey(null);
    setNotice(null);
    setSelectedPaperIds([]);
    setExpandedPaperId(null);
    setLibraryTotalCount(null);
    setExcludeReasonDrafts({});
    setPaperSearch('');
    setAppendOpen(false);
    setAppendSelection([]);
    setCellEditing(false);
    if (libraryReady) {
      api
        .listLibraryMatrices(projectId)
        .then((res) => {
          if (disposed) return;
          const list = Array.isArray(res?.matrices) ? res.matrices : [];
          const latest =
            list.find((item) => !item.requires_model && Array.isArray(item.rows) && item.rows.length > 0) ||
            list[0] ||
            null;
          if (latest) {
            setMatrix(latest as AuditableLibraryMatrix);
            if (Array.isArray(latest.columns) && latest.columns.length) {
              setColumns(latest.columns);
            }
          }
        })
        .catch(() => {
          // Ignore matrix restore errors when endpoint is unavailable
        });
    }
    return () => {
      disposed = true;
      reloadPapersAbortRef.current?.abort();
      reloadPapersSeqRef.current += 1;
      queryAbortRef.current?.abort();
      querySeqRef.current += 1;
      setListLoading(false);
      setQueryLoading(false);
    };
  }, [projectId, reloadPapers, libraryReady]);

  useEffect(() => {
    if (subView !== 'matrix') return;
    let disposed = false;
    void fetchMatrixPresets().then(({ presets }) => {
      if (!disposed && presets.length) setMatrixPresets(presets);
    });
    return () => {
      disposed = true;
    };
  }, [subView]);

  const papersById = useMemo(() => {
    const map = new Map<string, LibraryPaper>();
    papers.forEach((p) => map.set(p.id, p));
    return map;
  }, [papers]);

  const fulltextCount = useMemo(
    () => stats?.with_fulltext ?? papers.filter((p) => isPaperFulltextIndexed(p)).length,
    [stats, papers],
  );

  const totalLibraryKnown = useMemo(
    () => Math.max(papers.length, libraryTotalCount ?? 0, Number(stats?.total ?? 0)),
    [papers.length, libraryTotalCount, stats?.total],
  );

  const handleUpdatePaperScreening = useCallback(
    async (
      paper: LibraryPaper,
      nextStage: 'identification' | 'included' | 'excluded',
      reasonOverride?: string,
    ) => {
      if (screeningBusyId) return;
      const rawReason =
        nextStage === 'excluded'
          ? (reasonOverride ?? excludeReasonDrafts[paper.id] ?? paper.exclude_reason ?? '').trim()
          : '';
      setScreeningBusyId(paper.id);
      try {
        const res = await updatePaperScreening(
          projectId,
          paper.id,
          nextStage as ScreeningStage,
          nextStage === 'excluded' ? rawReason : undefined,
        );
        if (!res.available) {
          setNotice({
            tone: 'warn',
            text: res.message || '当前服务尚未启用单篇 PRISMA 筛查持久化接口。',
          });
          return;
        }
        if (!res.ok) {
          setNotice({
            tone: 'warn',
            text: res.message || 'PRISMA 筛查状态更新失败。',
          });
          return;
        }
        const savedStage = String(res.stage || nextStage);
        const savedReason = savedStage === 'excluded' ? (res.reason ?? rawReason) : '';
        setPapers((prev) =>
          prev.map((row) =>
            row.id === paper.id
              ? { ...row, screening_stage: savedStage, exclude_reason: savedReason }
              : row,
          ),
        );
        setExcludeReasonDrafts((prev) => ({ ...prev, [paper.id]: savedReason }));
        setPrismaRefresh((n) => n + 1);
        const labelMap: Record<string, string> = {
          identification: '未筛查',
          included: '已纳入',
          excluded: '已排除',
        };
        showToast(`已更新 PRISMA 状态：${labelMap[savedStage] || savedStage}`);
      } finally {
        setScreeningBusyId('');
      }
    },
    [screeningBusyId, excludeReasonDrafts, projectId, showToast],
  );

  const visiblePapers = useMemo(() => {
    const q = paperSearch.trim().toLowerCase();
    const filtered = q
      ? papers.filter((p) => {
          const hay = [
            p.title,
            formatAuthors(p),
            p.journal || p.venue || '',
            p.doi || '',
            String(p.year || ''),
          ]
            .join(' ')
            .toLowerCase();
          return hay.includes(q);
        })
      : papers;

    return [...filtered].sort((a, b) => {
      if (sortBy === 'year') {
        return (Number(b.year) || 0) - (Number(a.year) || 0);
      }
      if (sortBy === 'citations') {
        return paperCitationCount(b) - paperCitationCount(a);
      }
      if (sortBy === 'fulltext') {
        const rank = (p: LibraryPaper) =>
          explicitFulltextPages(p) > 0
            ? 3
            : isPaperFulltextIndexed(p)
              ? 2
              : (p.abstract || '').trim()
                ? 1
                : 0;
        const diff = rank(b) - rank(a);
        if (diff !== 0) return diff;
        return (Number(b.year) || 0) - (Number(a.year) || 0);
      }
      // updated / added desc
      const ta = parseTimestamp(a.updated_at) || parseTimestamp(a.added_at);
      const tb = parseTimestamp(b.updated_at) || parseTimestamp(b.added_at);
      return tb - ta;
    });
  }, [papers, paperSearch, sortBy]);

  useEffect(() => {
    if (subView !== 'papers' || !focusedPaperId) return;
    const row = paperRowRefs.current.get(focusedPaperId);
    row?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }, [subView, focusedPaperId, visiblePapers.length]);

  const allVisibleSelected = useMemo(
    () => visiblePapers.length > 0 && visiblePapers.every((p) => selectedPaperIds.includes(p.id)),
    [visiblePapers, selectedPaperIds],
  );

  const toggleSelectAllVisible = () => {
    if (allVisibleSelected) {
      const visibleSet = new Set(visiblePapers.map((p) => p.id));
      setSelectedPaperIds((prev) => prev.filter((id) => !visibleSet.has(id)));
    } else {
      setSelectedPaperIds((prev) => {
        const set = new Set(prev);
        visiblePapers.forEach((p) => set.add(p.id));
        return Array.from(set);
      });
    }
  };

  const toggleSelectPaper = (paperId: string) => {
    setSelectedPaperIds((prev) =>
      prev.includes(paperId) ? prev.filter((id) => id !== paperId) : [...prev, paperId],
    );
  };

  const toggleExpandPaper = async (paper: LibraryPaper) => {
    if (expandedPaperId === paper.id) {
      setExpandedPaperId(null);
      return;
    }
    setExpandedPaperId(paper.id);
    if (isPaperFulltextIndexed(paper) && !previewChunksByPaper[paper.id] && !apiUnavailable) {
      setPreviewLoadingId(paper.id);
      try {
        const res = await api.getLibraryChunks(projectId, paper.id, 1);
        const chunks = Array.isArray(res?.chunks) ? res.chunks.slice(0, 2) : [];
        setPreviewChunksByPaper((prev) => ({ ...prev, [paper.id]: chunks }));
      } catch {
        // non-blocking preview fetch
      } finally {
        setPreviewLoadingId((cur) => (cur === paper.id ? '' : cur));
      }
    }
  };

  const openSource = useCallback((target: ProvenanceTarget, cellKey: string | null = null) => {
    setSource(target);
    setActiveCellKey(cellKey);
    setPdfView(false);
    setSourceChunks([]);
    setSourceNotice('');
    setCellEditing(false);
  }, []);

  const closeSource = useCallback(() => {
    setSource(null);
    setActiveCellKey(null);
    setCellEditing(false);
  }, []);

  useEffect(() => {
    if (!source) return;
    let disposed = false;
    setSourceLoading(true);
    setSourceChunks([]);
    setSourceNotice('');
    const page = source.pageNumber && source.pageNumber > 0 ? source.pageNumber : undefined;
    api
      .getLibraryChunks(projectId, source.paperId, page)
      .then((res) => {
        if (disposed) return;
        const list = Array.isArray(res?.chunks) ? res.chunks : [];
        setSourceChunks(list);
        if (!list.length) {
          setSourceNotice('该页暂无已索引原文分块；若有本地 PDF，可切换「PDF 原页视图」直接查看。');
        }
      })
      .catch((err) => {
        if (disposed) return;
        setSourceNotice(
          isMissingEndpoint(err)
            ? '原文分块接口尚未就绪；若有本地 PDF，可切换「PDF 原页视图」查看。'
            : `原文分块读取失败：${messageOf(err)}`,
        );
      })
      .finally(() => {
        if (!disposed) setSourceLoading(false);
      });
    return () => {
      disposed = true;
    };
  }, [projectId, source]);

  const handleCollect = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = collectQuery.trim();
    if (!q || collecting || apiUnavailable) return;
    setCollecting(true);
    setNotice(null);
    try {
      const res = await api.collectLibrary(projectId, {
        query: q,
        limit: collectLimit,
        auto_fetch_pdf: autoFetchPdf,
        max_pdfs: autoFetchPdf ? 5 : 0,
      });
      const warnings = Array.isArray(res?.warnings) ? res.warnings : [];
      const detail = `已自动建库：新增 ${res?.added ?? 0} 篇、更新 ${res?.updated ?? 0} 篇、索引全文 ${res?.pdfs_indexed ?? 0} 篇。`;
      setNotice({
        tone: warnings.length ? 'warn' : 'ok',
        text: warnings.length ? `${detail} ${warnings.slice(0, 2).join('；')}` : detail,
      });
      showToast(detail);
      await reloadPapers();
    } catch (err) {
      if (isMissingEndpoint(err)) {
        setApiUnavailable(true);
        setNotice({ tone: 'warn', text: '当前运行的后端尚未提供项目文献库接口。' });
      } else {
        setNotice({ tone: 'warn', text: `自动检索建库失败：${messageOf(err)}` });
      }
    } finally {
      setCollecting(false);
    }
  };

  const handleFiles = async (files: FileList | File[]) => {
    if (apiUnavailable) {
      setNotice({ tone: 'warn', text: '当前运行的后端尚未提供项目文献库接口。' });
      return;
    }
    const pdfs = Array.from(files || []).filter((f) => /\.pdf$/i.test(f.name) || f.type === 'application/pdf');
    if (!pdfs.length) {
      setNotice({ tone: 'warn', text: '请选择 .pdf 文件。' });
      return;
    }
    setUploading(true);
    setNotice(null);
    let okCount = 0;
    const errors: string[] = [];
    for (const file of pdfs) {
      try {
        const res = await api.uploadLibraryPdf(projectId, file);
        if (res?.ok !== false) okCount += 1;
        else errors.push(`${file.name}: ${res?.error || '上传失败'}`);
      } catch (err) {
        errors.push(`${file.name}: ${isMissingEndpoint(err) ? '文献库接口尚未就绪' : messageOf(err)}`);
      }
    }
    setUploading(false);
    if (okCount) {
      setNotice({ tone: okCount === pdfs.length ? 'ok' : 'warn', text: `已上传 ${okCount} 份本地 PDF。` });
      await reloadPapers();
    }
    if (errors.length) {
      setNotice({ tone: 'warn', text: errors.slice(0, 2).join('；') });
    }
  };

  const handleZotero = async () => {
    if (importingZotero || apiUnavailable) {
      if (apiUnavailable) {
        setNotice({ tone: 'warn', text: '未检测到正在运行的本机 Zotero；可直接使用自动检索建库或上传本地 PDF，无需 Zotero。' });
      }
      return;
    }
    setImportingZotero(true);
    setNotice(null);
    try {
      const res = await api.importLibraryZotero(projectId);
      if (res?.zotero_reachable && res?.ok) {
        setNotice({ tone: 'ok', text: `已从本机 Zotero 导入 ${res.imported ?? 0} 篇文献。` });
        await reloadPapers();
      } else {
        setNotice({
          tone: 'warn',
          text: res?.error || '未检测到正在运行的本机 Zotero；可直接使用自动检索建库或上传本地 PDF，无需 Zotero。',
        });
      }
    } catch (err) {
      setNotice({
        tone: 'warn',
        text: isMissingEndpoint(err)
          ? '当前后端尚未提供 Zotero 导入接口；可直接使用自动检索建库或上传本地 PDF。'
          : `Zotero 导入不可用：${messageOf(err)}`,
      });
    } finally {
      setImportingZotero(false);
    }
  };

  const handleFetchFulltext = async (paper: LibraryPaper) => {
    setFetchingId(paper.id);
    setNotice(null);
    try {
      await api.fetchLibraryFulltext(projectId, paper.id);
      setNotice({ tone: 'ok', text: `已请求拉取《${paper.title}》的开放获取全文。` });
      await reloadPapers();
    } catch (err) {
      setNotice({ tone: 'warn', text: `拉取全文失败：${messageOf(err)}` });
    } finally {
      setFetchingId('');
    }
  };

  const handleDeletePaper = (paper: LibraryPaper) => {
    setDeletingId((cur) => (cur === paper.id ? '' : paper.id));
  };

  const confirmDeletePaper = async (paper: LibraryPaper) => {
    setDeletingId('');
    try {
      await api.deleteLibraryPaper(projectId, paper.id);
      await reloadPapers();
      if (source?.paperId === paper.id) closeSource();
      showToast('已从项目文献库移除该文献');
    } catch (err) {
      setNotice({ tone: 'warn', text: `移除失败：${messageOf(err)}` });
    }
  };

  useEffect(() => {
    let disposed = false;
    void probeR8Capabilities().then((caps) => {
      if (!disposed) setCitationsIoReady(caps.citationsIo);
    });
    return () => {
      disposed = true;
    };
  }, []);

  useEffect(() => {
    if (!matrixExportMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (matrixExportMenuRef.current && !matrixExportMenuRef.current.contains(e.target as Node)) {
        setMatrixExportMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMatrixExportMenuOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [matrixExportMenuOpen]);

  const handleBibtex = () => {
    const a = document.createElement('a');
    a.href = api.libraryBibtexUrl(projectId);
    a.download = 'library.bib';
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const handleExportRis = () => {
    if (!citationsIoReady) {
      setNotice({
        tone: 'warn',
        text: '当前运行的服务尚未启用 RIS 题录导出接口；您可先使用「导出 BibTeX」。',
      });
      return;
    }
    const a = document.createElement('a');
    a.href = exportCitationsUrl(projectId, 'ris');
    a.download = 'library.ris';
    document.body.appendChild(a);
    a.click();
    a.remove();
    showToast('已请求导出 RIS 题录');
  };

  const handleRetryLibrary = () => {
    cachedCapabilities = null;
    cachedCapabilitiesPromise = null;
    resetR8CapabilitiesCache();
    setNotice(null);
    setLibraryReady(null);
    void probeCapabilities().then((caps) => {
      setLibraryReady(caps.libraryReady);
      setHypothesisReady(caps.hypothesisReady);
      setPrecedentReady(caps.precedentReady);
      if (caps.libraryReady) {
        void reloadPapers();
      }
    });
  };

  const handleExportSelectedBibtex = () => {
    const picked = papers.filter((p) => selectedPaperIds.includes(p.id));
    if (!picked.length) return;
    const bib = buildBibtexForPapers(picked);
    const blob = new Blob([bib + '\n'], { type: 'application/x-bibtex;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `library-selected-${picked.length}.bib`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1200);
    showToast(`已导出所选 ${picked.length} 篇文献的 BibTeX`);
  };

  const handleGenerateMatrix = async (overridePaperIds?: string[]) => {
    if (apiUnavailable) {
      setMatrixNotice('当前运行的后端尚未提供对比矩阵接口。');
      return;
    }
    setMatrixLoading(true);
    setMatrixNotice('');
    try {
      const targetIds = overridePaperIds && overridePaperIds.length > 0 ? overridePaperIds : undefined;
      const res = await api.generateLibraryMatrix(projectId, {
        columns: columns.filter((c) => c.trim()),
        ...(targetIds ? { paper_ids: targetIds } : {}),
      });
      const m = res?.matrix;
      if (!m) {
        setMatrixNotice('后端未返回对比矩阵；请确认已配置模型或先收录文献。');
        return;
      }
      const requiresModel = Boolean(res?.requires_model || m.requires_model);
      const modelError = res?.model_error || m.model_error || '';
      setMatrix({
        ...(m as AuditableLibraryMatrix),
        requires_model: requiresModel,
        model_error: modelError || m.model_error,
      });
      if (Array.isArray(m.columns) && m.columns.length) setColumns(m.columns);
      if (requiresModel || modelError) {
        setMatrixNotice(modelError || '当前操作需要可用的对话模型，未生成对比矩阵。请先在设置中配置模型后重试。');
      }
    } catch (err) {
      if (isMissingEndpoint(err)) {
        setMatrixNotice('当前运行的后端尚未提供对比矩阵接口。');
      } else {
        setMatrixNotice(messageOf(err));
      }
    } finally {
      setMatrixLoading(false);
    }
  };

  const handleApplyPreset = (preset: MatrixPreset) => {
    setActivePresetId(preset.id);
    setColumns([...preset.columns]);
    showToast(`已切换至「${preset.label}」列模板（${preset.columns.length} 列）`);
  };

  const handleOpenAppendPanel = () => {
    if (!matrix) return;
    const existingIds = new Set((matrix.rows || []).map((r) => r.paper_id));
    const candidates = papers.filter((p) => !existingIds.has(p.id));
    const preselected = selectedPaperIds.filter((id) => !existingIds.has(id));
    setAppendSelection(preselected.length ? preselected : candidates.slice(0, 5).map((p) => p.id));
    setAppendOpen((v) => !v);
  };

  const handleAppendPapers = async () => {
    if (!matrix || !appendSelection.length || appending) return;
    setAppending(true);
    try {
      const res = await appendPapersToLibraryMatrix(projectId, matrix.id, appendSelection);
      if (res.matrix) {
        // Guard: preserve any locally manually verified cell flags if server didn't overwrite them
        setMatrix((prev) => {
          if (!prev) return res.matrix as AuditableLibraryMatrix;
          const prevRows = new Map(prev.rows.map((r) => [r.paper_id, r]));
          const mergedRows: AuditableMatrixRow[] = (res.matrix?.rows || []).map((nr) => {
            const oldRow = prevRows.get(nr.paper_id);
            if (!oldRow) return nr;
            const mergedCells: Record<string, AuditableMatrixCell> = { ...nr.cells };
            for (const [ck, oldCell] of Object.entries(oldRow.cells || {})) {
              if (oldCell.manual_verified || oldCell.verified) {
                mergedCells[ck] = { ...nr.cells?.[ck], ...oldCell };
              }
            }
            return { ...nr, cells: mergedCells };
          });
          return { ...(res.matrix as AuditableLibraryMatrix), rows: mergedRows };
        });
        setAppendOpen(false);
        setAppendSelection([]);
        showToast(res.message || `已增量追加 ${res.added ?? appendSelection.length} 篇文献，已核验格保持不变`);
      } else {
        setMatrixNotice(res.message || '暂无法增量追加文献行');
        showToast(res.message || '后端暂未启用增量添篇接口');
      }
    } catch (err) {
      setMatrixNotice(`增量添篇失败：${messageOf(err)}`);
    } finally {
      setAppending(false);
    }
  };

  const handleExportMatrix = async (format: 'latex' | 'markdown' | 'csv') => {
    if (!matrix || !matrix.rows.length) return;
    const activeCols = matrix.columns.length ? matrix.columns : columns;
    const spec = matrixToBooktabsSpec(matrix, activeCols);
    const res = await exportLibraryMatrixFormat(projectId, matrix.id, format, spec);
    if (format === 'csv') {
      downloadTextFile(
        res.content,
        `matrix-${(matrix.id || 'library').slice(0, 12)}.csv`,
        'text/csv;charset=utf-8',
        true,
      );
      showToast(res.source === 'server' ? '已导出对比矩阵 CSV' : '已离线生成并导出对比矩阵 CSV');
      return;
    }
    const ok = await copyPlainText(res.content);
    if (ok) {
      setExportCopied(format);
      if (exportCopyTimerRef.current) window.clearTimeout(exportCopyTimerRef.current);
      exportCopyTimerRef.current = window.setTimeout(
        () => setExportCopied((cur) => (cur === format ? '' : cur)),
        1800,
      );
      showToast(
        format === 'latex'
          ? res.source === 'server'
            ? '已复制 LaTeX booktabs 三线表'
            : '已离线生成并复制 LaTeX booktabs 三线表'
          : '已复制 Markdown 对比矩阵',
      );
    }
  };

  const activeMatrixRef = useMemo(() => {
    if (!matrix || !activeCellKey) return null;
    const sep = activeCellKey.indexOf('::');
    if (sep < 0) return null;
    const paperId = activeCellKey.slice(0, sep);
    const col = activeCellKey.slice(sep + 2);
    const row = matrix.rows.find((r) => r.paper_id === paperId);
    if (!row) return null;
    const cell: AuditableMatrixCell = row.cells?.[col] || { value: '' };
    return { paperId, col, row, cell };
  }, [matrix, activeCellKey]);

  const applyLocalMatrixCellUpdate = useCallback(
    (
      paperId: string,
      col: string,
      nextPatch: Partial<AuditableMatrixCell>,
    ) => {
      setMatrix((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          rows: prev.rows.map((r) => {
            if (r.paper_id !== paperId) return r;
            const prevCell: AuditableMatrixCell = r.cells?.[col] || { value: '' };
            const preserveOriginal =
              nextPatch.value !== undefined &&
              nextPatch.value !== prevCell.value &&
              !prevCell.original_value
                ? prevCell.value
                : prevCell.original_value;
            return {
              ...r,
              cells: {
                ...r.cells,
                [col]: {
                  ...prevCell,
                  ...nextPatch,
                  original_value: preserveOriginal,
                  edited_at: new Date().toISOString(),
                },
              },
            };
          }),
        };
      });
    },
    [],
  );

  const handleToggleCellVerified = async () => {
    if (!matrix || !activeMatrixRef || cellSaving) return;
    const { paperId, col, cell } = activeMatrixRef;
    const nextVerified = !(cell.verified || cell.manual_verified);
    setCellSaving(true);
    try {
      const res = await patchLibraryMatrixCell(projectId, matrix.id, {
        paper_id: paperId,
        column: col,
        verified: nextVerified,
        note: cell.note,
      });
      if (res.matrix) {
        setMatrix(res.matrix);
      } else {
        applyLocalMatrixCellUpdate(paperId, col, {
          verified: nextVerified,
          manual_verified: nextVerified,
          human_verified: nextVerified,
        } as Partial<AuditableMatrixCell>);
      }
      setSource((prev) =>
        prev
          ? {
              ...prev,
              status: nextVerified ? 'fulltext' : prev.sourceScope === 'abstract' ? 'abstract' : 'unverified',
            }
          : prev,
      );
      showToast(
        res.persisted === 'server'
          ? nextVerified
            ? '已标记为人工核验 ✓'
            : '已取消人工核验标记'
          : res.message || (nextVerified ? '已在当前视图标记为已核验 ✓' : '已取消核验标记'),
      );
    } catch (err) {
      showToast(`核验状态更新失败：${messageOf(err)}`);
    } finally {
      setCellSaving(false);
    }
  };

  const handleSaveCellEdit = async () => {
    if (!matrix || !activeMatrixRef || cellSaving) return;
    const { paperId, col, cell } = activeMatrixRef;
    const nextVal = cellDraftValue.trim();
    setCellSaving(true);
    try {
      const res = await patchLibraryMatrixCell(projectId, matrix.id, {
        paper_id: paperId,
        column: col,
        value: nextVal,
        verified: true,
        note: cellDraftNote.trim() || undefined,
      });
      if (res.matrix) {
        setMatrix(res.matrix);
      } else {
        applyLocalMatrixCellUpdate(paperId, col, {
          value: nextVal,
          verified: true,
          manual_verified: true,
          human_verified: true,
          note: cellDraftNote.trim() || undefined,
        } as Partial<AuditableMatrixCell>);
      }
      setCellEditing(false);
      showToast(
        res.persisted === 'server'
          ? '单元格修订已保存并标记为已核验 ✓'
          : res.message || '已在当前视图保存修订并保留原文对比',
      );
    } catch (err) {
      showToast(`保存修订失败：${messageOf(err)}`);
    } finally {
      setCellSaving(false);
    }
  };

  const handleCrystallizeCell = async () => {
    if (!activeMatrixRef || !activeCellKey) return;
    const { paperId, col, row, cell } = activeMatrixRef;
    if (crystallizingKey) return;
    setCrystallizingKey(activeCellKey);
    const quote = cell.source_quote || cell.exact_quote || '';
    const title = `${col} · ${row.title.length > 34 ? `${row.title.slice(0, 34)}…` : row.title}`;
    const content = [
      `结论值：${cell.value || '—'}`,
      row.doi ? `DOI：${row.doi}` : '',
      cell.page_number ? `物理页码：p.${cell.page_number}` : '',
      quote ? `原文摘录：${quote}` : '',
    ]
      .filter(Boolean)
      .join('\n');
    // Only strictly human-verified cells may be promoted directly to `verified`.
    // Machine quote_verified never auto-grants human verification status.
    const isCellVerified = isCellHumanVerified(cell);
    try {
      const res = await createCrystalFromPayload({
        project_id: projectId,
        title,
        content,
        origin_type: 'literature',
        source_kind: 'library_matrix',
        source_quote: quote || undefined,
        page_number: cell.page_number ?? null,
        paper_id: paperId,
        doi: row.doi,
        status: isCellVerified ? 'verified' : 'candidate',
      });
      setCrystallizedKeys((prev) => ({ ...prev, [activeCellKey]: true }));
      showToast(
        isCellVerified
          ? res.message
          : `${res.message || '已沉淀为候选结晶'}（未经人工核验，已标记为候选）`,
      );
    } catch (err) {
      showToast(`沉淀结晶失败：${messageOf(err)}`);
    } finally {
      setCrystallizingKey('');
    }
  };

  const handleGenerateMatrixForSelected = () => {
    if (!selectedPaperIds.length) return;
    const ids = [...selectedPaperIds];
    setSubView('matrix');
    void handleGenerateMatrix(ids);
  };

  const handleQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q) return;
    if (apiUnavailable) {
      setQueryNotice('当前运行的后端尚未提供全文问答检索接口。');
      return;
    }
    queryAbortRef.current?.abort();
    const controller = new AbortController();
    queryAbortRef.current = controller;
    const seq = ++querySeqRef.current;
    const targetProjectId = projectId;
    setQueryLoading(true);
    setQueryNotice('');
    try {
      const res = await api.queryLibrary(
        targetProjectId,
        { question: q, top_k: 8, use_rcs: true },
        controller.signal,
      );
      if (controller.signal.aborted || querySeqRef.current !== seq) return;
      setQueryResult({
        mode: res?.mode || 'bm25_only',
        warning: res?.warning,
        hits: Array.isArray(res?.hits) ? res.hits : [],
        answer: (res?.answer || res?.synthesis || '').trim(),
        citations: Array.isArray(res?.citations) ? res.citations : [],
      });
    } catch (err) {
      if (controller.signal.aborted || querySeqRef.current !== seq) return;
      if (isMissingEndpoint(err)) {
        setQueryNotice('当前运行的后端尚未提供全文问答检索接口。');
      } else {
        setQueryNotice(`检索失败：${messageOf(err)}`);
      }
    } finally {
      if (!controller.signal.aborted && querySeqRef.current === seq) {
        setQueryLoading(false);
      }
    }
  };

  const cellTarget = (row: AuditableMatrixRow | LibraryMatrixRow, col: string): ProvenanceTarget => {
    const cell = row.cells?.[col] as AuditableMatrixCell | undefined;
    return {
      paperId: row.paper_id,
      title: row.title,
      year: row.year,
      doi: row.doi,
      pageNumber: cell?.page_number,
      exactQuote: cell?.source_quote || cell?.exact_quote,
      sourceScope: cell?.source_scope,
      status: cellStatus(cell),
    };
  };

  const hitTarget = (hit: LibraryQueryHit): ProvenanceTarget => ({
    paperId: hit.paper_id,
    title: hit.title,
    year: hit.year,
    doi: hit.doi,
    pageNumber: hit.page_number,
    exactQuote: hit.quote,
    sourceScope: hit.source_scope,
    status: hit.source_scope === 'abstract' ? 'abstract' : 'fulltext',
  });

  const citationTarget = (cit: LibraryQueryCitation): ProvenanceTarget => {
    const p = papersById.get(cit.paper_id);
    return {
      paperId: cit.paper_id,
      title: cit.title || p?.title || cit.label,
      year: cit.year ?? p?.year,
      doi: p?.doi,
      pageNumber: cit.page_number,
      exactQuote: cit.exact_quote,
      sourceScope: cit.page_number ? 'fulltext' : 'abstract',
      status: cit.page_number ? 'fulltext' : 'abstract',
    };
  };

  const sourcePaper = source ? papersById.get(source.paperId) : undefined;
  const sourcePage = source?.pageNumber && source.pageNumber > 0 ? source.pageNumber : undefined;
  const sourceStatus: SourceStatus =
    source?.status || (sourcePaper && !isPaperFulltextIndexed(sourcePaper) ? 'abstract' : 'unverified');

  const sanitizedAnswer = useMemo(() => {
    if (!queryResult) return '';
    if (queryResult.mode === 'bm25_only') return '';
    return sanitizeAnswerText(queryResult.answer || '', queryResult.citations, papersById);
  }, [queryResult, papersById]);

  const buildSourceTitle = () => (
    <span className="flex items-center gap-2 min-w-0">
      <BookMarked className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
      <span className="truncate">文献库</span>
      <span className="hidden sm:inline text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
        {projectName || '当前项目'}
      </span>
    </span>
  );

  return (
    <div className="flex-1 min-w-0 h-full flex overflow-hidden">
      <WorkspaceHeaderSlot
        leading={buildSourceTitle()}
        center={
          <SegmentedControl
            mode="tablist"
            size="sm"
            ariaLabel="文献库工作视图"
            value={subView}
            onChange={(v) => {
              setSubView(v as SubView);
              closeSource();
            }}
            options={[
              { value: 'papers', label: '项目文献列表', icon: <FileText className="h-3.5 w-3.5" /> },
              { value: 'matrix', label: '对比矩阵', icon: <Table2 className="h-3.5 w-3.5" /> },
              { value: 'query', label: '全文问答检索', icon: <FileSearch className="h-3.5 w-3.5" /> },
              { value: 'gaps', label: '空白与创新查新', icon: <Lightbulb className="h-3.5 w-3.5" /> },
            ]}
          />
        }
      />

      <div data-testid="literature-library" className="h-full flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* Collection toolbar ONLY visible on 'papers' subView so matrix/query/gaps get full vertical space */}
        {subView === 'papers' && (
          <div
            className="shrink-0 border-b px-4 sm:px-6 py-3 space-y-2.5"
            style={{ borderColor: 'var(--dl-border-soft)' }}
          >
            <form
              onSubmit={handleCollect}
              className="flex flex-wrap items-center gap-2"
              data-testid="library-collect-form"
            >
              <div
                className="dl-interactive flex items-center gap-2 h-[34px] px-3 rounded-lg border flex-1 min-w-[200px] max-w-[640px]"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
              >
                <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                <input
                  data-testid="library-collect-input"
                  type="text"
                  value={collectQuery}
                  onChange={(e) => setCollectQuery(e.target.value)}
                  placeholder="输入科研需求自动检索建库，如：二维材料光催化产氢 原位表征"
                  aria-label="输入科研需求自动检索建库"
                  className="dl-input-bare flex-1 min-w-0 bg-transparent text-[13px] outline-none"
                  style={{ color: 'var(--dl-text)' }}
                />
              </div>
              <select
                aria-label="检索篇数"
                data-testid="library-collect-limit"
                value={collectLimit}
                onChange={(e) => setCollectLimit(Number(e.target.value))}
                className="h-[34px] rounded-lg px-2 text-[12.5px] border outline-none"
                style={{
                  backgroundColor: 'var(--dl-card)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text-secondary)',
                }}
              >
                {COLLECT_LIMITS.map((n) => (
                  <option key={n} value={n}>
                    {n} 篇
                  </option>
                ))}
              </select>
              <label
                className="inline-flex items-center gap-1.5 text-[12.5px] cursor-pointer select-none"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <input
                  type="checkbox"
                  checked={autoFetchPdf}
                  onChange={(e) => setAutoFetchPdf(e.target.checked)}
                  style={{ accentColor: 'var(--dl-accent)' }}
                />
                自动拉取 OA 全文
              </label>
              <button
                type="submit"
                data-testid="library-collect-btn"
                disabled={collecting || !collectQuery.trim()}
                className="dl-btn dl-btn-primary dl-btn-sm h-[34px] shrink-0"
              >
                {collecting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                自动检索建库
              </button>
            </form>

            <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
              <button
                type="button"
                data-testid="library-upload-btn"
                disabled={uploading}
                onClick={() => fileInputRef.current?.click()}
                className="dl-btn dl-btn-outline dl-btn-sm"
              >
                {uploading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                上传本地 PDF
              </button>
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,application/pdf"
                multiple
                hidden
                onChange={(e) => {
                  if (e.target.files) void handleFiles(e.target.files);
                  e.target.value = '';
                }}
              />
              <button
                type="button"
                data-testid="library-import-citations-btn"
                onClick={() => setCitationImportOpen(true)}
                className="dl-btn dl-btn-outline dl-btn-sm"
              >
                <Upload className="h-3.5 w-3.5" />
                导入题录
              </button>
              <button
                type="button"
                data-testid="library-bibtex-btn"
                onClick={handleBibtex}
                className="dl-btn dl-btn-ghost dl-btn-sm"
              >
                <Download className="h-3.5 w-3.5" />
                导出 BibTeX
              </button>
              <button
                type="button"
                data-testid="library-ris-btn"
                onClick={handleExportRis}
                className="dl-btn dl-btn-ghost dl-btn-sm"
              >
                <Download className="h-3.5 w-3.5" />
                导出 RIS
              </button>
              <button
                type="button"
                data-testid="library-zotero-btn"
                disabled={importingZotero}
                onClick={() => void handleZotero()}
                className="dl-btn dl-btn-ghost dl-btn-sm"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                {importingZotero ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <ExternalLink className="h-3.5 w-3.5" />
                )}
                从 Zotero 导入（可选）
              </button>
              <span className="ml-auto flex items-center gap-2.5 dl-tabular text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                {totalLibraryKnown > papers.length ? (
                  <span data-testid="library-pagination-hint">
                    已加载 {papers.length} / 共 {totalLibraryKnown} 篇
                  </span>
                ) : (
                  <span>共 {totalLibraryKnown} 篇</span>
                )}
                <span>全文 {fulltextCount} 篇</span>
                <span>分块 {stats?.chunk_count ?? 0}</span>
              </span>
            </div>
          </div>
        )}

        {/* Global restrained notice bar (stays visible across subviews) */}
        {notice && subView !== 'gaps' && (
          <div className="shrink-0 px-4 sm:px-6 pt-3">
            <div
              data-testid="library-notice"
              role="status"
              className={`rounded-lg border px-3 py-2 flex items-start gap-2 text-[12.5px] ${
                notice.tone === 'warn' ? 'dl-status-warn' : ''
              }`}
              style={
                notice.tone === 'warn'
                  ? undefined
                  : { color: 'var(--dl-text-secondary)', borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }
              }
            >
              {notice.tone === 'warn' && <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />}
              <span className="flex-1">{notice.text}</span>
              <button
                type="button"
                aria-label="关闭提示"
                onClick={() => setNotice(null)}
                className="opacity-60 hover:opacity-100"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}

        {/* Scrollable work area */}
        <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 py-4">
          {subView === 'papers' && (
            <div
              data-testid="library-papers-view"
              className="space-y-3"
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                if (e.dataTransfer.files) void handleFiles(e.dataTransfer.files);
              }}
            >
              {dragging && (
                <div
                  className="rounded-xl border border-dashed px-4 py-6 text-center text-[13px]"
                  style={{ borderColor: 'var(--dl-accent)', color: 'var(--dl-text-secondary)' }}
                >
                  松开以将 PDF 加入当前项目文献库
                </div>
              )}

              {/* Default-collapsed PRISMA 2020 screening strip */}
              <div className="space-y-2">
                <button
                  type="button"
                  data-testid="library-prisma-toggle"
                  aria-expanded={prismaOpen}
                  onClick={() => setPrismaOpen((v) => !v)}
                  className="dl-btn dl-btn-ghost dl-btn-sm"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  {prismaOpen ? (
                    <ChevronDown className="h-3.5 w-3.5" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5" />
                  )}
                  <span>系统综述筛查 (PRISMA)</span>
                </button>
                {prismaOpen && (
                  <PrismaScreeningStrip
                    projectId={projectId}
                    paperCount={papers.length}
                    refreshToken={prismaRefresh}
                  />
                )}
              </div>

              {libraryReady === null || (listLoading && papers.length === 0) ? (
                /* Crisp table skeleton rows — no blocking 2-hop spinner */
                <div className="dl-card rounded-xl overflow-hidden" aria-label="正在加载项目文献库">
                  <div
                    className="px-3.5 py-2.5 border-b flex items-center justify-between text-[12px]"
                    style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
                  >
                    <span>正在载入项目文献…</span>
                  </div>
                  <div className="divide-y" style={{ borderColor: 'var(--dl-border-soft)' }}>
                    {[0, 1, 2, 3].map((idx) => (
                      <div key={idx} className="px-3.5 py-3 flex items-center gap-3 animate-pulse">
                        <div className="h-4 w-4 rounded" style={{ backgroundColor: 'var(--dl-subtle)' }} />
                        <div className="flex-1 space-y-2 min-w-0">
                          <div
                            className="h-3.5 rounded"
                            style={{ backgroundColor: 'var(--dl-subtle)', width: `${72 - idx * 8}%` }}
                          />
                          <div
                            className="h-3 rounded"
                            style={{ backgroundColor: 'var(--dl-subtle)', width: `${46 + idx * 5}%` }}
                          />
                        </div>
                        <div className="h-5 w-20 rounded" style={{ backgroundColor: 'var(--dl-subtle)' }} />
                      </div>
                    ))}
                  </div>
                </div>
              ) : papers.length === 0 ? (
                <EmptyState
                  title={apiUnavailable ? '文献库服务暂时未就绪' : '当前项目还没有文献'}
                  description={
                    apiUnavailable
                      ? '请确认本地科研服务已正常启动，或点击下方按钮重新尝试加载文献库。'
                      : '在上方输入科研需求自动检索建库，或直接拖入 / 上传本地 PDF；无需 Zotero 即可开始。'
                  }
                  action={
                    apiUnavailable ? (
                      <button
                        type="button"
                        data-testid="library-retry-btn"
                        onClick={handleRetryLibrary}
                        className="dl-btn dl-btn-outline dl-btn-sm"
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        <span>重新加载文献库</span>
                      </button>
                    ) : undefined
                  }
                />
              ) : (
                <div className="space-y-2.5">
                  {/* In-library filter + sort bar */}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div
                      className="dl-interactive flex items-center gap-2 h-[30px] px-2.5 rounded-lg border flex-1 min-w-[180px] max-w-[360px]"
                      style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                    >
                      <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                      <input
                        data-testid="library-filter-input"
                        type="text"
                        value={paperSearch}
                        onChange={(e) => setPaperSearch(e.target.value)}
                        placeholder="筛选库内标题 / 作者 / 期刊 / DOI…"
                        aria-label="筛选库内文献"
                        className="dl-input-bare flex-1 min-w-0 bg-transparent text-[12.5px] outline-none"
                        style={{ color: 'var(--dl-text)' }}
                      />
                      {paperSearch && (
                        <button
                          type="button"
                          aria-label="清空筛选"
                          onClick={() => setPaperSearch('')}
                          className="opacity-65 hover:opacity-100"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          <X className="h-3 w-3" />
                        </button>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[12px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                        显示 {visiblePapers.length} / {papers.length} 篇
                        {totalLibraryKnown > papers.length
                          ? `（已加载 ${papers.length} / 共 ${totalLibraryKnown} 篇）`
                          : ''}
                      </span>
                      <select
                        aria-label="排序方式"
                        data-testid="library-sort-select"
                        value={sortBy}
                        onChange={(e) => setSortBy(e.target.value as SortKey)}
                        className="h-[30px] rounded-lg px-2.5 text-[12px] border outline-none"
                        style={{
                          backgroundColor: 'var(--dl-card)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text-secondary)',
                        }}
                      >
                        <option value="updated">按最近更新</option>
                        <option value="year">按发表年份</option>
                        <option value="citations">按被引次数</option>
                        <option value="fulltext">按全文状态</option>
                      </select>
                    </div>
                  </div>

                  {/* Floating inline batch selection bar */}
                  {selectedPaperIds.length > 0 && (
                    <div
                      data-testid="library-batch-bar"
                      className="rounded-lg border px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-[12.5px] dl-fade-up"
                      style={{
                        backgroundColor: 'var(--dl-accent-soft)',
                        borderColor: 'var(--dl-accent-border)',
                        color: 'var(--dl-text)',
                      }}
                    >
                      <div className="flex items-center gap-2">
                        <span className="font-medium dl-tabular">已选 {selectedPaperIds.length} 篇文献</span>
                        <button
                          type="button"
                          onClick={() => setSelectedPaperIds([])}
                          className="text-[12px] hover:underline"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          取消选择
                        </button>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          data-testid="library-batch-matrix-btn"
                          onClick={handleGenerateMatrixForSelected}
                          className="dl-btn dl-btn-primary dl-btn-sm"
                        >
                          <Table2 className="h-3.5 w-3.5" />
                          生成所选对比矩阵
                        </button>
                        <button
                          type="button"
                          data-testid="library-batch-bibtex-btn"
                          onClick={handleExportSelectedBibtex}
                          className="dl-btn dl-btn-outline dl-btn-sm"
                        >
                          <Download className="h-3.5 w-3.5" />
                          导出所选 BibTeX
                        </button>
                      </div>
                    </div>
                  )}

                  {visiblePapers.length === 0 ? (
                    <EmptyState
                      compact
                      title="没有匹配的库内文献"
                      description="尝试清空或更换筛选关键词。"
                    />
                  ) : (
                    <div className="dl-card rounded-xl overflow-x-auto">
                      <table className="w-full text-left text-[12.5px] border-collapse">
                        <thead>
                          <tr
                            className="border-b"
                            style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
                          >
                            <th className="py-2.5 pl-3 pr-1.5 w-[34px]">
                              <input
                                type="checkbox"
                                aria-label="全选当前列表文献"
                                checked={allVisibleSelected}
                                onChange={toggleSelectAllVisible}
                              />
                            </th>
                            <th className="py-2.5 px-2.5 font-medium">标题 / 作者 / 期刊</th>
                            <th className="py-2.5 px-3 font-medium w-[84px]">被引</th>
                            <th className="py-2.5 px-3 font-medium w-[156px]">全文状态</th>
                            <th className="py-2.5 px-3 font-medium w-[200px] text-right">操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {visiblePapers.map((paper) => {
                            const badge = fulltextBadge(paper);
                            const deleting = deletingId === paper.id;
                            const checked = selectedPaperIds.includes(paper.id);
                            const expanded = expandedPaperId === paper.id;
                            const focused = focusedPaperId === paper.id;
                            const previewChunks = previewChunksByPaper[paper.id] || [];
                            const doiHref = paper.doi
                              ? /^https?:\/\//i.test(paper.doi)
                                ? paper.doi
                                : `https://doi.org/${paper.doi.replace(/^doi:\s*/i, '')}`
                              : '';

                            return (
                              <React.Fragment key={paper.id}>
                                <tr
                                  ref={(el) => {
                                    if (el) paperRowRefs.current.set(paper.id, el);
                                    else paperRowRefs.current.delete(paper.id);
                                  }}
                                  data-testid={`library-paper-row-${paper.id}`}
                                  className="border-b last:border-b-0 transition hover:bg-[var(--dl-hover)]"
                                  style={{
                                    borderColor: 'var(--dl-border-soft)',
                                    backgroundColor: focused
                                      ? 'var(--dl-status-info-bg)'
                                      : checked
                                        ? 'var(--dl-accent-soft)'
                                        : undefined,
                                    boxShadow: focused ? 'inset 3px 0 0 var(--dl-status-info)' : undefined,
                                  }}
                                >
                                  <td className="py-2.5 pl-3 pr-1.5 align-top">
                                    <input
                                      type="checkbox"
                                      aria-label={`选择 ${paper.title}`}
                                      checked={checked}
                                      onChange={() => toggleSelectPaper(paper.id)}
                                      className="mt-0.5"
                                    />
                                  </td>
                                  <td
                                    className="py-2.5 px-2.5 align-top min-w-0 cursor-pointer"
                                    onClick={() => void toggleExpandPaper(paper)}
                                  >
                                    <div className="flex items-start gap-1.5 min-w-0">
                                      <span
                                        className="mt-0.5 shrink-0"
                                        style={{ color: 'var(--dl-text-muted)' }}
                                        aria-hidden="true"
                                      >
                                        {expanded ? (
                                          <ChevronDown className="h-3.5 w-3.5" />
                                        ) : (
                                          <ChevronRight className="h-3.5 w-3.5" />
                                        )}
                                      </span>
                                      <div className="min-w-0 flex-1">
                                        <div className="font-medium leading-5" style={{ color: 'var(--dl-text)' }}>
                                          {paper.title}
                                        </div>
                                        <div className="mt-0.5 text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                                          {formatAuthors(paper)} · {paper.year || '年份未收录'}
                                          {paper.journal || paper.venue ? ` · ${paper.journal || paper.venue}` : ''}
                                          {paper.doi ? ` · ${paper.doi}` : ''}
                                        </div>
                                      </div>
                                    </div>
                                  </td>
                                  <td
                                    className="py-2.5 px-3 align-top dl-tabular"
                                    style={{ color: 'var(--dl-text-secondary)' }}
                                  >
                                    {paper.citation_count ?? paper.cited_by_count ?? '—'}
                                  </td>
                                  <td className="py-2.5 px-3 align-top">
                                    <Badge
                                      size="sm"
                                      variant={badge.tone === 'ok' ? 'ok' : badge.tone === 'warn' ? 'warn' : 'neutral'}
                                    >
                                      {badge.label}
                                    </Badge>
                                  </td>
                                  <td className="py-2.5 px-3 align-top">
                                    <div className="flex items-center justify-end gap-1.5 flex-wrap">
                                      {badge.tone !== 'ok' && (
                                        <button
                                          type="button"
                                          data-testid={`library-fetch-fulltext-${paper.id}`}
                                          disabled={fetchingId === paper.id}
                                          onClick={() => void handleFetchFulltext(paper)}
                                          className="dl-btn dl-btn-ghost dl-btn-sm"
                                        >
                                          {fetchingId === paper.id ? (
                                            <Loader2 className="h-3 w-3 animate-spin" />
                                          ) : (
                                            <Download className="h-3 w-3" />
                                          )}
                                          拉取全文
                                        </button>
                                      )}
                                      <button
                                        type="button"
                                        data-testid={`library-view-source-${paper.id}`}
                                        onClick={() => {
                                          openSource({
                                            paperId: paper.id,
                                            title: paper.title,
                                            year: paper.year,
                                            doi: paper.doi,
                                            pageNumber: 1,
                                            status: badge.tone === 'ok' ? 'fulltext' : 'abstract',
                                          });
                                          setPdfView(hasLocalPdf(paper));
                                        }}
                                        className="dl-btn dl-btn-outline dl-btn-sm"
                                      >
                                        查看原文
                                      </button>
                                      {deleting ? (
                                        <button
                                          type="button"
                                          onClick={() => void confirmDeletePaper(paper)}
                                          className="dl-btn dl-btn-danger-ghost dl-btn-sm"
                                        >
                                          确认移除
                                        </button>
                                      ) : (
                                        <button
                                          type="button"
                                          aria-label={`移除 ${paper.title}`}
                                          onClick={() => handleDeletePaper(paper)}
                                          className="p-1 rounded hover:bg-[var(--dl-hover)]"
                                          style={{ color: 'var(--dl-text-muted)' }}
                                        >
                                          <Trash2 className="h-3.5 w-3.5" />
                                        </button>
                                      )}
                                    </div>
                                  </td>
                                </tr>

                                {expanded && (
                                  <tr
                                    data-testid={`library-paper-detail-${paper.id}`}
                                    className="border-b last:border-b-0"
                                    style={{
                                      borderColor: 'var(--dl-border-soft)',
                                      backgroundColor: 'var(--dl-wash-bg)',
                                    }}
                                  >
                                    <td colSpan={5} className="px-5 py-3 space-y-2.5 text-[12.5px]">
                                      <div className="space-y-1">
                                        <div className="text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                                          摘要
                                        </div>
                                        <p className="leading-6 whitespace-pre-wrap" style={{ color: 'var(--dl-text-secondary)' }}>
                                          {(paper.abstract || '').trim() || '暂无已收录摘要。'}
                                        </p>
                                      </div>

                                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                                        {paper.doi && (
                                          <span className="inline-flex items-center gap-1 font-mono">
                                            DOI:
                                            {doiHref ? (
                                              <a
                                                href={doiHref}
                                                target="_blank"
                                                rel="noopener noreferrer"
                                                className="underline hover:opacity-80 inline-flex items-center gap-0.5"
                                                style={{ color: 'var(--dl-text-secondary)' }}
                                              >
                                                {paper.doi}
                                                <ExternalLink className="h-3 w-3" />
                                              </a>
                                            ) : (
                                              paper.doi
                                            )}
                                          </span>
                                        )}
                                        {explicitFulltextPages(paper) > 0 && (
                                          <span>页数：{explicitFulltextPages(paper)} 页</span>
                                        )}
                                        {indexedChunkCount(paper) > 0 && (
                                          <span>已索引分块：{indexedChunkCount(paper)} 段</span>
                                        )}
                                      </div>

                                      {/* Lightweight PRISMA Screening Control inside expanded detail only */}
                                      {(() => {
                                        const rawStage = String(paper.screening_stage || 'included').trim().toLowerCase();
                                        const normStage: 'identification' | 'included' | 'excluded' =
                                          rawStage === 'excluded'
                                            ? 'excluded'
                                            : rawStage === 'identification' ||
                                                rawStage === 'screening' ||
                                                rawStage === 'eligibility' ||
                                                rawStage === 'identified' ||
                                                rawStage === 'screened' ||
                                                rawStage === 'awaiting'
                                              ? 'identification'
                                              : 'included';
                                        const reasonVal =
                                          excludeReasonDrafts[paper.id] ?? String(paper.exclude_reason || '');
                                        const isBusy = screeningBusyId === paper.id;
                                        return (
                                          <div
                                            data-testid={`library-paper-screening-${paper.id}`}
                                            className="rounded-lg border px-3 py-2 space-y-2"
                                            style={{
                                              borderColor: 'var(--dl-border-soft)',
                                              backgroundColor: 'var(--dl-card)',
                                            }}
                                          >
                                            <div className="flex flex-wrap items-center justify-between gap-2">
                                              <div className="flex items-center gap-2">
                                                <span className="text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                                                  PRISMA 筛查状态
                                                </span>
                                                {isBusy && (
                                                  <Loader2 className="h-3 w-3 animate-spin" style={{ color: 'var(--dl-text-muted)' }} />
                                                )}
                                              </div>
                                              <div
                                                role="radiogroup"
                                                aria-label="PRISMA 筛查状态"
                                                className="inline-flex items-center gap-1 rounded-md border p-0.5"
                                                style={{
                                                  borderColor: 'var(--dl-border)',
                                                  backgroundColor: 'var(--dl-subtle)',
                                                }}
                                              >
                                                {(
                                                  [
                                                    { id: 'identification', label: '未筛查' },
                                                    { id: 'included', label: '纳入' },
                                                    { id: 'excluded', label: '排除' },
                                                  ] as const
                                                ).map((opt) => {
                                                  const active = normStage === opt.id;
                                                  return (
                                                    <button
                                                      key={opt.id}
                                                      type="button"
                                                      role="radio"
                                                      aria-checked={active}
                                                      disabled={isBusy}
                                                      data-testid={`library-screening-${opt.id}-${paper.id}`}
                                                      onClick={() => void handleUpdatePaperScreening(paper, opt.id)}
                                                      className="dl-interactive rounded px-2 py-0.5 text-[11.5px] font-medium cursor-pointer disabled:opacity-50"
                                                      style={{
                                                        backgroundColor: active
                                                          ? opt.id === 'excluded'
                                                            ? 'var(--dl-status-warn-bg)'
                                                            : opt.id === 'included'
                                                              ? 'var(--dl-status-ok-bg)'
                                                              : 'var(--dl-card)'
                                                          : 'transparent',
                                                        color: active
                                                          ? opt.id === 'excluded'
                                                            ? 'var(--dl-status-warn)'
                                                            : opt.id === 'included'
                                                              ? 'var(--dl-status-ok)'
                                                              : 'var(--dl-text)'
                                                          : 'var(--dl-text-secondary)',
                                                      }}
                                                    >
                                                      {opt.label}
                                                    </button>
                                                  );
                                                })}
                                              </div>
                                            </div>
                                            {normStage === 'excluded' && (
                                              <div className="flex flex-wrap items-center gap-1.5">
                                                <input
                                                  type="text"
                                                  value={reasonVal}
                                                  onChange={(e) =>
                                                    setExcludeReasonDrafts((prev) => ({
                                                      ...prev,
                                                      [paper.id]: e.target.value,
                                                    }))
                                                  }
                                                  onKeyDown={(e) => {
                                                    if (e.key === 'Enter') {
                                                      e.preventDefault();
                                                      void handleUpdatePaperScreening(paper, 'excluded', reasonVal);
                                                    }
                                                  }}
                                                  placeholder="排除理由（可选，如：非目标体系 / 缺实验对照）"
                                                  aria-label="排除理由"
                                                  data-testid={`library-exclude-reason-${paper.id}`}
                                                  className="flex-1 min-w-[180px] rounded-md border px-2 py-1 text-[12px] outline-none"
                                                  style={{
                                                    backgroundColor: 'var(--dl-bg)',
                                                    borderColor: 'var(--dl-border)',
                                                    color: 'var(--dl-text)',
                                                  }}
                                                />
                                                <button
                                                  type="button"
                                                  disabled={isBusy}
                                                  onClick={() => void handleUpdatePaperScreening(paper, 'excluded', reasonVal)}
                                                  className="dl-btn dl-btn-outline dl-btn-sm"
                                                >
                                                  保存理由
                                                </button>
                                              </div>
                                            )}
                                          </div>
                                        );
                                      })()}

                                      {isPaperFulltextIndexed(paper) && (
                                        <div className="space-y-1">
                                          <div className="text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                                            已索引原文概览
                                          </div>
                                          {previewLoadingId === paper.id ? (
                                            <div className="flex items-center gap-1.5 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                                              <Loader2 className="h-3 w-3 animate-spin" /> 读取原文片段…
                                            </div>
                                          ) : previewChunks.length > 0 ? (
                                            <div className="space-y-1.5">
                                              {previewChunks.map((ch, cIdx) => (
                                                <p
                                                  key={cIdx}
                                                  className="text-[12px] leading-5 pl-2.5 border-l line-clamp-3"
                                                  style={{
                                                    borderColor: 'var(--dl-border-strong)',
                                                    color: 'var(--dl-text-secondary)',
                                                  }}
                                                >
                                                  <span className="font-mono mr-1.5" style={{ color: 'var(--dl-text-muted)' }}>
                                                    p.{ch.page_number}
                                                  </span>
                                                  {ch.text}
                                                </p>
                                              ))}
                                            </div>
                                          ) : (
                                            <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                                              点击右侧「查看原文」浏览完整分块与 PDF 原页。
                                            </div>
                                          )}
                                        </div>
                                      )}
                                    </td>
                                  </tr>
                                )}
                              </React.Fragment>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {subView === 'matrix' && (
            <div data-testid="library-matrix-view" className="space-y-3">
              {/* Matrix Action Toolbar + Discipline Presets */}
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="学科列模板快选">
                    <span className="text-[12px] mr-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                      列模板：
                    </span>
                    {matrixPresets.map((preset) => {
                      const active = activePresetId === preset.id;
                      return (
                        <button
                          key={preset.id}
                          type="button"
                          data-testid={`library-matrix-preset-${preset.id}`}
                          onClick={() => handleApplyPreset(preset)}
                          title={preset.description}
                          className="px-2.5 h-[26px] rounded-md text-[12px] border transition whitespace-nowrap"
                          style={{
                            borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                            backgroundColor: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                            color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                            fontWeight: active ? 500 : 400,
                          }}
                        >
                          {preset.label}
                        </button>
                      );
                    })}
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      data-testid="library-matrix-columns-btn"
                      onClick={() => setColumnEditorOpen((v) => !v)}
                      className="dl-btn dl-btn-ghost dl-btn-sm"
                    >
                      <Plus className="h-3.5 w-3.5" /> 自定义列
                    </button>
                    {matrix && matrix.rows.length > 0 && (
                      <button
                        type="button"
                        data-testid="library-matrix-append-btn"
                        onClick={handleOpenAppendPanel}
                        className="dl-btn dl-btn-outline dl-btn-sm"
                      >
                        <Plus className="h-3.5 w-3.5" /> 增量添篇
                      </button>
                    )}
                    <button
                      type="button"
                      data-testid="library-matrix-generate-btn"
                      disabled={matrixLoading}
                      onClick={() => void handleGenerateMatrix()}
                      className="dl-btn dl-btn-primary dl-btn-sm"
                    >
                      {matrixLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Table2 className="h-3.5 w-3.5" />}
                      生成溯源对比表
                    </button>
                  </div>
                </div>

                {/* Publication-Grade Export Dropdown (converged from 3 flat buttons) */}
                {matrix && !matrix.requires_model && matrix.rows.length > 0 && (
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                    <span style={{ color: 'var(--dl-text-muted)' }}>
                      点击任意单元格在右侧核对原文、人工核验、修正修订或沉淀结晶。
                    </span>
                    <div ref={matrixExportMenuRef} className="relative">
                      <button
                        type="button"
                        data-testid="library-matrix-export-dropdown"
                        aria-haspopup="menu"
                        aria-expanded={matrixExportMenuOpen}
                        onClick={() => setMatrixExportMenuOpen((v) => !v)}
                        className="dl-btn dl-btn-outline dl-btn-sm"
                      >
                        <Download className="h-3.5 w-3.5" />
                        <span>导出矩阵</span>
                        <ChevronDown className="h-3.5 w-3.5 opacity-70" />
                      </button>
                      {matrixExportMenuOpen && (
                        <div
                          role="menu"
                          className="dl-popover dl-pop-in absolute right-0 top-[34px] z-30 w-56 rounded-xl p-1 text-[12.5px]"
                          style={{
                            backgroundColor: 'var(--dl-elevated)',
                            borderColor: 'var(--dl-border)',
                          }}
                        >
                          <button
                            type="button"
                            role="menuitem"
                            data-testid="library-matrix-export-csv"
                            onClick={() => {
                              setMatrixExportMenuOpen(false);
                              void handleExportMatrix('csv');
                            }}
                            className="w-full h-[30px] px-2.5 rounded-lg flex items-center gap-2 text-left hover:bg-[var(--dl-hover)]"
                            style={{ color: 'var(--dl-text)' }}
                          >
                            <Download className="h-3.5 w-3.5 shrink-0" />
                            <span>导出 CSV 表格</span>
                          </button>
                          <button
                            type="button"
                            role="menuitem"
                            data-testid="library-matrix-export-md"
                            onClick={() => {
                              setMatrixExportMenuOpen(false);
                              void handleExportMatrix('markdown');
                            }}
                            className="w-full h-[30px] px-2.5 rounded-lg flex items-center gap-2 text-left hover:bg-[var(--dl-hover)]"
                            style={{ color: 'var(--dl-text)' }}
                          >
                            {exportCopied === 'markdown' ? (
                              <Check className="h-3.5 w-3.5 shrink-0" />
                            ) : (
                              <Copy className="h-3.5 w-3.5 shrink-0" />
                            )}
                            <span>{exportCopied === 'markdown' ? '已复制 Markdown' : '复制 Markdown 表格'}</span>
                          </button>
                          <button
                            type="button"
                            role="menuitem"
                            data-testid="library-matrix-export-latex"
                            onClick={() => {
                              setMatrixExportMenuOpen(false);
                              void handleExportMatrix('latex');
                            }}
                            className="w-full h-[30px] px-2.5 rounded-lg flex items-center gap-2 text-left hover:bg-[var(--dl-hover)]"
                            style={{ color: 'var(--dl-text)' }}
                          >
                            {exportCopied === 'latex' ? (
                              <Check className="h-3.5 w-3.5 shrink-0" />
                            ) : (
                              <Copy className="h-3.5 w-3.5 shrink-0" />
                            )}
                            <span>
                              {exportCopied === 'latex' ? '已复制 LaTeX' : '复制 LaTeX booktabs 三线表'}
                            </span>
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>

              {/* Incremental Paper Append Popover */}
              {appendOpen && matrix && (() => {
                const existingIds = new Set((matrix.rows || []).map((r) => r.paper_id));
                const candidates = papers.filter((p) => !existingIds.has(p.id));
                return (
                  <div
                    data-testid="library-matrix-append-panel"
                    className="dl-card rounded-xl p-3 space-y-2.5 text-[12.5px]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                        增量追加文献行（不覆盖已人工核验的格）
                      </span>
                      <button
                        type="button"
                        aria-label="关闭增量添篇"
                        onClick={() => setAppendOpen(false)}
                        className="opacity-60 hover:opacity-100"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    {candidates.length === 0 ? (
                      <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                        项目文献库中的全部文献均已包含在当前矩阵中。
                      </div>
                    ) : (
                      <>
                        <div className="max-h-40 overflow-y-auto divide-y rounded-lg border" style={{ borderColor: 'var(--dl-border-soft)' }}>
                          {candidates.map((p) => {
                            const checked = appendSelection.includes(p.id);
                            return (
                              <label
                                key={p.id}
                                className="flex items-center gap-2 px-2.5 py-2 cursor-pointer hover:bg-[var(--dl-hover)]"
                              >
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  onChange={() =>
                                    setAppendSelection((prev) =>
                                      prev.includes(p.id) ? prev.filter((id) => id !== p.id) : [...prev, p.id],
                                    )
                                  }
                                />
                                <span className="truncate flex-1" style={{ color: 'var(--dl-text)' }}>
                                  {p.title}
                                </span>
                                <span className="text-[11.5px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                                  {p.year || '—'}
                                </span>
                              </label>
                            );
                          })}
                        </div>
                        <div className="flex items-center justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => setAppendOpen(false)}
                            className="dl-btn dl-btn-ghost dl-btn-sm"
                          >
                            取消
                          </button>
                          <button
                            type="button"
                            disabled={appending || !appendSelection.length}
                            onClick={() => void handleAppendPapers()}
                            className="dl-btn dl-btn-primary dl-btn-sm"
                          >
                            {appending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                            追加所选 {appendSelection.length} 篇
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                );
              })()}

              {columnEditorOpen && (
                <div
                  className="dl-card rounded-xl p-3 flex flex-wrap items-center gap-2 text-[12.5px]"
                  data-testid="library-matrix-column-editor"
                >
                  {columns.map((col, idx) => (
                    <span
                      key={`${col}-${idx}`}
                      className="inline-flex items-center gap-1 rounded px-2 py-1 border"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                    >
                      {col}
                      <button
                        type="button"
                        aria-label={`移除列 ${col}`}
                        onClick={() => setColumns((prev) => prev.filter((_, i) => i !== idx))}
                        className="opacity-60 hover:opacity-100"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                  <input
                    value={newColumn}
                    onChange={(e) => setNewColumn(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && newColumn.trim()) {
                        setColumns((prev) => [...prev, newColumn.trim()]);
                        setNewColumn('');
                      }
                    }}
                    placeholder="新增对比列后回车"
                    aria-label="新增对比列"
                    className="dl-input-bare rounded px-2 py-1 border text-[12.5px] outline-none min-w-[160px]"
                    style={{
                      borderColor: 'var(--dl-border)',
                      backgroundColor: 'var(--dl-card)',
                      color: 'var(--dl-text)',
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => {
                      if (newColumn.trim()) {
                        setColumns((prev) => [...prev, newColumn.trim()]);
                        setNewColumn('');
                      }
                    }}
                    className="dl-btn dl-btn-outline dl-btn-sm"
                  >
                    添加
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setColumns(DEFAULT_COLUMNS);
                      setNewColumn('');
                    }}
                    className="dl-btn dl-btn-ghost dl-btn-sm"
                  >
                    恢复默认列
                  </button>
                </div>
              )}

              {matrixNotice && (
                <div
                  data-testid="library-matrix-model-required"
                  role="status"
                  className="rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px] dl-status-warn"
                >
                  <span className="flex items-start gap-2">
                    <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                    <span>{matrixNotice}</span>
                  </span>
                  {onOpenSettings && (
                    <button
                      type="button"
                      data-testid="library-matrix-open-settings"
                      onClick={() => onOpenSettings('chat')}
                      className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
                    >
                      前往设置配置模型
                    </button>
                  )}
                </div>
              )}

              {matrix && !matrix.requires_model && matrix.rows.length > 0 ? (
                <div className="dl-card rounded-xl overflow-x-auto" data-testid="library-matrix-table">
                  <table className="w-full text-left text-[12.5px] border-collapse">
                    <thead>
                      <tr
                        className="border-b"
                        style={{
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text-muted)',
                          backgroundColor: 'var(--dl-wash-bg)',
                        }}
                      >
                        <th
                          className={`py-2.5 px-3 font-medium sticky left-0 z-10 border-r ${
                            source ? 'min-w-[152px] max-w-[188px]' : 'min-w-[168px] max-w-[220px]'
                          }`}
                          style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border-soft)' }}
                        >
                          文献
                        </th>
                        {(matrix.columns.length ? matrix.columns : columns).map((col) => (
                          <th
                            key={col}
                            className={`py-2.5 px-3 font-medium border-r last:border-r-0 ${
                              source ? 'min-w-[128px]' : 'min-w-[168px]'
                            }`}
                            style={{ borderColor: 'var(--dl-border-soft)' }}
                          >
                            {col}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {matrix.rows.map((row) => (
                        <tr
                          key={row.paper_id}
                          className="border-b last:border-b-0"
                          style={{ borderColor: 'var(--dl-border-soft)' }}
                        >
                          <td
                            className={`py-2.5 px-3 align-top sticky left-0 z-10 border-r ${
                              source ? 'max-w-[188px]' : 'max-w-[220px]'
                            }`}
                            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border-soft)' }}
                          >
                            <div className="font-medium leading-5 line-clamp-2" style={{ color: 'var(--dl-text)' }}>
                              {row.title}
                            </div>
                            <div className="text-[11.5px] mt-0.5 truncate" style={{ color: 'var(--dl-text-muted)' }}>
                              {row.year || '—'}
                              {row.doi ? ` · ${row.doi}` : ''}
                            </div>
                          </td>
                          {(matrix.columns.length ? matrix.columns : columns).map((col) => {
                            const cell = row.cells?.[col];
                            const st = cellStatus(cell);
                            const key = `${row.paper_id}::${col}`;
                            const isActiveCell = Boolean(source && activeCellKey === key);
                            return (
                              <td
                                key={col}
                                className="p-0 align-top border-r last:border-r-0"
                                style={{ borderColor: 'var(--dl-border-soft)' }}
                              >
                                <button
                                  type="button"
                                  data-testid={`library-matrix-cell-${row.paper_id}-${col}`}
                                  data-active-cell={isActiveCell ? 'true' : undefined}
                                  onClick={() => openSource(cellTarget(row, col), key)}
                                  title="点击在右侧核对原文页码与摘录"
                                  className="w-full h-full px-3 py-2.5 text-left transition hover:bg-[var(--dl-hover)] space-y-1.5"
                                  style={{
                                    backgroundColor: isActiveCell ? 'var(--dl-accent-soft)' : 'transparent',
                                    boxShadow: isActiveCell ? 'inset 3px 0 0 var(--dl-accent)' : undefined,
                                  }}
                                >
                                  <div className="text-[12.5px] leading-5" style={{ color: 'var(--dl-text)' }}>
                                    {cell?.value || '—'}
                                  </div>
                                  <div className="flex flex-wrap items-center gap-1.5">
                                    {(() => {
                                      const mk = cellMatchKind(cell);
                                      if (mk === 'human_verified') {
                                        return (
                                          <span
                                            data-testid="provenance-status-fulltext"
                                            className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11.5px] font-medium dl-status-ok"
                                          >
                                            <Check className="h-3 w-3" /> 人工已核验
                                          </span>
                                        );
                                      }
                                      if (mk === 'exact_match') {
                                        return (
                                          <span
                                            data-testid="provenance-status-fulltext"
                                            className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11.5px] font-medium dl-status-info"
                                          >
                                            {cell?.page_number ? `p.${cell.page_number} · 精确原文命中` : '精确原文命中'}
                                          </span>
                                        );
                                      }
                                      if (mk === 'token_approx') {
                                        return (
                                          <span
                                            data-testid="provenance-status-unverified"
                                            className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11.5px] font-medium dl-status-warn"
                                          >
                                            词项近似（待人工核对）
                                          </span>
                                        );
                                      }
                                      return statusBadge(st, cell?.page_number, true);
                                    })()}
                                    {cell?.original_value && cell.original_value !== cell.value && (
                                      <span
                                        className="rounded px-1 py-0.5 text-[11.5px]"
                                        style={{ color: 'var(--dl-text-muted)', backgroundColor: 'var(--dl-subtle)' }}
                                      >
                                        已修订
                                      </span>
                                    )}
                                  </div>
                                </button>
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : !matrixNotice ? (
                <EmptyState
                  title="尚未生成对比矩阵"
                  description="调整对比列后点击「生成溯源对比表」，每个单元格都会标注原文核验状态并可直跳页码。"
                />
              ) : null}
            </div>
          )}

          {subView === 'query' && (
            <div data-testid="library-query-view" className="space-y-3">
              <form onSubmit={handleQuery} className="flex flex-wrap items-center gap-2">
                <div
                  className="dl-interactive flex items-center gap-2 h-[36px] px-3 rounded-lg border flex-1 min-w-[200px]"
                  style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                >
                  <FileSearch className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                  <input
                    data-testid="library-query-input"
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    placeholder="向项目文献库提问，如：不同催化剂在原位表征下的关键活性位点是什么？"
                    aria-label="向项目文献库提问"
                    className="dl-input-bare flex-1 min-w-0 bg-transparent text-[13px] outline-none"
                    style={{ color: 'var(--dl-text)' }}
                  />
                </div>
                <button
                  type="submit"
                  data-testid="library-query-btn"
                  disabled={queryLoading || !question.trim()}
                  className="dl-btn dl-btn-primary dl-btn-sm h-[36px]"
                >
                  {queryLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
                  检索证据
                </button>
              </form>

              <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                <span className="dl-tabular">
                  检索范围：当前项目文献库（共 {stats?.total ?? papers.length} 篇 · 全文 {fulltextCount} 篇）
                </span>
                <button
                  type="button"
                  data-testid="library-zotero-btn"
                  disabled={importingZotero}
                  onClick={() => void handleZotero()}
                  className="dl-btn dl-btn-ghost dl-btn-sm"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  {importingZotero ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <ExternalLink className="h-3.5 w-3.5" />
                  )}
                  从 Zotero 导入（可选）
                </button>
              </div>

              {queryNotice && (
                <div
                  data-testid="library-query-notice"
                  role="status"
                  className="rounded-xl border px-3.5 py-2.5 text-[12.5px] dl-status-warn flex items-start gap-2"
                >
                  <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                  <span>{queryNotice}</span>
                </div>
              )}

              {queryResult && (
                <div className="space-y-3" data-testid="library-query-results">
                  <div className="flex items-center gap-2 text-[12px] flex-wrap" style={{ color: 'var(--dl-text-muted)' }}>
                    <Badge size="sm" variant="neutral">
                      {queryResult.mode === 'rcs' ? 'RCS 语境重排' : 'BM25 原文检索'}
                    </Badge>
                    <span className="dl-tabular">命中 {queryResult.hits.length} 条原文证据</span>
                    {queryResult.warning && (
                      <span
                        data-testid="library-query-warning-badge"
                        className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md border text-[12px] dl-status-warn"
                      >
                        <AlertTriangle className="h-3 w-3 shrink-0" />
                        <span>{queryResult.warning}</span>
                      </span>
                    )}
                  </div>

                  {/* Only render synthesized answer when NOT degraded to bm25_only and answer text is non-empty */}
                  {sanitizedAnswer && (
                    <div
                      data-testid="library-query-answer"
                      className="dl-card rounded-xl px-4 py-3 text-[13px] leading-6 space-y-2.5"
                      style={{ color: 'var(--dl-text-secondary)' }}
                    >
                      <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                        综合回答
                      </div>
                      <p className="whitespace-pre-wrap" style={{ color: 'var(--dl-text)' }}>
                        {sanitizedAnswer}
                      </p>
                      {queryResult.citations.length > 0 && (
                        <div
                          className="pt-2 border-t flex flex-wrap items-center gap-1.5"
                          style={{ borderColor: 'var(--dl-border-soft)' }}
                        >
                          <span className="text-[11.5px] mr-1" style={{ color: 'var(--dl-text-muted)' }}>
                            溯源引用：
                          </span>
                          {queryResult.citations.map((cit) => (
                            <button
                              key={`${cit.index}-${cit.paper_id}-${cit.page_number ?? 0}`}
                              type="button"
                              data-testid={`library-query-citation-${cit.index}`}
                              onClick={() => openSource(citationTarget(cit))}
                              className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11.5px] transition hover:bg-[var(--dl-hover)] max-w-[300px]"
                              style={{
                                borderColor: 'var(--dl-border)',
                                backgroundColor: 'var(--dl-subtle)',
                                color: 'var(--dl-text-secondary)',
                              }}
                              title={cit.exact_quote || cit.title || cit.label}
                            >
                              <span className="font-mono font-semibold" style={{ color: 'var(--dl-text)' }}>
                                [{cit.index}]
                              </span>
                              <span className="truncate">{cit.title || cit.label}</span>
                              {cit.page_number ? (
                                <span className="font-mono shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                                  p.{cit.page_number}
                                </span>
                              ) : null}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {queryResult.hits.length === 0 ? (
                    <EmptyState
                      compact
                      title="未检索到相关原文证据"
                      description="可尝试更具体的科研问题，或先上传 / 索引全文 PDF。"
                    />
                  ) : (
                    <div className="space-y-2">
                      {queryResult.hits.map((hit, idx) => {
                        const isActiveHit =
                          source?.paperId === hit.paper_id &&
                          (source?.pageNumber ?? null) === (hit.page_number ?? null) &&
                          (source?.exactQuote || '') === (hit.quote || '');
                        return (
                          <button
                            key={`${hit.paper_id}-${hit.page_number || 0}-${idx}`}
                            type="button"
                            data-testid={`library-query-hit-${idx}`}
                            onClick={() => openSource(hitTarget(hit))}
                            className="dl-card w-full rounded-xl px-3.5 py-3 text-left transition hover:border-[var(--dl-border-strong)] space-y-1.5"
                            style={{
                              borderColor: isActiveHit ? 'var(--dl-accent)' : undefined,
                              backgroundColor: isActiveHit ? 'var(--dl-accent-soft)' : undefined,
                            }}
                          >
                            <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                              <span className="font-medium truncate max-w-[520px]" style={{ color: 'var(--dl-text)' }}>
                                {hit.title}
                              </span>
                              <span className="dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                                {hit.year || '—'}
                              </span>
                              {hit.page_number ? statusBadge('fulltext', hit.page_number, true) : statusBadge('abstract', undefined, true)}
                              {hit.section && (
                                <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                                  {hit.section}
                                </span>
                              )}
                              <span
                                className="ml-auto text-[11.5px] inline-flex items-center gap-0.5 shrink-0"
                                style={{ color: 'var(--dl-text-muted)' }}
                              >
                                定位原文 <ArrowRight className="h-3 w-3" />
                              </span>
                            </div>
                            <p className="text-[12.5px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                              {hit.rcs_summary || hit.quote}
                            </p>
                            {hit.rcs_summary && hit.quote && (
                              <blockquote
                                className="pl-2.5 border-l text-[12px] leading-5"
                                style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text-muted)' }}
                              >
                                {hit.quote}
                              </blockquote>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {!queryResult && !queryNotice && (
                <EmptyState
                  title="向项目文献库提问"
                  description="基于已收录文献的原文分块检索证据，点击证据卡片直接定位到原文物理页码与原句。"
                />
              )}
            </div>
          )}

          {subView === 'gaps' && (
            <HypothesisWorkbench
              projectId={projectId}
              projectName={projectName}
              papers={papers}
              hasModelKey={hasModelKey}
              hypothesisReady={hypothesisReady}
              precedentReady={precedentReady}
              focusedHypothesisId={focusedHypothesisId}
              onConsumeFocusedHypothesis={() => setFocusedHypothesisId(null)}
              onOpenSource={(t) => openSource(t, null)}
              onGoToPapers={() => setSubView('papers')}
              onStartConversationWithPrompt={onStartConversationWithPrompt}
              onOpenSettings={onOpenSettings}
              onShowToast={onShowToast}
            />
          )}
        </div>
      </div>

      {/* Unified Evidence Peek right pane (never covers left library view on desktop) */}
      {source && (
        <EvidencePeekDrawer
          projectId={projectId}
          target={{
            paperId: source.paperId,
            title: source.title,
            year: source.year,
            doi: source.doi,
            pageNumber: sourcePage,
            exactQuote: source.exactQuote,
            sourceScope: source.sourceScope,
            status: sourceStatus,
            humanVerified: activeMatrixRef ? isCellHumanVerified(activeMatrixRef.cell) : false,
            hasLocalPdf: hasLocalPdf(sourcePaper || ({} as LibraryPaper)),
          }}
          fallbackChunks={sourceChunks}
          fallbackLoading={sourceLoading}
          fallbackNotice={sourceNotice}
          pdfView={pdfView}
          onPdfViewChange={setPdfView}
          statusBadgeNode={statusBadge(sourceStatus, sourceStatus === 'unverified' ? undefined : sourcePage)}
          headerActions={
            <>
              {activeMatrixRef && (
                <button
                  type="button"
                  data-testid="source-drawer-verify-btn"
                  disabled={cellSaving}
                  onClick={() => void handleToggleCellVerified()}
                  className={`dl-btn dl-btn-sm ${
                    isCellHumanVerified(activeMatrixRef.cell)
                      ? 'dl-status-ok border'
                      : 'dl-btn-outline'
                  }`}
                >
                  <Check className="h-3.5 w-3.5" />
                  {isCellHumanVerified(activeMatrixRef.cell) ? '人工已核验' : '标记人工核验'}
                </button>
              )}
              {activeMatrixRef && (
                <button
                  type="button"
                  data-testid="source-drawer-crystallize-btn"
                  disabled={Boolean(crystallizingKey)}
                  onClick={() => void handleCrystallizeCell()}
                  className="dl-btn dl-btn-outline dl-btn-sm"
                >
                  {crystallizingKey === activeCellKey ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Gem className="h-3.5 w-3.5" />
                  )}
                  {activeCellKey && crystallizedKeys[activeCellKey]
                    ? '已沉淀'
                    : isCellHumanVerified(activeMatrixRef.cell)
                      ? '沉淀结晶'
                      : '沉淀为候选'}
                </button>
              )}
            </>
          }
          auditSlot={
            activeMatrixRef ? (
              <div
                data-testid="source-drawer-cell-audit"
                className="rounded-lg border p-2.5 space-y-2 text-[12px]"
                style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                    列：{activeMatrixRef.col}
                  </span>
                  {!cellEditing && (
                    <button
                      type="button"
                      data-testid="source-drawer-edit-cell-btn"
                      onClick={() => {
                        setCellDraftValue(activeMatrixRef.cell.value || '');
                        setCellDraftNote(activeMatrixRef.cell.note || '');
                        setCellEditing(true);
                      }}
                      className="inline-flex items-center gap-1 text-[11.5px] hover:underline shrink-0"
                      style={{ color: 'var(--dl-text-secondary)' }}
                    >
                      <Pencil className="h-3 w-3" /> 修正数值/描述
                    </button>
                  )}
                </div>

                {cellEditing ? (
                  <div className="space-y-2">
                    <textarea
                      rows={2}
                      aria-label="修正单元格值"
                      value={cellDraftValue}
                      onChange={(e) => setCellDraftValue(e.target.value)}
                      className="w-full rounded-md border px-2 py-1.5 text-[12px] outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-card)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                    <input
                      type="text"
                      aria-label="修订备注"
                      value={cellDraftNote}
                      onChange={(e) => setCellDraftNote(e.target.value)}
                      placeholder="核验说明 / 修订依据（可选）"
                      className="w-full rounded-md border px-2 py-1 text-[12px] outline-none"
                      style={{
                        backgroundColor: 'var(--dl-card)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                    <div className="flex items-center justify-end gap-1.5">
                      <button
                        type="button"
                        onClick={() => setCellEditing(false)}
                        className="dl-btn dl-btn-ghost dl-btn-sm"
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        disabled={cellSaving}
                        onClick={() => void handleSaveCellEdit()}
                        className="dl-btn dl-btn-primary dl-btn-sm"
                      >
                        {cellSaving ? <Loader2 className="h-3 w-3 animate-spin" /> : <Check className="h-3 w-3" />}
                        保存并核验
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-1">
                    <div className="leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                      当前值：{activeMatrixRef.cell.value || '—'}
                    </div>
                    {activeMatrixRef.cell.original_value &&
                      activeMatrixRef.cell.original_value !== activeMatrixRef.cell.value && (
                        <div
                          data-testid="source-drawer-original-value"
                          className="text-[11.5px] leading-5"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          修订前原值：
                          <span className="line-through">{activeMatrixRef.cell.original_value}</span>
                        </div>
                      )}
                    {activeMatrixRef.cell.note && (
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        核验备注：{activeMatrixRef.cell.note}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ) : undefined
          }
          onClose={closeSource}
          onShowToast={showToast}
        />
      )}

      {citationImportOpen && (
        <CitationImportModal
          projectId={projectId}
          onClose={() => setCitationImportOpen(false)}
          onImported={() => {
            void reloadPapers();
            setPrismaRefresh((n) => n + 1);
          }}
          onShowToast={showToast}
        />
      )}
    </div>
  );
};
