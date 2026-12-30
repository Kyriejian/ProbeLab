import React, { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Cpu,
  Loader2,
  Lock,
  MessageSquare,
  Scale,
  ShieldCheck,
  Terminal,
  Users,
  XCircle,
} from 'lucide-react';
import type { CouncilState } from '../types';
import { MarkdownRenderer } from './MarkdownRenderer';

interface CouncilViewProps {
  council: CouncilState;
  showSynthesis?: boolean;
  onOpenSettings?: () => void;
}

const PHASE_LABELS: Record<CouncilState['phase'], string> = {
  propose: '并发推演中…',
  critique: '模型交叉质询中…',
  synthesize: '主席综合裁决中…',
  done: '圆桌研讨完成',
  requires_model: '需要配置模型',
};

export const CouncilView: React.FC<CouncilViewProps> = ({ council, showSynthesis = true, onOpenSettings }) => {
  const [activeIdx, setActiveIdx] = useState<number>(0);
  const [viewAll, setViewAll] = useState<boolean>(council.entries.length <= 3);
  const [expandedReason, setExpandedReason] = useState<Record<string, boolean>>({});

  const hasRealEntry = council.entries.some((e) => e.source !== 'offline_role');
  const requiresModel =
    Boolean(council.requires_model) ||
    council.phase === 'requires_model' ||
    (council.entries.length > 0 && !hasRealEntry);

  if (requiresModel) {
    return (
      <div
        data-testid="council-requires-model"
        className="my-2 rounded-2xl border overflow-hidden"
        style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)' }}
      >
        <div className="px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-2 min-w-0">
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" style={{ color: 'var(--dl-status-warn)' }} />
            <div className="min-w-0 space-y-0.5">
              <div className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                多模型科研圆桌 · 尚未配置模型
              </div>
              <div className="text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                {council.model_error || '需要先配置可用的对话模型，才能发起真实的多模型圆桌研讨。'}
              </div>
            </div>
          </div>
          {onOpenSettings && (
            <button type="button" onClick={onOpenSettings} className="dl-btn dl-btn-sm dl-btn-primary shrink-0">
              前往设置配置模型
            </button>
          )}
        </div>
      </div>
    );
  }

  const safeIdx = Math.min(activeIdx, Math.max(0, council.entries.length - 1));
  const shownEntries = viewAll ? council.entries : council.entries[safeIdx] ? [council.entries[safeIdx]] : [];

  return (
    <div
      className="my-2 rounded-2xl border overflow-hidden"
      style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)' }}
    >
      {/* Header Bar */}
      <div
        className="px-4 py-3 border-b flex flex-wrap items-center justify-between gap-2"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
      >
        <div className="flex items-center gap-2 min-w-0">
          <Users className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
          <span className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            多模型科研圆桌 · {council.entries.length} 位专家
          </span>
          <span
            className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[12px]"
            style={{
              backgroundColor: council.phase === 'done' ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
              color: 'var(--dl-text-secondary)',
            }}
          >
            {council.phase !== 'done' && <Loader2 className="h-3 w-3 animate-spin" />}
            {PHASE_LABELS[council.phase]}
          </span>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {/* Privacy Telemetry Badge */}
          {council.privacy_summary?.mode === 'local_only' ? (
            <span className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[12px] bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
              <Lock className="h-3 w-3" />
              纯本地硬隔离
            </span>
          ) : council.privacy_summary?.total_masked > 0 ? (
            <span className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[12px] bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
              <ShieldCheck className="h-3 w-3" />
              隐私护盾已伪装 {council.privacy_summary.total_masked} 处并本地还原
            </span>
          ) : null}

          <button
            type="button"
            onClick={() => setViewAll((v) => !v)}
            className="px-2.5 py-1 rounded-lg text-[12px] border transition hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
          >
            {viewAll ? '标签切换' : '展开全部'}
          </button>
        </div>
      </div>

      {/* Model Selector Tabs (when in tabbed mode) */}
      {!viewAll && council.entries.length > 1 && (
        <div
          className="px-3 py-2 border-b flex flex-wrap gap-1.5"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-bg)' }}
        >
          {council.entries.map((entry, idx) => {
            const active = idx === safeIdx;
            return (
              <button
                key={entry.profile_id + idx}
                type="button"
                onClick={() => setActiveIdx(idx)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[13px] border transition"
                style={{
                  backgroundColor: active ? 'var(--dl-accent)' : 'var(--dl-subtle)',
                  color: active ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                  borderColor: active ? 'var(--dl-accent)' : 'transparent',
                }}
              >
                {entry.status === 'thinking' && <Loader2 className="h-3 w-3 animate-spin" />}
                {entry.status === 'done' && <CheckCircle2 className="h-3 w-3" />}
                {(entry.status === 'error' || entry.status === 'blocked') && <XCircle className="h-3 w-3" />}
                <span>{entry.name}</span>
              </button>
            );
          })}
        </div>
      )}

      {/* Participant Cards Grid */}
      <div className={`p-3.5 grid gap-3 ${viewAll && council.entries.length >= 2 ? 'grid-cols-1 lg:grid-cols-2' : 'grid-cols-1'}`}>
        {shownEntries.map((entry) => (
          <div
            key={entry.profile_id}
            className="rounded-xl border p-3.5 space-y-2.5 flex flex-col"
            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-bg)' }}
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 space-y-0.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[14px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    {entry.name}
                  </span>
                  {entry.engine === 'cli' && (
                    <span
                      className="inline-flex items-center gap-0.5 text-[11.5px] font-mono px-1.5 py-0.5 rounded-md border"
                      style={{
                        backgroundColor: 'var(--dl-accent-soft)',
                        borderColor: 'var(--dl-accent-border)',
                        color: 'var(--dl-text)',
                      }}
                    >
                      <Terminal className="h-3 w-3" /> CLI
                    </span>
                  )}
                  <span
                    className="font-mono text-[11.5px] px-2 py-0.5 rounded-md"
                    style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                  >
                    {entry.model}
                  </span>
                  {entry.is_local && (
                    <span className="inline-flex items-center gap-0.5 text-[11.5px] px-1.5 py-0.5 rounded-md bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                      <Cpu className="h-3 w-3" /> 本地
                    </span>
                  )}
                </div>
                <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                  {entry.role}
                </div>
              </div>

              <div className="flex items-center gap-1.5 shrink-0 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                {entry.status === 'thinking' ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" style={{ color: 'var(--dl-accent)' }} />
                ) : entry.status === 'done' ? (
                  <span>{(entry.elapsed_ms / 1000).toFixed(1)}s</span>
                ) : (
                  <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
                )}
              </div>
            </div>

            {entry.status === 'thinking' && (
              <div className="text-[13px] py-3 flex items-center gap-2" style={{ color: 'var(--dl-text-muted)' }}>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                正在独立推演科学观点…
              </div>
            )}

            {(entry.status === 'error' || entry.status === 'blocked') && (
              <div className="rounded-xl p-2.5 text-[13px] border border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300">
                {entry.error}
              </div>
            )}

            {entry.reasoning && (
              <div>
                <button
                  type="button"
                  onClick={() =>
                    setExpandedReason((prev) => ({ ...prev, [entry.profile_id]: !prev[entry.profile_id] }))
                  }
                  className="inline-flex items-center gap-1 text-[12px] hover:underline"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  {expandedReason[entry.profile_id] ? (
                    <ChevronDown className="h-3 w-3" />
                  ) : (
                    <ChevronRight className="h-3 w-3" />
                  )}
                  查看模型思考链
                </button>
                {expandedReason[entry.profile_id] && (
                  <pre
                    className="mt-1.5 rounded-lg p-2.5 text-[12px] whitespace-pre-wrap max-h-40 overflow-y-auto border"
                    style={{
                      backgroundColor: 'var(--dl-subtle)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text-secondary)',
                    }}
                  >
                    {entry.reasoning}
                  </pre>
                )}
              </div>
            )}

            {entry.statement && (
              <div className="text-[13.5px]">
                <MarkdownRenderer content={entry.statement} />
              </div>
            )}

            {entry.critique && (
              <div
                className="rounded-xl p-2.5 border text-[13px] space-y-1 mt-auto"
                style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
              >
                <div className="flex items-center gap-1.5 text-[12px] font-medium" style={{ color: 'var(--dl-accent)' }}>
                  <Scale className="h-3.5 w-3.5" />
                  交叉质询与互评
                </div>
                <div style={{ color: 'var(--dl-text-secondary)' }}>
                  <MarkdownRenderer content={entry.critique} />
                </div>
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Moderator Synthesis Footer (optional; in chat stream synthesis is also shown as main message) */}
      {showSynthesis && council.synthesis && (
        <div
          className="px-4 py-3.5 border-t space-y-1.5"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-accent-soft)' }}
        >
          <div className="flex items-center justify-between gap-2 text-[13px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            <span className="inline-flex items-center gap-1.5">
              <Scale className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
              圆桌综合裁决
            </span>
            {council.synthesizer_name && (
              <span className="text-[12px] font-normal flex items-center gap-1" style={{ color: 'var(--dl-text-muted)' }}>
                <MessageSquare className="h-3 w-3" />
                {council.synthesizer_name}
              </span>
            )}
          </div>
          <MarkdownRenderer content={council.synthesis} />
        </div>
      )}
    </div>
  );
};
