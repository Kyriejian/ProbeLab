import React from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Circle,
  Clock,
  ExternalLink,
  EyeOff,
  FileCheck2,
  Loader2,
  Play,
  RotateCcw,
  Send,
  Sparkles,
  Terminal,
  Trash2,
} from 'lucide-react';
import type { BoardCardItem, BoardColumnStatus } from '../../types';
import { EXEC_STATE_META, getSourceBadge } from './boardUiHelpers';

interface Props {
  card: BoardCardItem;
  isBusy: boolean;
  reworkOpen: boolean;
  reworkText: string;
  onToggleRework: () => void;
  onReworkTextChange: (val: string) => void;
  onRunCard: () => void;
  onReviewCard: (passed: boolean, notes?: string) => void;
  onSendManualFeedback: () => void;
  onMoveManualCard: (col: BoardColumnStatus) => void;
  onDeleteCard: () => void;
  onOpenConversation: (cid: string) => void;
  onOpenPlan?: (planId: string) => void;
}

export const BoardCardView: React.FC<Props> = ({
  card,
  isBusy,
  reworkOpen,
  reworkText,
  onToggleRework,
  onReworkTextChange,
  onRunCard,
  onReviewCard,
  onSendManualFeedback,
  onMoveManualCard,
  onDeleteCard,
  onOpenConversation,
  onOpenPlan,
}) => {
  const execState = card.execution_state || (card.running ? 'running' : 'ready');
  const execMeta = EXEC_STATE_META[execState] || EXEC_STATE_META.ready;
  const srcBadge = getSourceBadge(card);
  const isPlanCard = card.source_kind === 'plan_block';
  const deps = card.depends_on_items || [];
  const col = card.column_status;
  const showRetryLabel = execState === 'retryable' || execState === 'stopped' || Boolean(card.last_run_error);

  return (
    <article
      data-testid="board-card"
      data-card-id={card.id}
      data-exec-state={execState}
      data-source-kind={card.source_kind || 'manual'}
      className="dl-card rounded-2xl p-3 space-y-2.5 transition hover:border-[var(--dl-border-strong)] min-w-0"
      style={{
        borderColor:
          card.source_state === 'stale_version' || card.source_state === 'missing_plan'
            ? 'rgba(217,119,6,0.4)'
            : execState === 'retryable' || execState === 'stopped'
              ? 'rgba(225,29,72,0.35)'
              : execState === 'waiting_review'
                ? 'rgba(217,119,6,0.35)'
                : execState === 'passed'
                  ? 'rgba(16,185,129,0.32)'
                  : undefined,
      }}
    >
      {/* Title + Delete */}
      <div className="flex items-start justify-between gap-2 min-w-0">
        <h3 className="text-[13.5px] font-semibold leading-snug break-words min-w-0" style={{ color: 'var(--dl-text)' }}>
          {card.title}
        </h3>
        <button
          type="button"
          aria-label={`移除卡片 ${card.title}`}
          onClick={onDeleteCard}
          disabled={isBusy || Boolean(card.running)}
          className="p-1 rounded-md opacity-45 hover:opacity-100 hover:text-rose-400 transition shrink-0 disabled:opacity-25"
          title={card.running ? '运行中的卡片暂不可移除' : '移除看板卡片'}
        >
          <Trash2 className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Crisp Status + Source + Engine Badges (no duplicates) */}
      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full font-medium border ${execMeta.badgeClass}`}>
          {card.running && <Loader2 className="h-3 w-3 animate-spin shrink-0" />}
          <span>{execMeta.label}</span>
          {card.running && <span className="font-mono">{card.elapsed_s || 0}s</span>}
        </span>

        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border ${srcBadge.badgeClass}`}>
          {isPlanCard && <FileCheck2 className="h-3 w-3 shrink-0" />}
          <span>{srcBadge.label}</span>
        </span>

        <span
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border"
          style={{
            backgroundColor: 'var(--dl-subtle)',
            borderColor: 'var(--dl-border)',
            color: 'var(--dl-text-secondary)',
          }}
        >
          {card.runtime_kind === 'cli' ? (
            <Terminal className="h-3 w-3 text-indigo-300 shrink-0" />
          ) : (
            <Sparkles className="h-3 w-3 shrink-0" style={{ color: 'var(--dl-accent)' }} />
          )}
          <span className="truncate max-w-[130px]">{card.agent_label || card.engine_id}</span>
        </span>

        {card.isolated && (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border bg-violet-500/14 text-violet-300 border-violet-500/35">
            <EyeOff className="h-3 w-3 shrink-0" /> 盲审隔离
          </span>
        )}

        {card.needs_input && (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border bg-amber-500/16 text-amber-300 border-amber-500/35 font-medium">
            待审批
          </span>
        )}
      </div>

      {/* Prerequisite Dependencies with human-readable Titles */}
      {deps.length > 0 && (
        <div
          className="rounded-xl border px-2.5 py-2 space-y-1 text-[11.5px]"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
        >
          <div className="font-medium" style={{ color: 'var(--dl-text-muted)' }}>
            前置依赖
          </div>
          <div className="space-y-1">
            {deps.map((dep) => (
              <div key={dep.id} className="flex items-start gap-1.5 min-w-0">
                {dep.passed ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-300 shrink-0 mt-0.5" />
                ) : (
                  <Circle className="h-3.5 w-3.5 text-amber-300 shrink-0 mt-0.5" />
                )}
                <span
                  className="break-words leading-snug"
                  style={{ color: dep.passed ? 'var(--dl-text-secondary)' : 'var(--dl-text)' }}
                >
                  {dep.title}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Failure Reason */}
      {card.last_run_error && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-2.5 py-2 text-[12px] text-rose-300 flex items-start gap-1.5 break-words">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
          <span className="min-w-0">{card.last_run_error}</span>
        </div>
      )}

      {/* Review Notes (Rework / Passed feedback) */}
      {card.review_notes && (
        <div
          className="rounded-xl border px-2.5 py-1.5 text-[12px] break-words"
          style={{
            borderColor: execState === 'retryable' ? 'rgba(225,29,72,0.3)' : 'var(--dl-border)',
            backgroundColor: execState === 'retryable' ? 'rgba(225,29,72,0.06)' : 'var(--dl-subtle)',
            color: 'var(--dl-text-secondary)',
          }}
        >
          <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
            审阅意见：
          </span>
          {card.review_notes}
          {isPlanCard && card.max_review_cycles ? (
            <span className="ml-1.5 font-mono text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
              ({card.review_cycles || 0}/{card.max_review_cycles})
            </span>
          ) : null}
        </div>
      )}

      {/* Summary or Brief */}
      {(card.last_summary || card.brief) && (
        <p className="text-[12.5px] leading-relaxed line-clamp-3 break-words" style={{ color: 'var(--dl-text-secondary)' }}>
          {card.last_summary || card.brief}
        </p>
      )}

      {/* Clear Next Step + Visible Disabled Reason */}
      {(card.next_step || (!card.can_run && card.run_disabled_reason && col === 'todo')) && (
        <div className="text-[11.5px] flex items-start gap-1.5 break-words" style={{ color: 'var(--dl-text-muted)' }}>
          <ArrowRight className="h-3 w-3 shrink-0 mt-0.5" style={{ color: 'var(--dl-accent)' }} />
          <span className="min-w-0">
            {!card.can_run && card.run_disabled_reason && col === 'todo' ? card.run_disabled_reason : card.next_step}
          </span>
        </div>
      )}

      {/* Inline Rework / Reject Feedback Box */}
      {reworkOpen && (
        <div
          className="pt-1 space-y-1.5 dl-fade-up"
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.stopPropagation();
              onToggleRework();
            }
          }}
        >
          <textarea
            rows={2}
            autoFocus
            aria-label="返工意见"
            value={reworkText}
            onChange={(e) => onReworkTextChange(e.target.value)}
            placeholder={
              isPlanCard
                ? '填写打回返工意见（记录在方案审阅门控中，需修改后重跑）…'
                : '输入返工意见，将发回该卡片绑定线程重跑…'
            }
            className="w-full rounded-xl border px-2.5 py-1.5 text-[12.5px] outline-none resize-none"
            style={{
              backgroundColor: 'var(--dl-subtle)',
              borderColor: 'var(--dl-border-strong)',
              color: 'var(--dl-text)',
            }}
          />
          <div className="flex items-center justify-end gap-1.5">
            <button
              type="button"
              onClick={onToggleRework}
              className="px-2.5 py-1 rounded-lg text-[12px] hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              取消
            </button>
            <button
              type="button"
              disabled={isBusy || !reworkText.trim()}
              onClick={() => {
                if (isPlanCard) onReviewCard(false, reworkText.trim());
                else onSendManualFeedback();
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[12px] font-medium text-white bg-rose-600 hover:bg-rose-500 disabled:opacity-45"
            >
              <Send className="h-3 w-3" />
              <span>{isPlanCard ? '确认打回返工' : '发送返工重跑'}</span>
            </button>
          </div>
        </div>
      )}

      {/* Action Footer */}
      <div className="pt-2 border-t flex flex-wrap items-center gap-1.5" style={{ borderColor: 'var(--dl-border)' }}>
        {col === 'todo' && (
          <button
            type="button"
            disabled={isBusy || !card.can_run}
            title={!card.can_run ? card.run_disabled_reason || '当前不可启动' : undefined}
            onClick={onRunCard}
            className="dl-interactive dl-btn-primary inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[12px] font-medium disabled:opacity-40 disabled:cursor-not-allowed"
          >
            {isBusy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}
            <span>{showRetryLabel ? '重试执行' : '启动执行'}</span>
          </button>
        )}

        {card.conversation_id && (
          <button
            type="button"
            onClick={() => onOpenConversation(card.conversation_id)}
            className="dl-interactive inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-[12px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
          >
            <ExternalLink className="h-3 w-3 shrink-0" />
            <span>回看执行证据</span>
          </button>
        )}

        {isPlanCard && card.plan_id && onOpenPlan && (
          <button
            type="button"
            onClick={() => onOpenPlan(card.plan_id!)}
            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[12px] hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            <FileCheck2 className="h-3 w-3 shrink-0" />
            <span>查看方案</span>
          </button>
        )}

        {col === 'review' && (
          <>
            <button
              type="button"
              disabled={isBusy || (isPlanCard && !card.can_review)}
              title={isPlanCard && !card.can_review ? card.review_disabled_reason || '当前不可审阅' : undefined}
              onClick={onToggleRework}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-rose-500/40 bg-rose-500/10 text-rose-300 text-[12px] hover:bg-rose-500/18 disabled:opacity-40"
            >
              <RotateCcw className="h-3 w-3" />
              <span>打回返工</span>
            </button>
            <button
              type="button"
              disabled={isBusy || (isPlanCard && !card.can_review)}
              title={isPlanCard && !card.can_review ? card.review_disabled_reason || '当前不可审阅' : undefined}
              onClick={() => {
                if (isPlanCard) onReviewCard(true, '看板审阅确认通过');
                else onMoveManualCard('done');
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[12px] font-medium disabled:opacity-40"
            >
              <CheckCircle2 className="h-3 w-3" />
              <span>{isPlanCard ? '审阅通过' : '接受完成'}</span>
            </button>
          </>
        )}

        {col === 'done' && !isPlanCard && card.can_move_manually && (
          <button
            type="button"
            disabled={isBusy}
            onClick={() => onMoveManualCard('todo')}
            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[12px] hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-muted)' }}
          >
            <Clock className="h-3 w-3" />
            <span>放回待办</span>
          </button>
        )}
      </div>
    </article>
  );
};
