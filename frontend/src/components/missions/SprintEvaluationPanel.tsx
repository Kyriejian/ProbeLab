import React from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  EyeOff,
  Loader2,
  RotateCcw,
  ShieldCheck,
  UserCheck,
  XCircle,
} from 'lucide-react';
import type { MissionSprint } from '../../types';
import { describeEvaluationSource, formatShortTime } from './missionUiHelpers';

interface Props {
  sprint: MissionSprint;
  evaluatorModelConfigured: boolean;
  evalNote: string;
  onEvalNoteChange: (val: string) => void;
  evaluatingSprint: boolean;
  onEvaluate: (opts: { forceVerdict?: '' | 'pass' | 'rework'; mode?: '' | 'auto' | 'offline_precheck' }) => void;
}

export const SprintEvaluationPanel: React.FC<Props> = ({
  sprint,
  evaluatorModelConfigured,
  evalNote,
  onEvalNoteChange,
  evaluatingSprint,
  onEvaluate,
}) => {
  const isRunning = Boolean(sprint.generator_running || sprint.status === 'running');
  const latestAtt = sprint.latest_attempt;
  const hasCriteria = Boolean(sprint.active_contract?.criteria?.length);
  const isSigned = sprint.active_contract?.status === 'agreed';

  const canAutoEval =
    !evaluatingSprint &&
    (sprint.can_auto_evaluate !== undefined
      ? sprint.can_auto_evaluate
      : !isRunning && hasCriteria && isSigned && !sprint.legacy_unbound && !sprint.contract_stale);

  const autoDisabledReason =
    sprint.auto_evaluate_disabled_reason ||
    (isRunning
      ? '本轮仍在执行中，完成后才可复核。'
      : !hasCriteria
        ? '请先补充验收条款。'
        : !isSigned
          ? '请先签署验收契约生效后再执行自动复核。'
          : '');

  const alreadyPassedCurrent =
    sprint.status === 'passed' &&
    Boolean(
      (latestAtt && sprint.passed_attempt_id === latestAtt.id) ||
        (!latestAtt && sprint.passed_contract_hash && sprint.passed_contract_hash === sprint.active_contract?.contract_hash),
    );

  const canManualPass = !evaluatingSprint && !isRunning && hasCriteria && !alreadyPassedCurrent;
  const canManualRework = !evaluatingSprint && !isRunning && hasCriteria;

  const latestEv = sprint.latest_evaluation;
  const latestSrc = latestEv ? describeEvaluationSource(latestEv.evaluator_mode) : null;

  return (
    <section className="dl-card rounded-2xl p-4 sm:p-5 space-y-4 min-w-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <ShieldCheck className="h-4 w-4 shrink-0 text-violet-300" />
            <h2 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
              独立复核与裁定
            </h2>
            {latestAtt && (
              <span
                className="text-[11.5px] px-2 py-0.5 rounded-full border"
                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
              >
                当前对象：第 {latestAtt.attempt_number} 次尝试 · 契约 v{latestAtt.contract_version}
              </span>
            )}
          </div>
          <p className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            仅对照本次尝试绑定的产出与产物逐条评分；离线预检只作参考，正式通过由独立模型复核或研究者人工裁定。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {evaluatorModelConfigured ? (
            <>
              <button
                type="button"
                disabled={!canAutoEval}
                title={autoDisabledReason || undefined}
                onClick={() => onEvaluate({ mode: 'auto' })}
                className="dl-interactive inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl px-3.5 py-1.5 text-[12.5px] font-medium text-white disabled:opacity-40 disabled:cursor-not-allowed"
                style={{ backgroundColor: '#7c3aed' }}
              >
                {evaluatingSprint ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                ) : (
                  <EyeOff className="h-3.5 w-3.5 shrink-0" />
                )}
                <span>独立模型复核</span>
              </button>
              <button
                type="button"
                disabled={!canAutoEval}
                title={autoDisabledReason || '先做离线形式与证据预检（不会自动通过）'}
                onClick={() => onEvaluate({ mode: 'offline_precheck' })}
                className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-[12.5px] text-amber-300 hover:bg-amber-500/18 disabled:opacity-40 disabled:cursor-not-allowed"
              >
                <ClipboardCheck className="h-3.5 w-3.5 shrink-0" />
                <span>离线预检</span>
              </button>
            </>
          ) : (
            <button
              type="button"
              disabled={!canAutoEval}
              title={autoDisabledReason || undefined}
              onClick={() => onEvaluate({ mode: 'offline_precheck' })}
              className="dl-interactive inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl px-3.5 py-1.5 text-[12.5px] font-medium text-white disabled:opacity-40 disabled:cursor-not-allowed"
              style={{ backgroundColor: '#d97706' }}
            >
              {evaluatingSprint ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
              ) : (
                <ClipboardCheck className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>运行离线预检</span>
            </button>
          )}

          <button
            type="button"
            disabled={!canManualPass}
            title={
              alreadyPassedCurrent
                ? '当前尝试已通过验收，无需重复提交。'
                : isRunning
                  ? '执行完成后才可人工裁定。'
                  : undefined
            }
            onClick={() => onEvaluate({ forceVerdict: 'pass' })}
            className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-[12.5px] text-emerald-300 hover:bg-emerald-500/18 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <UserCheck className="h-3.5 w-3.5 shrink-0" />
            <span>人工裁定通过</span>
          </button>

          <button
            type="button"
            disabled={!canManualRework}
            title={isRunning ? '执行完成后才可人工裁定。' : undefined}
            onClick={() => onEvaluate({ forceVerdict: 'rework' })}
            className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-[12.5px] text-rose-300 hover:bg-rose-500/18 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <RotateCcw className="h-3.5 w-3.5 shrink-0" />
            <span>打回返工</span>
          </button>
        </div>
      </div>

      {/* Contextual Notice (disabled reason or offline precheck reminder) */}
      {(autoDisabledReason || !evaluatorModelConfigured) && (
        <div
          className={`rounded-xl border px-3 py-2 text-[12px] flex items-start gap-2 ${
            autoDisabledReason
              ? 'border-amber-500/35 bg-amber-500/10 text-amber-300'
              : 'border-amber-500/30 bg-amber-500/8 text-amber-300'
          }`}
        >
          <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
          <span className="break-words">
            {autoDisabledReason ||
              '当前未配置复核模型密钥：可先运行「离线预检」检查基本证据，正式通过请配置复核模型或点击「人工裁定通过」。'}
          </span>
        </div>
      )}

      <input
        type="text"
        aria-label="复核重点或人工裁定说明"
        value={evalNote}
        onChange={(e) => onEvalNoteChange(e.target.value)}
        placeholder="填写复核重点或人工裁定理由（可选，例如：已核对 CSV 原始均值与 p 值）"
        className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none focus:border-[var(--dl-accent)]"
        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
      />

      {latestEv && latestSrc ? (
        <div className="space-y-3 min-w-0">
          <div
            className="rounded-2xl border p-3.5 flex flex-wrap items-start justify-between gap-3"
            style={{
              borderColor: latestEv.overall_passed
                ? 'rgba(16,185,129,0.35)'
                : latestSrc.kind === 'offline_precheck'
                  ? 'rgba(217,119,6,0.35)'
                  : 'rgba(244,63,94,0.35)',
              backgroundColor: latestEv.overall_passed
                ? 'rgba(16,185,129,0.08)'
                : latestSrc.kind === 'offline_precheck'
                  ? 'rgba(217,119,6,0.08)'
                  : 'rgba(244,63,94,0.08)',
            }}
          >
            <div className="space-y-1 min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2 text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                {latestEv.overall_passed ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-300 shrink-0" />
                ) : latestSrc.kind === 'offline_precheck' ? (
                  <AlertTriangle className="h-4 w-4 text-amber-300 shrink-0" />
                ) : (
                  <XCircle className="h-4 w-4 text-rose-300 shrink-0" />
                )}
                <span>
                  第 {latestEv.attempt_number} 次尝试 ·{' '}
                  {latestSrc.kind === 'offline_precheck'
                    ? '离线预检记录'
                    : latestEv.overall_passed
                      ? '复核通过'
                      : '未通过，需返工'}
                </span>
                <span className={`text-[11px] px-2 py-0.5 rounded-full font-medium border ${latestSrc.badgeClass}`}>
                  {latestSrc.badge}
                </span>
                {latestEv.contract_version ? (
                  <span className="text-[11px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                    契约 v{latestEv.contract_version}
                  </span>
                ) : null}
              </div>
              <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                {latestSrc.detail}
              </div>
              <div className="text-[12.5px] break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                {latestEv.feedback_summary}
              </div>
            </div>
            <div
              className={`text-[20px] font-bold font-mono shrink-0 ${
                latestEv.overall_passed
                  ? 'text-emerald-300'
                  : latestSrc.kind === 'offline_precheck'
                    ? 'text-amber-300'
                    : 'text-rose-300'
              }`}
            >
              {latestEv.overall_score}/10
            </div>
          </div>

          <div className="space-y-2">
            {latestEv.grades.map((g) => (
              <div
                key={g.criterion_id}
                className="rounded-xl border p-3 flex flex-col sm:flex-row sm:items-start justify-between gap-2"
                style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
                    {g.passed ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-300 shrink-0" />
                    ) : (
                      <XCircle className="h-3.5 w-3.5 text-rose-300 shrink-0" />
                    )}
                    <span className="break-words">{g.label}</span>
                    {g.required && (
                      <span className="text-[10.5px] px-1.5 py-0.5 rounded-md border bg-rose-500/10 text-rose-300 border-rose-500/25">
                        必选
                      </span>
                    )}
                  </div>
                  <div
                    className={`text-[12px] break-words ${g.evidence ? '' : 'text-rose-300'}`}
                    style={g.evidence ? { color: 'var(--dl-text-secondary)' } : undefined}
                  >
                    证据：{g.evidence || '未提供可核验证据'}
                  </div>
                  {g.critique && (
                    <div
                      className={`text-[12px] break-words ${g.passed ? '' : 'text-rose-300'}`}
                      style={g.passed ? { color: 'var(--dl-text-muted)' } : undefined}
                    >
                      意见：{g.critique}
                    </div>
                  )}
                </div>
                <span
                  className={`font-mono text-[13px] font-semibold px-2.5 py-1 rounded-lg shrink-0 self-start ${
                    g.passed ? 'text-emerald-300' : 'text-rose-300'
                  }`}
                  style={{ backgroundColor: 'var(--dl-card)' }}
                >
                  {g.score}/10
                </span>
              </div>
            ))}
          </div>

          {sprint.evaluations.length > 1 && (
            <div className="pt-2 border-t space-y-1.5" style={{ borderColor: 'var(--dl-border)' }}>
              <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                历次复核记录（共 {sprint.evaluations.length} 次）
              </div>
              <div className="space-y-1">
                {[...sprint.evaluations].reverse().slice(0, 6).map((item) => {
                  const src = describeEvaluationSource(item.evaluator_mode);
                  return (
                    <div
                      key={item.id}
                      className="flex flex-wrap items-center justify-between gap-2 text-[12px] rounded-lg px-2.5 py-1.5"
                      style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                    >
                      <div className="flex flex-wrap items-center gap-2 min-w-0">
                        <span className="font-mono shrink-0">第 {item.attempt_number} 次</span>
                        <span className={`text-[10.5px] px-1.5 py-0.2 rounded-full border font-medium ${src.badgeClass}`}>
                          {src.badge}
                        </span>
                        <span className="truncate max-w-[260px] sm:max-w-[420px]">{item.feedback_summary}</span>
                      </div>
                      <span
                        className={`font-mono shrink-0 ${
                          item.overall_passed
                            ? 'text-emerald-300'
                            : src.kind === 'offline_precheck'
                              ? 'text-amber-300'
                              : 'text-rose-300'
                        }`}
                      >
                        {item.overall_score}/10 · {src.kind === 'offline_precheck' ? '预检' : item.overall_passed ? '通过' : '未通过'} ·{' '}
                        {formatShortTime(item.created_at)}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      ) : (
        <div
          className="rounded-xl border border-dashed py-5 px-4 text-center text-[12.5px]"
          style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
        >
          尚未产生复核记录。完成一次有效执行后，可在此运行离线预检、独立模型复核或人工裁定。
        </div>
      )}
    </section>
  );
};
