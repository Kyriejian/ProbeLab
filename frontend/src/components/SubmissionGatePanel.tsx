import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  GitBranch,
  Image as ImageIcon,
  Loader2,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { runPaperQualityGate } from '../apiR8Integrity';
import { getPaperExportReadiness, probeR9Capabilities } from '../apiR9Science';
import type {
  PaperQualityGateReport,
  QualityGateCheckItem,
  QualityGateIssueItem,
} from '../types/r8Integrity';
import type {
  ExportFigureDpiCheck,
  ExportReadinessReport,
  R9Capabilities,
} from '../types/r9Science';
import { downloadTextFile } from '../utils/booktabsExport';
import { StaleLineageBadge } from './StaleLineageBadge';
import { Badge, type BadgeVariant } from './ui/Badge';
import { StatusBanner } from './ui/StatusBanner';

export interface SubmissionGatePanelProps {
  paperId: string;
  projectId?: string;
  onJumpToLine?: (lineNo: number) => void;
  onExportDocx?: () => void;
  exportZipUrl?: string;
  exportingDocx?: boolean;
  className?: string;
}

const STATUS_META: Record<
  string,
  { label: string; variant: BadgeVariant; icon: React.ReactNode; borderColor: string }
> = {
  pass: {
    label: 'PASS',
    variant: 'ok',
    icon: <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />,
    borderColor: 'var(--dl-status-ok-border)',
  },
  warn: {
    label: 'WARN',
    variant: 'warn',
    icon: <AlertTriangle className="h-3.5 w-3.5 shrink-0" />,
    borderColor: 'var(--dl-status-warn-border)',
  },
  block: {
    label: 'BLOCK',
    variant: 'err',
    icon: <XCircle className="h-3.5 w-3.5 shrink-0" />,
    borderColor: 'var(--dl-status-err-border)',
  },
  info: {
    label: 'INFO',
    variant: 'neutral',
    icon: <ShieldCheck className="h-3.5 w-3.5 shrink-0" />,
    borderColor: 'var(--dl-border)',
  },
};

function getMeta(status: string) {
  const key = String(status || '').toLowerCase();
  return STATUS_META[key] || STATUS_META.info;
}

function collectItemLines(item: QualityGateIssueItem): number[] {
  const lines: number[] = [];
  if (typeof item.line_no === 'number' && Number.isFinite(item.line_no)) {
    lines.push(item.line_no);
  }
  if (Array.isArray(item.lines)) {
    for (const ln of item.lines) {
      if (typeof ln === 'number' && Number.isFinite(ln)) lines.push(ln);
    }
  }
  return Array.from(new Set(lines)).sort((a, b) => a - b);
}

function describeIssueReason(item: QualityGateIssueItem): string {
  if (item.missing_fields && item.missing_fields.length > 0) {
    return `缺 ${item.missing_fields.join(' / ')}`;
  }
  if (item.reason === 'missing_in_bib') return '未收录于 references.bib';
  if (item.reason === 'missing_in_bib_and_library') return '未收录于 .bib 与项目文献库';
  if (item.reason === 'unmapped_in_project_papers') return '未匹配项目文献库';
  if (item.completeness) return `完整度 ${item.completeness}`;
  if (item.verification_invalidated) {
    return item.verification_invalidated_reason
      ? `核验已失效（${item.verification_invalidated_reason}）`
      : '核验已失效';
  }
  if (item.status === 'missing') return '未找到结晶记录';
  if (item.status) return `状态：${item.status}`;
  if (item.reason) return item.reason;
  return '';
}

function getDpiBadge(fig: ExportFigureDpiCheck): { variant: BadgeVariant; label: string } {
  if (fig.status === 'pass' || fig.status === 'vector_ok') {
    return {
      variant: 'ok',
      label: fig.is_vector ? 'PASS · 矢量' : `PASS · ${fig.effective_dpi ?? 300} DPI`,
    };
  }
  if (fig.status === 'low_dpi') {
    return {
      variant: 'warn',
      label: `WARN · ${fig.effective_dpi ?? fig.metadata_dpi ?? '低'} DPI`,
    };
  }
  return {
    variant: 'err',
    label: fig.status === 'missing' ? 'BLOCK · 缺图' : 'BLOCK · 无效',
  };
}

