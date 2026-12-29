import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Clock,
  Loader2,
  Play,
  RefreshCw,
  Square,
  Terminal,
  X,
} from 'lucide-react';
import { api } from '../api';
import type { CliAgentKind, DispatchSnapshot } from '../types';
import { CliKindGlyph } from './RuntimeModelPicker';

interface Props {
  activeConvId?: string | null;
  onOpenConversation: (cid: string) => void;
  onQuickStartCli: (cliId: string) => void;
  onShowToast: (msg: string) => void;
}

const fmtElapsed = (sec?: number) => {
  if (!sec || sec < 0) return '0s';
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}m ${s}s`;
};

export const AgentDispatchSidebar: React.FC<Props> = ({
  activeConvId,
  onOpenConversation,
  onQuickStartCli,
  onShowToast,
}) => {
  const [snap, setSnap] = useState<DispatchSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncError, setSyncError] = useState(false);
  const [busyKey, setBusyKey] = useState('');

  const refresh = useCallback(async (silent = true) => {
    if (!silent) setLoading(true);
    try {
      const data = await api.getHarnessDispatch();
      setSnap(data);
      setSyncError(false);
    } catch {
      setSyncError(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh(false);
    const timer = window.setInterval(() => {
      void refresh(true);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const handleDecision = async (cid: string, partId: string, allow: boolean, e: React.MouseEvent) => {
    e.stopPropagation();
    const key = `${cid}:${partId}`;
    setBusyKey(key);
    try {
      await api.decide(cid, partId, allow);
      onShowToast(allow ? '已批准该工具/命令继续执行' : '已拒绝该工具/命令');
      await refresh(true);
    } catch (err: any) {
      onShowToast(err.message || '审批操作失败');
    } finally {
      setBusyKey('');
    }
  };

  const handleStop = async (cid: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setBusyKey(`stop:${cid}`);
    try {
      await api.stopConversation(cid);
      onShowToast('已发送停止指令');
      await refresh(true);
    } catch (err: any) {
      onShowToast(err.message || '停止失败');
    } finally {
      setBusyKey('');
    }
  };

  if (loading && !snap) {
    return (
      <div className="flex-1 flex items-center justify-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
        <span>加载调度态…</span>
      </div>
    );
  }

  const needsInput = snap?.needs_input || [];
  const working = snap?.working || [];
  const recentDone = snap?.recent_done || [];
  const readyCli = snap?.ready_cli_agents || [];

  return (
    <div className="flex-1 overflow-y-auto px-2.5 pb-3 space-y-4">
      {/* Header Telemetry Bar */}
      <div className="px-1.5 pt-1 flex items-center justify-between text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
        <span>
          运行 {working.length} · 待批 {needsInput.length} · CLI {readyCli.length}
        </span>
        <button
          type="button"
          onClick={() => void refresh(false)}
          className="p-1 rounded-md hover:bg-[var(--dl-hover)] transition"
          title="立即刷新调度台"
        >
          <RefreshCw className="h-3.5 w-3.5" />
        </button>
      </div>

      {syncError && (
        <button
          type="button"
          onClick={() => void refresh(false)}
          className="w-full rounded-lg border px-2.5 py-1.5 text-left text-[12px] dl-status-warn flex items-center justify-between gap-2"
          role="status"
        >
          <span>状态同步受阻，点击重试</span>
          <RefreshCw className="h-3 w-3 shrink-0" />
        </button>
      )}

      {/* 1. Needs Input (Highest Attention Bucket) */}
      {needsInput.length > 0 && (
        <div className="space-y-1.5">
          <div className="px-1.5 flex items-center gap-1.5 text-[12px] font-medium text-amber-600 dark:text-amber-400">
            <AlertCircle className="h-3.5 w-3.5" />
            <span>需你审批 ({needsInput.length})</span>
          </div>
          {needsInput.map((item) => (
            <div
              key={item.conversation_id}
              onClick={() => onOpenConversation(item.conversation_id)}
              className="rounded-xl p-2.5 border cursor-pointer transition space-y-2 bg-amber-500/8 border-amber-500/30 hover:border-amber-500/55"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                  {item.title}
                </span>
                <span className="text-[11px] font-mono shrink-0 text-amber-700 dark:text-amber-300">
                  {fmtElapsed(item.elapsed_s)}
                </span>
              </div>
              {(item.approvals || []).slice(0, 2).map((ap) => {
                const k = `${item.conversation_id}:${ap.part_id}`;
                return (
                  <div
                    key={ap.part_id}
                    className="rounded-lg p-2 space-y-1.5 border"
                    style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                  >
                    <div className="text-[11.5px] font-mono truncate" style={{ color: 'var(--dl-text-secondary)' }} title={ap.command}>
                      {ap.tool}: {ap.command || ap.label}
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={busyKey === k}
                        onClick={(e) => void handleDecision(item.conversation_id, ap.part_id, true, e)}
                        className="flex-1 inline-flex items-center justify-center gap-1 py-1 rounded-lg text-[11.5px] font-medium bg-emerald-600 hover:bg-emerald-500 text-white disabled:opacity-50"
                      >
                        <Check className="h-3 w-3" /> 允许
                      </button>
                      <button
                        type="button"
                        disabled={busyKey === k}
                        onClick={(e) => void handleDecision(item.conversation_id, ap.part_id, false, e)}
                        className="flex-1 inline-flex items-center justify-center gap-1 py-1 rounded-lg text-[11.5px] border hover:bg-rose-500/10 hover:text-rose-600"
                        style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                      >
                        <X className="h-3 w-3" /> 拒绝
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      )}

      {/* 2. Working Now */}
      <div className="space-y-1.5">
        <div className="px-1.5 flex items-center gap-1.5 text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
          <Loader2 className={`h-3.5 w-3.5 ${working.length ? 'animate-spin' : ''}`} style={{ color: working.length ? 'var(--dl-accent)' : undefined }} />
          <span>运行中 ({working.length})</span>
        </div>
        {working.length === 0 ? (
          <div
            className="mx-1 rounded-xl px-3 py-2.5 text-[12.5px] border border-dashed"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
          >
            当前没有运行中的 Agent 任务
          </div>
        ) : (
          working.map((item) => (
            <div
              key={item.conversation_id}
              onClick={() => onOpenConversation(item.conversation_id)}
              className="rounded-xl p-2.5 border cursor-pointer transition space-y-1.5 hover:bg-[var(--dl-hover)]"
              style={{
                borderColor: activeConvId === item.conversation_id ? 'var(--dl-accent)' : 'var(--dl-border)',
                backgroundColor: activeConvId === item.conversation_id ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
              }}
            >
              <div className="flex items-center justify-between gap-1.5">
                <span className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                  {item.title}
                </span>
                <button
                  type="button"
                  disabled={busyKey === `stop:${item.conversation_id}`}
                  onClick={(e) => void handleStop(item.conversation_id, e)}
                  className="p-1 rounded-md hover:bg-rose-500/15 hover:text-rose-500 shrink-0"
                  style={{ color: 'var(--dl-text-muted)' }}
                  title="停止任务"
                >
                  <Square className="h-3 w-3 fill-current" />
                </button>
              </div>
              <div className="flex items-center justify-between text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                <span className="truncate">{item.agent_label}</span>
                <span className="font-mono shrink-0">{fmtElapsed(item.elapsed_s)}</span>
              </div>
              {item.preview && (
                <div className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-secondary)' }}>
                  {item.preview}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {/* 3. Quick-Launch Local CLI Agents (Herdr Pool) */}
      {readyCli.length > 0 && (
        <div className="space-y-1.5">
          <div className="px-1.5 flex items-center gap-1.5 text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
            <Terminal className="h-3.5 w-3.5" />
            <span>本机就绪 CLI 代理 ({readyCli.length})</span>
          </div>
          <div className="space-y-1">
            {readyCli.map((ag) => (
              <button
                key={ag.id}
                type="button"
                onClick={() => onQuickStartCli(ag.id)}
                className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl text-left transition hover:bg-[var(--dl-hover)] border"
                style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                title={`立即使用 ${ag.name} 启动新科研会话`}
              >
                <span className="flex items-center gap-2 min-w-0">
                  <CliKindGlyph kind={ag.kind as CliAgentKind} className="h-3.5 w-3.5 shrink-0" />
                  <span className="text-[13px] truncate" style={{ color: 'var(--dl-text)' }}>
                    {ag.name}
                  </span>
                </span>
                <Play className="h-3 w-3 shrink-0" style={{ color: 'var(--dl-accent)' }} />
              </button>
            ))}
          </div>
        </div>
      )}

      {/* 4. Recent Completed Threads */}
      {recentDone.length > 0 && (
        <div className="space-y-1">
          <div className="px-1.5 flex items-center gap-1.5 text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
            <Clock className="h-3.5 w-3.5" />
            <span>最近线程 ({recentDone.length})</span>
          </div>
          <div className="space-y-0.5">
            {recentDone.slice(0, 12).map((item) => {
              const isDone = item.status === 'done';
              const active = activeConvId === item.conversation_id;
              return (
                <button
                  key={item.conversation_id}
                  type="button"
                  onClick={() => onOpenConversation(item.conversation_id)}
                  className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-xl text-left transition hover:bg-[var(--dl-hover)]"
                  style={{
                    backgroundColor: active ? 'var(--dl-hover)' : undefined,
                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                  }}
                >
                  {isDone ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                  ) : (
                    <span className="h-1.5 w-1.5 rounded-full shrink-0" style={{ backgroundColor: 'var(--dl-text-muted)' }} />
                  )}
                  <span className="text-[13px] truncate flex-1">{item.title}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
