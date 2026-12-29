import React, { useCallback, useEffect, useState } from 'react';
import {
  Check,
  Clock,
  Loader2,
  Play,
  RefreshCw,
  Square,
  Terminal,
  X,
} from 'lucide-react';
import { api } from '../api';
import { Badge, IconButton, StatusBanner } from './ui';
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
      <div className="flex-1 flex items-center justify-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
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
      <div
        className="px-1.5 pt-1 flex items-center justify-between text-[12px] dl-tabular"
        style={{ color: 'var(--dl-text-muted)' }}
      >
        <span>
          运行 {working.length} · 待批 {needsInput.length} · CLI {readyCli.length}
        </span>
        <IconButton
          size="xs"
          label="立即刷新调度台"
          icon={<RefreshCw className="h-3.5 w-3.5" />}
          onClick={() => void refresh(false)}
        />
      </div>

      {syncError && (
        <StatusBanner
          appearance="inline"
          variant="warning"
          onRetry={() => void refresh(false)}
        >
          状态同步受阻
        </StatusBanner>
      )}

      {/* 1. Needs Input */}
      {needsInput.length > 0 && (
        <div className="space-y-1.5">
          <div className="px-1.5 flex items-center justify-between text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
            <span>需你审批</span>
            <Badge variant="warn" dot size="sm">
              {needsInput.length}
            </Badge>
          </div>
          <div
            className="rounded-xl border overflow-hidden dl-hairline-list"
            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
          >
            {needsInput.map((item) => (
              <div
                key={item.conversation_id}
                onClick={() => onOpenConversation(item.conversation_id)}
                className="p-2.5 cursor-pointer dl-interactive hover:bg-[var(--dl-hover)] space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                    {item.title}
                  </span>
                  <span className="text-[11.5px] font-mono dl-tabular shrink-0" style={{ color: 'var(--dl-status-warn)' }}>
                    {fmtElapsed(item.elapsed_s)}
                  </span>
                </div>
                {(item.approvals || []).slice(0, 2).map((ap) => {
                  const k = `${item.conversation_id}:${ap.part_id}`;
                  return (
                    <div key={ap.part_id} className="space-y-1.5 pt-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                      <div
                        className="text-[11.5px] font-mono truncate"
                        style={{ color: 'var(--dl-text-secondary)' }}
                        title={ap.command}
                      >
                        {ap.tool}: {ap.command || ap.label}
                      </div>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={busyKey === k}
                          onClick={(e) => void handleDecision(item.conversation_id, ap.part_id, true, e)}
                          className="dl-btn dl-btn-sm dl-btn-primary flex-1 h-[26px] text-[12px]"
                        >
                          <Check className="h-3 w-3" />
                          <span>允许</span>
                        </button>
                        <button
                          type="button"
                          disabled={busyKey === k}
                          onClick={(e) => void handleDecision(item.conversation_id, ap.part_id, false, e)}
                          className="dl-btn dl-btn-sm dl-btn-outline flex-1 h-[26px] text-[12px]"
                        >
                          <X className="h-3 w-3" />
                          <span>拒绝</span>
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 2. Working Now */}
      <div className="space-y-1.5">
        <div className="px-1.5 flex items-center justify-between text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
          <span className="inline-flex items-center gap-1.5">
            <span>运行中</span>
            <span className="dl-tabular">({working.length})</span>
          </span>
        </div>
        {working.length === 0 ? (
          <div className="px-2 py-2 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
            当前没有运行中的任务
          </div>
        ) : (
          <div
            className="rounded-xl border overflow-hidden dl-hairline-list"
            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
          >
            {working.map((item) => {
              const active = activeConvId === item.conversation_id;
              return (
                <div
                  key={item.conversation_id}
                  onClick={() => onOpenConversation(item.conversation_id)}
                  className="p-2.5 cursor-pointer dl-interactive hover:bg-[var(--dl-hover)] space-y-1"
                  style={{ backgroundColor: active ? 'var(--dl-sel)' : undefined }}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="flex items-center gap-1.5 min-w-0">
                      <Badge variant="info" dot size="sm" className="px-1.5">
                        {fmtElapsed(item.elapsed_s)}
                      </Badge>
                      <span className="text-[12.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                        {item.title}
                      </span>
                    </span>
                    <IconButton
                      size="xs"
                      danger
                      disabled={busyKey === `stop:${item.conversation_id}`}
                      label="停止任务"
                      icon={<Square className="h-3 w-3 fill-current" />}
                      onClick={(e) => void handleStop(item.conversation_id, e)}
                    />
                  </div>
                  <div className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                    {item.agent_label}
                  </div>
                  {item.preview && (
                    <div className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-secondary)' }}>
                      {item.preview}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* 3. Quick-Launch Local CLI Agents */}
      {readyCli.length > 0 && (
        <div className="space-y-1.5">
          <div className="px-1.5 flex items-center gap-1.5 text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
            <Terminal className="h-3.5 w-3.5" />
            <span>本机就绪 CLI ({readyCli.length})</span>
          </div>
          <div
            className="rounded-xl border overflow-hidden dl-hairline-list"
            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
          >
            {readyCli.map((ag) => (
              <button
                key={ag.id}
                type="button"
                onClick={() => onQuickStartCli(ag.id)}
                className="w-full h-[32px] flex items-center justify-between gap-2 px-2.5 text-left"
                title={`使用 ${ag.name} 启动新会话`}
              >
                <span className="flex items-center gap-2 min-w-0">
                  <CliKindGlyph kind={ag.kind as CliAgentKind} className="h-3.5 w-3.5 shrink-0" />
                  <span className="text-[12.5px] truncate" style={{ color: 'var(--dl-text)' }}>
                    {ag.name}
                  </span>
                </span>
                <Play className="h-3 w-3 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
              </button>
            ))}
          </div>
        </div>
      )}

      {/* 4. Recent Completed Threads */}
      {recentDone.length > 0 && (
        <div className="space-y-1">
          <div className="px-1.5 flex items-center gap-1.5 text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
            <Clock className="h-3.5 w-3.5" />
            <span>最近线程 ({recentDone.length})</span>
          </div>
          <div className="space-y-px">
            {recentDone.slice(0, 12).map((item) => {
              const isDone = item.status === 'done';
              const active = activeConvId === item.conversation_id;
              return (
                <button
                  key={item.conversation_id}
                  type="button"
                  onClick={() => onOpenConversation(item.conversation_id)}
                  className="w-full h-[30px] flex items-center gap-2 px-2.5 rounded-lg text-left dl-interactive hover:bg-[var(--dl-hover)]"
                  style={{
                    backgroundColor: active ? 'var(--dl-sel)' : undefined,
                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                  }}
                >
                  <span
                    aria-hidden="true"
                    className="h-1.5 w-1.5 rounded-full shrink-0"
                    style={{ backgroundColor: isDone ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)' }}
                  />
                  <span className="text-[12.5px] truncate flex-1">{item.title}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
