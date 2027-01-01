import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  BookMarked,
  Check,
  Download,
  ExternalLink,
  FileSearch,
  FileText,
  Lightbulb,
  Loader2,
  Plus,
  Search,
  Table2,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { api, ApiError } from '../api';
import type {
  LibraryChunk,
  LibraryMatrix,
  LibraryMatrixCell,
  LibraryMatrixRow,
  LibraryPaper,
  LibraryQueryHit,
  LibraryStats,
} from '../types';
import { Badge, EmptyState, SegmentedControl, WorkspaceHeaderSlot } from './ui';
import { HypothesisWorkbench } from './HypothesisWorkbench';

export type LibrarySubView = 'papers' | 'matrix' | 'query' | 'gaps';
type SubView = LibrarySubView;
type SourceStatus = 'fulltext' | 'abstract' | 'unverified';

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

function isMissingEndpoint(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 405 || err.status === 501);
}

function messageOf(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err || '');
}

function formatAuthors(paper: LibraryPaper): string {
  const a = paper.authors;
  if (Array.isArray(a)) return a.slice(0, 3).join(', ') + (a.length > 3 ? ' 等' : '');
  if (typeof a === 'string') return a;
  return '作者未收录';
}

function fulltextPages(paper: LibraryPaper): number {
  return Number(paper.page_count || paper.chunk_count || 0);
}

function hasLocalPdf(paper: LibraryPaper): boolean {
  return Boolean(paper.local_pdf_path || paper.pdf_path || paper.has_pdf);
}

function fulltextBadge(paper: LibraryPaper): { label: string; tone: 'ok' | 'muted' | 'warn' } {
  const pages = fulltextPages(paper);
  if (pages > 0 || paper.fulltext_status === 'indexed' || paper.fulltext_status === 'fulltext') {
    return { label: `已索引全文 ${pages || '?'} 页`, tone: 'ok' };
  }
  if ((paper.abstract || '').trim()) return { label: '仅摘要', tone: 'muted' };
  return { label: '无摘要', tone: 'warn' };
}

function highlightParts(text: string, quote: string): Array<{ text: string; hit: boolean }> {
  const needle = quote.trim();
  if (!needle || needle.length < 3) return [{ text, hit: false }];
  // Prefer exact match; fall back to the longest meaningful trimmed slice for punctuation drift.
  let idx = text.indexOf(needle);
  let actual = needle;
  if (idx < 0) {
    const compact = needle.replace(/\s+/g, ' ').trim();
    const compactText = text.replace(/\s+/g, ' ');
    const cIdx = compactText.indexOf(compact);
    if (cIdx >= 0) {
      return [
        { text: compactText.slice(0, cIdx), hit: false },
        { text: compactText.slice(cIdx, cIdx + compact.length), hit: true },
        { text: compactText.slice(cIdx + compact.length), hit: false },
      ];
    }
    const shorter = needle.slice(0, Math.min(60, needle.length)).trim();
    if (shorter.length >= 12) {
      idx = text.indexOf(shorter);
      actual = shorter;
    }
  }
  if (idx < 0) return [{ text, hit: false }];
  return [
    { text: text.slice(0, idx), hit: false },
    { text: text.slice(idx, idx + actual.length), hit: true },
    { text: text.slice(idx + actual.length), hit: false },
  ];
}

function cellStatus(cell?: LibraryMatrixCell): SourceStatus {
  if (!cell) return 'unverified';
  if (cell.quote_verified === false || cell.source_scope === 'unverified') return 'unverified';
  if (cell.quote_verified === true) {
    return cell.source_scope === 'abstract' || cell.source_scope === '摘要' ? 'abstract' : 'fulltext';
  }
  return cell.source_scope === 'abstract' || cell.source_scope === '摘要' ? 'abstract' : 'unverified';
}

