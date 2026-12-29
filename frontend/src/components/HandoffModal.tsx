import React, { useEffect, useMemo, useState } from 'react';
import { ArrowRightLeft, Check, Cpu, Loader2, Terminal, X } from 'lucide-react';
import { api } from '../api';
import { Badge, IconButton, ToggleSwitch } from './ui';
import type { CliAgentPublic, HandoffResponse, PublicConfig } from '../types';

interface Props {
  open: boolean;
  conversationId: string | null;
  conversationTitle: string;
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  onClose: () => void;
  onHandoffComplete: (
    res: HandoffResponse,
    opts: { runtimeKind: 'native' | 'cli'; engineId: string; autoRun: boolean },
  ) => void;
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
    const opts: { key: string; label: string; kind: 'native' | 'cli'; badge: string; ready?: boolean }[] = [
      {
        key: 'native:primary',
        label: `ProbeLab 主模型 (${config?.chat.model || '默认'})`,
        kind: 'native',
        badge: '内置工具',
        ready: true,
      },
    ];
    for (const p of (config?.model_pool || []).filter((m) => m.enabled)) {
      opts.push({
        key: `native:${p.id}`,
        label: p.name,
        kind: 'native',
        badge: p.model,
        ready: true,
      });
    }
    for (const a of cliAgents.filter((x) => x.enabled)) {
      opts.push({
        key: `cli:${a.id}`,
        label: a.name,
        kind: 'cli',
        badge: a.detected ? '就绪' : '需安装',
        ready: a.detected,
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
      className={`fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4 ${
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
        className={`dl-popover w-full max-w-lg rounded-xl overflow-hidden ${
          closing ? 'dl-sheet-out' : 'dl-sheet-in'
        }`}
      >
        <div
          className="px-5 py-3.5 border-b flex items-center justify-between gap-3"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
              <ArrowRightLeft className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
              <span>跨智能体任务交接</span>
            </div>
            <p className="text-[12px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
              将「{conversationTitle || '当前会话'}」上下文移交至另一引擎继续推进
            </p>
          </div>
          <IconButton
            size="md"
            label="关闭"
            icon={<X className="h-4 w-4" />}
            onClick={onClose}
          />
        </div>

        <div className="p-5 space-y-4">
          <div className="space-y-1.5">
            <div className="text-[12px] font-medium pl-0.5" style={{ color: 'var(--dl-text-muted)' }}>
              选择接力目标引擎
            </div>
            <div
              className="rounded-xl border overflow-hidden max-h-52 overflow-y-auto dl-hairline-list"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              {engineOptions.map((opt) => {
                const active = engineKey === opt.key;
                return (
                  <button
                    key={opt.key}
                    type="button"
                    onClick={() => setEngineKey(opt.key)}
                    className="w-full h-[38px] px-3 text-left flex items-center justify-between gap-2"
                    style={{
                      backgroundColor: active ? 'var(--dl-sel)' : undefined,
                      color: 'var(--dl-text)',
                    }}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      {opt.kind === 'cli' ? (
                        <Terminal className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                      ) : (
                        <Cpu className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                      )}
                      <span className="text-[13px] font-medium truncate">{opt.label}</span>
                    </span>
                    <span className="flex items-center gap-2 shrink-0">
                      <Badge
                        variant={opt.kind === 'cli' ? (opt.ready ? 'ok' : 'warn') : 'neutral'}
                        dot={opt.kind === 'cli'}
                        size="sm"
                      >
                        {opt.badge}
                      </Badge>
                      {active && <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-text)' }} />}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="text-[12px] font-medium pl-0.5 block" style={{ color: 'var(--dl-text-muted)' }}>
              交接说明（可选）
            </label>
            <textarea
              rows={3}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="告诉下一位智能体要接手做什么…"
              className="w-full rounded-lg border px-3 py-2 text-[13px] outline-none resize-none dl-interactive focus:border-[var(--dl-border-strong)]"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            />
          </div>

          <div
            className="rounded-xl border divide-y divide-[var(--dl-border-soft)]"
            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
          >
            <div className="px-3.5 py-2.5 flex items-center justify-between gap-4">
              <div className="min-w-0">
                <div className="text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
                  独立盲审模式（--isolated）
                </div>
                <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  不携带历史聊天偏见与项目记忆
                </div>
              </div>
              <ToggleSwitch
                checked={isolated}
                onChange={setIsolated}
                ariaLabel="启用独立盲审模式"
              />
            </div>
            <div className="px-3.5 py-2.5 flex items-center justify-between gap-4">
              <div className="min-w-0">
                <div className="text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
                  创建后立即自动执行
                </div>
                <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  关闭则仅带入输入框供核对
                </div>
              </div>
              <ToggleSwitch
                checked={autoRun}
                onChange={setAutoRun}
                ariaLabel="创建后立即自动执行"
              />
            </div>
          </div>
        </div>

        <div
          className="px-5 py-3 border-t flex items-center justify-end gap-2"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
        >
          <button
            type="button"
            onClick={onClose}
            className="dl-btn dl-btn-outline h-[30px]"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={submitting || !conversationId}
            className="dl-btn dl-btn-primary h-[30px] px-4"
          >
            {submitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ArrowRightLeft className="h-3.5 w-3.5" />}
            <span>{autoRun ? '立即交接并启动' : '生成交接线程'}</span>
          </button>
        </div>
      </form>
    </div>
  );
};
