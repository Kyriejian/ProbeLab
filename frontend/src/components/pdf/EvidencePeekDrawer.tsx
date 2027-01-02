import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  Gem,
  Loader2,
  X,
} from 'lucide-react';
import { api } from '../../api';
import { createCrystalFromPayload } from '../../apiMatrixR7';
import { getPdfPageLayout, getPdfSafeUrl, probeR8Capabilities } from '../../apiR8Platform';
import type { LibraryChunk } from '../../types';
import type {
  EvidencePeekTarget,
  MatchMode,
  PdfLayoutBlock,
} from '../../types/r8Platform';
import { EmptyState } from '../ui';

export interface EvidencePeekDrawerProps {
  projectId: string;
  target: EvidencePeekTarget;
  fallbackChunks?: LibraryChunk[];
  fallbackLoading?: boolean;
  fallbackNotice?: string;
  /** Optional header status badge rendered in the drawer toolbar */
  statusBadgeNode?: React.ReactNode;
  /** Optional extra controls injected into the action bar (e.g. matrix verify / crystallize) */
  headerActions?: React.ReactNode;
  /** Optional matrix cell inline editor slot */
  auditSlot?: React.ReactNode;
  /** Initial view mode */
  defaultPdfView?: boolean;
  /** Controlled PDF view toggle (optional) */
  pdfView?: boolean;
  onPdfViewChange?: (next: boolean) => void;
  /** Docked overlay mode (for MessageStream) vs split-pane static on md+ (for LiteratureLibrary) */
  variant?: 'split' | 'overlay';
  onClose: () => void;
  onShowToast?: (msg: string) => void;
}

interface TextSegment {
  text: string;
  hit: boolean;
  approx?: boolean;
}

interface BlockMatchResult {
  mode: MatchMode;
  segments: TextSegment[];
}