function statusBadge(status: SourceStatus, page?: number | null): React.ReactNode {
  if (status === 'fulltext') {
    return (
      <span
        data-testid="provenance-status-fulltext"
        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] font-medium shrink-0"
        style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
      >
        <Check className="h-3 w-3" /> {page ? `p.${page} · 原文核验` : '原文核验'}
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
      <AlertTriangle className="h-3 w-3" /> 待核查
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
  const [subView, setSubView] = useState<SubView>(initialSubView || 'papers');
  const [papers, setPapers] = useState<LibraryPaper[]>([]);
  const [stats, setStats] = useState<LibraryStats | null>(null);
  const [listLoading, setListLoading] = useState(false);
  const [apiUnavailable, setApiUnavailable] = useState(false);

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
  const [matrix, setMatrix] = useState<LibraryMatrix | null>(null);
  const [matrixLoading, setMatrixLoading] = useState(false);
  const [matrixNotice, setMatrixNotice] = useState('');

  const [question, setQuestion] = useState('');
  const [queryLoading, setQueryLoading] = useState(false);
  const [queryResult, setQueryResult] = useState<{
    mode: string;
    warning?: string;
    hits: LibraryQueryHit[];
    synthesis?: string;
  } | null>(null);
  const [queryNotice, setQueryNotice] = useState('');

  const [source, setSource] = useState<ProvenanceTarget | null>(null);
  const [sourceChunks, setSourceChunks] = useState<LibraryChunk[]>([]);
  const [sourceLoading, setSourceLoading] = useState(false);
  const [sourceNotice, setSourceNotice] = useState('');
  const [pdfView, setPdfView] = useState(false);

  const showToast = useCallback((msg: string) => onShowToast?.(msg), [onShowToast]);

  // Probe the backend once before calling /library/* so a pre-Track-2B/3B server
  // never emits 404 console noise. When capabilities are advertised, cache them
  // for the session.
  const [libraryReady, setLibraryReady] = useState<boolean | null>(null);
  const [hypothesisReady, setHypothesisReady] = useState<boolean | null>(null);
  const [precedentReady, setPrecedentReady] = useState<boolean | null>(null);

  useEffect(() => {
    if (!initialSubView) return;
    setSubView(initialSubView);
    onConsumeInitialSubView?.();
  }, [initialSubView, onConsumeInitialSubView]);

  useEffect(() => {
    let disposed = false;
    api
      .meta()
      .then((m) => {
        if (disposed) return;
        const caps = (m && (m as { capabilities?: Record<string, unknown> }).capabilities) || {};
        const keys = Object.keys(caps);
        const advertised = keys.length
          ? keys.some((k) => /librar|zotero/i.test(k))
          : /librar|zotero/i.test(JSON.stringify(m || {}));
        setLibraryReady(advertised);
        setHypothesisReady(Boolean(caps.hypothesis_engine));
        setPrecedentReady(Boolean(caps.precedent_check));
      })
      .catch(() => {
        if (!disposed) {
          setLibraryReady(false);
          setHypothesisReady(false);
          setPrecedentReady(false);
        }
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
    setListLoading(true);
    try {
      const res = await api.listLibraryPapers(projectId);
      setPapers(Array.isArray(res?.papers) ? res.papers : []);
      setStats(res?.stats || null);
      setApiUnavailable(false);
    } catch (err) {
      if (isMissingEndpoint(err)) {
        setApiUnavailable(true);
        setPapers([]);
        setStats(null);
      } else {
        setNotice({ tone: 'warn', text: `文献库读取失败：${messageOf(err)}` });
      }
    } finally {
      setListLoading(false);
    }
  }, [projectId, libraryReady]);

  useEffect(() => {
    if (libraryReady === null) return;
    let disposed = false;
    void reloadPapers();
    setMatrix(null);
    setMatrixNotice('');
    setQueryResult(null);
    setSource(null);
    setNotice(null);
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
            setMatrix(latest);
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
    };
  }, [projectId, reloadPapers, libraryReady]);

  const papersById = useMemo(() => {
    const map = new Map<string, LibraryPaper>();
    papers.forEach((p) => map.set(p.id, p));
    return map;
  }, [papers]);

  const openSource = useCallback((target: ProvenanceTarget) => {
    setSource(target);
    setPdfView(false);
    setSourceChunks([]);
    setSourceNotice('');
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
        setNotice({ tone: 'warn', text: '当前运行的后端尚未提供项目文献库接口（需合入 Track 2B）。' });
      } else {
        setNotice({ tone: 'warn', text: `自动检索建库失败：${messageOf(err)}` });
      }
    } finally {
      setCollecting(false);
    }
  };

  const handleFiles = async (files: FileList | File[]) => {
    if (apiUnavailable) {
      setNotice({ tone: 'warn', text: '当前运行的后端尚未提供项目文献库接口（需合入 Track 2B）。' });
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

  const handleDeletePaper = async (paper: LibraryPaper) => {
    // Inline two-step deletion state (no blocking native dialog).
    setDeletingId((cur) => (cur === paper.id ? '' : paper.id));
  };

  const confirmDeletePaper = async (paper: LibraryPaper) => {
    setDeletingId('');
    try {
      await api.deleteLibraryPaper(projectId, paper.id);
      await reloadPapers();
      if (source?.paperId === paper.id) setSource(null);
      showToast('已从项目文献库移除该文献');
    } catch (err) {
      setNotice({ tone: 'warn', text: `移除失败：${messageOf(err)}` });
    }
  };

  const handleBibtex = () => {
    const a = document.createElement('a');
    a.href = api.libraryBibtexUrl(projectId);
    a.download = 'library.bib';
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const handleGenerateMatrix = async () => {
    if (apiUnavailable) {
      setMatrixNotice('当前运行的后端尚未提供对比矩阵接口（需合入 Track 2B）。');
      return;
    }
    setMatrixLoading(true);
    setMatrixNotice('');
    try {
      const res = await api.generateLibraryMatrix(projectId, {
        columns: columns.filter((c) => c.trim()),
      });
      const m = res?.matrix;
      if (!m) {
        setMatrixNotice('后端未返回对比矩阵；请确认已配置模型或先收录文献。');
        return;
      }
      const requiresModel = Boolean(res?.requires_model || m.requires_model);
      const modelError = res?.model_error || m.model_error || '';
      setMatrix({
        ...m,
        requires_model: requiresModel,
        model_error: modelError || m.model_error,
      });
      if (Array.isArray(m.columns) && m.columns.length) setColumns(m.columns);
      if (requiresModel || modelError) {
        setMatrixNotice(modelError || '当前操作需要可用的对话模型，未生成对比矩阵。请先在设置中配置模型后重试。');
      }
    } catch (err) {
      if (isMissingEndpoint(err)) {
        setMatrixNotice('当前运行的后端尚未提供对比矩阵接口（需合入 Track 2B）。');
      } else {
        setMatrixNotice(messageOf(err));
      }
    } finally {
      setMatrixLoading(false);
    }
  };

  const handleQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q || queryLoading) return;
    if (apiUnavailable) {
      setQueryNotice('当前运行的后端尚未提供全文问答检索接口（需合入 Track 2B）。');
      return;
    }
    setQueryLoading(true);
    setQueryNotice('');
    try {
      const res = await api.queryLibrary(projectId, { question: q, top_k: 8, use_rcs: true });
      setQueryResult({
        mode: res?.mode || 'bm25_only',
        warning: res?.warning,
        hits: Array.isArray(res?.hits) ? res.hits : [],
        synthesis: res?.synthesis,
      });
    } catch (err) {
      if (isMissingEndpoint(err)) {
        setQueryNotice('当前运行的后端尚未提供全文问答检索接口（需合入 Track 2B）。');
      } else {
        setQueryNotice(`检索失败：${messageOf(err)}`);
      }
    } finally {
      setQueryLoading(false);
    }
  };

  const cellTarget = (row: LibraryMatrixRow, col: string): ProvenanceTarget => {
    const cell = row.cells?.[col];
    return {
      paperId: row.paper_id,
      title: row.title,
      year: row.year,
      doi: row.doi,
      pageNumber: cell?.page_number,
      exactQuote: cell?.exact_quote,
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

  const sourcePaper = source ? papersById.get(source.paperId) : undefined;
  const sourcePage = source?.pageNumber && source.pageNumber > 0 ? source.pageNumber : undefined;
  const sourcePdfUrl = source ? api.libraryPdfUrl(projectId, source.paperId, sourcePage) : '';
  const sourceStatus: SourceStatus =
    source?.status || (sourcePaper && !fulltextPages(sourcePaper) ? 'abstract' : 'unverified');

  const buildSourceTitle = (title: string) => (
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
        leading={buildSourceTitle('文献库')}
        center={
          <SegmentedControl
            mode="tablist"
            size="sm"
            ariaLabel="文献库工作视图"
            value={subView}
            onChange={(v) => setSubView(v as SubView)}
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
        {/* Top minimal action bar: zero-form-friction research entry */}
        {subView !== 'gaps' && (
        <div className="shrink-0 border-b px-4 sm:px-6 py-3 space-y-2.5" style={{ borderColor: 'var(--dl-border-soft)' }}>
          <form onSubmit={handleCollect} className="flex flex-wrap items-center gap-2" data-testid="library-collect-form">
            <div
              className="dl-interactive flex items-center gap-2 h-[34px] px-3 rounded-lg border flex-1 min-w-[220px] max-w-[640px]"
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
              style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
            >
              {COLLECT_LIMITS.map((n) => (
                <option key={n} value={n}>{n} 篇</option>
              ))}
            </select>
            <label className="inline-flex items-center gap-1.5 text-[12.5px] cursor-pointer select-none" style={{ color: 'var(--dl-text-secondary)' }}>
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
              data-testid="library-bibtex-btn"
              onClick={handleBibtex}
              className="dl-btn dl-btn-ghost dl-btn-sm"
            >
              <Download className="h-3.5 w-3.5" />
              导出 BibTeX
            </button>
            <button
              type="button"
              data-testid="library-zotero-btn"
              disabled={importingZotero}
              onClick={() => void handleZotero()}
              className="dl-btn dl-btn-ghost dl-btn-sm"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              {importingZotero ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ExternalLink className="h-3.5 w-3.5" />}
              从 Zotero 导入（可选）
            </button>
            <span className="ml-auto flex items-center gap-2.5 dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
              <span>共 {stats?.total ?? papers.length} 篇</span>
              <span>全文 {stats?.with_fulltext ?? papers.filter((p) => fulltextPages(p) > 0).length} 篇</span>
              <span>分块 {stats?.chunk_count ?? 0}</span>
            </span>
          </div>

          {notice && (
            <div
              data-testid="library-notice"
              role="status"
              className={`rounded-lg border px-3 py-2 flex items-start gap-2 text-[12.5px] ${
                notice.tone === 'warn' ? 'dl-status-warn' : ''
              }`}
              style={notice.tone === 'warn' ? undefined : { color: 'var(--dl-text-secondary)', borderColor: 'var(--dl-border-soft)' }}
            >
              {notice.tone === 'warn' && <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />}
              <span className="flex-1">{notice.text}</span>
              <button type="button" aria-label="关闭提示" onClick={() => setNotice(null)} className="opacity-60 hover:opacity-100">
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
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

              {libraryReady === null || (listLoading && papers.length === 0) ? (
                <div className="py-12 flex items-center justify-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                  <Loader2 className="h-4 w-4 animate-spin" /> 正在读取项目文献库…
                </div>
              ) : papers.length === 0 ? (
                <EmptyState
                  title={apiUnavailable ? '项目文献库接口尚未就绪' : '当前项目还没有文献'}
                  description={
                    apiUnavailable
                      ? '当前运行的后端尚未提供 /library/* 接口；合入 Track 2B 后即可使用自动检索建库、本地 PDF 上传与原文溯源。'
                      : '在上方输入科研需求自动检索建库，或直接拖入 / 上传本地 PDF；无需 Zotero 即可开始。'
                  }
                />
              ) : (
                <div className="dl-card rounded-xl overflow-hidden">
                  <table className="w-full text-left text-[12.5px] border-collapse">
                    <thead>
                      <tr className="border-b" style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}>
                        <th className="py-2.5 px-3 font-medium">标题 / 作者 / 期刊</th>
                        <th className="py-2.5 px-3 font-medium w-[96px]">被引</th>
                        <th className="py-2.5 px-3 font-medium w-[148px]">全文状态</th>
                        <th className="py-2.5 px-3 font-medium w-[210px] text-right">操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {papers.map((paper) => {
                        const badge = fulltextBadge(paper);
                        const deleting = deletingId === paper.id;
                        return (
                          <tr
                            key={paper.id}
                            data-testid={`library-paper-row-${paper.id}`}
                            className="border-b last:border-b-0"
                            style={{ borderColor: 'var(--dl-border-soft)' }}
                          >
                            <td className="py-2.5 px-3 align-top min-w-0">
                              <div className="font-medium leading-5" style={{ color: 'var(--dl-text)' }}>
                                {paper.title}
                              </div>
                              <div className="mt-0.5 truncate" style={{ color: 'var(--dl-text-muted)' }}>
                                {formatAuthors(paper)} · {paper.year || '年份未收录'}
                                {paper.journal || paper.venue ? ` · ${paper.journal || paper.venue}` : ''}
                                {paper.doi ? ` · ${paper.doi}` : ''}
                              </div>
                            </td>
                            <td className="py-2.5 px-3 align-top dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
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
                                    {fetchingId === paper.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Download className="h-3 w-3" />}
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
                                    onClick={() => void handleDeletePaper(paper)}
                                    className="p-1 rounded hover:bg-[var(--dl-hover)]"
                                    style={{ color: 'var(--dl-text-muted)' }}
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {subView === 'matrix' && (
            <div data-testid="library-matrix-view" className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  默认 5 列溯源对比；点击任意单元格即可在右侧打开原文页码与高亮摘录。
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    data-testid="library-matrix-columns-btn"
                    onClick={() => setColumnEditorOpen((v) => !v)}
                    className="dl-btn dl-btn-ghost dl-btn-sm"
                  >
                    <Plus className="h-3.5 w-3.5" /> 自定义列
                  </button>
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
                    style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text)' }}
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
                      <tr className="border-b" style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}>
                        <th className="py-2.5 px-3 font-medium min-w-[150px] sticky left-0" style={{ backgroundColor: 'var(--dl-card)' }}>
                          文献
                        </th>
                        {(matrix.columns.length ? matrix.columns : columns).map((col) => (
                          <th key={col} className="py-2.5 px-3 font-medium min-w-[164px]">{col}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {matrix.rows.map((row) => (
                        <tr key={row.paper_id} className="border-b last:border-b-0" style={{ borderColor: 'var(--dl-border-soft)' }}>
                          <td className="py-2.5 px-3 align-top sticky left-0" style={{ backgroundColor: 'var(--dl-card)' }}>
                            <div className="font-medium leading-5" style={{ color: 'var(--dl-text)' }}>{row.title}</div>
                            <div style={{ color: 'var(--dl-text-muted)' }}>{row.year || '—'}{row.doi ? ` · ${row.doi}` : ''}</div>
                          </td>
                          {(matrix.columns.length ? matrix.columns : columns).map((col) => {
                            const cell = row.cells?.[col];
                            const st = cellStatus(cell);
                            return (
                              <td key={col} className="py-2 px-2 align-top">
                                <button
                                  type="button"
                                  data-testid={`library-matrix-cell-${row.paper_id}-${col}`}
                                  onClick={() => openSource(cellTarget(row, col))}
                                  className="w-full rounded-lg px-2.5 py-2 text-left transition hover:bg-[var(--dl-hover)] border space-y-1.5"
                                  style={{ borderColor: 'var(--dl-border-soft)' }}
                                >
                                  <div className="text-[12.5px] leading-5" style={{ color: 'var(--dl-text)' }}>
                                    {cell?.value || '—'}
                                  </div>
                                  <div className="flex flex-wrap items-center gap-1.5">
                                    {statusBadge(st, cell?.page_number)}
                                    <span className="text-[11.5px] inline-flex items-center gap-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                                      查看原文 <ArrowRight className="h-3 w-3" />
                                    </span>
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
                  className="dl-interactive flex items-center gap-2 h-[36px] px-3 rounded-lg border flex-1 min-w-[220px]"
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

              {queryNotice && (
                <div data-testid="library-query-notice" role="status" className="rounded-xl border px-3.5 py-2.5 text-[12.5px] dl-status-warn flex items-start gap-2">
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
                    <span>命中 {queryResult.hits.length} 条证据</span>
                    {queryResult.warning && <span className="dl-status-warn">{queryResult.warning}</span>}
                  </div>
                  {queryResult.synthesis && (
                    <div className="dl-card rounded-xl px-4 py-3 text-[13px] leading-6" style={{ color: 'var(--dl-text-secondary)' }}>
                      <div className="text-[12px] font-medium mb-1" style={{ color: 'var(--dl-text-muted)' }}>综合回答</div>
                      {queryResult.synthesis}
                    </div>
                  )}
                  {queryResult.hits.length === 0 ? (
                    <EmptyState compact title="未检索到相关原文证据" description="可尝试更具体的科研问题，或先上传 / 索引全文 PDF。" />
                  ) : (
                    <div className="space-y-2">
                      {queryResult.hits.map((hit, idx) => (
                        <button
                          key={`${hit.paper_id}-${hit.page_number || 0}-${idx}`}
                          type="button"
                          data-testid={`library-query-hit-${idx}`}
                          onClick={() => openSource(hitTarget(hit))}
                          className="dl-card w-full rounded-xl px-3.5 py-2.5 text-left transition hover:border-[var(--dl-border-strong)] space-y-1.5"
                        >
                          <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                            <span className="font-medium truncate" style={{ color: 'var(--dl-text)' }}>{hit.title}</span>
                            <span style={{ color: 'var(--dl-text-muted)' }}>{hit.year || '—'}</span>
                            {hit.page_number ? statusBadge('fulltext', hit.page_number) : statusBadge('abstract')}
                            {hit.section && (
                              <span style={{ color: 'var(--dl-text-muted)' }}>{hit.section}</span>
                            )}
                            <span className="ml-auto text-[11.5px] inline-flex items-center gap-0.5" style={{ color: 'var(--dl-text-muted)' }}>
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
                      ))}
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
              onOpenSource={openSource}
              onGoToPapers={() => setSubView('papers')}
              onStartConversationWithPrompt={onStartConversationWithPrompt}
              onOpenSettings={onOpenSettings}
              onShowToast={onShowToast}
            />
          )}
        </div>
      </div>

      {/* Right provenance split pane: never covers the left library view on desktop */}
      {source && (
        <>
          <div
            aria-hidden="true"
            onClick={() => setSource(null)}
            className="md:hidden fixed inset-0 z-30 bg-black/30"
          />
          <aside
            data-testid="library-source-drawer"
            aria-label="原文页码溯源阅读器"
            className="dl-floating-pane fixed inset-y-0 right-0 z-40 w-full max-w-[92vw] md:static md:inset-auto md:z-auto md:max-w-none h-full shrink-0 flex flex-col border-l overflow-hidden dl-slide-right"
            style={{ width: 'min(520px, 46vw)' }}
          >
            <div className="shrink-0 px-4 py-3 border-b space-y-2" style={{ borderColor: 'var(--dl-border-soft)' }}>
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="text-[13.5px] font-semibold leading-5" style={{ color: 'var(--dl-text)' }}>
                    {source.title}
                  </div>
                  <div className="text-[12px] flex flex-wrap items-center gap-2" style={{ color: 'var(--dl-text-muted)' }}>
                    <span>{source.year || '年份未收录'}</span>
                    {source.doi && <span className="truncate">{source.doi}</span>}
                    {sourcePage && (
                      <span data-testid="source-drawer-page" className="font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                        第 {sourcePage} 页
                      </span>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  aria-label="关闭原文溯源阅读器"
                  data-testid="source-drawer-close"
                  onClick={() => setSource(null)}
                  className="p-1 rounded hover:bg-[var(--dl-hover)] shrink-0"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span data-testid="source-drawer-status">
                  {statusBadge(
                    sourceStatus,
                    sourceStatus === 'unverified' ? undefined : sourcePage,
                  )}
                </span>
                {hasLocalPdf(sourcePaper || ({} as LibraryPaper)) && (
                  <button
                    type="button"
                    data-testid="source-drawer-toggle-pdf"
                    onClick={() => setPdfView((v) => !v)}
                    className="dl-btn dl-btn-outline dl-btn-sm ml-auto"
                  >
                    <FileText className="h-3.5 w-3.5" />
                    {pdfView ? '原文摘录视图' : 'PDF 原页视图'}
                  </button>
                )}
              </div>
            </div>

            <div className="flex-1 min-h-0 overflow-y-auto px-4 py-3 space-y-3">
              <div className="flex items-center gap-1.5 text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                <Lightbulb className="h-3.5 w-3.5" />
                {pdfView ? 'PDF 原页视图' : '原文高亮摘录'}
              </div>

              {pdfView ? (
                <iframe
                  data-testid="source-drawer-pdf"
                  title={`${source.title} 原文 PDF`}
                  src={sourcePdfUrl}
                  className="w-full h-[calc(100%-36px)] min-h-[520px] rounded-lg border"
                  style={{ borderColor: 'var(--dl-border)' }}
                />
              ) : (
                <>
                  {source.exactQuote && (
                    <div
                      data-testid="source-drawer-quote"
                      className="rounded-lg px-3 py-2.5 border text-[12.5px] leading-6"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                    >
                      <div className="text-[11.5px] mb-1" style={{ color: 'var(--dl-text-muted)' }}>核验原句</div>
                      {source.exactQuote}
                    </div>
                  )}
                  {sourceLoading ? (
                    <div className="py-10 flex items-center justify-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                      <Loader2 className="h-4 w-4 animate-spin" /> 正在读取原文分块…
                    </div>
                  ) : sourceChunks.length > 0 ? (
                    <div className="space-y-3" data-testid="source-drawer-chunks">
                      {sourceChunks.map((chunk, idx) => (
                        <article
                          key={`${chunk.page_number}-${idx}`}
                          className="rounded-lg border px-3 py-2.5 space-y-1.5"
                          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <div className="flex flex-wrap items-center gap-2 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                            <span>第 {chunk.page_number} 页</span>
                            {chunk.section && <span>· {chunk.section}</span>}
                            {chunk.source_scope && <span>· {chunk.source_scope}</span>}
                          </div>
                          <p className="text-[12.5px] leading-6 whitespace-pre-wrap" style={{ color: 'var(--dl-text-secondary)' }}>
                            {highlightParts(chunk.text, source.exactQuote || '').map((part, pidx) =>
                              part.hit ? (
                                <mark
                                  key={pidx}
                                  data-testid="source-drawer-highlight"
                                  className="rounded px-0.5"
                                  style={{ backgroundColor: 'var(--dl-status-warn-bg)', color: 'var(--dl-text)' }}
                                >
                                  {part.text}
                                </mark>
                              ) : (
                                <React.Fragment key={pidx}>{part.text}</React.Fragment>
                              ),
                            )}
                          </p>
                        </article>
                      ))}
                    </div>
                  ) : (
                    <EmptyState
                      compact
                      title="暂无原文分块"
                      description={sourceNotice || '该文献尚未索引全文分块；可在文献列表中拉取全文，或切换 PDF 原页视图。'}
                    />
                  )}
                  {sourceNotice && sourceChunks.length > 0 && (
                    <p className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>{sourceNotice}</p>
                  )}
                </>
              )}
            </div>
          </aside>
        </>
      )}
    </div>
  );
};
