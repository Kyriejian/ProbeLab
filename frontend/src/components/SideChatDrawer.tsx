import React, { useEffect, useRef, useState } from 'react';
import { ArrowUp, Copy, Loader2, MessageSquareDashed, Trash2, X } from 'lucide-react';
import { api } from '../api';
import type { PublicConfig } from '../types';
import { MarkdownRenderer } from './MarkdownRenderer';
import { EmptyState, IconButton } from './ui';

interface SideTurn {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  model?: string;
}

interface Props {
  open: boolean;
  conversationId: string | null;
  conversationTitle: string;
  config?: PublicConfig | null;
  onClose: () => void;
  onInsertToComposer: (text: string) => void;
  onShowToast: (msg: string) => void;
}

export const SideChatDrawer: React.FC<Props> = ({
  open,
  conversationId,
  conversationTitle,
  config,
  onClose,
  onInsertToComposer,
  onShowToast,
}) => {
  const [turns, setTurns] = useState<SideTurn[]>([]);
  const [input, setInput] = useState('');
  const [modelProfileId, setModelProfileId] = useState('primary');
  const [sending, setSending] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open) {
      window.setTimeout(() => inputRef.current?.focus(), 60);
    }
  }, [open]);

  useEffect(() => {
    setTurns([]);
  }, [conversationId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [turns.length]);

  if (!open) return null;

  const handleSend = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const q = input.trim();
    if (!q || sending) return;
    if (!conversationId) {
      onShowToast('请先开启或选择一个科研会话，再使用旁白问答');
      return;
    }
    const nextHistory = turns.map((t) => ({ role: t.role, content: t.content }));
    setTurns((prev) => [...prev, { id: `u_${Date.now()}`, role: 'user', content: q }]);
    setInput('');
    setSending(true);
    try {
      const res = await api.sideChat(conversationId, {
        question: q,
        history: nextHistory,
        model_profile_id: modelProfileId === 'primary' ? '' : modelProfileId,
      });
      setTurns((prev) => [
        ...prev,
        { id: `a_${Date.now()}`, role: 'assistant', content: res.answer, model: res.model },
      ]);
    } catch (err: any) {
      onShowToast(err.message || '旁白追问失败');
      setTurns((prev) => [
        ...prev,
        { id: `e_${Date.now()}`, role: 'assistant', content: `请求未完成：${err.message || '未知错误'}` },
      ]);
    } finally {
      setSending(false);
    }
  };

  const poolOptions = (config?.model_pool || []).filter((m) => m.enabled);

  return (
    <aside
      className="w-[376px] max-w-[92vw] h-full shrink-0 border-l flex flex-col dl-slide-right"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
    >
      <div
        className="px-4 py-3 border-b space-y-2 shrink-0"
        style={{ borderColor: 'var(--dl-border)' }}
      >
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-[14px] font-semibold" style={{ color: 'var(--dl-text)' }}>
              <MessageSquareDashed className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
              <span>旁白追问</span>
            </div>
            <div className="text-[12px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
              携带「{conversationTitle || '当前会话'}」上下文 · 不污染主实验流
            </div>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {turns.length > 0 && (
              <IconButton
                size="sm"
                danger
                label="清空旁白"
                icon={<Trash2 className="h-3.5 w-3.5" />}
                onClick={() => setTurns([])}
              />
            )}
            <IconButton
              size="sm"
              label="关闭旁白 (Ctrl+Alt+S)"
              icon={<X className="h-4 w-4" />}
              onClick={onClose}
            />
          </div>
        </div>
        {poolOptions.length > 0 && (
          <div className="flex items-center gap-2 text-[12px]">
            <span className="shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
              模型
            </span>
            <select
              value={modelProfileId}
              onChange={(e) => setModelProfileId(e.target.value)}
              className="flex-1 h-[28px] rounded-lg border px-2 text-[12px] outline-none"
              style={{
                backgroundColor: 'var(--dl-card)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            >
              <option value="primary">主对话模型 ({config?.chat.model || '默认'})</option>
              {poolOptions.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} ({m.model})
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-3">
        {turns.length === 0 ? (
          <div className="h-full flex items-center justify-center">
            <EmptyState
              compact
              icon={<MessageSquareDashed className="h-6 w-6" />}
              title="随时在主线旁追问"
              description="核对公式推导、查证术语口径或追问文献细节，所有讨论仅留在旁白抽屉，不打断主科研线程。"
            />
          </div>
        ) : (
          turns.map((t) => (
            <div key={t.id} className={t.role === 'user' ? 'flex justify-end' : 'space-y-1.5'}>
              {t.role === 'user' ? (
                <div
                  className="rounded-xl px-3 py-2 text-[13px] max-w-[88%]"
                  style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                >
                  {t.content}
                </div>
              ) : (
                <div
                  className="rounded-xl border p-3 space-y-2 text-[13px]"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                >
                  <MarkdownRenderer content={t.content} />
                  <div
                    className="flex items-center justify-between pt-1.5 border-t text-[11.5px]"
                    style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
                  >
                    <span className="font-mono truncate">{t.model || '旁白追问'}</span>
                    <button
                      type="button"
                      onClick={() => {
                        onInsertToComposer(t.content);
                        onShowToast('已将旁白结论带入主输入框');
                      }}
                      className="dl-btn dl-btn-sm dl-btn-ghost h-[24px] px-1.5 text-[11.5px] shrink-0"
                    >
                      <Copy className="h-3 w-3" />
                      <span>带入主对话</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))
        )}
        {sending && (
          <div className="flex items-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> 旁白思考中…
          </div>
        )}
        <div ref={endRef} />
      </div>

      <form
        onSubmit={handleSend}
        className="p-3 border-t shrink-0"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-bg)' }}
      >
        <div
          className="flex items-center gap-1.5 rounded-xl border h-[38px] pl-3 pr-1.5 dl-interactive focus-within:border-[var(--dl-border-strong)]"
          style={{
            backgroundColor: 'var(--dl-card)',
            borderColor: 'var(--dl-border)',
          }}
        >
          <input
            ref={inputRef}
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="快速追问概念、公式或细节…"
            disabled={sending}
            className="dl-input-bare flex-1 min-w-0 bg-transparent text-[13px] outline-none"
            style={{ color: 'var(--dl-text)' }}
          />
          <button
            type="submit"
            disabled={sending || !input.trim()}
            aria-label="发送旁白追问"
            className="h-7 w-7 rounded-lg flex items-center justify-center shrink-0 dl-interactive disabled:opacity-40"
            style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
          >
            <ArrowUp className="h-3.5 w-3.5" />
          </button>
        </div>
      </form>
    </aside>
  );
};
