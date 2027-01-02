import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Activity, AlertTriangle, Loader2, OctagonX, RefreshCw, X } from 'lucide-react';
import {
  cancelBackgroundJob,
  killAllActivity,
  listBackgroundJobs,
  probeR8Capabilities,
} from '../apiR8Platform';
import type { BackgroundJobItem } from '../types/r8Platform';

export interface TopbarTaskQueuePillProps {
  projectId?: string;
  onStopActiveConversation?: () => void;
  onShowToast?: (msg: string, variant?: 'info' | 'success' | 'warning' | 'error') => void;
}

function statusText(status: BackgroundJobItem['status']): string {
  switch (status) {
    case 'queued':
      return '排队中';
    case 'running':
      return '运行中';
    case 'interrupted':
      return '已中断';
    case 'cancelling':
      return '正在取消';
    case 'cancelled':
      return '已取消';
    case 'completed':
      return '已完成';
    case 'failed':
      return '失败';
    default:
      return status;
  }
}

export const TopbarTaskQueuePill: React.FC<TopbarTaskQueuePillProps> = ({
  projectId,
  onStopActiveConversation,
  onShowToast,
}) => {
  const [open, setOpen] = useState(false);
  const [available, setAvailable] = useState<boolean>(false);
  const [jobs, setJobs] = useState<BackgroundJobItem[]>([]);
  const [activeCount, setActiveCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [cancellingId, setCancellingId] = useState('');
  const [confirmKill, setConfirmKill] = useState(false);
  const [killing, setKilling] = useState(false);
  const [notice, setNotice] = useState('');
  const rootRef = useRef<HTMLDivElement>(null);
  const refreshSeqRef = useRef(0);
  const refreshAbortRef = useRef<AbortController | null>(null);

  const refresh = useCallback(
    async (force = false) => {
      refreshAbortRef.current?.abort();
      const controller = new AbortController();
      refreshAbortRef.current = controller;
      const seq = ++refreshSeqRef.current;
      if (force) setLoading(true);
      try {
        const res = await listBackgroundJobs(projectId, false, {
          force,
          signal: controller.signal,
        });
        if (controller.signal.aborted || refreshSeqRef.current !== seq) return;
        setAvailable(res.available);
        setJobs(res.jobs);
        setActiveCount(res.active_count);
      } finally {
        if (!controller.signal.aborted && refreshSeqRef.current === seq && force) {
          setLoading(false);
        }
      }
    },
    [projectId],
  );

  useEffect(() => {
    let disposed = false;
    let timer: number | undefined;
    void probeR8Capabilities().then((caps) => {
      if (disposed || !caps.jobs) return;
      void refresh(false);
      timer = window.setInterval(() => {
        void refresh(false);
      }, 6000);
    });
    return () => {
      disposed = true;
      if (timer) window.clearInterval(timer);
      refreshAbortRef.current?.abort();
      refreshSeqRef.current += 1;
      setLoading(false);
    };
  }, [refresh]);

  useEffect(() => {
    if (!open) {
      setConfirmKill(false);
      setNotice('');
      return;
    }
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    window.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const handleCancelJob = async (jobId: string) => {
    if (cancellingId) return;
    setCancellingId(jobId);
    setNotice('');
    try {
      const res = await cancelBackgroundJob(jobId);
      if (res.message) setNotice(res.message);
      if (res.ok) {
        onShowToast?.('已请求取消该后台任务', 'info');
        await refresh(true);
      }
    } finally {
      setCancellingId('');
    }
  };

  const handleConfirmKillAll = async () => {
    if (killing) return;
    setKilling(true);
    setNotice('');
    try {
      const res = await killAllActivity();
      onStopActiveConversation?.();
      setConfirmKill(false);
      if (res.ok) {
        const msg = `已全部停止：取消 ${res.cancelled_jobs} 项后台任务、终止 ${res.stopped_conversations} 个活跃会话`;
        setNotice(msg);
        onShowToast?.(msg, 'success');
        await refresh(true);
      } else {
        setNotice(res.message || '当前服务尚未启用全局急停接口。');
      }
    } finally {
      setKilling(false);
    }
  };

  const isActive = activeCount > 0;

  return (
    <div ref={rootRef} className="relative shrink-0">
      <button
        type="button"
        data-testid="topbar-task-queue-btn"
        aria-label={isActive ? `后台任务队列，运行中 ${activeCount} 项` : '后台任务队列'}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => {
          const next = !open;
          setOpen(next);
          if (next) void refresh(false);
        }}
        title={isActive ? `后台任务队列（运行中 ${activeCount}）` : '后台任务队列'}
        className={`dl-interactive h-[28px] rounded-md inline-flex items-center justify-center gap-1.5 text-[12px] cursor-pointer transition ${
          isActive ? 'px-2 border dl-status-info' : 'w-[28px] hover:bg-[var(--dl-hover)]'
        }`}
        style={
          isActive
            ? undefined
            : {
                color: open ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                backgroundColor: open ? 'var(--dl-sel)' : 'transparent',
              }
        }
      >
        <Activity className="h-[14px] w-[14px] shrink-0" strokeWidth={1.8} />
        {isActive && <span className="dl-tabular whitespace-nowrap">运行中 {activeCount}</span>}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="后台任务队列"
          data-testid="topbar-task-queue-popover"
          className="dl-popover dl-pop-in absolute right-0 top-[34px] z-50 w-[310px] max-w-[calc(100vw-24px)] rounded-[13px] p-3 space-y-2.5 text-[12px]"
          style={{
            backgroundColor: 'var(--dl-elevated)',
            borderColor: 'var(--dl-border)',
          }}
        >
          <div className="flex items-center justify-between gap-2">
            <div className="font-semibold text-[13px]" style={{ color: 'var(--dl-text)' }}>
              后台任务队列
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                aria-label="刷新任务队列"
                disabled={loading}
                onClick={() => void refresh(true)}
                className="h-6 w-6 rounded inline-flex items-center justify-center hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              </button>
              <button
                type="button"
                aria-label="关闭任务队列"
                onClick={() => setOpen(false)}
                className="h-6 w-6 rounded inline-flex items-center justify-center hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {!available ? (
            <div
              className="rounded-lg border px-2.5 py-2 text-[12px]"
              style={{
                borderColor: 'var(--dl-border-soft)',
                backgroundColor: 'var(--dl-subtle)',
                color: 'var(--dl-text-muted)',
              }}
            >
              当前暂无活跃的后台任务队列服务；正在生成的对话可在会话内点击停止。
            </div>
          ) : jobs.length === 0 ? (
            <div className="py-5 text-center text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              当前没有运行中或排队的后台任务
            </div>
          ) : (
            <div className="max-h-[240px] overflow-y-auto space-y-1.5 pr-0.5">
              {jobs.map((job) => {
                const running = job.status === 'running' || job.status === 'queued' || job.status === 'cancelling';
                return (
                  <div
                    key={job.job_id}
                    className="rounded-lg border px-2.5 py-2 space-y-1"
                    style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-card)' }}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                          {job.title || job.kind}
                        </div>
                        <div className="text-[11.5px] flex items-center gap-1.5" style={{ color: 'var(--dl-text-muted)' }}>
                          <span>{statusText(job.status)}</span>
                          {job.progress !== null && job.progress !== undefined && (
                            <span className="dl-tabular">{Math.round(job.progress)}%</span>
                          )}
                        </div>
                      </div>
                      {running && job.cancellable !== false && (
                        <button
                          type="button"
                          disabled={cancellingId === job.job_id}
                          onClick={() => void handleCancelJob(job.job_id)}
                          className="dl-btn dl-btn-ghost dl-btn-sm shrink-0"
                        >
                          {cancellingId === job.job_id ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            '取消'
                          )}
                        </button>
                      )}
                    </div>
                    {job.message && (
                      <div className="text-[11.5px] leading-snug" style={{ color: 'var(--dl-text-secondary)' }}>
                        {job.message}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {notice && (
            <div
              role="status"
              className="rounded-lg border px-2.5 py-1.5 text-[11.5px] flex items-start gap-1.5 dl-status-warn"
            >
              <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
              <span>{notice}</span>
            </div>
          )}

          {/* Inline two-step Kill Switch (never uses native confirm dialog) */}
          <div className="pt-2 border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
            {confirmKill ? (
              <div
                data-testid="topbar-kill-confirm"
                className="rounded-lg border p-2 space-y-2 dl-status-err"
              >
                <div className="text-[11.5px] font-medium">
                  确认立即停止全部运行中的任务与对话？
                </div>
                <div className="flex items-center justify-end gap-1.5">
                  <button
                    type="button"
                    disabled={killing}
                    onClick={() => setConfirmKill(false)}
                    className="dl-btn dl-btn-ghost dl-btn-sm"
                  >
                    取消
                  </button>
                  <button
                    type="button"
                    data-testid="topbar-kill-confirm-btn"
                    disabled={killing}
                    onClick={() => void handleConfirmKillAll()}
                    className="dl-btn dl-btn-sm border"
                    style={{
                      backgroundColor: 'var(--dl-status-err)',
                      borderColor: 'var(--dl-status-err)',
                      color: 'var(--dl-bg)',
                    }}
                  >
                    {killing && <Loader2 className="h-3 w-3 animate-spin" />}
                    <span>确认全部停止</span>
                  </button>
                </div>
              </div>
            ) : (
              <button
                type="button"
                data-testid="topbar-kill-all-btn"
                onClick={() => setConfirmKill(true)}
                className="dl-btn dl-btn-outline dl-btn-sm w-full"
                style={{ color: 'var(--dl-status-err)' }}
              >
                <OctagonX className="h-3.5 w-3.5" />
                <span>全部停止</span>
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
