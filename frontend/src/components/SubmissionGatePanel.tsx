import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { runPaperQualityGate } from '../apiR8Integrity';
import type { PaperQualityGateReport, QualityGateCheckItem } from '../types/r8Integrity';
import { Badge, type BadgeVariant } from './ui/Badge';
import { StatusBanner } from './ui/StatusBanner';

export interface SubmissionGatePanelProps {
  paperId: string;
  projectId?: string;
  onJumpToLine?: (lineNo: number) => void;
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

export const SubmissionGatePanel: React.FC<SubmissionGatePanelProps> = ({
  paperId,
  projectId,
  onJumpToLine,
  className = '',
}) => {
  const [report, setReport] = useState<PaperQualityGateReport | null>(null);
  const [available, setAvailable] = useState<boolean | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<'all' | 'block' | 'warn' | 'pass'>('all');

  const executeGate = useCallback(
    async (force = false) => {
      if (!paperId) return;
      setError(null);
      setRunning(true);
      try {
        const res = await runPaperQualityGate(paperId, projectId, { force });
        setAvailable(res.available);
        if (res.report) {
          setReport(res.report);
        } else if (res.error) {
          setError(res.error);
        }
      } finally {
        setRunning(false);
      }
    },
    [paperId, projectId],
  );

  useEffect(() => {
    setReport(null);
    setError(null);
    setFilter('all');
    void executeGate(false);
  }, [executeGate]);

  const checks = useMemo<QualityGateCheckItem[]>(
    () => (Array.isArray(report?.checks) ? report.checks : []),
    [report],
  );

  const filteredChecks = useMemo(() => {
    if (filter === 'all') return checks;
    return checks.filter((c) => String(c.status || '').toLowerCase() === filter);
  }, [checks, filter]);

  const overallMeta = report ? getMeta(report.overall_status) : null;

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
                投稿前多维质检闸门
              </h3>
              <Badge variant="neutral" size="sm">
                零 LLM 本地检查
              </Badge>
              {report && overallMeta && (
                <Badge variant={overallMeta.variant} size="sm" mono>
                  {overallMeta.label}
                </Badge>
              )}
            </div>
            <p className="text-[12px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
              核对图件来源、引用完整性、数值与血缘一致性；结果仅作风险提示，不影响本地导出权。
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

      {report && (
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
                  { key: 'all', label: `全部 ${report.summary.total}`, variant: 'neutral' },
                  { key: 'block', label: `BLOCK ${report.summary.block}`, variant: 'err' },
                  { key: 'warn', label: `WARN ${report.summary.warn}`, variant: 'warn' },
                  { key: 'pass', label: `PASS ${report.summary.pass}`, variant: 'ok' },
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
              {typeof report.score === 'number' && (
                <span className="font-mono dl-tabular">
                  评分 {Math.round(report.score)}
                </span>
              )}
              <span>
                {report.summary.block > 0
                  ? '存在阻断级提醒，建议处理后投稿（仍允许本地导出）'
                  : report.summary.warn > 0
                    ? '存在警告项，请人工复核'
                    : '未发现质检阻断项'}
              </span>
            </div>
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
                const firstLine = check.line_numbers && check.line_numbers.length > 0 ? check.line_numbers[0] : null;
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
                      {firstLine !== null && onJumpToLine && (
                        <button
                          type="button"
                          onClick={() => onJumpToLine(firstLine)}
                          className="dl-interactive rounded border px-1.5 py-0.5 font-mono text-[11.5px] shrink-0"
                          style={{
                            borderColor: 'var(--dl-border)',
                            backgroundColor: 'var(--dl-bg)',
                            color: 'var(--dl-text-secondary)',
                          }}
                        >
                          L{firstLine}
                        </button>
                      )}
                    </div>
                    {check.detail && (
                      <div className="text-[12px] leading-snug" style={{ color: 'var(--dl-text-secondary)' }}>
                        {check.detail}
                      </div>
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
        </>
      )}
    </section>
  );
};

export default SubmissionGatePanel;
