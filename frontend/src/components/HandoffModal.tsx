import React, { useEffect, useMemo, useState } from 'react';
import { ArrowRightLeft, EyeOff, Loader2, Sparkles, Terminal, X } from 'lucide-react';
import { api } from '../api';
import type { CliAgentPublic, HandoffResponse, PublicConfig } from '../types';

interface Props {
  open: boolean;
  conversationId: string | null;
  conversationTitle: string;
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  onClose: () => void;
  onHandoffComplete: (res: HandoffResponse, opts: { runtimeKind: 'native' | 'cli'; engineId: string; autoRun: boolean }) => void;
  onShowToast: (msg: string) => void;
}

export const HandoffModal: React.FC<Props> = ({
  open,
  conversationId,
  conversationTitle,
  config,
  cliAgents,
  onClose,
  onHandoffComplete,
  onShowToast,
}) => {
  const [rendered, setRendered] = useState(open);
  const [closing, setClosing] = useState(false);
  const [engineKey, setEngineKey] = useState('native:primary');
  const [note, setNote] = useState('');
  const [isolated, setIsolated] = useState(false);
  const [autoRun, setAutoRun] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (open) {
      setRendered(true);
      setClosing(false);
      setNote('');
      setIsolated(false);
      const firstReadyCli = cliAgents.find((a) => a.detected && a.enabled);
      setEngineKey(firstReadyCli ? `cli:${firstReadyCli.id}` : 'native:primary');
    } else if (rendered) {
      setClosing(true);
      const t = window.setTimeout(() => {
        setRendered(false);
        setClosing(false);
      }, 160);
      return () => window.clearTimeout(t);
    }
  }, [open, rendered, cliAgents]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const engineOptions = useMemo(() => {
    const opts: { key: string; label: string; kind: 'native' | 'cli'; badge: string }[] = [
      {
        key: 'native:primary',
        label: `ProbeLab 主模型 (${config?.chat.model || '默认'})`,
        kind: 'native',
        badge: '内置全工具',
      },
    ];
    for (const p of (config?.model_pool || []).filter((m) => m.enabled)) {
      opts.push({
        key: `native:${p.id}`,
        label: p.name,
        kind: 'native',
        badge: p.model,
      });
    }
    for (const a of cliAgents.filter((x) => x.enabled)) {
      opts.push({
        key: `cli:${a.id}`,
        label: a.name,
        kind: 'cli',
        badge: a.detected ? '本机就绪' : '需安装',
      });
    }
    return opts;
  }, [config, cliAgents]);

  if (!rendered) return null;

  const handleConfirm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!conversationId || submitting) return;
    const [rk, eid] = engineKey.split(':');
    const runtimeKind: 'native' | 'cli' = rk === 'cli' ? 'cli' : 'native';
    const engineId = eid || 'primary';
    setSubmitting(true);
    try {
      const res = await api.handoffConversation(conversationId, {
        target_runtime_kind: runtimeKind,
        target_engine_id: engineId,
        note: note.trim(),
        isolated,
        auto_run: autoRun,
      });
      onHandoffComplete(res, { runtimeKind, engineId, autoRun });
      onClose();
    } catch (err: any) {
      onShowToast(err.message || '交接失败');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className={`fixed inset-0 z-50 bg-black/32 backdrop-blur-[5px] flex items-center justify-center p-4 ${
        closing ? 'dl-overlay-out' : 'dl-overlay-in'
      }`}
      onClick={onClose}
    >
      <form
        onSubmit={handleConfirm}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="跨智能体任务交接"
        className={`dl-popover w-full max-w-lg rounded-[24px] overflow-hidden ${
          closing ? 'dl-sheet-out' : 'dl-sheet-in'
        }`}
      >
        <div
          className="px-5 py-4 border-b flex items-center justify-between gap-3"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-[15.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
              <ArrowRightLeft className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
              <span>跨智能体接力交接 (Handoff)</span>
            </div>
            <p className="text-[12.5px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
              把「{conversationTitle || '当前会话'}」的上下文精华移交给另一台 Agent / CLI 继续推进
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="h-8 w-8 rounded-full flex items-center justify-center hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-5 space-y-4">
          <div className="space-y-2">
            <label className="text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
              选择接力目标引擎
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-48 overflow-y-auto pr-0.5">
              {engineOptions.map((opt) => {
                const active = engineKey === opt.key;
                return (
                  <button
                    key={opt.key}
                    type="button"
                    onClick={() => setEngineKey(opt.key)}
                    className="dl-interactive rounded-xl border px-3 py-2.5 text-left flex items-center justify-between gap-2"
                    style={{
                      backgroundColor: active ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                      borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      {opt.kind === 'cli' ? (
                        <Terminal className="h-3.5 w-3.5 text-indigo-500 shrink-0" />
                      ) : (
                        <Sparkles className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                      )}
                      <span className="text-[13px] font-medium truncate">{opt.label}</span>
                    </span>
                    <span className="text-[11px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                      {opt.badge}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
              交接说明（可选）
            </label>
            <textarea
              rows={3}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="告诉下一位智能体要接手做什么（如：基于已有模拟脚本在终端完成 5 组参数扫描并绘图）"
              className="w-full rounded-xl border px-3 py-2 text-[13.5px] outline-none resize-none"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border-strong)',
                color: 'var(--dl-text)',
              }}
            />
          </div>

          <div className="space-y-2 pt-0.5">
            <label className="flex items-center gap-2 text-[13px] cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
              <input
                type="checkbox"
                checked={isolated}
                onChange={(e) => setIsolated(e.target.checked)}
                className="accent-violet-600"
              />
              <EyeOff className="h-3.5 w-3.5 text-violet-500" />
              <span>以独立盲审模式 (--isolated) 交接（不携带历史聊天偏见与项目记忆）</span>
            </label>

            <label className="flex items-center gap-2 text-[13px] cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
              <input
                type="checkbox"
                checked={autoRun}
                onChange={(e) => setAutoRun(e.target.checked)}
                className="accent-sky-600"
              />
              <span>创建接力线程后立即自动执行（取消勾选则带入输入框供核对）</span>
            </label>
          </div>
        </div>

        <div
          className="px-5 py-3.5 border-t flex items-center justify-end gap-2.5"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
        >
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border px-4 py-2 text-[13.5px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          >
            取消
          </button>
          <button
            type="submit"
            disabled={submitting || !conversationId}
            className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[13.5px] font-medium disabled:opacity-50"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowRightLeft className="h-4 w-4" />}
            <span>{autoRun ? '立即交接并启动' : '生成交接线程'}</span>
          </button>
        </div>
      </form>
    </div>
  );
};
