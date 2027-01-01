import React from 'react';
import { Clock, Database, GitCompare, History, ShieldCheck } from 'lucide-react';
import type { ReplicationRunItem } from '../../types';
import { EmptyState } from '../ui';
import { VERDICT_META, formatTimestamp, shortHash, shortPaperName } from './replicationUiHelpers';

interface Props {
  runs: ReplicationRunItem[];
  selectedId: string;
  compareIds: [string, string];
  showCompareControls?: boolean;
  onSelectRun: (runId: string) => void;
  onToggleCompareId: (runId: string) => void;
}

export const ReplicationHistoryList: React.FC<Props> = ({
  runs,
  selectedId,
  compareIds,
  showCompareControls = false,
  onSelectRun,
  onToggleCompareId,
}) => {
  if (runs.length === 0) {
    return (
      <div
        data-testid="replication-empty-history"
        className="h-full flex items-center justify-center p-4"
      >
        <EmptyState
          compact
          icon={<History className="h-5 w-5" />}
          title="当前项目暂无复算运行记录"
          description="点击「离线运行已验证案例」可在隔离目录内真实复算 Horst (2022) 企鹅数据，或通过「自定义复算」上传自有数值表。"
        />
      </div>
    );
  }

  return (
    <div data-testid="replication-history-list" className="min-w-0 flex flex-col">
      <div
        className="h-[34px] px-3.5 flex items-center justify-between border-b shrink-0"
        style={{ borderColor: 'var(--dl-border-soft)' }}
      >
        <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
          复算历史（{runs.length}）
        </span>
        <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
          {showCompareControls ? '点选查看 / 对比' : '点选查看详情'}
        </span>
      </div>
      <div className="dl-hairline-list">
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
              className="dl-interactive px-3.5 py-2.5 space-y-1.5 cursor-pointer min-w-0 hover:bg-[var(--dl-hover)]"
              style={{
                backgroundColor: selected ? 'var(--dl-sel)' : 'transparent',
                boxShadow: selected ? 'inset 2.5px 0 0 var(--dl-accent)' : undefined,
              }}
              onClick={() => onSelectRun(run.id)}
            >
              <div className="flex items-start justify-between gap-2 min-w-0">
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                    {shortPaperName(run.paper_ref)}
                  </div>
                  <div className="text-[11.5px] font-mono truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                    {run.id}
                  </div>
                </div>
                {showCompareControls && (
                  <button
                    type="button"
                    aria-pressed={inCompare}
                    aria-label={`选择 ${run.id} 参与对比`}
                    onClick={(e) => {
                      e.stopPropagation();
                      onToggleCompareId(run.id);
                    }}
                    className="dl-interactive inline-flex items-center gap-1 px-2 py-0.5 rounded-[5px] border text-[11.5px] shrink-0 hover:bg-[var(--dl-hover)]"
                    style={{
                      borderColor: inCompare ? 'var(--dl-accent)' : 'var(--dl-border)',
                      backgroundColor: inCompare ? 'var(--dl-accent-soft)' : 'transparent',
                      color: inCompare ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                    }}
                  >
                    <GitCompare className="h-3 w-3 shrink-0" />
                    <span>{inCompare ? '已选' : '对比'}</span>
                  </button>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
                <span className={`inline-flex items-center px-1.5 py-0.5 rounded-[5px] border font-medium leading-tight ${meta.badgeClass}`}>
                  {meta.shortLabel}
                </span>
                <span className="dl-pill-quiet inline-flex items-center px-1.5 py-0.5 rounded-[5px] font-mono uppercase leading-tight">
                  {run.effective_method || run.method}
                </span>
                {run.offline_cache && (
                  <span className="dl-status-ok inline-flex items-center gap-1 px-1.5 py-0.5 rounded-[5px] border leading-tight">
                    <ShieldCheck className="h-3 w-3 shrink-0" /> 离线复算
                  </span>
                )}
                {run.legacy && (
                  <span className="dl-pill-quiet inline-flex items-center px-1.5 py-0.5 rounded-[5px] leading-tight">
                    旧版
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-1.5 text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                <span className="inline-flex items-center gap-1 min-w-0 truncate dl-tabular">
                  <Database className="h-3 w-3 shrink-0 opacity-70" />
                  <span>
                    n={used || '—'}
                    {targetVal ? ` · 目标 ${targetVal}${unit}` : ''}
                  </span>
                </span>
                <span className="inline-flex items-center gap-1 font-mono dl-tabular text-[11.5px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                  <Clock className="h-3 w-3 shrink-0" />
                  <span>{formatTimestamp(run.created_at)}</span>
                </span>
              </div>

              {run.data_sha256 && (
                <div className="text-[11.5px] font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                  SHA-256：{shortHash(run.data_sha256, 16)}…
                </div>
              )}
            </article>
          );
        })}
      </div>
    </div>
  );
};
