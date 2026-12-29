import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  History,
  Loader2,
  Play,
  Sparkles,
} from 'lucide-react';
import type { MissionSprint, SprintAttempt } from '../../types';
import {
  ATTEMPT_STATUS_META,
  describeEvaluationSource,
  formatShortTime,
  getAttemptDisplayStatus,
  getSprintNextStep,
} from './missionUiHelpers';

interface Props {
  sprint: MissionSprint;
  evaluatorModelConfigured: boolean;
  extraNote: string;
  onExtraNoteChange: (val: string) => void;
  runningSprint: boolean;
  onRunSprint: () => void;
  onOpenConversation: (cid: string) => void;
}

export const SprintAttemptHistory: React.FC<Props> = ({
  sprint,
  evaluatorModelConfigured,
  extraNote,
  onExtraNoteChange,
  runningSprint,
  onRunSprint,
  onOpenConversation,
}) => {
  const attempts = sprint.attempts || [];
  const latestAttempt = sprint.latest_attempt || (attempts.length ? attempts[attempts.length - 1] : null);
  const [selectedAttemptId, setSelectedAttemptId] = useState<string>(latestAttempt?.id || '');

  useEffect(() => {
    setSelectedAttemptId(latestAttempt?.id || '');
  }, [sprint.id, latestAttempt?.id]);

  const selectedAttempt: SprintAttempt | null = useMemo(() => {
    if (!attempts.length) return null;
    return attempts.find((a) => a.id === selectedAttemptId) || latestAttempt || attempts[attempts.length - 1];
  }, [attempts, selectedAttemptId, latestAttempt]);

  const isViewingLatest = Boolean(selectedAttempt && latestAttempt && selectedAttempt.id === latestAttempt.id);
  const isRunning = Boolean(sprint.generator_running || sprint.status === 'running');
  const nextStep = getSprintNextStep(sprint, evaluatorModelConfigured);
  const hasAttempts = attempts.length > 0;
  const latestFailed = Boolean(latestAttempt && ATTEMPT_STATUS_META[latestAttempt.status]?.isFailure);

  const runButtonLabel = isRunning
    ? `执行中 (${sprint.generator_elapsed_s || 0}s)`
    : latestFailed
      ? '重新执行一轮'
      : sprint.status === 'needs_rework'
        ? '带返工意见再跑一轮'
        : hasAttempts || sprint.attempt_count > 0
          ? '再执行一轮'
          : '启动本轮执行';

  return (
    <section className="dl-card rounded-2xl p-4 sm:p-5 space-y-4 min-w-0">
      {/* Header + Primary Run Action */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Sparkles className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
            <h2 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
              执行与尝试记录
            </h2>
            <span
              className="text-[11.5px] font-mono px-2 py-0.5 rounded-full border"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
            >
              共 {Math.max(attempts.length, sprint.attempt_count)} 轮
            </span>
            {sprint.passed_attempt_number && (
              <span className="inline-flex items-center gap-1 text-[11.5px] px-2 py-0.5 rounded-full border bg-emerald-500/14 text-emerald-300 border-emerald-500/35">
                <CheckCircle2 className="h-3 w-3 shrink-0" />
                <span>通过于第 {sprint.passed_attempt_number} 次尝试</span>
              </span>
            )}
          </div>
          <p className="text-[12.5px] flex items-start gap-1.5" style={{ color: 'var(--dl-text-secondary)' }}>
            <ArrowRight className="h-3.5 w-3.5 mt-0.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />
            <span>下一步：{nextStep}</span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {(selectedAttempt?.conversation_id || sprint.generator_conversation_id) && (
            <button
              type="button"
              onClick={() => onOpenConversation(selectedAttempt?.conversation_id || sprint.generator_conversation_id)}
              className="inline-flex items-center gap-1 rounded-xl border px-3 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)] transition"
              style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
            >
              <ExternalLink className="h-3.5 w-3.5 shrink-0" />
              <span>查看会话</span>
            </button>
          )}
          <button
            type="button"
            disabled={runningSprint || isRunning}
            onClick={onRunSprint}
            className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-[13px] font-medium disabled:opacity-50"
          >
            {runningSprint || isRunning ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
            ) : (
              <Play className="h-3.5 w-3.5 shrink-0" />
            )}
            <span>{runButtonLabel}</span>
          </button>
        </div>
      </div>

      {/* Optional extra instruction input */}
      <input
        type="text"
        aria-label="补充执行说明"
        value={extraNote}
        onChange={(e) => onExtraNoteChange(e.target.value)}
        placeholder="补充本轮执行要求（可选，会随当前签署契约一并交给执行线程）"
        className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none focus:border-[var(--dl-accent)]"
        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
      />

      {/* Legacy unbound notice */}
      {sprint.legacy_unbound && (
        <div
          className="rounded-xl border border-amber-500/35 bg-amber-500/10 px-3.5 py-2.5 text-[12.5px] flex items-start gap-2 text-amber-300"
        >
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
          <span>
            该冲刺包含旧版未绑定单次运行的记录，系统不会猜测历史对话作为新产出；可直接点击下方人工裁定，或重新启动一轮执行以记录完整溯源。
          </span>
        </div>
      )}

      {/* Compact Attempt History Selector (Current vs Past) */}
      {hasAttempts ? (
        <div className="space-y-3 min-w-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex items-center gap-1.5 text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
              <History className="h-3.5 w-3.5" />
              <span>尝试历史（点选切换查看本次与历史详情）</span>
            </div>
          </div>

          <div
            className="flex flex-wrap gap-1.5"
            role="tablist"
            aria-label="冲刺执行尝试历史"
          >
            {[...attempts].reverse().map((att) => {
              const isLatest = latestAttempt?.id === att.id;
              const isSelected = selectedAttempt?.id === att.id;
              const st = getAttemptDisplayStatus(att);
              return (
                <button
                  key={att.id}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  onClick={() => setSelectedAttemptId(att.id)}
                  className="inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-[12px] transition focus-visible:outline-none focus-visible:ring-2"
                  style={{
                    backgroundColor: isSelected ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                    borderColor: isSelected ? 'var(--dl-accent)' : 'var(--dl-border)',
                    color: isSelected ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    fontWeight: isSelected ? 600 : 400,
                  }}
                >
                  <span>{isLatest ? `本次 · #${att.attempt_number}` : `历史 · #${att.attempt_number}`}</span>
                  <span className={`px-1.5 py-0.2 rounded-full text-[10.5px] border ${st.badgeClass}`}>
                    {st.label}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Selected Attempt Details Card */}
          {selectedAttempt && (() => {
            const st = getAttemptDisplayStatus(selectedAttempt);
            const evSrc = selectedAttempt.latest_evaluator_mode
              ? describeEvaluationSource(selectedAttempt.latest_evaluator_mode)
              : null;
            const isFailed = ATTEMPT_STATUS_META[selectedAttempt.status]?.isFailure;
            return (
              <div
                data-testid="selected-attempt-card"
                data-attempt-id={selectedAttempt.id}
                className="rounded-xl border p-3.5 space-y-2.5 min-w-0"
                style={{
                  borderColor: isFailed
                    ? 'rgba(225,29,72,0.35)'
                    : selectedAttempt.is_passed_attempt
                      ? 'rgba(16,185,129,0.35)'
                      : 'var(--dl-border)',
                  backgroundColor: 'var(--dl-subtle)',
                }}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                  <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                    <span className="font-semibold" style={{ color: 'var(--dl-text)' }}>
                      {isViewingLatest ? `本次执行（第 ${selectedAttempt.attempt_number} 次）` : `历史记录（第 ${selectedAttempt.attempt_number} 次）`}
                    </span>
                    <span className={`px-2 py-0.5 rounded-full text-[11px] font-medium border ${st.badgeClass}`}>
                      {st.label}
                    </span>
                    <span
                      className="px-2 py-0.5 rounded-full text-[11px] border"
                      style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                    >
                      契约 v{selectedAttempt.contract_version}
                    </span>
                    {!selectedAttempt.contract_matches_current && (
                      <span className="px-2 py-0.5 rounded-full text-[11px] border bg-amber-500/14 text-amber-300 border-amber-500/35">
                        契约已更新
                      </span>
                    )}
                    {evSrc && (
                      <span className={`px-2 py-0.5 rounded-full text-[11px] border ${evSrc.badgeClass}`}>
                        {evSrc.badge}
                        {selectedAttempt.latest_evaluation_score != null ? ` ${selectedAttempt.latest_evaluation_score}/10` : ''}
                      </span>
                    )}
                  </div>
                  <span className="inline-flex items-center gap-1 font-mono text-[11px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                    <Clock className="h-3 w-3" />
                    {formatShortTime(selectedAttempt.finished_at || selectedAttempt.started_at)}
                  </span>
                </div>

                {/* Failure / interruption explanation */}
                {selectedAttempt.error_detail && (
                  <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-[12.5px] text-rose-300 break-words">
                    失败原因：{selectedAttempt.error_detail}
                  </div>
                )}

                {/* Bounded result summary for THIS attempt */}
                {selectedAttempt.result_summary ? (
                  <div className="text-[12.5px] leading-relaxed break-words whitespace-pre-wrap" style={{ color: 'var(--dl-text-secondary)' }}>
                    {selectedAttempt.result_summary}
                  </div>
                ) : !selectedAttempt.error_detail && (
                  <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                    {selectedAttempt.status === 'running' || selectedAttempt.status === 'launching'
                      ? '执行器正在运行中，完成后将自动记录本轮摘要与产物。'
                      : '本次尝试未生成可展示的结果摘要。'}
                  </div>
                )}

                {/* Verified artifacts belonging ONLY to this attempt */}
                <div className="flex flex-wrap items-center gap-1.5 text-[11.5px] pt-1 border-t" style={{ borderColor: 'var(--dl-border)' }}>
                  <span style={{ color: 'var(--dl-text-muted)' }}>本轮产物：</span>
                  {selectedAttempt.artifacts && selectedAttempt.artifacts.length > 0 ? (
                    selectedAttempt.artifacts.slice(0, 10).map((f) => (
                      <span
                        key={f}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md font-mono border max-w-full break-all"
                        style={{
                          backgroundColor: 'var(--dl-card)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text-secondary)',
                        }}
                      >
                        <FileText className="h-3 w-3 shrink-0" />
                        <span>{f}</span>
                      </span>
                    ))
                  ) : (
                    <span style={{ color: 'var(--dl-text-muted)' }}>无新增或修改的工作区产物</span>
                  )}
                </div>
              </div>
            );
          })()}
        </div>
      ) : (
        !sprint.legacy_unbound && (
          <div
            className="rounded-xl border border-dashed py-5 px-4 text-center text-[12.5px]"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
          >
            尚未启动本阶段执行。确认上方验收契约后，点击「启动本轮执行」开始首次尝试。
          </div>
        )
      )}
    </section>
  );
};
