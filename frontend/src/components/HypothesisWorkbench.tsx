import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FlaskConical,
  Lightbulb,
  Loader2,
  MessageSquare,
  RefreshCw,
  Scale,
  Search,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  X,
  XCircle,
} from 'lucide-react';
import { api, ApiError } from '../api';
import type {
  EmpiricalEvidence,
  HypothesisEvidenceAnchor,
  HypothesisStatus,
  LibraryPaper,
  PairwiseDimensionNote,
  PairwiseMatch,
  PairwiseReviewRecord,
  PrecedentCheckResult,
  PrecedentItem,
  ResearchHypothesis,
} from '../types';
import { Badge, EmptyState, SegmentedControl } from './ui';
import type { ProvenanceTarget } from './LiteratureLibrary';

interface HypothesisWorkbenchProps {
  projectId: string;
  projectName?: string;
  papers: LibraryPaper[];
  hasModelKey: boolean;
  hypothesisReady: boolean | null;
  precedentReady: boolean | null;
  focusedHypothesisId?: string | null;
  onConsumeFocusedHypothesis?: () => void;
  onOpenSource: (target: ProvenanceTarget) => void;
  onGoToPapers?: () => void;
  onStartConversationWithPrompt?: (prompt: string, mode?: string) => void;
  onOpenSettings?: (tab?: string) => void;
  onShowToast?: (msg: string) => void;
}

interface WorkbenchNotice {
  tone: 'info' | 'warn' | 'ok' | 'err';
  text: string;
  requiresModel?: boolean;
  requiresLibrary?: boolean;
}

const DIMENSION_LABELS: Record<string, string> = {
  novelty_vs_precedents: '相对先驱新颖性',
  falsifiability: '可证伪性',
  feasibility: '现实可行性',
  scientific_rigor: '科学严谨性',
  novelty: '新颖性与差异化',
  differentiation: '差异化清晰度',
  mechanism: '机理严谨性',
  rigor: '科学严谨性',
  testability: '可证伪性',
  evidence_grounding: '文献证据锚定',
};

const HYPOTHESIS_COUNTS = [2, 3, 4];

const STATUS_META: Record<HypothesisStatus, { label: string; variant: 'neutral' | 'info' | 'ok' | 'err' | 'warn' }> = {
  draft: { label: '待核验', variant: 'neutral' },
  verified: { label: '已核验', variant: 'info' },
  selected: { label: '已锁定主攻', variant: 'ok' },
  rejected: { label: '已淘汰', variant: 'err' },
  validated: { label: '实验支持', variant: 'ok' },
  falsified: { label: '已证伪', variant: 'err' },
  inconclusive: { label: '证据不足', variant: 'warn' },
};

function isMissingEndpoint(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 405 || err.status === 501);
}

function messageOf(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err || '');
}

function formatAuthors(authors?: string | string[]): string {
  if (Array.isArray(authors)) {
    const clean = authors.map((a) => String(a || '').trim()).filter(Boolean);
    if (!clean.length) return '';
    return clean.slice(0, 3).join(', ') + (clean.length > 3 ? ' 等' : '');
  }
  return typeof authors === 'string' ? authors.trim() : '';
}

function formatOverlapPct(score: number): number {
  if (!Number.isFinite(score)) return 0;
  if (score >= 0 && score <= 1) return Math.round(score * 100);
  return Math.round(Math.min(100, Math.max(0, score)));
}

function formatSummaryText(summary?: string | { text?: string; [key: string]: unknown } | null): string {
  if (!summary) return '';
  if (typeof summary === 'string') return summary.trim();
  if (typeof summary === 'object' && typeof summary.text === 'string') return summary.text.trim();
  return '';
}

function verdictMeta(
  verdict?: string | null,
  customLabel?: string | null,
): { variant: 'ok' | 'warn' | 'err' | 'neutral'; label: string; barColor: string } {
  switch (verdict) {
    case 'high_novelty':
    case 'novel':
      return {
        variant: 'ok',
        label: customLabel || '高新颖性',
        barColor: 'var(--dl-status-ok)',
      };
    case 'partial_overlap':
      return {
        variant: 'warn',
        label: customLabel || '部分重合需聚焦差异',
        barColor: 'var(--dl-status-warn)',
      };
    case 'likely_duplicate':
    case 'high_overlap':
      return {
        variant: 'err',
        label: customLabel || '疑似撞车',
        barColor: 'var(--dl-status-err)',
      };
    case 'unchecked':
      return {
        variant: 'neutral',
        label: customLabel || '尚未反查新',
        barColor: 'var(--dl-text-muted)',
      };
    default:
      return {
        variant: 'neutral',
        label: customLabel || '检索证据不足',
        barColor: 'var(--dl-text-muted)',
      };
  }
}

function overlapBarColor(pct: number): string {
  if (pct >= 70) return 'var(--dl-status-err)';
  if (pct >= 40) return 'var(--dl-status-warn)';
  return 'var(--dl-status-ok)';
}

function maxOverlapOf(check: PrecedentCheckResult | null): number {
  if (!check || !Array.isArray(check.precedents) || check.precedents.length === 0) return 0;
  return check.precedents.reduce((best, item) => Math.max(best, formatOverlapPct(item.overlap_score)), 0);
}

function anchorVerifyState(anchor: HypothesisEvidenceAnchor): 'verified' | 'abstract' | 'unverified' {
  if (anchor.quote_verified === false || anchor.source_scope === 'unverified') {
    return 'unverified';
  }
  if (anchor.quote_verified === true) {
    return anchor.source_scope === 'abstract' || anchor.source_scope === '摘要' ? 'abstract' : 'verified';
  }
  return anchor.source_scope === 'abstract' || anchor.source_scope === '摘要' ? 'abstract' : 'unverified';
}

function renderAnchorBadge(anchor: HypothesisEvidenceAnchor): React.ReactNode {
  const st = anchorVerifyState(anchor);
  if (st === 'unverified') {
    return (
      <span
        data-testid="anchor-status-unverified"
        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] font-medium shrink-0 dl-status-err"
      >
        <AlertTriangle className="h-3 w-3" /> 待核查
      </span>
    );
  }
  if (st === 'abstract') {
    return (
      <span
        data-testid="anchor-status-abstract"
        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] font-medium shrink-0"
        style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}
      >
        摘要
      </span>
    );
  }
  return (
    <span
      data-testid="anchor-status-verified"
      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] font-medium shrink-0 dl-status-ok"
    >
      <Check className="h-3 w-3" /> {anchor.page_number ? `p.${anchor.page_number} ✓` : '原文 ✓'}
    </span>
  );
}

