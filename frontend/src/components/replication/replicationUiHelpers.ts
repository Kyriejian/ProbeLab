import type { ReplicationVerdictStatus } from '../../types';

export const VERDICT_META: Record<
  ReplicationVerdictStatus,
  { label: string; shortLabel: string; badgeClass: string; borderColor: string }
> = {
  passed_exact: {
    label: '复算完全匹配',
    shortLabel: '完全匹配',
    badgeClass: 'dl-status-ok',
    borderColor: 'var(--dl-status-ok-border)',
  },
  discrepancy_rounding_explained: {
    label: '复算一致 · 存在舍入差异',
    shortLabel: '存在舍入差异',
    badgeClass: 'dl-status-warn',
    borderColor: 'var(--dl-status-warn-border)',
  },
  blocked: {
    label: '受阻 · 证据不足或数值不符',
    shortLabel: '受阻未通过',
    badgeClass: 'dl-status-err',
    borderColor: 'var(--dl-status-err-border)',
  },
  failed: {
    label: '执行失败',
    shortLabel: '执行失败',
    badgeClass: 'dl-status-err',
    borderColor: 'var(--dl-status-err-border)',
  },
  stopped: {
    label: '已手动停止',
    shortLabel: '已停止',
    badgeClass: 'dl-status-err',
    borderColor: 'var(--dl-status-err-border)',
  },
  read_only: {
    label: '仅全文定位索引',
    shortLabel: '全文定位',
    badgeClass: 'dl-status-info',
    borderColor: 'var(--dl-status-info-border)',
  },
  baseline_only: {
    label: '扩展训练基线',
    shortLabel: '训练基线',
    badgeClass: 'dl-pill-quiet border-[var(--dl-border)]',
    borderColor: 'var(--dl-border-strong)',
  },
  partial: {
    label: '未完成复算',
    shortLabel: '未完成',
    badgeClass: 'dl-pill-quiet border-[var(--dl-border)]',
    borderColor: 'var(--dl-border)',
  },
};

export function shortHash(hash?: string, len = 10): string {
  if (!hash) return '无';
  return hash.slice(0, len);
}

export function formatTimestamp(ts?: number): string {
  if (!ts) return '—';
  const d = new Date(ts * 1000);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function formatNum(val: number | null | undefined, digits = 6): string {
  if (val == null || !Number.isFinite(val)) return '—';
  return Number(val).toFixed(digits);
}

export function shortPaperName(identifier?: string): string {
  if (!identifier) return '未命名文献';
  if (identifier.includes('RJ-2022-020')) return 'Horst et al. (2022) · RJ-2022-020';
  const parts = identifier.split('/');
  return parts[parts.length - 1] || identifier;
}
