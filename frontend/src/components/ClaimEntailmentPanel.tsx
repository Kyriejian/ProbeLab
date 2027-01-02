import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileWarning,
  Loader2,
  Lock,
  ScanSearch,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import {
  apiResearchR5,
  type CiteKeyResolutionEntry,
  type ClaimAuditItem,
  type ClaimEntailmentReport,
  type ClaimMismatchDetail,
  type ClaimVerdict,
} from '../apiResearchR5';
import { Badge, type BadgeVariant } from './ui/Badge';
import { StatusBanner } from './ui/StatusBanner';
import { ToggleSwitch } from './ui/ToggleSwitch';

export interface ClaimEntailmentPanelProps {
  paperId: string;
  initialReport?: ClaimEntailmentReport | null;
  onJumpToLine?: (lineNo: number) => void;
  onOpenPaperChunk?: (
    paperId: string,
    pageNumber?: number | null,
    quote?: string,
    chunkId?: string,
  ) => void;
  className?: string;
}

type FilterKey =
  | 'all'
  | 'contradicted'
  | 'partial'
  | 'unverified'
  | 'supported';

function resolveClaimVerificationMode(
  claim: ClaimAuditItem,
  reportMode?: string,
): 'llm_verified' | 'rule_based' {
  const claimMode = String(
    (claim as ClaimAuditItem & { verification_mode?: string }).verification_mode || '',
  )
    .trim()
    .toLowerCase();
  if (claimMode === 'llm_verified' || claimMode === 'hybrid_llm') {
    return 'llm_verified';
  }
  if (claimMode === 'rule_based' || claimMode === 'deterministic_local' || claimMode === 'offline_rule') {
    return 'rule_based';
  }
  return reportMode === 'hybrid_llm' ? 'llm_verified' : 'rule_based';
}

const VERDICT_META: Record<
  ClaimVerdict,
  { label: string; variant: BadgeVariant; borderColor: string }
> = {
  supported: {
    label: '规则一致（未发现冲突，非语义证实）',
    variant: 'neutral',
    borderColor: 'var(--dl-border-strong)',
  },
  partial: {
    label: '部分支持',
    variant: 'warn',
    borderColor: 'var(--dl-status-warn)',
  },
  contradicted: {
    label: '与原文矛盾',
    variant: 'err',
    borderColor: 'var(--dl-status-err)',
  },
  unverified_no_fulltext: {
    label: '缺全文待补',
    variant: 'neutral',
    borderColor: 'var(--dl-border-strong)',
  },
  missing_bib_entry: {
    label: '缺 BibTeX',
    variant: 'neutral',
    borderColor: 'var(--dl-border-strong)',
  },
};

const RESOLUTION_STATUS_LABELS: Record<string, { label: string; variant: BadgeVariant }> = {
  mapped_with_fulltext: { label: '已关联全文', variant: 'ok' },
  mapped_abstract_only: { label: '仅摘要', variant: 'warn' },
  unmapped_in_library: { label: '库中未匹配', variant: 'neutral' },
  missing_bib_entry: { label: '缺 BibTeX', variant: 'err' },
};

const MATCH_METHOD_LABELS: Record<string, string> = {
  doi: 'DOI 精确匹配',
  title_similarity: '标题相似度',
  first_author_year: '第一作者 + 年份',
};

function formatMismatchDetail(mm: ClaimMismatchDetail): string {
  switch (mm.type) {
    case 'numeric_conflict':
      return `数值冲突（${mm.dimension || '数值'}）：声明 ${mm.claim_value ?? '—'} ≠ 原文 ${mm.evidence_value ?? '—'}${mm.bib_key ? ` [${mm.bib_key}${mm.page_number ? ` p.${mm.page_number}` : ''}]` : ''}`;
    case 'polarity_conflict':
      return `极性/方向反转：声明偏 ${mm.claim_polarity ?? '—'}${mm.claim_cue ? `（“${mm.claim_cue}”）` : ''}，原文偏 ${mm.evidence_polarity ?? '—'}${mm.evidence_cue ? `（“${mm.evidence_cue}”）` : ''}${mm.bib_key ? ` [${mm.bib_key}${mm.page_number ? ` p.${mm.page_number}` : ''}]` : ''}`;
    case 'unmatched_numeric':
      return `量化值未在召回原句中直接命中：${mm.claim_value ?? '—'}`;
    case 'missing_bib_entry':
      return `references.bib 缺失条目：${mm.bib_key ?? '—'}`;
    case 'missing_fulltext':
      return `项目文献库缺少全文 PDF 分块：${mm.bib_key ?? '—'}`;
    case 'no_matching_evidence':
      return `所引文献全文中未找到匹配证据句：${mm.bib_key ?? '—'}`;
    case 'guard_override':
      return mm.reason === 'selected_quote_lacks_numeric_support'
        ? '确定性数值护栏拦截：模型所选原句缺乏数值支撑，已保留本地核查结果。'
        : `确定性冲突护栏拦截：已拒绝模型将明确冲突降级为「${mm.llm_verdict ?? '—'}」。`;
    default:
      return mm.reason || mm.type;
  }
}