function normalizeForMatch(raw: string): string {
  return raw
    .replace(/[\u00ad]/g, '')
    .replace(/-\s*\n\s*/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();
}

function extractMatchTokens(quote: string): string[] {
  const cleaned = quote.replace(/[^\p{L}\p{N}\s]+/gu, ' ').trim().toLowerCase();
  if (!cleaned) return [];
  const words = cleaned
    .split(/\s+/)
    .filter((w) => w.length >= 3)
    .slice(0, 14);
  if (words.length >= 2) return Array.from(new Set(words));
  // CJK bigram fallback when quote has few whitespace-separated words
  const compact = cleaned.replace(/\s+/g, '');
  const bigrams: string[] = [];
  for (let i = 0; i < compact.length - 1 && bigrams.length < 14; i += 2) {
    const bg = compact.slice(i, i + 2);
    if (bg.length === 2) bigrams.push(bg);
  }
  return Array.from(new Set([...words, ...bigrams]));
}

function matchBlockText(blockText: string, quote?: string): BlockMatchResult {
  const text = blockText || '';
  const needle = (quote || '').trim();
  if (!needle || !text) {
    return { mode: 'page_only', segments: [{ text, hit: false }] };
  }

  // 1) Exact substring match
  const exactIdx = text.indexOf(needle);
  if (exactIdx >= 0) {
    return {
      mode: 'exact',
      segments: [
        { text: text.slice(0, exactIdx), hit: false },
        { text: text.slice(exactIdx, exactIdx + needle.length), hit: true },
        { text: text.slice(exactIdx + needle.length), hit: false },
      ],
    };
  }

  // 2) Case-insensitive / whitespace-normalized match (including cross-block spans)
  const normText = normalizeForMatch(text);
  const normNeedle = normalizeForMatch(needle);
  if (normNeedle.length >= 6 && normText.includes(normNeedle)) {
    const shorter = needle.slice(0, Math.min(48, needle.length)).trim();
    const sIdx = text.toLowerCase().indexOf(shorter.toLowerCase());
    if (sIdx >= 0) {
      return {
        mode: 'normalized',
        segments: [
          { text: text.slice(0, sIdx), hit: false },
          { text: text.slice(sIdx, sIdx + shorter.length), hit: true },
          { text: text.slice(sIdx + shorter.length), hit: false },
        ],
      };
    }
    return { mode: 'normalized', segments: [{ text, hit: true }] };
  }
  if (normText.length >= 16 && normNeedle.includes(normText)) {
    return { mode: 'normalized', segments: [{ text, hit: true }] };
  }

  // 3) Token approximation — explicitly marked as approx, never disguised as exact match
  const tokens = extractMatchTokens(needle);
  if (tokens.length >= 2) {
    const lowerText = text.toLowerCase();
    const hits = tokens.filter((tk) => lowerText.includes(tk));
    const ratio = hits.length / tokens.length;
    if (hits.length >= 2 && ratio >= 0.35) {
      return {
        mode: 'token_approx',
        segments: [{ text, hit: false, approx: true }],
      };
    }
  }

  return { mode: 'page_only', segments: [{ text, hit: false }] };
}

function matchModeBadge(mode: MatchMode): { label: string; className: string } {
  if (mode === 'exact' || mode === 'normalized') {
    return { label: '精确原文匹配', className: 'dl-status-ok' };
  }
  if (mode === 'token_approx') {
    return { label: '词项近似匹配（请对照原页）', className: 'dl-status-warn' };
  }
  return { label: '仅定位至页码', className: 'dl-status-info' };
}

export const EvidencePeekDrawer: React.FC<EvidencePeekDrawerProps> = ({
  projectId,
  target,
  fallbackChunks = [],
  fallbackLoading = false,
  fallbackNotice = '',
  statusBadgeNode,
  headerActions,
  auditSlot,
  defaultPdfView = false,
  pdfView: controlledPdfView,
  onPdfViewChange,
  variant = 'split',
  onClose,
  onShowToast,
}) => {
  const initialPage = target.pageNumber && target.pageNumber > 0 ? Math.floor(target.pageNumber) : 1;
  const [currentPage, setCurrentPage] = useState<number>(initialPage);
  const [internalPdfView, setInternalPdfView] = useState<boolean>(defaultPdfView);
  const [pdfSafeReady, setPdfSafeReady] = useState<boolean>(false);
  const [layoutBlocks, setLayoutBlocks] = useState<PdfLayoutBlock[]>([]);
  const [totalPages, setTotalPages] = useState<number | undefined>(undefined);
  const [layoutSource, setLayoutSource] = useState<'layout_engine' | 'chunks_fallback' | 'unavailable'>('unavailable');
  const [layoutLoading, setLayoutLoading] = useState<boolean>(false);
  const [layoutNotice, setLayoutNotice] = useState<string>('');
  const [savingBlockId, setSavingBlockId] = useState<string>('');
  const [savedBlockIds, setSavedBlockIds] = useState<Record<string, boolean>>({});

  const pdfView = controlledPdfView !== undefined ? controlledPdfView : internalPdfView;
  const setPdfView = (next: boolean) => {
    if (onPdfViewChange) {
      onPdfViewChange(next);
    } else {
      setInternalPdfView(next);
    }
  };

  useEffect(() => {
    setTotalPages(undefined);
  }, [target.paperId]);

  useEffect(() => {
    setCurrentPage(target.pageNumber && target.pageNumber > 0 ? Math.floor(target.pageNumber) : 1);
    setSavedBlockIds({});
  }, [target.paperId, target.pageNumber]);

  useEffect(() => {
    let disposed = false;
    void probeR8Capabilities().then((caps) => {
      if (!disposed) setPdfSafeReady(caps.pdfSafe);
    });
    return () => {
      disposed = true;
    };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => {
    if (!target.paperId) {
      setLayoutBlocks([]);
      setLayoutSource('unavailable');
      return;
    }
    let disposed = false;
    setLayoutLoading(true);
    setLayoutNotice('');
    void getPdfPageLayout(projectId, target.paperId, currentPage)
      .then((res) => {
        if (disposed) return;
        if (res.available) {
          setTotalPages(res.total_pages);
        } else {
          setTotalPages(undefined);
        }
        if (res.available && res.blocks.length > 0) {
          const sorted = [...res.blocks].sort((a, b) => {
            const colDiff = (a.column ?? 0) - (b.column ?? 0);
            if (colDiff !== 0) return colDiff;
            return (a.order ?? 0) - (b.order ?? 0);
          });
          setLayoutBlocks(sorted);
          setLayoutSource('layout_engine');
        } else {
          setLayoutBlocks([]);
          setLayoutSource('chunks_fallback');
          if (res.notice) setLayoutNotice(res.notice);
        }
      })
      .finally(() => {
        if (!disposed) setLayoutLoading(false);
      });
    return () => {
      disposed = true;
    };
  }, [projectId, target.paperId, currentPage]);

  const effectiveBlocks = useMemo<PdfLayoutBlock[]>(() => {
    if (layoutSource === 'layout_engine' && layoutBlocks.length > 0) {
      return layoutBlocks;
    }
    return fallbackChunks.map((chunk, idx) => ({
      block_id: `chunk-p${chunk.page_number}-${idx + 1}`,
      page_number: chunk.page_number,
      order: idx,
      section: chunk.section,
      text: chunk.text,
      source_scope: chunk.source_scope,
    }));
  }, [layoutSource, layoutBlocks, fallbackChunks]);

  const evaluatedBlocks = useMemo(() => {
    return effectiveBlocks.map((block) => ({
      block,
      match: matchBlockText(block.text, target.exactQuote),
    }));
  }, [effectiveBlocks, target.exactQuote]);

  const overallMatchMode = useMemo<MatchMode>(() => {
    if (!target.exactQuote?.trim()) return 'page_only';
    if (evaluatedBlocks.some((b) => b.match.mode === 'exact')) return 'exact';
    if (evaluatedBlocks.some((b) => b.match.mode === 'normalized')) return 'normalized';
    if (evaluatedBlocks.some((b) => b.match.mode === 'token_approx')) return 'token_approx';
    return 'page_only';
  }, [evaluatedBlocks, target.exactQuote]);

  const effectiveMatchMode: MatchMode =
    target.matchMode && overallMatchMode === 'page_only' ? target.matchMode : overallMatchMode;
  const matchInfo = matchModeBadge(effectiveMatchMode);

  const matchReasonText = useMemo(() => {
    if (target.matchReason) return target.matchReason;
    if (!target.exactQuote?.trim()) {
      return '当前来源未携带核验原句，已定位至页码。';
    }
    if (effectiveMatchMode === 'exact' || effectiveMatchMode === 'normalized') {
      return '';
    }
    if (effectiveMatchMode === 'token_approx') {
      return '未找到完全一致的连续原句，仅命中多个相同词项，请切换「PDF 原页视图」对照核验。';
    }
    return '当前页文本块中未检索到与摘录匹配的内容，已仅定位至页码（未伪造高亮），请对照 PDF 原页核验。';
  }, [target.exactQuote, target.matchReason, effectiveMatchMode]);

  const pdfSrc = useMemo(() => {
    if (!target.paperId) return '';
    return pdfSafeReady
      ? getPdfSafeUrl(projectId, target.paperId, currentPage)
      : api.libraryPdfUrl(projectId, target.paperId, currentPage);
  }, [pdfSafeReady, projectId, target.paperId, currentPage]);

  const handleSaveBlockCrystal = async (block: PdfLayoutBlock) => {
    if (!target.paperId || savingBlockId) return;
    setSavingBlockId(block.block_id);
    const snippet = block.text.slice(0, 600);
    const shortTitle = target.title.length > 36 ? `${target.title.slice(0, 36)}…` : target.title;
    try {
      const res = await createCrystalFromPayload({
        project_id: projectId,
        title: `原文摘录 · p.${block.page_number} · ${shortTitle}`,
        content: [
          `来源：${target.title}`,
          target.doi ? `DOI：${target.doi}` : '',
          `定位：paper_id=${target.paperId}, page_number=${block.page_number}, block_id=${block.block_id}`,
          `摘录：${snippet}`,
        ]
          .filter(Boolean)
          .join('\n'),
        origin_type: 'literature',
        source_kind: 'literature_quote',
        source_quote: snippet,
        page_number: block.page_number,
        paper_id: target.paperId,
        doi: target.doi,
        status: 'candidate',
      });
      setSavedBlockIds((prev) => ({ ...prev, [block.block_id]: true }));
      onShowToast?.(res.message || '已沉淀为候选结晶（待人工核验）');
    } catch {
      onShowToast?.('沉淀候选结晶失败，请稍后重试。');
    } finally {
      setSavingBlockId('');
    }
  };

  const canShowPdfToggle = Boolean(target.paperId && target.hasLocalPdf);
  const showLoading = layoutLoading || (layoutSource !== 'layout_engine' && fallbackLoading);

  const asideClass =
    variant === 'overlay'
      ? 'dl-floating-pane fixed inset-y-0 right-0 z-50 w-full max-w-[min(460px,96vw)] h-full shrink-0 flex flex-col border-l overflow-hidden dl-slide-right'
      : 'dl-floating-pane fixed inset-y-0 right-0 z-40 w-full max-w-[92vw] md:static md:inset-auto md:z-auto md:w-[min(420px,36vw)] md:max-w-none h-full shrink-0 flex flex-col border-l overflow-hidden dl-slide-right';

  return (
    <>
      <div
        aria-hidden="true"
        onClick={onClose}
        className={variant === 'overlay' ? 'fixed inset-0 z-40 bg-black/25' : 'md:hidden fixed inset-0 z-30 bg-black/30'}
      />
      <aside
        data-testid="library-source-drawer"
        aria-label="原文页码溯源阅读器"
        className={asideClass}
      >
        {/* Top bar (avoids landmark heading element to preserve single-header rule) */}
        <div
          className="shrink-0 px-4 py-3 border-b space-y-2"
          style={{ borderColor: 'var(--dl-border-soft)' }}
        >
          <div className="flex items-start gap-2">
            <div className="min-w-0 flex-1 space-y-1">
              <div className="text-[13.5px] font-semibold leading-5" style={{ color: 'var(--dl-text)' }}>
                {target.title}
              </div>
              <div className="text-[12px] flex flex-wrap items-center gap-2" style={{ color: 'var(--dl-text-muted)' }}>
                {target.year && <span>{target.year}</span>}
                {target.venue && <span className="truncate">{target.venue}</span>}
                {target.doi && <span className="truncate font-mono">{target.doi}</span>}
                <span
                  data-testid="source-drawer-page"
                  className="font-medium dl-tabular"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  第 {currentPage} 页{totalPages ? ` / ${totalPages}` : ''}
                </span>
              </div>
            </div>
            <button
              type="button"
              aria-label="关闭原文溯源阅读器"
              data-testid="source-drawer-close"
              onClick={onClose}
              className="p-1 rounded hover:bg-[var(--dl-hover)] shrink-0"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {statusBadgeNode && <span data-testid="source-drawer-status">{statusBadgeNode}</span>}
            {headerActions}
            {canShowPdfToggle && (
              <div
                role="tablist"
                aria-label="原文视图切换"
                className="ml-auto inline-flex items-center rounded-md p-0.5 border text-[11.5px]"
                style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={!pdfView}
                  onClick={() => setPdfView(false)}
                  className="px-2 py-0.5 rounded transition cursor-pointer"
                  style={{
                    backgroundColor: !pdfView ? 'var(--dl-card)' : 'transparent',
                    color: !pdfView ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                    fontWeight: !pdfView ? 500 : 400,
                  }}
                >
                  结构化块
                </button>
                <button
                  type="button"
                  role="tab"
                  data-testid="source-drawer-toggle-pdf"
                  aria-selected={pdfView}
                  onClick={() => setPdfView(true)}
                  className="px-2 py-0.5 rounded transition cursor-pointer"
                  style={{
                    backgroundColor: pdfView ? 'var(--dl-card)' : 'transparent',
                    color: pdfView ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                    fontWeight: pdfView ? 500 : 400,
                  }}
                >
                  PDF 原页
                </button>
              </div>
            )}
          </div>

          {auditSlot}
        </div>

        {/* Body */}
        <div
          className="flex-1 min-h-0 overflow-y-auto px-4 py-3 space-y-3"
          style={{ backgroundColor: pdfView ? 'var(--dl-subtle)' : 'transparent' }}
        >
          {/* Page navigation & view caption */}
          <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
            <div className="flex items-center gap-1.5" style={{ color: 'var(--dl-text-secondary)' }}>
              <FileText className="h-3.5 w-3.5 shrink-0" />
              <span>{pdfView ? 'PDF 原页视图' : '结构化原文块（高亮锚定）'}</span>
              {!pdfView && target.exactQuote && (
                <span
                  data-testid="source-drawer-match-mode"
                  className={`inline-flex items-center rounded px-1.5 py-0.5 text-[11.5px] font-medium ${matchInfo.className}`}
                >
                  {matchInfo.label}
                </span>
              )}
            </div>
            {target.paperId && (
              <div className="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  aria-label="上一页"
                  disabled={currentPage <= 1}
                  onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                  className="h-6 w-6 rounded border inline-flex items-center justify-center disabled:opacity-40 hover:bg-[var(--dl-hover)]"
                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
                <span className="px-1 font-mono dl-tabular text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  p.{currentPage}
                </span>
                <button
                  type="button"
                  aria-label="下一页"
                  disabled={Boolean(totalPages && currentPage >= totalPages)}
                  onClick={() => setCurrentPage((p) => p + 1)}
                  className="h-6 w-6 rounded border inline-flex items-center justify-center disabled:opacity-40 hover:bg-[var(--dl-hover)]"
                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
                {pdfView && pdfSrc && (
                  <a
                    href={pdfSrc}
                    target="_blank"
                    rel="noopener noreferrer"
                    title="在新标签页打开原页 PDF"
                    className="h-6 px-1.5 rounded border inline-flex items-center gap-1 text-[11.5px] hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                  >
                    <ExternalLink className="h-3 w-3" />
                    新标签
                  </a>
                )}
              </div>
            )}
          </div>

          {pdfView && pdfSrc ? (
            <div
              className="rounded-lg border overflow-hidden flex flex-col"
              style={{
                borderColor: 'var(--dl-border)',
                backgroundColor: 'var(--dl-subtle)',
                minHeight: '520px',
                height: 'calc(100% - 40px)',
              }}
            >
              {!pdfSafeReady && (
                <div
                  className="px-3 py-1.5 border-b text-[11.5px] flex items-center justify-between gap-2"
                  style={{
                    borderColor: 'var(--dl-border-soft)',
                    backgroundColor: 'var(--dl-card)',
                    color: 'var(--dl-text-muted)',
                  }}
                >
                  <span>若内嵌预览被浏览器拦截，请点击右侧「新标签」打开原页。</span>
                </div>
              )}
              <iframe
                data-testid="source-drawer-pdf"
                title={`${target.title} 原文 PDF`}
                src={pdfSrc}
                className="w-full flex-1 border-0"
                style={{ backgroundColor: 'var(--dl-subtle)', minHeight: '480px' }}
              />
            </div>
          ) : (
            <>
              {target.exactQuote && (
                <div
                  data-testid="source-drawer-quote"
                  className="rounded-lg px-3 py-2.5 border text-[12.5px] leading-6"
                  style={{
                    borderColor: 'var(--dl-border)',
                    backgroundColor: 'var(--dl-subtle)',
                    color: 'var(--dl-text-secondary)',
                  }}
                >
                  <div className="text-[11.5px] mb-1" style={{ color: 'var(--dl-text-muted)' }}>
                    待核验原句
                  </div>
                  {target.exactQuote}
                </div>
              )}

              {matchReasonText && (
                <div
                  data-testid="source-drawer-match-reason"
                  className={`rounded-lg border px-3 py-2 flex items-start gap-2 text-[12px] ${
                    effectiveMatchMode === 'token_approx' ? 'dl-status-warn' : ''
                  }`}
                  style={
                    effectiveMatchMode === 'token_approx'
                      ? undefined
                      : {
                          borderColor: 'var(--dl-border-soft)',
                          backgroundColor: 'var(--dl-wash-bg)',
                          color: 'var(--dl-text-secondary)',
                        }
                  }
                >
                  <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                  <span>{matchReasonText}</span>
                </div>
              )}

              {showLoading ? (
                <div
                  className="py-10 flex items-center justify-center gap-2 text-[12.5px]"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  <Loader2 className="h-4 w-4 animate-spin" /> 正在读取第 {currentPage} 页原文块…
                </div>
              ) : evaluatedBlocks.length > 0 ? (
                <div className="space-y-2.5" data-testid="source-drawer-chunks">
                  {evaluatedBlocks.map(({ block, match }) => {
                    const isSaved = Boolean(savedBlockIds[block.block_id]);
                    const isSaving = savingBlockId === block.block_id;
                    const isHit = match.mode === 'exact' || match.mode === 'normalized';
                    const isApprox = match.mode === 'token_approx';
                    return (
                      <article
                        key={block.block_id}
                        className="group rounded-lg border px-3 py-2.5 space-y-1.5 transition"
                        style={{
                          borderColor: isHit
                            ? 'var(--dl-status-ok-border)'
                            : isApprox
                              ? 'var(--dl-status-warn-border)'
                              : 'var(--dl-border-soft)',
                          backgroundColor: 'var(--dl-card)',
                        }}
                      >
                        <div
                          className="flex flex-wrap items-center justify-between gap-2 text-[11.5px]"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span>第 {block.page_number} 页</span>
                            {block.column !== undefined && <span>· 第 {block.column + 1} 栏</span>}
                            {block.section && <span>· {block.section}</span>}
                            {isHit && (
                              <span className="px-1.5 py-0.2 rounded dl-status-ok font-medium">
                                精确原文匹配
                              </span>
                            )}
                            {isApprox && (
                              <span className="px-1.5 py-0.2 rounded dl-status-warn font-medium">
                                词项近似
                              </span>
                            )}
                          </div>
                          {target.paperId && (
                            <button
                              type="button"
                              disabled={isSaving || isSaved}
                              onClick={() => void handleSaveBlockCrystal(block)}
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] transition hover:bg-[var(--dl-hover)] disabled:opacity-70"
                              style={{ color: isSaved ? 'var(--dl-status-ok)' : 'var(--dl-text-secondary)' }}
                              title="附带 paper_id、页码与 block_id 溯源，沉淀为候选结晶"
                            >
                              {isSaving ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : isSaved ? (
                                <Check className="h-3 w-3" />
                              ) : (
                                <Gem className="h-3 w-3" />
                              )}
                              <span>{isSaved ? '已沉淀候选' : '摘录沉淀'}</span>
                            </button>
                          )}
                        </div>
                        <p
                          className="text-[12.5px] leading-6 whitespace-pre-wrap"
                          style={{ color: 'var(--dl-text-secondary)' }}
                        >
                          {match.segments.map((seg, pidx) =>
                            seg.hit ? (
                              <mark
                                key={pidx}
                                data-testid="source-drawer-highlight"
                                className="rounded px-0.5"
                                style={{ backgroundColor: 'var(--dl-status-warn-bg)', color: 'var(--dl-text)' }}
                              >
                                {seg.text}
                              </mark>
                            ) : (
                              <React.Fragment key={pidx}>{seg.text}</React.Fragment>
                            ),
                          )}
                        </p>
                      </article>
                    );
                  })}
                </div>
              ) : target.abstract ? (
                <div
                  className="rounded-lg border px-3 py-2.5 space-y-1.5"
                  style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-card)' }}
                >
                  <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    摘要（当前无本地全文分块）
                  </div>
                  <p className="text-[12.5px] leading-6 whitespace-pre-wrap" style={{ color: 'var(--dl-text-secondary)' }}>
                    {target.abstract}
                  </p>
                </div>
              ) : (
                <EmptyState
                  compact
                  title="暂无可锚定的原文块"
                  description={
                    layoutNotice ||
                    fallbackNotice ||
                    '该文献当前页尚未索引结构化文本块；若有本地 PDF，可切换「PDF 原页」直接查看。'
                  }
                />
              )}

              {(layoutNotice || fallbackNotice) && evaluatedBlocks.length > 0 && (
                <p className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                  {layoutNotice || fallbackNotice}
                </p>
              )}
            </>
          )}
        </div>
      </aside>
    </>
  );
};
