import type { BoardCardExecutionState, BoardCardItem } from '../../types';

export const EXEC_STATE_META: Record<
  BoardCardExecutionState,
  { label: string; badgeClass: string; dotColor: string }
> = {
  running: {
    label: '运行中',
    badgeClass: 'dl-status-info',
    dotColor: 'var(--dl-status-info)',
  },
  waiting_deps: {
    label: '等待前置条件',
    badgeClass: 'dl-pill-quiet border-[var(--dl-border)]',
    dotColor: 'var(--dl-text-muted)',
  },
  waiting_review: {
    label: '等待研究者',
    badgeClass: 'dl-status-warn',
    dotColor: 'var(--dl-status-warn)',
  },
  retryable: {
    label: '允许重试',
    badgeClass: 'dl-status-err',
    dotColor: 'var(--dl-status-err)',
  },
  stopped: {
    label: '已停止',
    badgeClass: 'dl-status-err',
    dotColor: 'var(--dl-status-err)',
  },
  ready: {
    label: '就绪',
    badgeClass: 'dl-status-info',
    dotColor: 'var(--dl-status-info)',
  },
  passed: {
    label: '已通过',
    badgeClass: 'dl-status-ok',
    dotColor: 'var(--dl-status-ok)',
  },
  done_manual: {
    label: '手工完成',
    badgeClass: 'dl-pill-quiet border-[var(--dl-border)]',
    dotColor: 'var(--dl-text-muted)',
  },
};

export function getSourceBadge(card: BoardCardItem): { label: string; badgeClass: string } {
  if (card.source_kind === 'plan_block') {
    if (card.source_state === 'stale_version') {
      return {
        label: card.source_label || '方案已过期',
        badgeClass: 'dl-status-warn',
      };
    }
    if (card.source_state === 'missing_plan' || card.source_state === 'missing_block' || card.source_state === 'cross_project_mismatch') {
      return {
        label: card.source_label || '原方案异常',
        badgeClass: 'dl-status-err',
      };
    }
    return {
      label: card.source_label || `方案 v${card.plan_version || 1}`,
      badgeClass: 'dl-pill-quiet border-[var(--dl-border)]',
    };
  }
  if (card.source_kind === 'gathered_thread') {
    return {
      label: card.source_label || '收拢会话（手工）',
      badgeClass: 'dl-pill-quiet border-[var(--dl-border)]',
    };
  }
  return {
    label: card.source_label || '手工卡片',
    badgeClass: 'dl-pill-quiet border-[var(--dl-border)]',
  };
}
