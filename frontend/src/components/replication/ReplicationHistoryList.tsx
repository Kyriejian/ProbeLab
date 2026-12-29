import React from 'react';
import { Clock, Database, GitCompare, History, ShieldCheck } from 'lucide-react';
import type { ReplicationRunItem } from '../../types';
import { VERDICT_META, formatTimestamp, shortHash, shortPaperName } from './replicationUiHelpers';

interface Props {
  runs: ReplicationRunItem[];
  selectedId: string;
  compareIds: [string, string];
  onSelectRun: (runId: string) => void;
  onToggleCompareId: (runId: string) => void;
}

export const ReplicationHistoryList: React.FC<Props> = ({
  runs,
  selectedId,
  compareIds,
  onSelectRun,
  onToggleCompareId,
}) => {
  if (runs.length === 0) {
    return (
      <div
        data-testid="replication-empty-history"
        className="dl-card rounded-2xl p-5 text-center space-y-2"
      >
        <History className="h-6 w-6 mx-auto opacity-50" style={{ color: 'var(--dl-text-muted)' }} />
        <div className="text-[13.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
          当前项目暂无复算运行记录
        </div>
        <p className="text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
          点击上方「离线运行已验证案例」可在隔离目录内真实复算 Horst (2022) 企鹅数据，或通过「自定义复算」上传自有数值表（PCA / Pearson）。本工具不宣称任意论文皆可自动复现。
        </p>
      </div>
    );
  }

  return (
    <div data-testid="replication-history-list" className="space-y-2 min-w-0">
      <div className="flex items-center justify-between px-1">
        <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
          同项目复算历史（{runs.length} 次）
        </span>
        <span className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
          点击切换详情 / 勾选对比
        </span>
      </div>
      {runs.map((run) => {
        const meta = VERDICT_META[run.status] || VERDICT_META.partial;
        const selected = run.id === selectedId;
        const inCompare = compareIds.includes(run.id);
        const rec = run.record;
        const used = rec?.inputs_and_method?.input_summary?.used_rows ?? 0;
        const targetVal = rec?.paper_target?.target_value || '';
        const unit = rec?.paper_target?.unit || '';

        return (
          <article
            key={run.id}
            data-testid="replication-run-card"
            data-run-id={run.id}
            className="dl-card rounded-2xl p-3 space-y-2 transition cursor-pointer min-w-0"
            style={{
              borderColor: selected ? 'var(--dl-accent)' : meta.borderColor,
              backgroundColor: selected ? 'var(--dl-accent-soft)' : undefined,
            }}
            onClick={() => onSelectRun(run.id)}
          >
            <div className="flex items-start justify-between gap-2 min-w-0">
              <div className="min-w-0">
                <div className="text-[13px] font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
                  {shortPaperName(run.paper_ref)}
                </div>
                <div className="text-[11px] font-mono truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                  {run.id}
                </div>
              </div>
              <button
                type="button"
                aria-pressed={inCompare}
                aria-label={`选择 ${run.id} 参与对比`}
                onClick={(e) => {
                  e.stopPropagation();
                  onToggleCompareId(run.id);
                }}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border text-[11px] shrink-0 transition hover:bg-[var(--dl-hover)]"
                style={{
                  borderColor: inCompare ? 'var(--dl-accent)' : 'var(--dl-border)',
                  backgroundColor: inCompare ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                  color: inCompare ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                }}
              >
                <GitCompare className="h-3 w-3 shrink-0" />
                <span>{inCompare ? '已选对比' : '对比'}</span>
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <span className={`inline-flex items-center px-2 py-0.5 rounded-full border font-medium ${meta.badgeClass}`}>
                {meta.shortLabel}
              </span>
              <span
                className="inline-flex items-center px-2 py-0.5 rounded-full border font-mono uppercase"
                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)', backgroundColor: 'var(--dl-subtle)' }}
              >
                {run.effective_method || run.method}
              </span>
              {run.offline_cache && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border bg-teal-500/14 text-teal-300 border-teal-500/35">
                  <ShieldCheck className="h-3 w-3 shrink-0" /> 离线缓存
                </span>
              )}
              {run.legacy && (
                <span
                  className="inline-flex items-center px-2 py-0.5 rounded-full border"
                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                >
                  旧版记录
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-1.5 text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
              <span className="inline-flex items-center gap-1 min-w-0 truncate">
                <Database className="h-3 w-3 shrink-0 opacity-70" />
                <span>
                  n={used || '—'}
                  {targetVal ? ` · 目标 ${targetVal}${unit}` : ''}
                </span>
              </span>
              <span className="inline-flex items-center gap-1 font-mono text-[11px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                <Clock className="h-3 w-3 shrink-0" />
                <span>{formatTimestamp(run.created_at)}</span>
              </span>
            </div>

            {run.data_sha256 && (
              <div className="text-[10.5px] font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                数据 SHA-256：{shortHash(run.data_sha256, 16)}…
              </div>
            )}
          </article>
        );
      })}
    </div>
  );
};
