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
  Cpu,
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
      className="dl-card rounded-lg p-3 space-y-2 transition-colors hover:border-[var(--dl-border-strong)] min-w-0"
      style={{
        borderColor:
          card.source_state === 'stale_version' || card.source_state === 'missing_plan'
            ? 'var(--dl-status-warn-border)'
            : execState === 'retryable' || execState === 'stopped'
              ? 'var(--dl-status-err-border)'
              : execState === 'waiting_review'
                ? 'var(--dl-status-warn-border)'
                : execState === 'passed'
                  ? 'var(--dl-status-ok-border)'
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
          className="dl-interactive p-1 rounded-md opacity-45 hover:opacity-100 hover:bg-[var(--dl-status-err-bg)] hover:text-[var(--dl-status-err)] shrink-0 disabled:opacity-25"
          title={card.running ? '运行中的卡片暂不可移除' : '移除看板卡片'}
        >
          <Trash2 className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Quiet status dot + source + engine meta row */}
      <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
        <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-[5px] font-medium border leading-tight ${execMeta.badgeClass}`}>
          {card.running ? (
            <Loader2 className="h-3 w-3 animate-spin shrink-0" />
          ) : (
            <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full shrink-0" style={{ backgroundColor: execMeta.dotColor }} />
          )}
          <span>{execMeta.label}</span>
          {card.running && <span className="font-mono dl-tabular">{card.elapsed_s || 0}s</span>}
        </span>

        <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-[5px] border leading-tight ${srcBadge.badgeClass}`}>
          {isPlanCard && <FileCheck2 className="h-3 w-3 shrink-0" />}
          <span>{srcBadge.label}</span>
        </span>

        <span
          className="dl-pill-quiet inline-flex items-center gap-1 px-1.5 py-0.5 rounded-[5px] leading-tight"
        >
          {card.runtime_kind === 'cli' ? (
            <Terminal className="h-3 w-3 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          ) : (
            <Cpu className="h-3 w-3 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          )}
          <span className="truncate max-w-[130px]">{card.agent_label || card.engine_id}</span>
        </span>

        {card.isolated && (
          <span className="dl-pill-quiet inline-flex items-center gap-1 px-1.5 py-0.5 rounded-[5px] border leading-tight" style={{ borderColor: 'var(--dl-border)' }}>
            <EyeOff className="h-3 w-3 shrink-0" /> 盲审隔离
          </span>
        )}

        {card.needs_input && (
          <span className="dl-status-warn inline-flex items-center gap-1 px-1.5 py-0.5 rounded-[5px] border font-medium leading-tight">
            待审批
          </span>
        )}
      </div>

      {/* Prerequisite Dependencies with human-readable Titles */}
      {deps.length > 0 && (
        <div
          className="rounded-md px-2.5 py-2 space-y-1 text-[11.5px]"
          style={{ backgroundColor: 'var(--dl-wash-bg)' }}
        >
          <div className="font-medium" style={{ color: 'var(--dl-text-muted)' }}>
            前置依赖
          </div>
          <div className="space-y-1">
            {deps.map((dep) => (
              <div key={dep.id} className="flex items-start gap-1.5 min-w-0">
                {dep.passed ? (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 mt-0.5" style={{ color: 'var(--dl-status-ok)' }} />
                ) : (
                  <Circle className="h-3.5 w-3.5 shrink-0 mt-0.5" style={{ color: 'var(--dl-status-warn)' }} />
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
        <div className="dl-status-err rounded-md border px-2.5 py-1.5 text-[12px] flex items-start gap-1.5 break-words">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
          <span className="min-w-0">{card.last_run_error}</span>
        </div>
      )}

      {/* Review Notes (Rework / Passed feedback) */}
      {card.review_notes && (
        <div
          className="rounded-md px-2.5 py-1.5 text-[12px] break-words"
          style={{
            backgroundColor: execState === 'retryable' ? 'var(--dl-status-err-bg)' : 'var(--dl-wash-bg)',
            color: 'var(--dl-text-secondary)',
          }}
        >
          <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
            审阅意见：
          </span>
          {card.review_notes}
          {isPlanCard && card.max_review_cycles ? (
            <span className="ml-1.5 font-mono dl-tabular text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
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
            className="w-full rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none resize-none"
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
              className="dl-btn dl-btn-sm dl-btn-ghost"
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
              className="dl-btn dl-btn-sm dl-btn-danger"
            >
              <Send className="h-3 w-3" />
              <span>{isPlanCard ? '确认打回返工' : '发送返工重跑'}</span>
            </button>
          </div>
        </div>
      )}

      {/* Action Footer */}
      <div className="pt-2 border-t flex flex-wrap items-center gap-1.5" style={{ borderColor: 'var(--dl-border-soft)' }}>
        {col === 'todo' && (
          <button
            type="button"
            disabled={isBusy || !card.can_run}
            title={!card.can_run ? card.run_disabled_reason || '当前不可启动' : undefined}
            onClick={onRunCard}
            className="dl-btn dl-btn-sm dl-btn-primary"
          >
            {isBusy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}
            <span>{showRetryLabel ? '重试执行' : '启动执行'}</span>
          </button>
        )}

        {card.conversation_id && (
          <button
            type="button"
            onClick={() => onOpenConversation(card.conversation_id)}
            className="dl-btn dl-btn-sm dl-btn-outline"
          >
            <ExternalLink className="h-3 w-3 shrink-0" />
            <span>回看执行证据</span>
          </button>
        )}

        {isPlanCard && card.plan_id && onOpenPlan && (
          <button
            type="button"
            onClick={() => onOpenPlan(card.plan_id!)}
            className="dl-btn dl-btn-sm dl-btn-ghost"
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
              className="dl-btn dl-btn-sm dl-btn-danger-ghost border"
              style={{ borderColor: 'var(--dl-status-err-border)' }}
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
              className="dl-btn dl-btn-sm dl-btn-primary"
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
            className="dl-btn dl-btn-sm dl-btn-ghost"
          >
            <Clock className="h-3 w-3" />
            <span>放回待办</span>
          </button>
        )}
      </div>
    </article>
  );
};