export const ClaimEntailmentPanel: React.FC<ClaimEntailmentPanelProps> = ({
  paperId,
  initialReport = null,
  onJumpToLine,
  onOpenPaperChunk,
  className = '',
}) => {
  const [report, setReport] = useState<ClaimEntailmentReport | null>(initialReport);
  const [useLlm, setUseLlm] = useState(false);
  const [isAuditing, setIsAuditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterKey>('all');
  const [resolutionOpen, setResolutionOpen] = useState(false);

  useEffect(() => {
    setReport(initialReport ?? null);
  }, [initialReport, paperId]);

  const handleAudit = useCallback(async () => {
    if (!paperId) {
      setError('缺少有效稿件 ID，无法发起核查。');
      return;
    }
    setError(null);
    setIsAuditing(true);
    try {
      const res = await apiResearchR5.auditPaperCitations(paperId, { use_llm: useLlm });
      setReport(res);
      setFilter('all');
    } catch (err) {
      setError(err instanceof Error ? err.message : '引文事实验证失败，请稍后重试。');
    } finally {
      setIsAuditing(false);
    }
  }, [paperId, useLlm]);

  const summary = report?.summary;
  const allClaims = useMemo<ClaimAuditItem[]>(
    () => (Array.isArray(report?.claims) ? report.claims : []),
    [report],
  );
  const keyResolutionEntries = useMemo<CiteKeyResolutionEntry[]>(
    () => (report?.key_resolution ? Object.values(report.key_resolution) : []),
    [report],
  );

  const counts = useMemo(() => {
    const supported = summary?.supported ?? allClaims.filter((c) => c.verdict === 'supported').length;
    const partial = summary?.partial ?? allClaims.filter((c) => c.verdict === 'partial').length;
    const contradicted =
      summary?.contradicted ?? allClaims.filter((c) => c.verdict === 'contradicted').length;
    const unverifiedNoFulltext =
      summary?.unverified_no_fulltext ??
      allClaims.filter((c) => c.verdict === 'unverified_no_fulltext').length;
    const missingBib =
      summary?.missing_bib_entry ??
      allClaims.filter((c) => c.verdict === 'missing_bib_entry').length;
    const total = summary?.total_claims ?? allClaims.length;
    const score =
      typeof summary?.entailment_score === 'number'
        ? summary.entailment_score
        : total > 0
          ? (supported + 0.5 * partial) / total
          : 0;
    return { supported, partial, contradicted, unverifiedNoFulltext, missingBib, total, score };
  }, [allClaims, summary]);

  const filteredClaims = useMemo(() => {
    switch (filter) {
      case 'contradicted':
        return allClaims.filter((c) => c.verdict === 'contradicted');
      case 'partial':
        return allClaims.filter((c) => c.verdict === 'partial');
      case 'unverified':
        return allClaims.filter(
          (c) =>
            c.verdict === 'unverified_no_fulltext' || c.verdict === 'missing_bib_entry',
        );
      case 'supported':
        return allClaims.filter((c) => c.verdict === 'supported');
      default:
        return allClaims;
    }
  }, [allClaims, filter]);

  const isHybridReport = report?.mode === 'hybrid_llm' && !report?.privacy_blocked_llm;
  const supportedLabelShort = isHybridReport ? '语义核验支持' : '规则一致（未发现冲突）';

  const filterChips: Array<{ key: FilterKey; label: string; count: number }> = [
    { key: 'all', label: '全部', count: counts.total },
    { key: 'contradicted', label: '仅看矛盾', count: counts.contradicted },
    { key: 'partial', label: '部分支持', count: counts.partial },
    {
      key: 'unverified',
      label: '缺全文',
      count: counts.unverifiedNoFulltext + counts.missingBib,
    },
    { key: 'supported', label: supportedLabelShort, count: counts.supported },
  ];

  return (
    <section
      className={`flex flex-col gap-3.5 rounded-xl border p-4 ${className}`}
      style={{
        backgroundColor: 'var(--dl-bg)',
        borderColor: 'var(--dl-border)',
        color: 'var(--dl-text)',
      }}
    >
      {/* Compact Top Toolbar */}
      <div
        className="flex flex-wrap items-center justify-between gap-2.5 pb-3 border-b"
        style={{ borderColor: 'var(--dl-border-soft)' }}
      >
        <div className="flex items-center gap-2 min-w-0">
          <div
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border"
            style={{
              backgroundColor: 'var(--dl-subtle)',
              borderColor: 'var(--dl-border)',
              color: 'var(--dl-text)',
            }}
          >
            <ScanSearch className="h-3.5 w-3.5" />
          </div>
          <div className="min-w-0">
            <h3 className="text-[13.5px] font-semibold leading-tight truncate">
              句级引文事实验证
            </h3>
            <p className="text-[12px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
              核对正文每句 <span className="font-mono">\cite&#123;&#125;</span> 与所引文献全文证据，检测数值与极性冲突
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <ToggleSwitch
            checked={useLlm}
            onChange={setUseLlm}
            label={
              <span className="inline-flex items-center gap-1 text-[12px]">
                <Lock className="h-3 w-3" style={{ color: 'var(--dl-text-muted)' }} />
                <span>模型 NLI 辅助</span>
              </span>
            }
          />
          <button
            type="button"
            disabled={isAuditing || !paperId}
            onClick={() => void handleAudit()}
            className="dl-interactive inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[12.5px] font-medium cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed whitespace-nowrap"
            style={{
              backgroundColor: 'var(--dl-accent)',
              color: 'var(--dl-accent-fg)',
            }}
          >
            {isAuditing ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <ScanSearch className="h-3.5 w-3.5" />
            )}
            <span>{isAuditing ? '正在逐句核查…' : '立即核查全部 \\cite{}'}</span>
          </button>
        </div>
      </div>

      {error && (
        <StatusBanner variant="error" title="核查失败">
          {error}
        </StatusBanner>
      )}

      {!report && !isAuditing && !error && (
        <div
          className="flex flex-col items-center justify-center gap-1.5 rounded-lg border border-dashed px-4 py-8 text-center"
          style={{
            backgroundColor: 'var(--dl-subtle)',
            borderColor: 'var(--dl-border)',
          }}
        >
          <BookOpen className="h-5 w-5" style={{ color: 'var(--dl-text-muted)' }} />
          <div className="text-[12.5px] font-medium">尚未运行句级引文事实验证</div>
          <div className="text-[12px] max-w-md" style={{ color: 'var(--dl-text-muted)' }}>
            默认采用纯本地离线确定性核查（零外发）。开启「模型 NLI 辅助」后仍受系统{' '}
            <span className="font-mono">local_only</span> 隐私策略保护。
          </div>
        </div>
      )}

      {report && (
        <>
          {/* Summary Stats Strip */}
          <div
            className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border px-3 py-2.5"
            style={{
              backgroundColor: 'var(--dl-card)',
              borderColor: 'var(--dl-border)',
            }}
          >
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant={isHybridReport ? 'ok' : 'neutral'} dot mono>
                {supportedLabelShort} {counts.supported}
              </Badge>
              <Badge variant="warn" dot mono>
                部分支持 {counts.partial}
              </Badge>
              <Badge variant="err" dot mono>
                与原文矛盾 {counts.contradicted}
              </Badge>
              <Badge variant="neutral" dot mono>
                缺全文待补 {counts.unverifiedNoFulltext}
              </Badge>
              <Badge variant="neutral" mono>
                缺 BibTeX {counts.missingBib}
              </Badge>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span
                className="text-[12px] dl-tabular"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                句级支持率{' '}
                <strong
                  className="font-mono font-semibold text-[13px]"
                  style={{ color: 'var(--dl-text)' }}
                >
                  {(counts.score * 100).toFixed(1)}%
                </strong>
              </span>
              {report.privacy_blocked_llm ? (
                <Badge variant="info" icon={<Lock className="h-3 w-3" />}>
                  已按本地隐私策略仅用确定性核查
                </Badge>
              ) : (
                <Badge variant="neutral" icon={<ShieldCheck className="h-3 w-3" />}>
                  {report.mode === 'hybrid_llm' ? '确定性 + 模型混合核查' : '纯本地确定性核查'}
                </Badge>
              )}
            </div>
          </div>

          {/* Status Filter Chips */}
          <div className="flex flex-wrap items-center gap-1.5">
            {filterChips.map((chip) => {
              const active = filter === chip.key;
              return (
                <button
                  key={chip.key}
                  type="button"
                  onClick={() => setFilter(chip.key)}
                  className="dl-interactive inline-flex items-center gap-1.5 rounded-[6px] border px-2.5 py-1 text-[12px] font-medium cursor-pointer"
                  style={{
                    backgroundColor: active ? 'var(--dl-accent)' : 'var(--dl-subtle)',
                    borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                    color: active ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                  }}
                >
                  <span>{chip.label}</span>
                  <span
                    className="font-mono text-[11.5px] dl-tabular opacity-85"
                  >
                    {chip.count}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Claim-by-Claim Evidence Audit List */}
          {filteredClaims.length === 0 ? (
            <div
              className="rounded-lg border px-4 py-6 text-center text-[12.5px]"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border-soft)',
                color: 'var(--dl-text-muted)',
              }}
            >
              {allClaims.length === 0
                ? '稿件正文中未检测到任何 \\cite{} 引用句。'
                : '当前筛选条件下没有匹配的引文声明句。'}
            </div>
          ) : (
            <div className="flex flex-col gap-2.5">
              {filteredClaims.map((claim, idx) => {
                const vMode = resolveClaimVerificationMode(claim, report?.mode);
                const isLlmVerified = vMode === 'llm_verified' && !report?.privacy_blocked_llm;
                const baseMeta = VERDICT_META[claim.verdict] ?? {
                  label: claim.verdict,
                  variant: 'neutral' as BadgeVariant,
                  borderColor: 'var(--dl-border-strong)',
                };
                const vMeta =
                  claim.verdict === 'supported'
                    ? isLlmVerified
                      ? {
                          label: '语义核验支持',
                          variant: 'ok' as BadgeVariant,
                          borderColor: 'var(--dl-status-ok)',
                        }
                      : {
                          label: '规则一致（未发现冲突，非语义证实）',
                          variant: 'neutral' as BadgeVariant,
                          borderColor: 'var(--dl-border-strong)',
                        }
                    : baseMeta;
                const isContradicted = claim.verdict === 'contradicted';
                const hasMismatchDetails =
                  Array.isArray(claim.mismatch_details) && claim.mismatch_details.length > 0;
                const evidenceList = Array.isArray(claim.evidence) ? claim.evidence : [];

                return (
                  <article
                    key={`${claim.line_no}-${idx}`}
                    className="flex flex-col gap-2 rounded-lg border p-3"
                    style={{
                      backgroundColor: 'var(--dl-card)',
                      borderColor: isContradicted ? 'var(--dl-status-err-border)' : 'var(--dl-border)',
                    }}
                  >
                    {/* Claim Header */}
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                        <Badge variant="neutral" mono>
                          L{claim.line_no}
                        </Badge>
                        {claim.cite_keys.map((key) => (
                          <Badge key={key} variant="accent" mono>
                            \cite&#123;{key}&#125;
                          </Badge>
                        ))}
                        <Badge
                          variant={vMeta.variant}
                          icon={
                            claim.verdict === 'supported' ? (
                              isLlmVerified ? (
                                <CheckCircle2 className="h-3 w-3" />
                              ) : (
                                <ShieldCheck className="h-3 w-3" />
                              )
                            ) : claim.verdict === 'contradicted' ? (
                              <XCircle className="h-3 w-3" />
                            ) : claim.verdict === 'partial' ? (
                              <AlertTriangle className="h-3 w-3" />
                            ) : (
                              <FileWarning className="h-3 w-3" />
                            )
                          }
                        >
                          {vMeta.label}
                        </Badge>
                        <Badge variant={isLlmVerified ? 'info' : 'neutral'} size="sm">
                          {isLlmVerified ? '语义核验' : '离线规则模式'}
                        </Badge>
                        <span
                          className="font-mono text-[11.5px] dl-tabular"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          置信度 {Math.round((claim.confidence ?? 0) * 100)}%
                        </span>
                      </div>

                      {onJumpToLine && (
                        <button
                          type="button"
                          onClick={() => onJumpToLine(claim.line_no)}
                          className="dl-interactive inline-flex items-center gap-1 rounded-[5px] border px-2 py-0.5 font-mono text-[11.5px] font-medium cursor-pointer shrink-0"
                          style={{
                            backgroundColor: 'var(--dl-bg)',
                            borderColor: 'var(--dl-border)',
                            color: 'var(--dl-text)',
                          }}
                        >
                          <span>定位 L{claim.line_no} →</span>
                        </button>
                      )}
                    </div>

                    {/* Clean Claim Text & Rationale */}
                    <div className="text-[13px] leading-relaxed font-medium">
                      {claim.claim_text}
                    </div>
                    {claim.rationale && (
                      <div
                        className="text-[12px] leading-relaxed"
                        style={{ color: 'var(--dl-text-secondary)' }}
                      >
                        {claim.rationale}
                      </div>
                    )}

                    {/* Mismatch / Contradiction Left-Border Strip */}
                    {(isContradicted || hasMismatchDetails) && (
                      <div
                        className="rounded-r-md border-l-2 px-3 py-2 flex flex-col gap-1 text-[12px] leading-relaxed"
                        style={{
                          borderLeftColor: isContradicted
                            ? 'var(--dl-status-err)'
                            : 'var(--dl-status-warn)',
                          backgroundColor: isContradicted
                            ? 'var(--dl-status-err-bg)'
                            : 'var(--dl-status-warn-bg)',
                          color: isContradicted
                            ? 'var(--dl-status-err)'
                            : 'var(--dl-status-warn)',
                        }}
                      >
                        {hasMismatchDetails ? (
                          claim.mismatch_details.map((mm, mIdx) => (
                            <div key={mIdx}>{formatMismatchDetail(mm)}</div>
                          ))
                        ) : (
                          <div>检测到与所引原文存在矛盾，请点击定位核对上下文。</div>
                        )}
                      </div>
                    )}

                    {/* Missing Fulltext Guidance */}
                    {claim.verdict === 'unverified_no_fulltext' && (
                      <div
                        className="rounded-md border px-2.5 py-2 text-[12px]"
                        style={{
                          backgroundColor: 'var(--dl-subtle)',
                          borderColor: 'var(--dl-border-soft)',
                          color: 'var(--dl-text-secondary)',
                        }}
                      >
                        请先在项目文献库上传该篇 PDF 以启用原文逐句核查。
                      </div>
                    )}

                    {/* Associated Literature Evidence Cards */}
                    {evidenceList.length > 0 && (
                      <div className="flex flex-col gap-1.5 pt-0.5">
                        {evidenceList.map((ev, eIdx) => {
                          const canOpen = Boolean(onOpenPaperChunk && ev.paper_id);
                          const isAbstract = ev.source_scope === 'abstract';
                          const chunkId = (ev as { chunk_id?: string }).chunk_id;
                          return (
                            <div
                              key={`${ev.paper_id}-${ev.page_number}-${eIdx}`}
                              onClick={
                                canOpen
                                  ? () =>
                                      onOpenPaperChunk?.(
                                        ev.paper_id,
                                        ev.page_number > 0 ? ev.page_number : null,
                                        ev.exact_quote,
                                        chunkId,
                                      )
                                  : undefined
                              }
                              role={canOpen ? 'button' : undefined}
                              tabIndex={canOpen ? 0 : undefined}
                              onKeyDown={
                                canOpen
                                  ? (e) => {
                                      if (e.key === 'Enter' || e.key === ' ') {
                                        e.preventDefault();
                                        onOpenPaperChunk?.(
                                          ev.paper_id,
                                          ev.page_number > 0 ? ev.page_number : null,
                                          ev.exact_quote,
                                          chunkId,
                                        );
                                      }
                                    }
                                  : undefined
                              }
                              className={`flex flex-col gap-1 rounded-md border px-2.5 py-2 text-[12px] ${
                                canOpen ? 'dl-interactive cursor-pointer' : ''
                              }`}
                              style={{
                                backgroundColor: 'var(--dl-bg)',
                                borderColor: 'var(--dl-border-soft)',
                              }}
                            >
                              <div className="flex flex-wrap items-center justify-between gap-1.5">
                                <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                                  <span className="font-medium truncate max-w-[360px]">
                                    {ev.title || ev.bib_key}
                                  </span>
                                  {ev.year ? (
                                    <span
                                      className="font-mono dl-tabular"
                                      style={{ color: 'var(--dl-text-muted)' }}
                                    >
                                      ({ev.year})
                                    </span>
                                  ) : null}
                                  {ev.page_number > 0 && (
                                    <Badge variant="neutral" mono>
                                      p.{ev.page_number}
                                    </Badge>
                                  )}
                                  <Badge variant={isAbstract ? 'warn' : 'info'}>
                                    {isAbstract ? '摘要片段' : '全文证据'}
                                  </Badge>
                                </div>
                                {canOpen && (
                                  <ArrowUpRight
                                    className="h-3.5 w-3.5 shrink-0"
                                    style={{ color: 'var(--dl-text-muted)' }}
                                  />
                                )}
                              </div>
                              <blockquote
                                className="m-0 pl-2.5 border-l text-[12px] leading-relaxed"
                                style={{
                                  borderLeftColor: 'var(--dl-border-strong)',
                                  color: 'var(--dl-text-secondary)',
                                }}
                              >
                                {ev.exact_quote}
                              </blockquote>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}

          {/* Collapsible BibTeX Key Resolution Audit */}
          {keyResolutionEntries.length > 0 && (
            <div
              className="rounded-lg border overflow-hidden"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <button
                type="button"
                onClick={() => setResolutionOpen((v) => !v)}
                className="dl-interactive w-full flex items-center justify-between gap-2 px-3 py-2 text-left text-[12px] font-medium cursor-pointer"
                style={{
                  backgroundColor: 'var(--dl-subtle)',
                  color: 'var(--dl-text-secondary)',
                }}
              >
                <span className="inline-flex items-center gap-1.5">
                  <span>引文键与项目文献库映射明细</span>
                  <Badge variant="neutral" mono>
                    {keyResolutionEntries.length}
                  </Badge>
                </span>
                {resolutionOpen ? (
                  <ChevronDown className="h-4 w-4 shrink-0" />
                ) : (
                  <ChevronRight className="h-4 w-4 shrink-0" />
                )}
              </button>
              {resolutionOpen && (
                <div className="overflow-x-auto border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                  <table className="w-full border-collapse text-left text-[12px]">
                    <thead>
                      <tr
                        className="border-b"
                        style={{
                          backgroundColor: 'var(--dl-card)',
                          borderColor: 'var(--dl-border-soft)',
                          color: 'var(--dl-text-muted)',
                        }}
                      >
                        <th className="py-1.5 px-3 font-medium">BibTeX Key</th>
                        <th className="py-1.5 px-2.5 font-medium">状态</th>
                        <th className="py-1.5 px-2.5 font-medium">匹配策略</th>
                        <th className="py-1.5 px-3 font-medium">关联文献</th>
                      </tr>
                    </thead>
                    <tbody>
                      {keyResolutionEntries.map((entry, idx) => {
                        const rMeta = RESOLUTION_STATUS_LABELS[entry.status] ?? {
                          label: entry.status,
                          variant: 'neutral' as BadgeVariant,
                        };
                        return (
                          <tr
                            key={entry.bib_key}
                            className={idx < keyResolutionEntries.length - 1 ? 'border-b' : ''}
                            style={{ borderColor: 'var(--dl-border-soft)' }}
                          >
                            <td className="py-1.5 px-3 font-mono font-medium whitespace-nowrap">
                              {entry.bib_key}
                            </td>
                            <td className="py-1.5 px-2.5 whitespace-nowrap">
                              <Badge variant={rMeta.variant}>{rMeta.label}</Badge>
                            </td>
                            <td
                              className="py-1.5 px-2.5 whitespace-nowrap"
                              style={{ color: 'var(--dl-text-secondary)' }}
                            >
                              {entry.match_method
                                ? `${MATCH_METHOD_LABELS[entry.match_method] ?? entry.match_method}${
                                    entry.match_score ? ` (${Math.round(entry.match_score * 100)}%)` : ''
                                  }`
                                : '—'}
                            </td>
                            <td
                              className="py-1.5 px-3 truncate max-w-[320px]"
                              style={{ color: 'var(--dl-text-secondary)' }}
                            >
                              {entry.title || '—'}
                              {entry.year ? ` (${entry.year})` : ''}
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
        </>
      )}
    </section>
  );
};
