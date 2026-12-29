import type { ReplicationVerdictStatus } from '../../types';

export const VERDICT_META: Record<
  ReplicationVerdictStatus,
  { label: string; shortLabel: string; badgeClass: string; borderColor: string }
> = {
  passed_exact: {
    label: '复算完全匹配',
    shortLabel: '完全匹配',
    badgeClass: 'bg-emerald-500/14 text-emerald-300 border-emerald-500/35',
    borderColor: 'rgba(16,185,129,0.35)',
  },
  discrepancy_rounding_explained: {
    label: '复算一致 · 存在舍入差异',
    shortLabel: '存在舍入差异',
    badgeClass: 'bg-amber-500/16 text-amber-300 border-amber-500/40',
    borderColor: 'rgba(217,119,6,0.42)',
  },
  blocked: {
    label: '受阻 · 证据不足或数值不符',
    shortLabel: '受阻未通过',
    badgeClass: 'bg-rose-500/14 text-rose-300 border-rose-500/35',
    borderColor: 'rgba(225,29,72,0.38)',
  },
  failed: {
    label: '执行失败',
    shortLabel: '执行失败',
    badgeClass: 'bg-rose-500/14 text-rose-300 border-rose-500/35',
    borderColor: 'rgba(225,29,72,0.38)',
  },
  stopped: {
    label: '已手动停止',
    shortLabel: '已停止',
    badgeClass: 'bg-rose-500/14 text-rose-300 border-rose-500/35',
    borderColor: 'rgba(225,29,72,0.35)',
  },
  read_only: {
    label: '仅全文定位索引',
    shortLabel: '全文定位',
    badgeClass: 'bg-indigo-500/14 text-indigo-300 border-indigo-500/35',
    borderColor: 'rgba(99,102,241,0.35)',
  },
  baseline_only: {
    label: '扩展训练基线',
    shortLabel: '训练基线',
    badgeClass: 'bg-violet-500/14 text-violet-300 border-violet-500/35',
    borderColor: 'rgba(139,92,246,0.35)',
  },
  partial: {
    label: '未完成复算',
    shortLabel: '未完成',
    badgeClass: 'bg-zinc-500/12 text-[var(--dl-text-secondary)] border-zinc-500/25',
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