function safeExternalUrl(item: PrecedentItem): string {
  const candidate = (item.url || '').trim();
  if (/^https?:\/\//i.test(candidate)) return candidate;
  const doi = (item.doi || '').trim();
  if (!doi) return '';
  if (/^https?:\/\//i.test(doi)) return doi;
  return `https://doi.org/${doi.replace(/^doi:\s*/i, '')}`;
}

function normalizeDimensionNotes(
  raw?: Record<string, string> | PairwiseDimensionNote[],
): Array<{ label: string; text: string }> {
  if (!raw) return [];
  if (Array.isArray(raw)) {
    return raw
      .map((entry) => {
        const key = String(entry.label || entry.dimension || '').trim();
        const label = DIMENSION_LABELS[key.toLowerCase()] || key || '评审维度';
        const parts = [
          entry.comment,
          entry.hypothesis_a ? `A：${entry.hypothesis_a}` : '',
          entry.hypothesis_b ? `B：${entry.hypothesis_b}` : '',
          entry.winner ? `较优：${entry.winner}` : '',
        ].filter(Boolean);
        return { label, text: parts.join('；') };
      })
      .filter((item) => item.text);
  }
  return Object.entries(raw)
    .filter(([, val]) => String(val || '').trim().length > 0)
    .map(([key, val]) => ({
      label: DIMENSION_LABELS[key.toLowerCase()] || key,
      text: String(val),
    }));
}

function normalizeStringList(raw?: string[] | string | null): string[] {
  if (!raw) return [];
  if (Array.isArray(raw)) return raw.map((s) => String(s || '').trim()).filter(Boolean);
  if (typeof raw === 'string') {
    const trimmed = raw.trim();
    return trimmed ? [trimmed] : [];
  }
  return [];
}

function normalizeRevisionSuggestions(
  raw?: string[] | string | Record<string, string> | null,
  hypothesesById?: Map<string, ResearchHypothesis>,
): string[] {
  if (!raw) return [];
  if (Array.isArray(raw)) return raw.map((s) => String(s || '').trim()).filter(Boolean);
  if (typeof raw === 'string') {
    const trimmed = raw.trim();
    return trimmed ? [trimmed] : [];
  }
  if (typeof raw === 'object') {
    return Object.entries(raw)
      .map(([key, val]) => {
        const text = String(val || '').trim();
        if (!text) return '';
        const title = hypothesesById?.get(key)?.title;
        return title ? `《${title}》：${text}` : text;
      })
      .filter(Boolean);
  }
  return [];
}

function buildLocalHandoffPrompt(h: ResearchHypothesis): string {
  const anchors = (h.evidence_anchors || [])
    .map((a) => {
      const title = a.title || a.paper_id;
      const yr = a.year ? ` (${a.year})` : '';
      const pg = a.page_number ? ` p.${a.page_number}` : '';
      const qt = a.exact_quote ? `：「${a.exact_quote}」` : '';
      return `- ${title}${yr}${pg}${qt}`;
    })
    .join('\n');
  const controls = normalizeStringList(h.falsification_test?.control_groups).join('；') || '待补充对照组';
  const metrics = normalizeStringList(h.falsification_test?.quantitative_metrics).join('；') || '待补充定量指标';
  const chars = normalizeStringList(h.feasibility?.required_characterization_or_data).join('、') || '待补充';
  const failures = normalizeStringList(h.feasibility?.key_failure_modes).join('；') || '待补充主要失效风险';

  const lines = [
    '请围绕以下来自项目文献库的可证伪研究假说，设计可落地的实验验证与数据分析方案：',
    '',
    `【假说标题】${h.title}`,
    `【文献空白】${h.gap_summary}`,
    `【核心假说】${h.hypothesis_statement}`,
    h.mechanism_rationale ? `【机理依据】${h.mechanism_rationale}` : '',
    anchors ? `【文献证据锚点】\n${anchors}` : '',
    `【最小可证伪对照实验（MVP）】${h.falsification_test?.mvp_experiment || '待细化'}`,
    `【对照组设置】${controls}`,
    `【定量指标】${metrics}`,
    `【证伪阈值】${h.falsification_test?.falsification_threshold || '待量化'}`,
    `【可行性硬约束】难度：${h.feasibility?.synthesis_or_impl_difficulty || '未标注'}；所需表征/数据：${chars}；资源开销：${h.feasibility?.compute_or_resource_cost || '未标注'}`,
    `【失效风险与缓解】${failures}${h.feasibility?.mitigation_plan ? `；缓解方案：${h.feasibility.mitigation_plan}` : ''}`,
    '',
    '请输出分阶段实验步骤、关键变量控制矩阵、样本量/重复次数要求以及明确的证伪判据表。',
  ];
  return lines.filter((line, idx, arr) => line !== '' || (idx > 0 && arr[idx - 1] !== '')).join('\n');
}

function renderPrecedentTable(
  precedents: PrecedentItem[],
  onOpenSource: (target: ProvenanceTarget) => void,
  compact = false,
): React.ReactNode {
  const items = precedents.slice(0, 5);
  if (!items.length) {
    return (
      <div className="text-[12px] py-2" style={{ color: 'var(--dl-text-muted)' }}>
        未检索到高重合度先驱文献。
      </div>
    );
  }
  return (
    <div
      data-testid="precedent-comparison-table"
      className="rounded-lg border overflow-x-auto"
      style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-card)' }}
    >
      <table className="dl-table min-w-[560px] [&_th]:!px-2 [&_td]:!px-2 [&_td]:!py-2">
        <thead>
          <tr>
            <th className="w-[27%]">先驱文献与来源</th>
            <th className="w-[10%]">重合度</th>
            <th className="w-[17%]">体系重合</th>
            <th className="w-[17%]">方法重合</th>
            <th className="w-[18%]">关键差异</th>
            <th className="w-[11%] text-right">溯源</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, idx) => {
            const pct = formatOverlapPct(item.overlap_score);
            const isLibrary = item.source_origin === 'library' && Boolean(item.paper_id);
            const extUrl = safeExternalUrl(item);
            const authors = formatAuthors(item.authors);
            const sourceLabels =
              Array.isArray(item.sources) && item.sources.length
                ? item.sources.slice(0, 2).join(' / ')
                : '外部公开库';
            return (
              <tr
                key={`${item.paper_id || item.doi || item.title}-${idx}`}
                data-testid={`precedent-row-${idx}`}
              >
                <td className="align-top">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-1">
                      <Badge size="sm" variant={isLibrary ? 'accent' : 'neutral'}>
                        {isLibrary ? '项目文献库' : sourceLabels}
                      </Badge>
                      {item.year && (
                        <span className="text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                          {item.year}
                        </span>
                      )}
                      {item.venue && (
                        <span className="text-[11.5px] truncate max-w-[140px]" style={{ color: 'var(--dl-text-muted)' }}>
                          {item.venue}
                        </span>
                      )}
                    </div>
                    <div className="text-[12px] font-medium leading-5" style={{ color: 'var(--dl-text)' }}>
                      {item.title}
                    </div>
                    {!compact && authors && (
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        {authors}
                      </div>
                    )}
                    {Array.isArray(item.matched_terms) && item.matched_terms.length > 0 && (
                      <div className="flex flex-wrap gap-1 pt-0.5">
                        {item.matched_terms.slice(0, 3).map((term) => (
                          <span
                            key={term}
                            className="rounded px-1.5 py-0.5 text-[11.5px]"
                            style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                          >
                            {term}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </td>
                <td className="align-top">
                  <div className="space-y-1 pt-0.5">
                    <span
                      className="text-[12px] font-semibold dl-tabular"
                      style={{ color: overlapBarColor(pct) }}
                    >
                      {pct}%
                    </span>
                    <div
                      className="h-1.5 w-11 rounded-full overflow-hidden"
                      style={{ backgroundColor: 'var(--dl-subtle)' }}
                    >
                      <div
                        className="h-full rounded-full"
                        style={{ width: `${pct}%`, backgroundColor: overlapBarColor(pct) }}
                      />
                    </div>
                  </div>
                </td>
                <td className="align-top text-[11.5px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                  {item.comparison?.system_overlap || '—'}
                </td>
                <td className="align-top text-[11.5px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                  {item.comparison?.method_overlap || '—'}
                </td>
                <td className="align-top text-[11.5px] leading-5" style={{ color: 'var(--dl-text)' }}>
                  {item.comparison?.key_difference || '—'}
                </td>
                <td className="align-top text-right">
                  {isLibrary && item.paper_id ? (
                    <button
                      type="button"
                      data-testid={`precedent-open-source-${item.paper_id}`}
                      onClick={() =>
                        onOpenSource({
                          paperId: item.paper_id as string,
                          title: item.title,
                          year: item.year,
                          doi: item.doi,
                          pageNumber: item.page_number && item.page_number > 0 ? item.page_number : 1,
                          exactQuote: item.exact_quote || item.abstract_snippet || '',
                          sourceScope: 'fulltext',
                          status: 'fulltext',
                        })
                      }
                      className="dl-btn dl-btn-outline dl-btn-sm !px-2 whitespace-nowrap"
                    >
                      原文高亮
                    </button>
                  ) : extUrl ? (
                    <a
                      href={extUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="dl-btn dl-btn-ghost dl-btn-sm !px-2 inline-flex whitespace-nowrap"
                    >
                      外链 <ExternalLink className="h-3 w-3" />
                    </a>
                  ) : (
                    <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                      {item.doi || '无外链'}
                    </span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export const HypothesisWorkbench: React.FC<HypothesisWorkbenchProps> = ({
  projectId,
  papers,
  hasModelKey,
  hypothesisReady,
  precedentReady,
  focusedHypothesisId,
  onConsumeFocusedHypothesis,
  onOpenSource,
  onGoToPapers,
  onStartConversationWithPrompt,
  onOpenSettings,
  onShowToast,
}) => {
  const [activeTrack, setActiveTrack] = useState<'precedent' | 'generate'>('precedent');
  const [hypotheses, setHypotheses] = useState<ResearchHypothesis[]>([]);
  const [checksHistory, setChecksHistory] = useState<PrecedentCheckResult[]>([]);
  const [activeCheck, setActiveCheck] = useState<PrecedentCheckResult | null>(null);
  // Collapse historical precedent report to 1-line summary by default so hypotheses show above the fold!
  const [precedentReportExpanded, setPrecedentReportExpanded] = useState(false);
  const [loadingList, setLoadingList] = useState(false);

  // Track A: Standalone Precedent Check (works without chat LLM)
  const [ideaText, setIdeaText] = useState('');
  const [checkingPrecedent, setCheckingPrecedent] = useState(false);

  // Track B: Library-grounded gap mining & falsifiable hypothesis generation
  const [focusTopic, setFocusTopic] = useState('');
  const [hypothesisCount, setHypothesisCount] = useState(3);
  const [autoPrecedentCheck, setAutoPrecedentCheck] = useState(true);
  const [generating, setGenerating] = useState(false);

  // Pairwise review state
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [reviewing, setReviewing] = useState(false);
  const [pairwiseResult, setPairwiseResult] = useState<{
    reviewMode: 'multi_model_pairwise' | 'single_model_review' | 'requires_model';
    warning?: string;
    matches: PairwiseMatch[];
    critiques: PairwiseReviewRecord[];
  } | null>(null);

  // Per-card UI state: details collapsed by default so 2–3 cards compare effortlessly in one viewport
  const [statusFilter, setStatusFilter] = useState<'all' | HypothesisStatus>('all');
  const [expandedDetailIds, setExpandedDetailIds] = useState<Record<string, boolean>>({});
  const [expandedPrecedentIds, setExpandedPrecedentIds] = useState<Record<string, boolean>>({});
  const [highlightedHypId, setHighlightedHypId] = useState<string | null>(null);
  const hypCardRefs = React.useRef<Map<string, HTMLElement>>(new Map());
  const hypHighlightTimerRef = React.useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (hypHighlightTimerRef.current) window.clearTimeout(hypHighlightTimerRef.current);
    };
  }, []);

  useEffect(() => {
    if (!focusedHypothesisId || !hypotheses.length) return;
    if (!hypotheses.some((h) => h.id === focusedHypothesisId)) return;
    setStatusFilter('all');
    setExpandedDetailIds((prev) => ({ ...prev, [focusedHypothesisId]: true }));
    setHighlightedHypId(focusedHypothesisId);
    onConsumeFocusedHypothesis?.();
    if (hypHighlightTimerRef.current) window.clearTimeout(hypHighlightTimerRef.current);
    hypHighlightTimerRef.current = window.setTimeout(() => {
      setHighlightedHypId((cur) => (cur === focusedHypothesisId ? null : cur));
    }, 2600);
    window.setTimeout(() => {
      hypCardRefs.current.get(focusedHypothesisId)?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }, 40);
  }, [focusedHypothesisId, hypotheses, onConsumeFocusedHypothesis]);
  const [recheckingId, setRecheckingId] = useState('');
  const [updatingStatusId, setUpdatingStatusId] = useState('');
  const [handoffLoadingId, setHandoffLoadingId] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState('');

  const [notice, setNotice] = useState<WorkbenchNotice | null>(null);

  const backendUnavailable = hypothesisReady === false && precedentReady === false;

  const fulltextCount = useMemo(
    () =>
      papers.filter(
        (p) =>
          Number(p.fulltext_pages || p.page_count || p.chunk_count || 0) > 0 ||
          p.fulltext_status === 'indexed' ||
          p.fulltext_status === 'fulltext',
      ).length,
    [papers],
  );

  const hypothesesById = useMemo(() => {
    const map = new Map<string, ResearchHypothesis>();
    hypotheses.forEach((h) => map.set(h.id, h));
    return map;
  }, [hypotheses]);

  const loadData = useCallback(async () => {
    if (hypothesisReady === null && precedentReady === null) return;
    if (!hypothesisReady && !precedentReady) {
      setHypotheses([]);
      setChecksHistory([]);
      setActiveCheck(null);
      return;
    }
    setLoadingList(true);
    try {
      const tasks: Promise<void>[] = [];
      if (hypothesisReady) {
        tasks.push(
          api
            .listLibraryHypotheses(projectId)
            .then((res) => {
              const list = Array.isArray(res?.hypotheses) ? res.hypotheses : [];
              setHypotheses(list);
            })
            .catch((err) => {
              if (!isMissingEndpoint(err)) {
                setNotice({ tone: 'warn', text: `假说列表读取失败：${messageOf(err)}` });
              }
            }),
        );
      }
      if (precedentReady) {
        tasks.push(
          api
            .listLibraryPrecedentChecks(projectId)
            .then((res) => {
              const list = Array.isArray(res?.checks) ? res.checks : [];
              setChecksHistory(list);
              if (list.length > 0) {
                setActiveCheck((prev) => prev || list[0]);
              }
            })
            .catch((err) => {
              if (!isMissingEndpoint(err)) {
                setNotice({ tone: 'warn', text: `反查新记录读取失败：${messageOf(err)}` });
              }
            }),
        );
      }
      await Promise.all(tasks);
    } finally {
      setLoadingList(false);
    }
  }, [projectId, hypothesisReady, precedentReady]);

  useEffect(() => {
    setNotice(null);
    setSelectedIds([]);
    setPairwiseResult(null);
    setActiveCheck(null);
    setPrecedentReportExpanded(false);
    setConfirmDeleteId('');
    void loadData();
  }, [projectId, loadData]);

  const effectiveNotice: WorkbenchNotice | null = useMemo(() => {
    if (notice) return notice;
    if (backendUnavailable) {
      return {
        tone: 'info',
        text: '当前运行的后端尚未启用研究空白挖掘与强制反查新接口；启用后即可无模型执行反查新、配置模型后生成带原文页码锚点的可证伪假说，绝不虚构结果。',
        requiresModel: !hasModelKey,
      };
    }
    return null;
  }, [notice, backendUnavailable, hasModelKey]);

  const handleRunPrecedentCheck = async (e: React.FormEvent) => {
    e.preventDefault();
    const idea = ideaText.trim();
    if (!idea || checkingPrecedent) return;
    if (!precedentReady) {
      setNotice({
        tone: 'warn',
        text: '当前运行的后端尚未启用反查新接口；启用后即使未配置对话模型也可检索项目文献库与外部公开索引核查撞车风险。',
        requiresModel: !hasModelKey,
      });
      return;
    }
    setCheckingPrecedent(true);
    setNotice(null);
    try {
      const res = await api.runLibraryPrecedentCheck(projectId, {
        idea_text: idea,
        limit: 5,
      });
      if (res?.check) {
        setActiveCheck(res.check);
        setPrecedentReportExpanded(true);
        setChecksHistory((prev) => [res.check, ...prev.filter((c) => c.id !== res.check.id)].slice(0, 12));
        onShowToast?.(`反查新完成：${verdictMeta(res.check.novelty_verdict, res.check.verdict_label).label}`);
      } else {
        setNotice({ tone: 'warn', text: '反查新未返回结果，请稍后重试。' });
      }
    } catch (err) {
      setNotice({
        tone: 'warn',
        text: isMissingEndpoint(err)
          ? '当前运行的后端尚未启用反查新接口。'
          : `反查新执行失败：${messageOf(err)}`,
      });
    } finally {
      setCheckingPrecedent(false);
    }
  };

  const handleGenerateHypotheses = async (e: React.FormEvent) => {
    e.preventDefault();
    if (generating) return;
    if (!hypothesisReady) {
      setNotice({
        tone: 'warn',
        text: hasModelKey
          ? '当前运行的后端尚未启用研究空白与假说生成接口，未生成任何假说。'
          : '当前运行的后端尚未启用假说生成接口且尚未配置对话模型；请在设置中配置模型后重试，系统绝不伪造假说。',
        requiresModel: !hasModelKey,
      });
      return;
    }
    setGenerating(true);
    setNotice(null);
    try {
      const res = await api.generateLibraryHypotheses(projectId, {
        focus: focusTopic.trim() || undefined,
        count: hypothesisCount,
        run_precedent_check: autoPrecedentCheck,
      });
      if (res?.requires_model) {
        setNotice({
          tone: 'warn',
          text: res.model_error || '当前操作需要可用的对话模型，未生成假说。请先前往模型配置完成后重试。',
          requiresModel: true,
        });
        return;
      }
      if (res?.requires_library) {
        setNotice({
          tone: 'warn',
          text: res.warning || '当前项目文献库为空，请先检索建库或上传本地 PDF 后再挖掘研究空白。',
          requiresLibrary: true,
        });
        return;
      }
      const created = Array.isArray(res?.hypotheses) ? res.hypotheses : [];
      if (created.length > 0) {
        setHypotheses((prev) => {
          const nextIds = new Set(created.map((item) => item.id));
          return [...created, ...prev.filter((item) => !nextIds.has(item.id))];
        });
        onShowToast?.(`已基于项目文献库生成 ${created.length} 条可证伪假说`);
      }
      if (res?.warning) {
        setNotice({ tone: 'warn', text: res.warning });
      } else if (!created.length && res?.ok === false) {
        setNotice({ tone: 'warn', text: res.model_error || '未能生成假说，请检查文献库与模型配置。' });
      }
    } catch (err) {
      setNotice({
        tone: 'warn',
        text: isMissingEndpoint(err)
          ? '当前运行的后端尚未启用假说生成接口。'
          : `假说生成失败：${messageOf(err)}`,
        requiresModel: !hasModelKey,
      });
    } finally {
      setGenerating(false);
    }
  };

  const handleRecheckHypothesis = async (h: ResearchHypothesis) => {
    if (recheckingId) return;
    if (!precedentReady) {
      setNotice({ tone: 'warn', text: '当前运行的后端尚未启用反查新接口。' });
      return;
    }
    setRecheckingId(h.id);
    setNotice(null);
    try {
      const res = await api.runLibraryPrecedentCheck(projectId, {
        idea_text: `${h.title}\n${h.hypothesis_statement}`,
        title: h.title,
        hypothesis_id: h.id,
        limit: 5,
      });
      if (res?.check) {
        setActiveCheck(res.check);
        setPrecedentReportExpanded(true);
        setChecksHistory((prev) => [res.check, ...prev.filter((c) => c.id !== res.check.id)].slice(0, 12));
        setHypotheses((prev) =>
          prev.map((item) =>
            item.id === h.id
              ? res.hypothesis || {
                  ...item,
                  novelty_verdict: res.check.novelty_verdict,
                  precedent_check: res.check,
                }
              : item,
          ),
        );
        onShowToast?.(`已更新《${h.title}》的反查新结论`);
      }
    } catch (err) {
      setNotice({ tone: 'warn', text: `重新反查新失败：${messageOf(err)}` });
    } finally {
      setRecheckingId('');
    }
  };

  const handlePairwiseReview = async () => {
    if (selectedIds.length < 2 || reviewing) return;
    if (!hypothesisReady) {
      setNotice({
        tone: 'warn',
        text: '当前运行的后端尚未启用成对审稿接口。',
        requiresModel: !hasModelKey,
      });
      return;
    }
    setReviewing(true);
    setNotice(null);
    try {
      const res = await api.runLibraryPairwiseReview(projectId, {
        hypothesis_ids: selectedIds,
      });
      if (res?.requires_model || res?.review_mode === 'requires_model') {
        setNotice({
          tone: 'warn',
          text: res?.model_error || '成对审稿需要可用的对话模型。请先在设置中配置模型后重试。',
          requiresModel: true,
        });
        return;
      }
      setPairwiseResult({
        reviewMode: res.review_mode,
        warning: res.warning,
        matches: Array.isArray(res.matches) ? res.matches : [],
        critiques: Array.isArray(res.critiques) ? res.critiques : [],
      });
      if (Array.isArray(res.hypotheses) && res.hypotheses.length > 0) {
        const updatedMap = new Map(res.hypotheses.map((item) => [item.id, item]));
        setHypotheses((prev) => prev.map((item) => updatedMap.get(item.id) || item));
      }
      onShowToast?.(
        res.review_mode === 'multi_model_pairwise'
          ? '多模型成对辩论审稿已完成'
          : '已完成单模型审稿（可配置多模型池开启交叉辩论）',
      );
    } catch (err) {
      setNotice({
        tone: 'warn',
        text: isMissingEndpoint(err)
          ? '当前运行的后端尚未启用成对审稿接口。'
          : `成对审稿失败：${messageOf(err)}`,
      });
    } finally {
      setReviewing(false);
    }
  };

  const handleStatusChange = async (h: ResearchHypothesis, nextStatus: HypothesisStatus) => {
    if (updatingStatusId || h.status === nextStatus) return;
    if (!hypothesisReady) {
      setHypotheses((prev) => prev.map((item) => (item.id === h.id ? { ...item, status: nextStatus } : item)));
      return;
    }
    setUpdatingStatusId(h.id);
    try {
      const res = await api.updateLibraryHypothesis(projectId, h.id, { status: nextStatus });
      if (res?.hypothesis) {
        setHypotheses((prev) => prev.map((item) => (item.id === h.id ? res.hypothesis : item)));
      } else {
        setHypotheses((prev) => prev.map((item) => (item.id === h.id ? { ...item, status: nextStatus } : item)));
      }
      onShowToast?.(`已将假说标记为「${STATUS_META[nextStatus]?.label || nextStatus}」`);
    } catch (err) {
      setNotice({ tone: 'warn', text: `更新状态失败：${messageOf(err)}` });
    } finally {
      setUpdatingStatusId('');
    }
  };

  const handleConfirmDelete = async (h: ResearchHypothesis) => {
    setConfirmDeleteId('');
    if (!hypothesisReady) {
      setHypotheses((prev) => prev.filter((item) => item.id !== h.id));
      setSelectedIds((prev) => prev.filter((id) => id !== h.id));
      return;
    }
    try {
      await api.deleteLibraryHypothesis(projectId, h.id);
      setHypotheses((prev) => prev.filter((item) => item.id !== h.id));
      setSelectedIds((prev) => prev.filter((id) => id !== h.id));
      onShowToast?.('已删除该假说记录');
    } catch (err) {
      setNotice({ tone: 'warn', text: `删除失败：${messageOf(err)}` });
    }
  };

  const handleHandoff = async (h: ResearchHypothesis) => {
    if (!onStartConversationWithPrompt || handoffLoadingId) return;
    setHandoffLoadingId(h.id);
    let promptText = '';
    let targetMode = 'data_experiment';
    if (hypothesisReady) {
      try {
        const res = await api.getLibraryHypothesisHandoffPrompt(projectId, h.id);
        if (res?.ok && res.prompt?.trim()) {
          promptText = res.prompt.trim();
          if (res.workflow_mode) targetMode = res.workflow_mode;
        }
      } catch {
        // Fall back to deterministic local structured prompt below.
      }
    }
    if (!promptText) {
      promptText = buildLocalHandoffPrompt(h);
    }
    setHandoffLoadingId('');
    onStartConversationWithPrompt(promptText, targetMode);
  };

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]));
  };

  const filteredHypotheses = useMemo(() => {
    if (statusFilter === 'all') return hypotheses;
    return hypotheses.filter((h) => h.status === statusFilter);
  }, [hypotheses, statusFilter]);

  return (
    <div data-testid="library-gaps-view" className="space-y-3 pb-6">
      {/* Unified Single-Column Workbench Bar (replaces imbalanced side-by-side form cards) */}
      <div className="dl-card rounded-xl overflow-hidden">
        <div
          className="px-3.5 py-2.5 border-b flex flex-wrap items-center justify-between gap-2"
          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
        >
          <SegmentedControl<'precedent' | 'generate'>
            mode="radiogroup"
            size="sm"
            ariaLabel="创新查新工作模式"
            value={activeTrack}
            onChange={setActiveTrack}
            options={[
              { value: 'precedent', label: '验证我的设想（反查新）', icon: <ShieldCheck className="h-3.5 w-3.5" /> },
              { value: 'generate', label: '从文献库挖掘空白与假说', icon: <Lightbulb className="h-3.5 w-3.5" /> },
            ]}
          />
          <div className="flex items-center gap-2 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
            {activeTrack === 'precedent' ? (
              <Badge variant="ok" size="sm">
                免模型可用
              </Badge>
            ) : null}
            <span className="dl-tabular">
              文献库 {papers.length} 篇 · 全文 {fulltextCount} 篇
            </span>
          </div>
        </div>

        {activeTrack === 'precedent' ? (
          <>
            <form
              onSubmit={handleRunPrecedentCheck}
              data-testid="precedent-check-form"
              className="p-3.5 space-y-2.5"
            >
              <textarea
                data-testid="precedent-idea-input"
                rows={2}
                value={ideaText}
                onChange={(e) => setIdeaText(e.target.value)}
                placeholder="输入研究设想或待检假说，交叉比对项目文献库与外部公开索引核查撞车风险"
                aria-label="输入待反查新的研究想法或假说"
                className="dl-input-bare w-full rounded-lg border px-3 py-2 text-[13px] leading-5 resize-none outline-none"
                style={{
                  backgroundColor: 'var(--dl-bg)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                  联查项目文献库与外部公开索引，输出先驱重合度与差异化建议
                </span>
                <button
                  type="submit"
                  data-testid="precedent-check-btn"
                  disabled={checkingPrecedent || !ideaText.trim()}
                  className="dl-btn dl-btn-primary dl-btn-sm shrink-0"
                >
                  {checkingPrecedent ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Search className="h-3.5 w-3.5" />
                  )}
                  反查先驱文献
                </button>
              </div>
            </form>

            {/* Slim single-line quick trigger for library gap mining inside the same bar */}
            <form
              onSubmit={handleGenerateHypotheses}
              data-testid="hypothesis-generate-form"
              className="px-3.5 py-2 border-t flex flex-wrap items-center gap-2"
              style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
            >
              <span className="text-[12px] font-medium shrink-0" style={{ color: 'var(--dl-text-secondary)' }}>
                快速挖掘空白：
              </span>
              <input
                data-testid="hypothesis-focus-input"
                type="text"
                value={focusTopic}
                onChange={(e) => setFocusTopic(e.target.value)}
                placeholder="可选：聚焦子方向（如低过电位下工况稳定性）"
                aria-label="可选聚焦子方向"
                className="dl-input-bare h-[28px] rounded-md border px-2.5 text-[12px] flex-1 min-w-[180px] outline-none"
                style={{
                  backgroundColor: 'var(--dl-card)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              />
              <select
                aria-label="生成假说条数"
                value={hypothesisCount}
                onChange={(e) => setHypothesisCount(Number(e.target.value))}
                className="h-[28px] rounded-md px-2 text-[12px] border outline-none"
                style={{
                  backgroundColor: 'var(--dl-card)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text-secondary)',
                }}
              >
                {HYPOTHESIS_COUNTS.map((n) => (
                  <option key={n} value={n}>
                    {n} 条
                  </option>
                ))}
              </select>
              <label
                className="inline-flex items-center gap-1.5 text-[12px] cursor-pointer select-none"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <input
                  type="checkbox"
                  data-testid="hypothesis-auto-precedent"
                  checked={autoPrecedentCheck}
                  onChange={(e) => setAutoPrecedentCheck(e.target.checked)}
                />
                自动反查新
              </label>
              <button
                type="submit"
                data-testid="hypothesis-generate-btn"
                disabled={generating}
                className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
              >
                {generating ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FlaskConical className="h-3.5 w-3.5" />
                )}
                挖掘空白并生成假说
              </button>
            </form>
          </>
        ) : (
          <>
            <form
              onSubmit={handleGenerateHypotheses}
              data-testid="hypothesis-generate-form"
              className="p-3.5 space-y-2.5"
            >
              <textarea
                data-testid="hypothesis-focus-input"
                rows={2}
                value={focusTopic}
                onChange={(e) => setFocusTopic(e.target.value)}
                placeholder="可选：填写聚焦子方向或工程约束（如：低过电位下长期工况稳定性与原位表征）"
                aria-label="可选聚焦子方向"
                className="dl-input-bare w-full rounded-lg border px-3 py-2 text-[13px] leading-5 resize-none outline-none"
                style={{
                  backgroundColor: 'var(--dl-bg)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-3">
                  <label
                    className="inline-flex items-center gap-1.5 text-[12px] cursor-pointer select-none"
                    style={{ color: 'var(--dl-text-secondary)' }}
                  >
                    <input
                      type="checkbox"
                      data-testid="hypothesis-auto-precedent"
                      checked={autoPrecedentCheck}
                      onChange={(e) => setAutoPrecedentCheck(e.target.checked)}
                    />
                    生成后自动强制反查新
                  </label>
                  <select
                    aria-label="生成假说条数"
                    value={hypothesisCount}
                    onChange={(e) => setHypothesisCount(Number(e.target.value))}
                    className="h-[28px] rounded-md px-2 text-[12px] border outline-none"
                    style={{
                      backgroundColor: 'var(--dl-card)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text-secondary)',
                    }}
                  >
                    {HYPOTHESIS_COUNTS.map((n) => (
                      <option key={n} value={n}>
                        生成 {n} 条
                      </option>
                    ))}
                  </select>
                </div>
                <button
                  type="submit"
                  data-testid="hypothesis-generate-btn"
                  disabled={generating}
                  className="dl-btn dl-btn-primary dl-btn-sm shrink-0"
                >
                  {generating ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <FlaskConical className="h-3.5 w-3.5" />
                  )}
                  挖掘空白并生成可证伪假说
                </button>
              </div>
            </form>

            {/* Slim single-line quick trigger for precedent check inside the same bar */}
            <form
              onSubmit={handleRunPrecedentCheck}
              data-testid="precedent-check-form"
              className="px-3.5 py-2 border-t flex flex-wrap items-center gap-2"
              style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
            >
              <span className="text-[12px] font-medium shrink-0" style={{ color: 'var(--dl-text-secondary)' }}>
                快速反查新：
              </span>
              <input
                data-testid="precedent-idea-input"
                type="text"
                value={ideaText}
                onChange={(e) => setIdeaText(e.target.value)}
                placeholder="输入单条研究设想即时核查撞车风险"
                aria-label="输入待反查新的研究想法或假说"
                className="dl-input-bare h-[28px] rounded-md border px-2.5 text-[12px] flex-1 min-w-[180px] outline-none"
                style={{
                  backgroundColor: 'var(--dl-card)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              />
              <button
                type="submit"
                data-testid="precedent-check-btn"
                disabled={checkingPrecedent || !ideaText.trim()}
                className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
              >
                {checkingPrecedent ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                反查先驱文献
              </button>
            </form>
          </>
        )}
      </div>

      {/* Honest status / degradation notice banner */}
      {effectiveNotice && (
        <div
          data-testid="gaps-notice"
          role="status"
          className={`rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px] ${
            effectiveNotice.tone === 'warn'
              ? 'dl-status-warn'
              : effectiveNotice.tone === 'err'
                ? 'dl-status-err'
                : effectiveNotice.tone === 'ok'
                  ? 'dl-status-ok'
                  : ''
          }`}
          style={
            effectiveNotice.tone === 'info'
              ? {
                  backgroundColor: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text-secondary)',
                }
              : undefined
          }
        >
          <span className="flex items-start gap-2 min-w-0 flex-1">
            <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
            <span className="leading-5">{effectiveNotice.text}</span>
          </span>
          <div className="flex items-center gap-1.5 shrink-0">
            {effectiveNotice.requiresLibrary && onGoToPapers && (
              <button
                type="button"
                onClick={onGoToPapers}
                className="dl-btn dl-btn-outline dl-btn-sm"
              >
                前往文献列表建库
              </button>
            )}
            {effectiveNotice.requiresModel && onOpenSettings && (
              <button
                type="button"
                data-testid="gaps-open-settings-btn"
                onClick={() => onOpenSettings('chat')}
                className="dl-btn dl-btn-outline dl-btn-sm"
              >
                前往模型配置
              </button>
            )}
            {notice && (
              <button
                type="button"
                aria-label="关闭提示"
                onClick={() => setNotice(null)}
                className="p-1 rounded hover:bg-[var(--dl-hover)]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      )}

      {/* Historical / Active Precedent Check: Collapsed 1-Line Summary Strip by default! */}
      {activeCheck && !precedentReportExpanded && (
        <div
          data-testid="precedent-summary-strip"
          className="dl-card rounded-xl px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-[12.5px]"
        >
          <div className="flex flex-wrap items-center gap-2 min-w-0 flex-1">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              最近反查：
            </span>
            <span className="font-medium truncate max-w-[340px]" style={{ color: 'var(--dl-text)' }}>
              {activeCheck.title || activeCheck.idea_text}
            </span>
            {(() => {
              const vm = verdictMeta(activeCheck.novelty_verdict, activeCheck.verdict_label);
              return (
                <Badge size="sm" variant={vm.variant}>
                  <span data-testid="precedent-verdict-badge">{vm.label}</span>
                </Badge>
              );
            })()}
            <span className="text-[12px] dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
              最高重合{' '}
              <strong style={{ color: overlapBarColor(maxOverlapOf(activeCheck)) }}>
                {maxOverlapOf(activeCheck)}%
              </strong>
            </span>
            {checksHistory.length > 1 && (
              <span className="text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                （共 {checksHistory.length} 条记录）
              </span>
            )}
          </div>
          <button
            type="button"
            data-testid="precedent-expand-btn"
            onClick={() => setPrecedentReportExpanded(true)}
            className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
          >
            展开对照表 <ChevronDown className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Expanded Precedent Check Result Panel */}
      {activeCheck && precedentReportExpanded && (
        <section
          data-testid="precedent-result-panel"
          aria-label="反查新先驱文献对照结果"
          className="dl-card rounded-xl p-4 space-y-3"
        >
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="space-y-1 min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                {(() => {
                  const vm = verdictMeta(activeCheck.novelty_verdict, activeCheck.verdict_label);
                  const badgeIcon =
                    vm.variant === 'err' ? (
                      <ShieldAlert className="h-3.5 w-3.5" />
                    ) : vm.variant === 'ok' ? (
                      <ShieldCheck className="h-3.5 w-3.5" />
                    ) : undefined;
                  return (
                    <Badge size="md" variant={vm.variant} dot={!badgeIcon} icon={badgeIcon}>
                      <span data-testid="precedent-verdict-badge">{vm.label}</span>
                    </Badge>
                  );
                })()}
                <span className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  {activeCheck.title || '反查新对照报告'}
                </span>
                {activeCheck.local_only && (
                  <Badge size="sm" variant="neutral">
                    仅本地文献库检索
                  </Badge>
                )}
              </div>
              <p className="text-[12px] leading-5" style={{ color: 'var(--dl-text-muted)' }}>
                待检设想：{activeCheck.idea_text}
              </p>
            </div>
            <button
              type="button"
              aria-label="收起反查新报告"
              onClick={() => setPrecedentReportExpanded(false)}
              className="dl-btn dl-btn-ghost dl-btn-sm shrink-0"
            >
              收起 <ChevronUp className="h-3.5 w-3.5" />
            </button>
          </div>

          {formatSummaryText(activeCheck.summary) && (
            <p className="text-[12.5px] leading-6" style={{ color: 'var(--dl-text-secondary)' }}>
              {formatSummaryText(activeCheck.summary)}
            </p>
          )}

          {activeCheck.differentiation_advice && (
            <div
              className="rounded-lg border-l-2 px-3 py-2 text-[12.5px] leading-5"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderLeftColor: 'var(--dl-border-strong)',
                color: 'var(--dl-text)',
              }}
            >
              <span className="font-medium mr-1.5" style={{ color: 'var(--dl-text-secondary)' }}>
                差异化聚焦建议：
              </span>
              {activeCheck.differentiation_advice}
            </div>
          )}

          {Array.isArray(activeCheck.warnings) && activeCheck.warnings.length > 0 && (
            <div className="text-[12px] dl-status-warn rounded-lg border px-2.5 py-1.5">
              {activeCheck.warnings.join('；')}
            </div>
          )}

          <div className="space-y-1.5">
            <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
              最相近先驱文献逐维对照（Top {Math.min(5, activeCheck.precedents?.length || 0)}）
            </div>
            {renderPrecedentTable(activeCheck.precedents || [], onOpenSource)}
          </div>

          {checksHistory.length > 1 && (
            <div className="flex flex-wrap items-center gap-1.5 pt-1 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              <span>历史反查：</span>
              {checksHistory.slice(0, 5).map((item, idx) => {
                const selected = item.id && activeCheck.id ? item.id === activeCheck.id : item === activeCheck;
                return (
                  <button
                    key={`${item.id || idx}`}
                    type="button"
                    onClick={() => setActiveCheck(item)}
                    className="rounded px-2 py-0.5 border transition hover:bg-[var(--dl-hover)] max-w-[200px] truncate"
                    style={{
                      borderColor: selected ? 'var(--dl-border-strong)' : 'var(--dl-border-soft)',
                      backgroundColor: selected ? 'var(--dl-sel)' : 'transparent',
                      color: selected ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                    }}
                  >
                    {item.title || item.idea_text}
                  </button>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* Pairwise Review Results Panel */}
      {pairwiseResult &&
        (pairwiseResult.matches.length > 0 ||
          pairwiseResult.critiques.length > 0 ||
          Boolean(pairwiseResult.warning)) && (
          <section
            data-testid="pairwise-review-panel"
            aria-label="假说成对审稿结果"
            className="dl-card rounded-xl p-4 space-y-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Scale className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                <span className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  成对审稿评述
                </span>
                {pairwiseResult.reviewMode === 'multi_model_pairwise' ? (
                  <Badge variant="ok" size="sm">
                    多模型成对辩论
                  </Badge>
                ) : (
                  <Badge variant="warn" size="sm">
                    单模型审稿（降级模式）
                  </Badge>
                )}
              </div>
              <button
                type="button"
                aria-label="关闭成对审稿面板"
                onClick={() => setPairwiseResult(null)}
                className="p-1 rounded hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {pairwiseResult.reviewMode === 'single_model_review' && (
              <div className="rounded-lg border px-3 py-2 text-[12px] dl-status-warn">
                {pairwiseResult.warning ||
                  '当前仅配置了单个对话模型，本次为单模型审稿降级输出；在设置 › 多模型池中启用 ≥2 个模型后可开启独立多模型成对辩论。'}
              </div>
            )}

            {pairwiseResult.matches.length > 0 && (
              <div className="divide-y" style={{ borderColor: 'var(--dl-border-soft)' }}>
                {pairwiseResult.matches.map((match, idx) => {
                  const titleA =
                    match.hypothesis_a_title || hypothesesById.get(match.hypothesis_a_id)?.title || match.hypothesis_a_id;
                  const titleB =
                    match.hypothesis_b_title || hypothesesById.get(match.hypothesis_b_id)?.title || match.hypothesis_b_id;
                  const winnerTitle =
                    match.winner_id === match.hypothesis_a_id
                      ? titleA
                      : match.winner_id === match.hypothesis_b_id
                        ? titleB
                        : '双方并列待进一步实验区分';
                  const dimNotes = normalizeDimensionNotes(
                    match.criteria_breakdown || match.dimension_notes || match.dimensions,
                  );
                  const suggestions = normalizeRevisionSuggestions(match.revision_suggestions, hypothesesById);
                  const models =
                    Array.isArray(match.reviewer_models) && match.reviewer_models.length > 0
                      ? match.reviewer_models
                      : Array.isArray(match.reviewer_ballots)
                        ? match.reviewer_ballots
                            .map((b) => String(b.reviewer_name || b.reviewer_model || b.model || '').trim())
                            .filter(Boolean)
                        : [];
                  return (
                    <div key={`${match.id || match.match_id || idx}`} className="py-3 first:pt-0 last:pb-0 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                        <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                          <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                            {titleA}
                          </span>
                          <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                            vs
                          </span>
                          <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                            {titleB}
                          </span>
                        </div>
                        <Badge variant="ok" size="sm">
                          本轮优胜：{winnerTitle}
                        </Badge>
                      </div>
                      {models.length > 0 && (
                        <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                          审稿模型：{models.join(' · ')}
                        </div>
                      )}
                      {(match.rationale || match.summary) && (
                        <p className="text-[12.5px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                          {match.rationale || match.summary}
                        </p>
                      )}
                      {dimNotes.length > 0 && (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {dimNotes.slice(0, 4).map((d) => (
                            <div
                              key={d.label}
                              className="rounded-md px-2.5 py-1.5 text-[12px] space-y-0.5"
                              style={{ backgroundColor: 'var(--dl-wash-bg)' }}
                            >
                              <div className="font-medium text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                {d.label}
                              </div>
                              <div className="leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                                {d.text}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                      {suggestions.length > 0 && (
                        <div className="text-[12px] space-y-0.5" style={{ color: 'var(--dl-text-secondary)' }}>
                          <span className="font-medium text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                            修订建议：
                          </span>
                          {suggestions.join('；')}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {pairwiseResult.matches.length === 0 && pairwiseResult.critiques.length > 0 && (
              <div className="divide-y" style={{ borderColor: 'var(--dl-border-soft)' }}>
                {pairwiseResult.critiques.map((crit, cIdx) => {
                  const targetTitle =
                    (crit.hypothesis_id && hypothesesById.get(crit.hypothesis_id)?.title) ||
                    crit.hypothesis_id ||
                    `假说 #${cIdx + 1}`;
                  const dimNotes = normalizeDimensionNotes(
                    crit.criteria_breakdown || crit.dimension_notes || crit.dimensions,
                  );
                  const suggestions = normalizeRevisionSuggestions(
                    crit.revision_suggestion || crit.revision_suggestions,
                    hypothesesById,
                  );
                  return (
                    <div key={`${crit.id || cIdx}`} className="py-3 first:pt-0 last:pb-0 space-y-1.5">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                        <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                          {targetTitle}
                        </span>
                        {crit.reviewer_name && (
                          <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                            审稿模型：{crit.reviewer_name}
                          </span>
                        )}
                      </div>
                      {crit.rationale && (
                        <p className="text-[12.5px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                          {crit.rationale}
                        </p>
                      )}
                      {dimNotes.length > 0 && (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {dimNotes.slice(0, 4).map((d) => (
                            <div
                              key={d.label}
                              className="rounded-md px-2.5 py-1.5 text-[12px] space-y-0.5"
                              style={{ backgroundColor: 'var(--dl-wash-bg)' }}
                            >
                              <div className="font-medium text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                {d.label}
                              </div>
                              <div className="leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                                {d.text}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                      {suggestions.length > 0 && (
                        <div className="text-[12px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                          <span className="font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                            修订建议：
                          </span>
                          {suggestions.join('；')}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        )}

      {/* Hypothesis List Header + Pairwise Review Trigger */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            结构化可证伪假说
          </span>
          <span className="text-[12px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
            共 {hypotheses.length} 条
          </span>
          {hypotheses.length > 0 && (
            <div className="flex flex-wrap items-center gap-1 ml-1">
              {(
                [
                  { id: 'all', label: '全部' },
                  ...(Object.keys(STATUS_META) as HypothesisStatus[]).map((id) => ({ id, label: STATUS_META[id].label })),
                ] as const
              ).map((tab) => {
                const active = statusFilter === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setStatusFilter(tab.id)}
                    className="rounded-md px-2 py-0.5 text-[12px] transition hover:bg-[var(--dl-hover)]"
                    style={{
                      backgroundColor: active ? 'var(--dl-sel)' : 'transparent',
                      color: active ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                      fontWeight: active ? 500 : 400,
                    }}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {selectedIds.length > 0 && (
            <span className="text-[12px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
              已选 {selectedIds.length} 条
            </span>
          )}
          <button
            type="button"
            data-testid="pairwise-review-btn"
            disabled={reviewing || selectedIds.length < 2}
            title={selectedIds.length < 2 ? '勾选至少 2 条假说以发起成对审稿' : '对已选假说发起成对审稿'}
            onClick={() => void handlePairwiseReview()}
            className="dl-btn dl-btn-outline dl-btn-sm"
          >
            {reviewing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Scale className="h-3.5 w-3.5" />}
            发起成对审稿
          </button>
        </div>
      </div>

      {/* Hypothesis Decision Cards List (Flat hairline design — zero nested box clutter) */}
      {loadingList && hypotheses.length === 0 ? (
        <div
          className="py-10 flex items-center justify-center gap-2 text-[13px]"
          style={{ color: 'var(--dl-text-muted)' }}
        >
          <Loader2 className="h-4 w-4 animate-spin" /> 正在读取研究假说与反查记录…
        </div>
      ) : filteredHypotheses.length === 0 ? (
        <EmptyState
          title={hypotheses.length === 0 ? '尚未生成可证伪研究假说' : '当前筛选下无假说记录'}
          description={
            hypotheses.length === 0
              ? '可在上方输入设想执行免模型反查新，或在收录项目文献后点击「挖掘空白并生成假说」。'
              : '切换上方状态筛选可查看其余假说记录。'
          }
        />
      ) : (
        <div className="space-y-3">
          {filteredHypotheses.map((h) => {
            const checked = selectedIds.includes(h.id);
            const statusMeta = STATUS_META[h.status] || STATUS_META.draft;
            const prec = h.precedent_check || null;
            // Fix contradictory badge: when precedent_check is null, ALWAYS show neutral '尚未反查新'.
            const nMeta = prec
              ? verdictMeta(prec.novelty_verdict, prec.verdict_label)
              : verdictMeta('unchecked');
            const anchors = Array.isArray(h.evidence_anchors) ? h.evidence_anchors : [];
            const detailOpen = Boolean(expandedDetailIds[h.id]);
            const precExpanded = Boolean(expandedPrecedentIds[h.id]);
            const history = Array.isArray(h.review_history) ? h.review_history : [];
            const evidence = history.filter((r): r is EmpiricalEvidence => r.kind === 'empirical_evidence');
            const reviews = history.filter((r): r is PairwiseReviewRecord => r.kind !== 'empirical_evidence');
            const totalPairwise = (h.pairwise_wins || 0) + (h.pairwise_losses || 0);
            const deleting = confirmDeleteId === h.id;
            const requiredData = normalizeStringList(h.feasibility?.required_characterization_or_data);
            const failureModes = normalizeStringList(h.feasibility?.key_failure_modes);
            const controlGroups = normalizeStringList(h.falsification_test?.control_groups);
            const quantMetrics = normalizeStringList(h.falsification_test?.quantitative_metrics);

            const difficulty = h.feasibility?.synthesis_or_impl_difficulty || '未标注';
            const resourceCost = h.feasibility?.compute_or_resource_cost || '未标注';
            const timeline = h.falsification_test?.expected_timeline || '';

            return (
              <article
                key={h.id}
                ref={(el) => {
                  if (el) hypCardRefs.current.set(h.id, el);
                  else hypCardRefs.current.delete(h.id);
                }}
                data-testid="hypothesis-card"
                className="dl-card rounded-xl px-4 py-3.5 space-y-2.5 transition-colors"
                style={{
                  borderColor: highlightedHypId === h.id ? 'var(--dl-status-warn)' : undefined,
                  backgroundColor: highlightedHypId === h.id ? 'var(--dl-status-warn-bg)' : undefined,
                  borderLeftWidth: h.status === 'selected' || highlightedHypId === h.id ? 3 : 1,
                  borderLeftColor:
                    highlightedHypId === h.id
                      ? 'var(--dl-status-warn)'
                      : h.status === 'selected'
                        ? 'var(--dl-status-ok)'
                        : undefined,
                  opacity: h.status === 'rejected' ? 0.72 : 1,
                }}
              >
                {/* 1. Decision Header: Title + Status + Novelty Verdict */}
                <div className="flex items-start gap-2.5">
                  <input
                    type="checkbox"
                    data-testid={`hypothesis-select-${h.id}`}
                    aria-label={`选择假说：${h.title}`}
                    checked={checked}
                    onChange={() => toggleSelect(h.id)}
                    className="mt-1 shrink-0"
                  />
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge size="sm" variant={statusMeta.variant} dot>
                        {statusMeta.label}
                      </Badge>
                      <Badge size="sm" variant={nMeta.variant}>
                        {nMeta.label}
                      </Badge>
                      {prec && prec.precedents?.length > 0 && (
                        <span className="text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                          最高重合 {maxOverlapOf(prec)}%
                        </span>
                      )}
                      {totalPairwise > 0 && (
                        <Badge size="sm" variant="neutral" mono>
                          成对审稿 {h.pairwise_wins || 0} 胜 {h.pairwise_losses || 0} 负
                        </Badge>
                      )}
                    </div>
                    <h3 className="text-[14.5px] font-semibold leading-5" style={{ color: 'var(--dl-text)' }}>
                      {h.title}
                    </h3>
                  </div>
                </div>

                {/* 2. Core Hypothesis Statement (clean left hairline, zero nested box) */}
                <div
                  className="pl-3 border-l-2 space-y-1"
                  style={{ borderLeftColor: 'var(--dl-border-strong)' }}
                >
                  <p className="text-[13px] leading-5 font-medium" style={{ color: 'var(--dl-text)' }}>
                    {h.hypothesis_statement}
                  </p>
                  {h.gap_summary && (
                    <p className="text-[12px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                      <span style={{ color: 'var(--dl-text-muted)' }}>文献空白：</span>
                      {h.gap_summary}
                    </p>
                  )}
                </div>

                {/* 3. Grounded Literature Evidence Anchors Row */}
                {anchors.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                    <span className="text-[11.5px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                      证据锚点：
                    </span>
                    {anchors.map((anchor, aIdx) => {
                      const st = anchorVerifyState(anchor);
                      return (
                        <button
                          key={`${anchor.paper_id}-${anchor.page_number || 0}-${aIdx}`}
                          type="button"
                          data-testid={`hypothesis-anchor-${h.id}-${aIdx}`}
                          title={anchor.exact_quote ? `原句：「${anchor.exact_quote}」` : '点击查看右侧原文高亮'}
                          onClick={() =>
                            onOpenSource({
                              paperId: anchor.paper_id,
                              title: anchor.title || anchor.paper_id,
                              year: anchor.year,
                              doi: anchor.doi,
                              pageNumber: anchor.page_number,
                              exactQuote: anchor.exact_quote,
                              sourceScope: anchor.source_scope,
                              status: st === 'verified' ? 'fulltext' : st === 'abstract' ? 'abstract' : 'unverified',
                            })
                          }
                          className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px] transition hover:bg-[var(--dl-hover)] max-w-full"
                          style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' }}
                        >
                          <BookOpen className="h-3 w-3 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                          <span className="truncate max-w-[260px] font-medium" style={{ color: 'var(--dl-text)' }}>
                            {anchor.title || anchor.paper_id}
                          </span>
                          {anchor.year && (
                            <span className="text-[11.5px] dl-tabular shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                              {anchor.year}
                            </span>
                          )}
                          {renderAnchorBadge(anchor)}
                        </button>
                      );
                    })}
                  </div>
                )}

                {/* 4. Falsification Threshold Strip (always visible in summary mode) */}
                {h.falsification_test?.falsification_threshold && (
                  <div
                    className="rounded-md px-2.5 py-1.5 text-[12px] leading-5 dl-status-warn border"
                    data-testid={`hypothesis-threshold-${h.id}`}
                  >
                    <span className="font-medium mr-1">证伪阈值：</span>
                    {h.falsification_test.falsification_threshold}
                  </div>
                )}

                {/* 5. Collapsed 1-Line Summary for Feasibility + MVP Experiment (+ Precedent details) */}
                <div className="pt-2 border-t space-y-2.5" style={{ borderColor: 'var(--dl-border-soft)' }}>
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                    <div
                      className="flex flex-wrap items-center gap-x-3 gap-y-1 min-w-0 flex-1"
                      style={{ color: 'var(--dl-text-secondary)' }}
                    >
                      <span>
                        <span style={{ color: 'var(--dl-text-muted)' }}>实现难度：</span>
                        {difficulty}
                      </span>
                      <span>
                        <span style={{ color: 'var(--dl-text-muted)' }}>资源开销：</span>
                        {resourceCost}
                      </span>
                      {timeline && (
                        <span>
                          <span style={{ color: 'var(--dl-text-muted)' }}>MVP 周期：</span>
                          {timeline}
                        </span>
                      )}
                      {controlGroups.length > 0 && (
                        <span className="dl-tabular">
                          <span style={{ color: 'var(--dl-text-muted)' }}>对照组：</span>
                          {controlGroups.length} 组
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      data-testid={`hypothesis-toggle-detail-${h.id}`}
                      onClick={() => setExpandedDetailIds((prev) => ({ ...prev, [h.id]: !prev[h.id] }))}
                      className="dl-btn dl-btn-ghost dl-btn-sm shrink-0"
                    >
                      {detailOpen ? (
                        <>
                          收起可行性与实验设计 <ChevronUp className="h-3.5 w-3.5" />
                        </>
                      ) : (
                        <>
                          展开可行性与 MVP 设计 <ChevronDown className="h-3.5 w-3.5" />
                        </>
                      )}
                    </button>
                  </div>

                  {/* Expanded Full Details (Mechanism + Feasibility + MVP + Precedent Table + Reviews) */}
                  {detailOpen && (
                    <div
                      data-testid={`hypothesis-detail-expanded-${h.id}`}
                      className="pt-2.5 border-t space-y-3 text-[12.5px] dl-fade-up"
                      style={{ borderColor: 'var(--dl-border-soft)' }}
                    >
                      {h.mechanism_rationale && (
                        <div className="space-y-0.5">
                          <div className="text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                            机理与理论依据
                          </div>
                          <p className="leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                            {h.mechanism_rationale}
                          </p>
                        </div>
                      )}

                      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 pt-1">
                        {/* Feasibility */}
                        <div className="space-y-2">
                          <div className="text-[12px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                            现实可行性硬约束
                          </div>
                          {requiredData.length > 0 && (
                            <div className="space-y-1">
                              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                所需表征 / 数据
                              </div>
                              <div className="flex flex-wrap gap-1">
                                {requiredData.map((item) => (
                                  <span
                                    key={item}
                                    className="rounded px-1.5 py-0.5 text-[11.5px]"
                                    style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                                  >
                                    {item}
                                  </span>
                                ))}
                              </div>
                            </div>
                          )}
                          {failureModes.length > 0 && (
                            <div className="space-y-0.5">
                              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                主要失效风险
                              </div>
                              <ul
                                className="list-disc pl-4 space-y-0.5 text-[12px] leading-5"
                                style={{ color: 'var(--dl-text-secondary)' }}
                              >
                                {failureModes.map((fm, fIdx) => (
                                  <li key={fIdx}>{fm}</li>
                                ))}
                              </ul>
                            </div>
                          )}
                          {h.feasibility?.mitigation_plan && (
                            <div className="text-[12px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                              <span className="font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                                缓解方案：
                              </span>
                              {h.feasibility.mitigation_plan}
                            </div>
                          )}
                        </div>

                        {/* MVP Experiment */}
                        <div className="space-y-2">
                          <div className="text-[12px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                            最小可证伪对照实验（MVP）
                          </div>
                          <p className="text-[12px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                            {h.falsification_test?.mvp_experiment || '待补充最小验证实验设计。'}
                          </p>
                          {controlGroups.length > 0 && (
                            <div className="space-y-1">
                              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                对照组设置
                              </div>
                              <div className="flex flex-wrap gap-1">
                                {controlGroups.map((cg) => (
                                  <span
                                    key={cg}
                                    className="rounded px-1.5 py-0.5 text-[11.5px]"
                                    style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                                  >
                                    {cg}
                                  </span>
                                ))}
                              </div>
                            </div>
                          )}
                          {quantMetrics.length > 0 && (
                            <div className="space-y-1">
                              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                定量观测指标
                              </div>
                              <div className="flex flex-wrap gap-1">
                                {quantMetrics.map((qm) => (
                                  <span
                                    key={qm}
                                    className="rounded px-1.5 py-0.5 text-[11.5px] dl-tabular"
                                    style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                                  >
                                    {qm}
                                  </span>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                      </div>

                      {/* Precedent check detail inside expanded view */}
                      {prec && (
                        <div className="pt-2 border-t space-y-2" style={{ borderColor: 'var(--dl-border-soft)' }}>
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="text-[12px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                              反查新先驱对照详情
                            </span>
                            {prec.precedents?.length > 0 && (
                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedPrecedentIds((prev) => ({ ...prev, [h.id]: !prev[h.id] }))
                                }
                                className="dl-btn dl-btn-ghost dl-btn-sm"
                              >
                                {precExpanded ? '收起对照表' : `展开对照表 (${prec.precedents.length})`}
                              </button>
                            )}
                          </div>
                          {formatSummaryText(prec.summary) && (
                            <p className="text-[12px] leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                              {formatSummaryText(prec.summary)}
                            </p>
                          )}
                          {precExpanded && renderPrecedentTable(prec.precedents || [], onOpenSource, true)}
                        </div>
                      )}

                      {evidence.length > 0 && (
                        <section className="pt-2 border-t space-y-2" style={{ borderColor: 'var(--dl-border-soft)' }}>
                          <h4 className="font-medium text-[13px]">实验证据回写</h4>
                          {evidence.map((record, index) => (
                            <div key={index} className="space-y-1 text-[12.5px] break-words">
                              <Badge variant={STATUS_META[record.verdict].variant}>{STATUS_META[record.verdict].label}</Badge>
                              <p>{record.summary}</p>
                              <dl className="flex flex-wrap gap-x-4 gap-y-1 dl-tabular">
                                {Object.entries(record.metrics || {}).map(([key, value]) => (
                                  <div key={key} className="flex gap-2 min-w-0">
                                    <dt style={{ color: 'var(--dl-text-muted)' }}>{key}</dt>
                                    <dd className="min-w-0">{typeof value === 'string' ? value : JSON.stringify(value)}</dd>
                                  </div>
                                ))}
                              </dl>
                            </div>
                          ))}
                        </section>
                      )}

                      {/* Latest Pairwise Review History */}
                      {reviews.length > 0 && (
                        <div className="pt-2 border-t space-y-1.5" style={{ borderColor: 'var(--dl-border-soft)' }}>
                          {reviews.slice(-1).map((rec: PairwiseReviewRecord, rIdx) => {
                            const revs = normalizeRevisionSuggestions(
                              rec.revision_suggestion || rec.revision_suggestions,
                              hypothesesById,
                            );
                            const reviewMode = rec.review_mode || rec.mode;
                            const isMulti = reviewMode === 'multi_model_pairwise';
                            return (
                              <div key={`${rec.id || rIdx}`} className="space-y-1 text-[12px]">
                                <div className="flex flex-wrap items-center gap-2">
                                  <Scale className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                                  <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                                    最近成对审稿评述
                                  </span>
                                  <Badge size="sm" variant={isMulti ? 'ok' : 'warn'}>
                                    {isMulti ? '多模型成对辩论' : '单模型审稿'}
                                  </Badge>
                                </div>
                                {(rec.rationale || rec.winner_reason) && (
                                  <p className="leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                                    {rec.rationale || rec.winner_reason}
                                  </p>
                                )}
                                {revs.length > 0 && (
                                  <p className="leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                                    <span className="font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                                      修订建议：
                                    </span>
                                    {revs.join('；')}
                                  </p>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* 6. Card Footer Actions */}
                <div
                  className="pt-2 border-t flex flex-wrap items-center justify-between gap-2"
                  style={{ borderColor: 'var(--dl-border-soft)' }}
                >
                  <div className="flex flex-wrap items-center gap-1">
                    <button
                      type="button"
                      disabled={updatingStatusId === h.id}
                      onClick={() => void handleStatusChange(h, 'draft')}
                      className={`dl-btn dl-btn-sm ${h.status === 'draft' ? 'dl-btn-secondary' : 'dl-btn-ghost'}`}
                    >
                      待核验
                    </button>
                    <button
                      type="button"
                      disabled={updatingStatusId === h.id}
                      onClick={() => void handleStatusChange(h, 'selected')}
                      className={`dl-btn dl-btn-sm ${h.status === 'selected' ? 'dl-btn-secondary' : 'dl-btn-ghost'}`}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      已锁定主攻
                    </button>
                    <button
                      type="button"
                      disabled={updatingStatusId === h.id}
                      onClick={() => void handleStatusChange(h, 'rejected')}
                      className={`dl-btn dl-btn-sm ${h.status === 'rejected' ? 'dl-btn-secondary' : 'dl-btn-ghost'}`}
                    >
                      <XCircle className="h-3.5 w-3.5" />
                      淘汰
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      data-testid={`hypothesis-recheck-${h.id}`}
                      disabled={recheckingId === h.id}
                      onClick={() => void handleRecheckHypothesis(h)}
                      className="dl-btn dl-btn-outline dl-btn-sm"
                    >
                      {recheckingId === h.id ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <RefreshCw className="h-3 w-3" />
                      )}
                      {prec ? '重新反查新' : '立即反查新'}
                    </button>

                    {onStartConversationWithPrompt && (
                      <button
                        type="button"
                        data-testid={`hypothesis-handoff-${h.id}`}
                        disabled={handoffLoadingId === h.id}
                        onClick={() => void handleHandoff(h)}
                        className="dl-btn dl-btn-primary dl-btn-sm"
                      >
                        {handoffLoadingId === h.id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <MessageSquare className="h-3.5 w-3.5" />
                        )}
                        带入研究对话开展实验设计
                      </button>
                    )}

                    {deleting ? (
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          data-testid={`hypothesis-confirm-delete-${h.id}`}
                          onClick={() => void handleConfirmDelete(h)}
                          className="dl-btn dl-btn-danger-ghost dl-btn-sm"
                        >
                          确认删除
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId('')}
                          className="dl-btn dl-btn-ghost dl-btn-sm"
                        >
                          取消
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        data-testid={`hypothesis-delete-${h.id}`}
                        aria-label={`删除假说 ${h.title}`}
                        onClick={() => setConfirmDeleteId(h.id)}
                        className="p-1.5 rounded hover:bg-[var(--dl-hover)]"
                        style={{ color: 'var(--dl-text-muted)' }}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
