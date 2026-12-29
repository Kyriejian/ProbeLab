import type { BoardCardExecutionState, BoardCardItem } from '../../types';

export const EXEC_STATE_META: Record<
  BoardCardExecutionState,
  { label: string; badgeClass: string }
> = {
  running: {
    label: '运行中',
    badgeClass: 'bg-indigo-500/14 text-indigo-300 border-indigo-500/35',
  },
  waiting_deps: {
    label: '等待前置条件',
    badgeClass: 'bg-zinc-500/12 text-[var(--dl-text-secondary)] border-zinc-500/25',
  },
  waiting_review: {
    label: '等待研究者',
    badgeClass: 'bg-amber-500/14 text-amber-300 border-amber-500/35',
  },
  retryable: {
    label: '允许重试',
    badgeClass: 'bg-rose-500/14 text-rose-300 border-rose-500/35',
  },
  stopped: {
    label: '已停止',
    badgeClass: 'bg-rose-500/14 text-rose-300 border-rose-500/35',
  },
  ready: {
    label: '就绪',
    badgeClass: 'bg-teal-500/14 text-teal-300 border-teal-500/35',
  },
  passed: {
    label: '已通过',
    badgeClass: 'bg-emerald-500/14 text-emerald-300 border-emerald-500/35',
  },
  done_manual: {
    label: '手工完成',
    badgeClass: 'bg-zinc-500/12 text-[var(--dl-text-secondary)] border-zinc-500/25',
  },
};

export function getSourceBadge(card: BoardCardItem): { label: string; badgeClass: string } {
  if (card.source_kind === 'plan_block') {
    if (card.source_state === 'stale_version') {
      return {
        label: card.source_label || `方案已过期`,
        badgeClass: 'bg-amber-500/14 text-amber-300 border-amber-500/35',
      };
    }
    if (card.source_state === 'missing_plan' || card.source_state === 'missing_block' || card.source_state === 'cross_project_mismatch') {
      return {
        label: card.source_label || '原方案异常',
        badgeClass: 'bg-rose-500/14 text-rose-300 border-rose-500/35',
      };
    }
    return {
      label: card.source_label || `方案 v${card.plan_version || 1}`,
      badgeClass: 'bg-violet-500/12 text-violet-300 border-violet-500/30',
    };
  }
  if (card.source_kind === 'gathered_thread') {
    return {
      label: card.source_label || '收拢会话（手工）',
      badgeClass: 'bg-zinc-500/12 text-[var(--dl-text-secondary)] border-zinc-500/25',
    };
  }
  return {
    label: card.source_label || '手工卡片',
    badgeClass: 'bg-zinc-500/12 text-[var(--dl-text-secondary)] border-zinc-500/25',
  };
}
