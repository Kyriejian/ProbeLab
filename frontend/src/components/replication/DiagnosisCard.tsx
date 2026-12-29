import React from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileSearch,
  GitCompare,
  Info,
  Settings,
  ShieldAlert,
  SlidersHorizontal,
} from 'lucide-react';
import type { RunDiagnosis, RunDiagnosisStep } from '../../types';

interface Props {
  diagnosis: RunDiagnosis;
  compact?: boolean;
  onAction?: (step: RunDiagnosisStep) => void;
}

const SEVERITY_STYLE: Record<
  RunDiagnosis['severity'],
  { border: string; bg: string; titleColor: string; Icon: React.FC<{ className?: string }> }
> = {
  ok: {
    border: 'rgba(16, 185, 129, 0.35)',
    bg: 'rgba(16, 185, 129, 0.08)',
    titleColor: '#059669',
    Icon: CheckCircle2,
  },
  warning: {
    border: 'rgba(245, 158, 11, 0.38)',
    bg: 'rgba(245, 158, 11, 0.08)',
    titleColor: '#d97706',
    Icon: AlertTriangle,
  },
  error: {
    border: 'rgba(244, 63, 94, 0.38)',
    bg: 'rgba(244, 63, 94, 0.08)',
    titleColor: '#e11d48',
    Icon: ShieldAlert,
  },
  info: {
    border: 'rgba(14, 165, 233, 0.35)',
    bg: 'rgba(14, 165, 233, 0.08)',
    titleColor: '#0284c7',
    Icon: Info,
  },
};

function stepIcon(type: RunDiagnosisStep['action_type']) {
  switch (type) {
    case 'open_evidence':
      return <FileSearch className="h-3.5 w-3.5 shrink-0" />;
    case 'open_settings':
      return <Settings className="h-3.5 w-3.5 shrink-0" />;
    case 'open_custom_lab':
      return <SlidersHorizontal className="h-3.5 w-3.5 shrink-0" />;
    case 'switch_compare':
      return <GitCompare className="h-3.5 w-3.5 shrink-0" />;
    default:
      return <ExternalLink className="h-3.5 w-3.5 shrink-0" />;
  }
}

export const DiagnosisCard: React.FC<Props> = ({ diagnosis, compact = false, onAction }) => {
  const meta = SEVERITY_STYLE[diagnosis.severity] || SEVERITY_STYLE.info;
  const Icon = meta.Icon;

  return (
    <section
      data-testid="diagnosis-card"
      data-diagnosis-code={diagnosis.code}
      aria-label={`自动诊断：${diagnosis.category_label}`}
      className="rounded-xl border p-3.5 space-y-2.5 min-w-0"
      style={{ borderColor: meta.border, backgroundColor: meta.bg }}
    >
      <div className="flex flex-wrap items-start justify-between gap-2 min-w-0">
        <div className="flex items-start gap-2 min-w-0">
          <Icon className="h-4 w-4 shrink-0 mt-0.5" />
          <div className="min-w-0 space-y-0.5">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <strong className="text-[13px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                {diagnosis.category_label}
              </strong>
              <span className="text-[11.5px] font-medium" style={{ color: meta.titleColor }}>
                [{diagnosis.domain_label}]
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              <span>受影响阶段：{diagnosis.affected_stage}</span>
              <span>可重试：{diagnosis.retryable ? '是（需人工触发）' : '否（需先处理前置条件）'}</span>
              {diagnosis.retry_after_s != null && diagnosis.retry_after_s > 0 && (
                <span className="inline-flex items-center gap-1 font-mono">
                  <Clock className="h-3 w-3 shrink-0" />
                  Retry-After: {diagnosis.retry_after_s}s
                </span>
              )}
            </div>
          </div>
        </div>
      </div>

      <p className="text-[12.5px] leading-relaxed break-words" style={{ color: 'var(--dl-text)' }}>
        {diagnosis.summary}
      </p>

      {!compact && diagnosis.evidence_signals.length > 0 && (
        <div className="text-[11.5px] flex flex-wrap gap-x-3 gap-y-1" style={{ color: 'var(--dl-text-secondary)' }}>
          {diagnosis.evidence_signals.slice(0, 5).map((sig, i) => (
            <span key={i} className="font-mono break-all">
              · {sig}
            </span>
          ))}
        </div>
      )}

      <div
        className="rounded-lg border px-2.5 py-1.5 text-[11.5px] leading-relaxed break-words"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-secondary)' }}
      >
        <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
          系统无法判定：
        </span>
        {diagnosis.system_cannot_determine}
      </div>

      {onAction && diagnosis.next_steps.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 pt-0.5">
          {diagnosis.next_steps.slice(0, 2).map((step, idx) => (
            <button
              key={`${step.action_type}-${idx}`}
              type="button"
              data-testid={`diag-action-${step.action_type}`}
              onClick={() => onAction(step)}
              className="dl-interactive inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[12px] font-medium hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
              style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text)' }}
            >
              {stepIcon(step.action_type)}
              <span>{step.label}</span>
            </button>
          ))}
        </div>
      )}
    </section>
  );
};
