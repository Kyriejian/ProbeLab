import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  EyeOff,
  Loader2,
  Play,
  ShieldCheck,
  X,
} from 'lucide-react';
import type { ReadyPreviewResponse } from '../../types';

interface Props {
  open: boolean;
  loading: boolean;
  error: string;
  preview: ReadyPreviewResponse | null;
  submitting: boolean;
  onClose: () => void;
  onRefresh: () => void;
  onConfirm: (cardIds: string[]) => void;
}

export const RunReadyModal: React.FC<Props> = ({
  open,
  loading,
  error,
  preview,
  submitting,
  onClose,
  onRefresh,
  onConfirm,
}) => {
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  useEffect(() => {
    if (preview) {
      setSelectedIds(preview.planned_card_ids || []);
    } else {
      setSelectedIds([]);
    }
  }, [preview]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !submitting) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, submitting, onClose]);

  if (!open) return null;

  const toggleId = (cid: string) => {
    setSelectedIds((prev) => (prev.includes(cid) ? prev.filter((x) => x !== cid) : [...prev, cid]));
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50"
      onClick={() => {
        if (!submitting) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="run-ready-title"
        data-testid="run-ready-modal"
        onClick={(e) => e.stopPropagation()}
        className="dl-card rounded-2xl w-full max-w-xl max-h-[85vh] flex flex-col overflow-hidden shadow-2xl dl-pop-in"
      >
        {/* Header */}
        <div
          className="px-5 py-4 border-b flex items-center justify-between gap-3 shrink-0"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <div className="min-w-0">
            <h2 id="run-ready-title" className="text-[16px] font-semibold" style={{ color: 'var(--dl-text)' }}>
              运行就绪任务 · 派发前确认
            </h2>
            <p className="text-[12px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
              确认后仅派发下方勾选的就绪任务，不会后台自动续跑后续排队项。
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭派发确认框"
            disabled={submitting}
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-muted)' }}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
          {loading ? (
            <div className="py-8 flex items-center justify-center gap-2 text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>正在检查就绪任务与项目并发余量…</span>
            </div>
          ) : error ? (
            <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 flex items-center justify-between gap-2 text-[13px] text-rose-300">
              <span>{error}</span>
              <button
                type="button"
                onClick={onRefresh}
                className="px-2.5 py-1 rounded-lg border border-rose-500/40 text-[12px] hover:bg-rose-500/15"
              >
                重试
              </button>
            </div>
          ) : preview ? (
            <>
              {/* Concurrency Summary */}
              <div
                className="rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px]"
                style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
              >
                <span className="inline-flex items-center gap-1.5 font-medium" style={{ color: 'var(--dl-text)' }}>
                  <ShieldCheck className="h-4 w-4 text-emerald-300 shrink-0" />
                  <span>
                    同项目并发上限：当前运行 <strong className="font-mono">{preview.active_count}</strong> /{' '}
                    <strong className="font-mono">{preview.max_parallel}</strong>
                  </span>
                </span>
                <span className="font-mono text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                  本次可用槽位：{preview.available_slots}
                </span>
              </div>

              {/* Planned Cards */}
              <div className="space-y-2">
                <div className="text-[12.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  预计本次派发（{preview.planned_cards.length} 项）
                </div>
                {preview.planned_cards.length === 0 ? (
                  <div
                    className="rounded-xl border border-dashed px-3.5 py-4 text-center text-[12.5px]"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                  >
                    {preview.available_slots === 0
                      ? '当前项目并行槽位已满，请等待运行中任务结束后再发起下一批。'
                      : '当前没有可直接派发的就绪任务。'}
                  </div>
                ) : (
                  <div className="space-y-1.5">
                    {preview.planned_cards.map((c) => {
                      const checked = selectedIds.includes(c.card_id);
                      return (
                        <label
                          key={c.card_id}
                          className="flex items-start gap-2.5 rounded-xl border px-3 py-2.5 cursor-pointer transition hover:bg-[var(--dl-hover)]"
                          style={{
                            borderColor: checked ? 'var(--dl-accent)' : 'var(--dl-border)',
                            backgroundColor: checked ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleId(c.card_id)}
                            className="mt-0.5"
                            style={{ accentColor: 'var(--dl-accent)' }}
                          />
                          <div className="min-w-0 flex-1 space-y-0.5">
                            <div className="flex flex-wrap items-center gap-1.5 text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
                              <span className="break-words">{c.title}</span>
                              <span
                                className="text-[10.5px] px-1.5 py-0.2 rounded-full border"
                                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                              >
                                {c.source_label}
                              </span>
                              {c.isolated && (
                                <span className="inline-flex items-center gap-0.5 text-[10.5px] px-1.5 py-0.2 rounded-full border bg-violet-500/14 text-violet-300 border-violet-500/35">
                                  <EyeOff className="h-2.5 w-2.5" /> 盲审隔离
                                </span>
                              )}
                            </div>
                            <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                              引擎：{c.agent_label}
                            </div>
                          </div>
                        </label>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Deferred Cards (exceeding concurrency cap) */}
              {preview.deferred_cards.length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[12.5px] font-semibold text-amber-300 flex items-center gap-1.5">
                    <Clock className="h-3.5 w-3.5 shrink-0" />
                    <span>超出并发上限，等待下次手动运行（{preview.deferred_cards.length} 项）</span>
                  </div>
                  <div className="space-y-1">
                    {preview.deferred_cards.map((c) => (
                      <div
                        key={c.card_id}
                        className="rounded-xl border border-amber-500/30 bg-amber-500/8 px-3 py-2 text-[12px]"
                      >
                        <div className="font-medium" style={{ color: 'var(--dl-text)' }}>
                          {c.title}
                        </div>
                        <div className="text-amber-300 mt-0.5">{c.reason}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Skipped Cards with exact reasons */}
              {preview.skipped_cards.length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                    本次跳过的任务及原因（{preview.skipped_cards.length} 项）
                  </div>
                  <div className="space-y-1 max-h-40 overflow-y-auto pr-1">
                    {preview.skipped_cards.map((c) => (
                      <div
                        key={c.card_id}
                        className="rounded-lg px-3 py-1.5 text-[12px] flex flex-col gap-0.5"
                        style={{ backgroundColor: 'var(--dl-subtle)' }}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                            {c.title}
                          </span>
                          <span className="text-[11px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                            {c.source_label}
                          </span>
                        </div>
                        <div className="text-[11.5px] break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                          原因：{c.reason}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Scope notice */}
              <div
                className="rounded-xl border px-3 py-2 text-[11.5px] flex items-start gap-2"
                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
              >
                <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                <span>{preview.scope_note}</span>
              </div>
            </>
          ) : null}
        </div>

        {/* Footer */}
        <div
          className="px-5 py-3.5 border-t flex flex-wrap items-center justify-end gap-2 shrink-0"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="rounded-xl border px-3.5 py-1.5 text-[13px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text-secondary)' }}
          >
            取消
          </button>
          <button
            type="button"
            disabled={submitting || loading || selectedIds.length === 0}
            onClick={() => onConfirm(selectedIds)}
            className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-[13px] font-medium disabled:opacity-45"
          >
            {submitting ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : selectedIds.length > 0 ? (
              <Play className="h-3.5 w-3.5" />
            ) : (
              <CheckCircle2 className="h-3.5 w-3.5" />
            )}
            <span>{submitting ? '派发中…' : `确认派发 (${selectedIds.length} 项)`}</span>
          </button>
        </div>
      </div>
    </div>
  );
};
