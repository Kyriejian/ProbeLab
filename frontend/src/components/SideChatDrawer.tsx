import React, { useEffect, useRef, useState } from 'react';
import { ArrowUp, Copy, Loader2, MessageSquareDashed, Sparkles, Trash2, X } from 'lucide-react';
import { api } from '../api';
import type { PublicConfig } from '../types';
import { MarkdownRenderer } from './MarkdownRenderer';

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
        className="px-4 py-3 border-b space-y-2"
        style={{ borderColor: 'var(--dl-border)' }}
      >
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-[14px] font-semibold" style={{ color: 'var(--dl-text)' }}>
              <MessageSquareDashed className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
              <span>旁白研究 (Side Chat)</span>
            </div>
            <div className="text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
              携带「{conversationTitle || '当前会话'}」上下文 · 不污染主实验流
            </div>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {turns.length > 0 && (
              <button
                type="button"
                onClick={() => setTurns([])}
                className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-muted)' }}
                title="清空旁白"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
              title="关闭旁白 (Ctrl+Alt+S)"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
        {poolOptions.length > 0 && (
          <div className="flex items-center gap-2 text-[12px]">
            <span style={{ color: 'var(--dl-text-muted)' }}>旁白模型</span>
            <select
              value={modelProfileId}
              onChange={(e) => setModelProfileId(e.target.value)}
              className="flex-1 rounded-lg border px-2 py-1 text-[12px] outline-none"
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
          <div
            className="rounded-2xl p-4 border border-dashed space-y-2 text-[13px]"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
          >
            <div className="flex items-center gap-1.5 font-medium" style={{ color: 'var(--dl-text)' }}>
              <Sparkles className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
              <span>随时在主线旁追问</span>
            </div>
            <p style={{ color: 'var(--dl-text-muted)' }}>
              核对公式推导、查证术语口径、检查代码边界或追问某篇参考文献细节，所有讨论仅留在旁白抽屉，不打断主科研线程。
            </p>
          </div>
        ) : (
          turns.map((t) => (
            <div key={t.id} className={t.role === 'user' ? 'flex justify-end' : 'space-y-1.5'}>
              {t.role === 'user' ? (
                <div
                  className="rounded-2xl px-3.5 py-2 text-[13.5px] max-w-[88%]"
                  style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                >
                  {t.content}
                </div>
              ) : (
                <div
                  className="dl-card rounded-2xl p-3.5 space-y-2 text-[13.5px]"
                  style={{ borderColor: 'var(--dl-border)' }}
                >
                  <MarkdownRenderer content={t.content} />
                  <div className="flex items-center justify-between pt-1 border-t text-[11.5px]" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}>
                    <span>{t.model || 'Side Chat'}</span>
                    <button
                      type="button"
                      onClick={() => {
                        onInsertToComposer(t.content);
                        onShowToast('已将旁白结论带入主输入框');
                      }}
                      className="inline-flex items-center gap-1 hover:underline"
                      style={{ color: 'var(--dl-accent)' }}
                    >
                      <Copy className="h-3 w-3" /> 带入主对话
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))
        )}
        {sending && (
          <div className="flex items-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> 旁白思考中…
          </div>
        )}
        <div ref={endRef} />
      </div>

      <form
        onSubmit={handleSend}
        className="p-3 border-t flex items-center gap-2"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-bg)' }}
      >
        <input
          ref={inputRef}
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="快速追问概念、公式或细节…"
          disabled={sending}
          className="flex-1 rounded-xl px-3 py-2 text-[13.5px] border outline-none"
          style={{
            backgroundColor: 'var(--dl-subtle)',
            borderColor: 'var(--dl-border)',
            color: 'var(--dl-text)',
          }}
        />
        <button
          type="submit"
          disabled={sending || !input.trim()}
          className="h-9 w-9 rounded-xl flex items-center justify-center shrink-0 transition disabled:opacity-45"
          style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
          title="发送旁白追问"
        >
          <ArrowUp className="h-4 w-4" />
        </button>
      </form>
    </aside>
  );
};
