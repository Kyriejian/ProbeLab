import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertCircle, Check, ChevronDown, ChevronRight, Loader2 } from 'lucide-react';
import { ackLineageEdge, listStaleLineage } from '../apiR8Integrity';
import type { StaleLineageEdge } from '../types/r8Integrity';
import { Badge } from './ui/Badge';

export interface StaleLineageBadgeProps {
  projectId: string;
  onAcked?: (edgeId: string) => void;
  className?: string;
}

const KIND_LABELS: Record<string, string> = {
  analysis_run: '分析记录',
  stats_run: '统计分析',
  crystal: '科研结晶',
  literature: '文献',
  paper: '论文',
  figure: '图件',
  hypothesis: '假说',
  knowledge_card: '知识卡片',
};

function labelForKind(kind: string): string {
  return KIND_LABELS[kind] || kind || '资产';
}

export const StaleLineageBadge: React.FC<StaleLineageBadgeProps> = ({
  projectId,
  onAcked,
  className = '',
}) => {
  const [edges, setEdges] = useState<StaleLineageEdge[]>([]);
  const [available, setAvailable] = useState<boolean>(false);
  const [expanded, setExpanded] = useState(false);
  const [ackingId, setAckingId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState('');
  const seqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const projectIdRef = useRef(projectId);
  projectIdRef.current = projectId;

  const loadStale = useCallback(async () => {
    if (!projectId) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = ++seqRef.current;
    const res = await listStaleLineage(projectId, { signal: controller.signal });
    if (controller.signal.aborted || seqRef.current !== seq) return;
    setAvailable(res.available);
    setEdges(res.edges);
  }, [projectId]);

  useEffect(() => {
    setExpanded(false);
    setErrorMsg('');
    void loadStale();
    return () => {
      abortRef.current?.abort();
      seqRef.current += 1;
    };
  }, [loadStale]);

  const handleAck = async (edgeId: string) => {
    const targetPid = projectId;
    setErrorMsg('');
    setAckingId(edgeId);
    try {
      const res = await ackLineageEdge(targetPid, edgeId);
      if (projectIdRef.current !== targetPid) return;
      if (res.ok) {
        setEdges((prev) => prev.filter((e) => e.id !== edgeId));
        onAcked?.(edgeId);
      } else {
        setErrorMsg(res.error || '复核确认未成功');
      }
    } finally {
      if (projectIdRef.current === targetPid) {
        setAckingId(null);
      }
    }
  };

  if (!available || edges.length === 0) return null;

  return (
    <div
      data-testid="stale-lineage-badge"
      className={`rounded-xl border overflow-hidden ${className}`}
      style={{
        backgroundColor: 'var(--dl-card)',
        borderColor: 'var(--dl-status-warn-border)',
      }}
    >
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="dl-interactive w-full flex items-center justify-between gap-2 px-3.5 py-2.5 text-left"
        style={{
          backgroundColor: 'var(--dl-status-warn-bg)',
          color: 'var(--dl-status-warn)',
        }}
      >
        <div className="flex items-center gap-2 min-w-0 text-[12.5px]">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span className="truncate">
            上游分析、结晶或文献有变更，共{' '}
            <strong className="font-mono dl-tabular">{edges.length}</strong>{' '}
            项下游关联资产待复核
          </span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <Badge variant="warn" size="sm" mono>
            Stale {edges.length}
          </Badge>
          {expanded ? (
            <ChevronDown className="h-4 w-4 shrink-0" />
          ) : (
            <ChevronRight className="h-4 w-4 shrink-0" />
          )}
        </div>
      </button>

      {expanded && (
        <div
          className="px-3.5 py-2.5 space-y-2 border-t"
          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-bg)' }}
        >
          {errorMsg && (
            <div className="text-[12px]" style={{ color: 'var(--dl-status-err)' }}>
              {errorMsg}
            </div>
          )}
          <div className="space-y-1.5">
            {edges.map((edge) => {
              const busy = ackingId === edge.id;
              return (
                <div
                  key={edge.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-[12px]"
                  style={{
                    backgroundColor: 'var(--dl-card)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text)',
                  }}
                >
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant="neutral" size="sm">
                        {labelForKind(edge.source_kind)}
                      </Badge>
                      <span className="font-medium truncate max-w-[240px]">
                        {edge.source_label || edge.source_id}
                      </span>
                      <span style={{ color: 'var(--dl-text-muted)' }}>→</span>
                      <Badge variant="warn" size="sm">
                        {labelForKind(edge.target_kind)}
                      </Badge>
                      <span className="truncate max-w-[240px]">
                        {edge.target_label || edge.target_id}
                      </span>
                    </div>
                    {edge.reason && (
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        原因：{edge.reason}
                      </div>
                    )}
                  </div>

                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleAck(edge.id)}
                    className="dl-btn dl-btn-sm dl-btn-outline shrink-0"
                  >
                    {busy ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Check className="h-3.5 w-3.5" />
                    )}
                    <span>已复核确认</span>
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};

export default StaleLineageBadge;
