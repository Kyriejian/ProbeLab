import React, { useEffect, useRef, useState } from 'react';
import { Loader2, RefreshCw } from 'lucide-react';
import { getPrismaSummary } from '../../apiR8Platform';
import type { PrismaSummaryResponse } from '../../types/r8Platform';

export interface PrismaScreeningStripProps {
  projectId: string;
  paperCount: number;
  refreshToken?: number;
}

export const PrismaScreeningStrip: React.FC<PrismaScreeningStripProps> = ({
  projectId,
  paperCount,
  refreshToken = 0,
}) => {
  const [summary, setSummary] = useState<PrismaSummaryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const reqSeqRef = useRef(0);

  const load = async (force = false) => {
    const seq = ++reqSeqRef.current;
    setLoading(true);
    try {
      const res = await getPrismaSummary(projectId, { force });
      if (reqSeqRef.current === seq) {
        setSummary(res);
      }
    } finally {
      if (reqSeqRef.current === seq) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    setSummary(null);
  }, [projectId]);

  useEffect(() => {
    let cancelled = false;
    const seq = ++reqSeqRef.current;
    setLoading(true);
    void getPrismaSummary(projectId, { force: false })
      .then((res) => {
        if (!cancelled && reqSeqRef.current === seq) {
          setSummary(res);
        }
      })
      .finally(() => {
        if (!cancelled && reqSeqRef.current === seq) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
      reqSeqRef.current += 1;
    };
  }, [projectId, refreshToken]);

  const available = Boolean(summary?.available);
  const identified = available ? summary!.identified : paperCount;
  const duplicates = available ? summary!.duplicates_removed : 0;
  const screened = available ? summary!.screened : 0;
  const included = available ? summary!.included : 0;
  const excluded = available ? summary!.excluded : 0;
  const awaiting = available ? summary!.awaiting : paperCount;

  const stages = [
    { key: 'identified', label: '检出记录', value: identified },
    { key: 'duplicates', label: '去重移除', value: duplicates },
    { key: 'screened', label: '已初筛', value: screened },
    { key: 'included', label: '最终纳入', value: included, tone: 'ok' as const },
    { key: 'excluded', label: '已排除', value: excluded, tone: 'warn' as const },
    { key: 'awaiting', label: '待筛查', value: awaiting },
  ];

  return (
    <div
      data-testid="prisma-screening-strip"
      className="rounded-xl border px-3.5 py-3 space-y-2.5 text-[12px]"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
            PRISMA 2020 筛查统计
          </span>
          <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            {available ? '后端实时汇总' : '当前服务未启用持久化筛查统计，仅展示库内总数'}
          </span>
        </div>
        <button
          type="button"
          onClick={() => void load(false)}
          disabled={loading}
          className="dl-btn dl-btn-ghost dl-btn-sm"
        >
          {loading ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
          <span>刷新</span>
        </button>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2">
        {stages.map((st) => (
          <div
            key={st.key}
            className="rounded-lg border px-2.5 py-2"
            style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
          >
            <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              {st.label}
            </div>
            <div
              className="mt-0.5 text-[15px] font-semibold dl-tabular"
              style={{
                color:
                  st.tone === 'ok'
                    ? 'var(--dl-status-ok)'
                    : st.tone === 'warn'
                      ? 'var(--dl-status-warn)'
                      : 'var(--dl-text)',
              }}
            >
              {st.value}
            </div>
          </div>
        ))}
      </div>

      {available && summary && summary.exclusion_reasons.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
          <span style={{ color: 'var(--dl-text-muted)' }}>排除原因：</span>
          {summary.exclusion_reasons.slice(0, 6).map((item, idx) => (
            <span
              key={`${item.reason}-${idx}`}
              className="rounded border px-2 py-0.5"
              style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
            >
              {item.reason} ({item.count})
            </span>
          ))}
        </div>
      )}
    </div>
  );
};