export const SubmissionGatePanel: React.FC<SubmissionGatePanelProps> = ({
  paperId,
  projectId,
  onJumpToLine,
  onExportDocx,
  exportZipUrl,
  exportingDocx = false,
  className = '',
}) => {
  const [report, setReport] = useState<PaperQualityGateReport | null>(null);
  const [available, setAvailable] = useState<boolean | null>(null);
  const [r9Caps, setR9Caps] = useState<R9Capabilities | null>(null);
  const [readiness, setReadiness] = useState<ExportReadinessReport | null>(null);
  const [readinessAvailable, setReadinessAvailable] = useState<boolean | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<'all' | 'block' | 'warn' | 'pass'>('all');
  const gateSeqRef = useRef(0);
  const gateAbortRef = useRef<AbortController | null>(null);

  const normalizedProjectId = useMemo(() => {
    const clean = String(projectId || '').trim();
    return clean && clean !== 'all' ? clean : 'default';
  }, [projectId]);

  const executeGate = useCallback(
    async (force = false) => {
      if (!paperId) return;
      gateAbortRef.current?.abort();
      const controller = new AbortController();
      gateAbortRef.current = controller;
      const seq = ++gateSeqRef.current;
      setError(null);
      setRunning(true);
      try {
        const caps = await probeR9Capabilities(force);
        if (controller.signal.aborted || gateSeqRef.current !== seq) return;
        setR9Caps(caps);

        const [qgRes, readinessRes] = await Promise.all([
          runPaperQualityGate(paperId, normalizedProjectId, {
            force,
            signal: controller.signal,
          }),
          caps.r9_export_gate
            ? getPaperExportReadiness(paperId, {
                projectId: normalizedProjectId,
                exportFormat: 'docx',
                signal: controller.signal,
                force,
              })
            : Promise.resolve<{ available: boolean; report: ExportReadinessReport | null; error?: string }>({
                available: false,
                report: null,
              }),
        ]);

        if (controller.signal.aborted || gateSeqRef.current !== seq) return;

        setAvailable(qgRes.available);
        setReadinessAvailable(readinessRes.available);
        if (readinessRes.report) {
          setReadiness(readinessRes.report);
        } else {
          setReadiness(null);
        }

        if (qgRes.report) {
          setReport(qgRes.report);
        } else if (qgRes.error || readinessRes.error) {
          setError(qgRes.error || readinessRes.error || null);
        }
      } finally {
        if (!controller.signal.aborted && gateSeqRef.current === seq) {
          setRunning(false);
        }
      }
    },
    [paperId, normalizedProjectId],
  );

  useEffect(() => {
    setReport(null);
    setReadiness(null);
    setError(null);
    setFilter('all');
    void executeGate(false);
    return () => {
      gateAbortRef.current?.abort();
      gateSeqRef.current += 1;
    };
  }, [executeGate]);

  const checks = useMemo<QualityGateCheckItem[]>(() => {
    if (readiness && Array.isArray(readiness.checks) && readiness.checks.length > 0) {
      const qgByCode = new Map((report?.checks || []).map((c) => [c.id, c]));
      return readiness.checks.map((c) => {
        const matched = qgByCode.get(c.code);
        return {
          id: c.code,
          category: c.category,
          label: c.title,
          status: c.severity,
          detail: c.detail,
          suggestion: matched?.suggestion,
          count: Array.isArray(c.items) ? c.items.length : matched?.count,
          line_numbers: matched?.line_numbers,
          items: matched?.items,
          blocking: c.severity === 'block',
        };
      });
    }
    return Array.isArray(report?.checks) ? report.checks : [];
  }, [readiness, report]);

  const displaySummary = useMemo(() => {
    if (readiness?.summary) {
      return {
        total: checks.length,
        pass: readiness.summary.passed,
        warn: readiness.summary.warnings,
        block: readiness.summary.blockers,
      };
    }
    return report?.summary ?? { total: 0, pass: 0, warn: 0, block: 0 };
  }, [readiness, report, checks.length]);

  const effectiveOverallStatus = useMemo(() => {
    if (readiness?.verdict) return readiness.verdict;
    return report?.overall_status || 'info';
  }, [readiness, report]);

  const filteredChecks = useMemo(() => {
    if (filter === 'all') return checks;
    return checks.filter((c) => String(c.status || '').toLowerCase() === filter);
  }, [checks, filter]);

  const overallMeta = report || readiness ? getMeta(effectiveOverallStatus) : null;

  return (
    <section
      data-testid="submission-gate-panel"
      className={`flex flex-col gap-3 rounded-xl border p-4 ${className}`}
      style={{
        backgroundColor: 'var(--dl-bg)',
        borderColor: 'var(--dl-border)',
        color: 'var(--dl-text)',
      }}
    >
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
            <ShieldCheck className="h-3.5 w-3.5" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-[13.5px] font-semibold leading-tight">
                投稿与导出前就绪闸门
              </h3>
              <Badge variant="neutral" size="sm">
                零 LLM 本地检查
              </Badge>
              {r9Caps !== null && (
                <span data-testid="export-gate-omml-status" className="inline-flex">
                  <Badge
                    variant={r9Caps.r9_omml_docx ? 'ok' : 'neutral'}
                    size="sm"
                  >
                    {r9Caps.r9_omml_docx
                      ? 'Word (.docx) 已启用原生可编辑公式 (OMML)'
                      : 'Word (.docx) OMML 公式未声明'}
                  </Badge>
                </span>
              )}
              {(report || readiness) && overallMeta && (
                <Badge variant={overallMeta.variant} size="sm" mono>
                  {overallMeta.label}
                </Badge>
              )}
            </div>
            <p className="text-[12px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
              核对 300-DPI 图件物理分辨率、关联血缘时效、引用完整性与 OMML 公式支持；结果仅作风险提示，不影响本地导出权。
            </p>
          </div>
        </div>

        <button
          type="button"
          disabled={running || !paperId}
          onClick={() => void executeGate(available === false ? true : false)}
          className="dl-interactive inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-[12.5px] font-medium cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed whitespace-nowrap"
          style={{
            backgroundColor: 'var(--dl-card)',
            borderColor: 'var(--dl-border)',
            color: 'var(--dl-text)',
          }}
        >
          {running ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <RefreshCw className="h-3.5 w-3.5" />
          )}
          <span>{running ? '质检中…' : '重新运行质检'}</span>
        </button>
      </div>

      {error && (
        <StatusBanner variant="error" title="质检运行提示">
          {error}
        </StatusBanner>
      )}

      {available === false && !report && !running && (
        <div
          className="rounded-lg border border-dashed px-3.5 py-4 text-[12px] leading-relaxed"
          style={{
            backgroundColor: 'var(--dl-subtle)',
            borderColor: 'var(--dl-border)',
            color: 'var(--dl-text-secondary)',
          }}
        >
          当前后端尚未启用自动质检闸门接口（<span className="font-mono">POST /api/papers/&#123;id&#125;/quality-gate</span>）。待服务端就绪后点击「重新运行质检」即可获取 PASS / WARN / BLOCK 检查项；您仍可正常编译和本地导出稿件。
        </div>
      )}

      {(report || readiness) && (
        <>
          <div
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2"
            style={{
              backgroundColor: 'var(--dl-card)',
              borderColor: 'var(--dl-border)',
            }}
          >
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { key: 'all', label: `全部 ${displaySummary.total}`, variant: 'neutral' },
                  { key: 'block', label: `BLOCK ${displaySummary.block}`, variant: 'err' },
                  { key: 'warn', label: `WARN ${displaySummary.warn}`, variant: 'warn' },
                  { key: 'pass', label: `PASS ${displaySummary.pass}`, variant: 'ok' },
                ] as const
              ).map((chip) => {
                const active = filter === chip.key;
                return (
                  <button
                    key={chip.key}
                    type="button"
                    onClick={() => setFilter(chip.key)}
                    className="dl-interactive inline-flex items-center rounded-[6px] border px-2 py-0.5 text-[12px] font-mono dl-tabular cursor-pointer"
                    style={{
                      backgroundColor: active ? 'var(--dl-accent)' : 'var(--dl-subtle)',
                      borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                      color: active ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                    }}
                  >
                    {chip.label}
                  </button>
                );
              })}
            </div>

            <div className="flex flex-wrap items-center gap-2 text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
              {typeof report?.score === 'number' && (
                <span className="font-mono dl-tabular">
                  评分 {Math.round(report.score)}
                </span>
              )}
              <span>
                {displaySummary.block > 0
                  ? '存在阻断级提醒，建议处理后再导出（仍允许本地导出）'
                  : displaySummary.warn > 0
                    ? '存在警告项，请人工复核'
                    : '未发现导出阻断项'}
              </span>
            </div>
          </div>

          {/* Round 9 Pre-Export 300-DPI Figure Audit Table */}
          {readiness ? (
            <div
              data-testid="export-gate-dpi-section"
              className="rounded-lg border overflow-hidden"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <div
                className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b text-[12px]"
                style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-soft)' }}
              >
                <div className="flex items-center gap-1.5 font-medium" style={{ color: 'var(--dl-text)' }}>
                  <ImageIcon className="h-3.5 w-3.5 shrink-0" />
                  <span>图件物理尺寸与 300-DPI 实测核验</span>
                  <Badge variant="neutral" size="sm" mono>
                    {readiness.figure_dpi_checks.length} 图
                  </Badge>
                </div>
                <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  单栏 85 mm / 双栏 170 mm 实际印刷版宽核验
                </span>
              </div>
              {readiness.figure_dpi_checks.length === 0 ? (
                <div className="px-3 py-3 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                  本文稿暂未关联需校验分辨率的图件。
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-[12px] dl-tabular">
                    <thead>
                      <tr style={{ color: 'var(--dl-text-muted)', backgroundColor: 'var(--dl-wash-bg)' }}>
                        <th className="text-left px-3 py-1.5 font-medium">图件</th>
                        <th className="text-left px-3 py-1.5 font-medium">版宽规格</th>
                        <th className="text-right px-3 py-1.5 font-medium">物理尺寸</th>
                        <th className="text-right px-3 py-1.5 font-medium">有效 DPI</th>
                        <th className="text-right px-3 py-1.5 font-medium">判定</th>
                      </tr>
                    </thead>
                    <tbody>
                      {readiness.figure_dpi_checks.map((fig, fIdx) => {
                        const dpiBadge = getDpiBadge(fig);
                        return (
                          <tr
                            key={`${fig.figure_id || fig.file_path}-${fIdx}`}
                            className="border-t"
                            style={{ borderColor: 'var(--dl-border-soft)' }}
                          >
                            <td className="px-3 py-2 align-top">
                              <div className="font-medium" style={{ color: 'var(--dl-text)' }}>
                                {fig.label || fig.file_path || fig.figure_id}
                              </div>
                              {fig.file_path && (
                                <div className="font-mono text-[11.5px] truncate max-w-[260px]" style={{ color: 'var(--dl-text-muted)' }}>
                                  {fig.file_path}
                                </div>
                              )}
                              {fig.warnings.length > 0 && (
                                <div className="mt-1 text-[11.5px]" style={{ color: fig.status === 'low_dpi' ? 'var(--dl-status-warn)' : 'var(--dl-status-err)' }}>
                                  {fig.warnings[0]}
                                </div>
                              )}
                            </td>
                            <td className="px-3 py-2 align-top whitespace-nowrap">
                              {fig.layout_span === 'double' ? '双栏' : '单栏'} ({fig.target_width_mm} mm)
                            </td>
                            <td className="text-right px-3 py-2 align-top font-mono whitespace-nowrap">
                              {fig.exists
                                ? `${fig.width_px}×${fig.height_px} ${fig.is_vector ? 'pt' : 'px'}`
                                : '缺失'}
                            </td>
                            <td className="text-right px-3 py-2 align-top font-mono whitespace-nowrap">
                              {fig.is_vector ? (
                                '矢量'
                              ) : fig.effective_dpi != null ? (
                                <span>
                                  {fig.effective_dpi}
                                  {fig.metadata_dpi != null && (
                                    <span className="block text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                      图像头 {fig.metadata_dpi} DPI
                                    </span>
                                  )}
                                </span>
                              ) : (
                                '—'
                              )}
                            </td>
                            <td className="text-right px-3 py-2 align-top whitespace-nowrap">
                              <Badge variant={dpiBadge.variant} size="sm" mono>
                                {dpiBadge.label}
                              </Badge>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ) : readinessAvailable === false && r9Caps && !r9Caps.r9_export_gate ? (
            <div
              className="rounded-lg border px-3 py-2 text-[11.5px]"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border-soft)',
                color: 'var(--dl-text-muted)',
              }}
            >
              当前服务尚未启用图件 300-DPI 物理核验与导出审计清单接口（<span className="font-mono">GET /api/papers/&#123;id&#125;/export-readiness</span>），以下展示基础质检项。
            </div>
          ) : null}

          {/* Entity Lineage Freshness Status + StaleLineageBadge link */}
          <div data-testid="export-gate-lineage-section" className="space-y-2">
            {readiness?.lineage_status && (
              <div
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-[12px]"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <GitBranch className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                  <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                    关联实体血缘新鲜度
                  </span>
                  <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    本文血缘边 {readiness.lineage_status.paper_edge_count} 条 · 直接关联过期{' '}
                    {readiness.lineage_status.paper_stale_count} 条
                  </span>
                </div>
                <Badge
                  variant={
                    readiness.lineage_status.status === 'clean'
                      ? 'ok'
                      : readiness.lineage_status.status === 'stale_blocking'
                        ? 'err'
                        : 'warn'
                  }
                  size="sm"
                >
                  {readiness.lineage_status.status === 'clean'
                    ? 'PASS · 上下游同步'
                    : readiness.lineage_status.status === 'stale_blocking'
                      ? 'BLOCK · 关联资产过期'
                      : 'WARN · 项目存在过期血缘'}
                </Badge>
              </div>
            )}
            <StaleLineageBadge
              projectId={normalizedProjectId}
              onAcked={() => void executeGate(false)}
            />
          </div>

          {filteredChecks.length === 0 ? (
            <div
              className="rounded-lg border px-3.5 py-4 text-center text-[12px]"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border-soft)',
                color: 'var(--dl-text-muted)',
              }}
            >
              当前筛选下没有匹配的检查项。
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              {filteredChecks.map((check) => {
                const meta = getMeta(check.status);
                const lineNumbers = Array.isArray(check.line_numbers) ? check.line_numbers : [];
                const checkItems = Array.isArray(check.items) ? check.items : [];
                return (
                  <div
                    key={check.id}
                    className="rounded-lg border px-3 py-2.5 flex flex-col gap-1.5"
                    style={{
                      backgroundColor: 'var(--dl-card)',
                      borderColor: meta.borderColor,
                    }}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 min-w-0">
                        <Badge variant={meta.variant} size="sm" mono>
                          {meta.label}
                        </Badge>
                        <span className="text-[12.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                          {check.label}
                        </span>
                      </div>
                      {lineNumbers.length > 0 && onJumpToLine && (
                        <div className="flex flex-wrap items-center justify-end gap-1 shrink-0">
                          {lineNumbers.map((ln) => (
                            <button
                              key={ln}
                              type="button"
                              onClick={() => onJumpToLine(ln)}
                              className="dl-interactive rounded border px-1.5 py-0.5 font-mono text-[11.5px] shrink-0 cursor-pointer"
                              style={{
                                borderColor: 'var(--dl-border)',
                                backgroundColor: 'var(--dl-bg)',
                                color: 'var(--dl-text-secondary)',
                              }}
                              title={`跳转到第 ${ln} 行`}
                            >
                              L{ln}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                    {check.detail && (
                      <div className="text-[12px] leading-snug" style={{ color: 'var(--dl-text-secondary)' }}>
                        {check.detail}
                      </div>
                    )}
                    {checkItems.length > 0 && (
                      <ul
                        data-testid={`gate-check-items-${check.id}`}
                        className="rounded-md border px-2.5 py-1.5 space-y-1 max-h-40 overflow-y-auto text-[11.5px]"
                        style={{
                          backgroundColor: 'var(--dl-subtle)',
                          borderColor: 'var(--dl-border-soft)',
                          color: 'var(--dl-text-secondary)',
                        }}
                      >
                        {checkItems.map((item, itemIdx) => {
                          const itemLines = collectItemLines(item);
                          const reasonText = describeIssueReason(item);
                          return (
                            <li
                              key={`${check.id}-item-${itemIdx}`}
                              className="flex flex-wrap items-center justify-between gap-1.5 leading-snug"
                            >
                              <div className="min-w-0 flex-1 break-words space-x-1.5">
                                {item.bib_key && (
                                  <code
                                    className="font-mono font-medium rounded px-1 py-0.2 border"
                                    style={{
                                      backgroundColor: 'var(--dl-card)',
                                      borderColor: 'var(--dl-border)',
                                      color: 'var(--dl-text)',
                                    }}
                                  >
                                    \cite&#123;{item.bib_key}&#125;
                                  </code>
                                )}
                                {item.ref && (
                                  <code
                                    className="font-mono font-medium rounded px-1 py-0.2 border"
                                    style={{
                                      backgroundColor: 'var(--dl-card)',
                                      borderColor: 'var(--dl-border)',
                                      color: 'var(--dl-text)',
                                    }}
                                  >
                                    \ref&#123;{item.ref}&#125;
                                  </code>
                                )}
                                {item.crystal_id && (
                                  <code
                                    className="font-mono font-medium rounded px-1 py-0.2 border"
                                    style={{
                                      backgroundColor: 'var(--dl-card)',
                                      borderColor: 'var(--dl-border)',
                                      color: 'var(--dl-text)',
                                    }}
                                  >
                                    {item.crystal_id}
                                  </code>
                                )}
                                {!item.bib_key && !item.ref && !item.crystal_id && (item.leak_type || item.preview) && (
                                  <code
                                    className="font-mono font-medium rounded px-1 py-0.2 border"
                                    style={{
                                      backgroundColor: 'var(--dl-card)',
                                      borderColor: 'var(--dl-border)',
                                      color: 'var(--dl-text)',
                                    }}
                                  >
                                    {item.field ? `${item.field}: ` : ''}
                                    {item.preview || item.leak_type}
                                  </code>
                                )}
                                {!item.bib_key &&
                                  !item.ref &&
                                  !item.crystal_id &&
                                  !item.leak_type &&
                                  !item.preview &&
                                  (item.source_label || item.target_label || item.edge_id) && (
                                    <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                                      {item.source_label || '上游'} → {item.target_label || '下游'}
                                    </span>
                                  )}
                                {item.title && (
                                  <span style={{ color: 'var(--dl-text)' }}>{item.title}</span>
                                )}
                                {reasonText && (
                                  <span style={{ color: 'var(--dl-text-muted)' }}>{reasonText}</span>
                                )}
                              </div>
                              {itemLines.length > 0 && onJumpToLine && (
                                <div className="flex flex-wrap items-center gap-1 shrink-0">
                                  {itemLines.map((ln) => (
                                    <button
                                      key={ln}
                                      type="button"
                                      onClick={() => onJumpToLine(ln)}
                                      className="dl-interactive rounded border px-1.5 py-0.2 font-mono text-[11.5px] cursor-pointer"
                                      style={{
                                        borderColor: 'var(--dl-border)',
                                        backgroundColor: 'var(--dl-card)',
                                        color: 'var(--dl-text-secondary)',
                                      }}
                                      title={`跳转到第 ${ln} 行`}
                                    >
                                      L{ln}
                                    </button>
                                  ))}
                                </div>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    )}
                    {check.suggestion && (
                      <div className="text-[11.5px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
                        建议：{check.suggestion}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {(onExportDocx || exportZipUrl || readiness?.export_audit_manifest_json) && (
            <div
              data-testid="export-gate-actions-bar"
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2.5 text-[12px]"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border-soft)',
              }}
            >
              <div className="flex flex-wrap items-center gap-2 min-w-0">
                <FileText className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                <span style={{ color: 'var(--dl-text-secondary)' }}>
                  {r9Caps?.r9_omml_docx
                    ? 'Word (.docx) 导出已启用原生可编辑公式 (OMML) 转换'
                    : '完成核验后可直接导出本地稿件'}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                {readiness?.export_audit_manifest_json && (
                  <button
                    type="button"
                    data-testid="export-gate-manifest-btn"
                    onClick={() =>
                      downloadTextFile(
                        readiness.export_audit_manifest_json!,
                        `export_audit_manifest_${paperId.slice(0, 12)}.json`,
                        'application/json;charset=utf-8',
                      )
                    }
                    className="dl-interactive inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[12px] font-medium cursor-pointer"
                    style={{
                      backgroundColor: 'var(--dl-card)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text-secondary)',
                    }}
                  >
                    <Download className="h-3 w-3" />
                    <span>审计清单 JSON</span>
                  </button>
                )}
                {exportZipUrl && (
                  <a
                    href={exportZipUrl}
                    className="dl-interactive inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[12px] font-medium"
                    style={{
                      backgroundColor: 'var(--dl-card)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    <Download className="h-3 w-3" />
                    <span>投稿包 (ZIP)</span>
                  </a>
                )}
                {onExportDocx && (
                  <button
                    type="button"
                    data-testid="export-gate-docx-btn"
                    disabled={exportingDocx}
                    onClick={onExportDocx}
                    className="dl-interactive inline-flex items-center gap-1 rounded-md px-3 py-1 text-[12px] font-medium cursor-pointer disabled:opacity-50"
                    style={{
                      backgroundColor: 'var(--dl-accent)',
                      color: 'var(--dl-accent-fg)',
                    }}
                  >
                    {exportingDocx ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <Download className="h-3 w-3" />
                    )}
                    <span>
                      {r9Caps?.r9_omml_docx ? '导出 Word (.docx · OMML 公式)' : '导出 Word (.docx)'}
                    </span>
                  </button>
                )}
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
};

export default SubmissionGatePanel;
