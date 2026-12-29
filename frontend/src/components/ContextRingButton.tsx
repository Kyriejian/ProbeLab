import React, { useEffect, useRef, useState } from 'react';
import { BookOpen, EyeOff, Minimize2 } from 'lucide-react';
import { api } from '../api';
import type { ContextUsageInfo } from '../types';
import { Badge } from './ui';

interface Props {
  conversationId: string | null;
  messageCount: number;
  disabled?: boolean;
  onCompactNow: () => void;
}

export const ContextRingButton: React.FC<Props> = ({
  conversationId,
  messageCount,
  disabled,
  onCompactNow,
}) => {
  const [info, setInfo] = useState<ContextUsageInfo | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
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

  useEffect(() => {
    if (!conversationId) {
      setInfo(null);
      return;
    }
    let cancelled = false;
    setLoadError(false);
    api
      .getContextUsage(conversationId)
      .then((res) => {
        if (!cancelled) {
          setInfo(res);
          setLoadError(false);
        }
      })
      .catch(() => {
        if (!cancelled) setLoadError(true);
      });
    return () => {
      cancelled = true;
    };
  }, [conversationId, messageCount]);

  if (!conversationId) return null;
  if (!info) {
    if (!loadError) return null;
    return (
      <span
        className="text-[11.5px] px-1.5"
        style={{ color: 'var(--dl-status-warn)' }}
        title="上下文占用信息暂不可用"
      >
        上下文未知
      </span>
    );
  }

  const pct = Math.min(100, Math.max(2, info.percent));
  const r = 7;
  const circ = 2 * Math.PI * r;
  const offset = circ * (1 - pct / 100);
  const strokeColor = pct >= 82 ? 'var(--dl-status-err)' : pct >= 65 ? 'var(--dl-status-warn)' : 'var(--dl-accent)';

  return (
    <div ref={rootRef} className="relative" data-dl-popover-anchor>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={`上下文占用 ${info.percent}%`}
        className="h-7 px-1.5 rounded-md inline-flex items-center gap-1 transition hover:bg-[var(--dl-hover)]"
        style={{ backgroundColor: open ? 'var(--dl-hover)' : 'transparent' }}
        title={`上下文占用 ${info.percent}% (${info.used_tokens.toLocaleString()} / ${info.context_window.toLocaleString()} tokens)`}
      >
        <svg width="16" height="16" viewBox="0 0 18 18" className="-rotate-90 shrink-0" aria-hidden="true">
          <circle cx="9" cy="9" r={r} fill="none" stroke="var(--dl-border-strong)" strokeWidth="2" opacity="0.45" />
          <circle
            cx="9"
            cy="9"
            r={r}
            fill="none"
            stroke={strokeColor}
            strokeWidth="2"
            strokeDasharray={circ}
            strokeDashoffset={offset}
            strokeLinecap="round"
          />
        </svg>
        <span className="text-[11.5px] font-mono dl-tabular hidden sm:inline" style={{ color: 'var(--dl-text-muted)' }}>
          {info.percent}%
        </span>
      </button>

      {open && (
        <div className="dl-popover dl-pop-in absolute bottom-9 right-0 z-50 w-72 rounded-xl p-3.5 space-y-3 text-[12.5px]">
          <div className="flex items-center justify-between">
            <span className="font-semibold" style={{ color: 'var(--dl-text)' }}>
              上下文窗口占用
            </span>
            <span className="font-mono font-medium dl-tabular" style={{ color: strokeColor }}>
              {info.percent}%
            </span>
          </div>

          <div className="h-1.5 w-full rounded-full overflow-hidden" style={{ backgroundColor: 'var(--dl-subtle)' }}>
            <div className="h-full rounded-full transition-all" style={{ width: `${pct}%`, backgroundColor: strokeColor }} />
          </div>

          <div className="space-y-1 font-mono text-[12px] dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
            <div className="flex justify-between">
              <span>总估算 Token</span>
              <span>
                {info.used_tokens.toLocaleString()} / {info.context_window.toLocaleString()}
              </span>
            </div>
            <div className="flex justify-between">
              <span>系统与知识代谢</span>
              <span>{info.system_and_memory_tokens.toLocaleString()}</span>
            </div>
            <div className="flex justify-between">
              <span>对话与工具产物</span>
              <span>{(info.conversation_tokens + info.tool_tokens).toLocaleString()}</span>
            </div>
          </div>

          <div
            className="flex items-center justify-between gap-2 pt-2 border-t text-[12px]"
            style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
          >
            {info.isolated ? (
              <span className="inline-flex items-center gap-1.5 min-w-0">
                <Badge variant="neutral" size="sm" icon={<EyeOff className="h-3 w-3" />}>
                  盲审隔离
                </Badge>
                <span className="text-[11.5px] truncate">已屏蔽项目记忆</span>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5">
                <BookOpen className="h-3.5 w-3.5 shrink-0" style={{ color: info.auto_inject_knowledge ? 'var(--dl-text-secondary)' : 'var(--dl-text-muted)' }} />
                <span>知识代谢：{info.auto_inject_knowledge ? `${info.active_knowledge_cards} 张注入中` : '已暂停'}</span>
              </span>
            )}
          </div>

          <button
            type="button"
            disabled={disabled || info.message_count < 2}
            onClick={() => {
              setOpen(false);
              onCompactNow();
            }}
            className="dl-btn dl-btn-outline w-full rounded-lg"
          >
            <Minimize2 className="h-3.5 w-3.5" /> 立即压缩上下文 (/compact)
          </button>
        </div>
      )}
    </div>
  );
};
