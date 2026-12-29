import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Copy,
  FileCheck2,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react';
import { api } from '../../api';
import type { ResearchEvidenceDetail } from '../../types';

interface Props {
  projectId: string;
  conversationId: string;
  evidenceId: string;
  runId?: string;
  returnFocusTo?: HTMLElement | null;
  onClose: () => void;
  onShowToast?: (msg: string) => void;
}

const VERIFY_BADGE: Record<
  ResearchEvidenceDetail['verification_status'],
  { label: string; border: string; bg: string; icon: 'ok' | 'warn' | 'err' }
> = {
  verified: {
    label: '已重算校验一致',
    border: 'rgba(16, 185, 129, 0.4)',
    bg: 'rgba(16, 185, 129, 0.1)',
    icon: 'ok',
  },
  changed: {
    label: '文件已变更（校验失败）',
    border: 'rgba(244, 63, 94, 0.4)',
    bg: 'rgba(244, 63, 94, 0.1)',
    icon: 'err',
  },
  missing: {
    label: '文件已缺失',
    border: 'rgba(244, 63, 94, 0.4)',
    bg: 'rgba(244, 63, 94, 0.1)',
    icon: 'err',
  },
  unverified_legacy: {
    label: '旧记录字段不足（未核实）',
    border: 'rgba(245, 158, 11, 0.4)',
    bg: 'rgba(245, 158, 11, 0.1)',
    icon: 'warn',
  },
  restricted: {
    label: '受限路径（已拒绝）',
    border: 'rgba(244, 63, 94, 0.4)',
    bg: 'rgba(244, 63, 94, 0.1)',
    icon: 'err',
  },
};

export const EvidenceInspectorDrawer: React.FC<Props> = ({
  projectId,
  conversationId,
  evidenceId,
  runId = '',
  returnFocusTo,
  onClose,
  onShowToast,
}) => {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [detail, setDetail] = useState<ResearchEvidenceDetail | null>(null);
  const [copied, setCopied] = useState(false);

  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const seqRef = useRef(0);

  const handleClose = () => {
    onClose();
    window.setTimeout(() => {
      if (returnFocusTo && document.contains(returnFocusTo)) {
        returnFocusTo.focus();
      }
    }, 0);
  };

  useEffect(() => {
    closeBtnRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        handleClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const seq = ++seqRef.current;
    setLoading(true);
    setError('');
    setDetail(null);
    api
      .inspectResearchEvidence(projectId, conversationId, evidenceId, runId)
      .then((res) => {
        if (seq !== seqRef.current) return;
        setDetail(res.evidence);
      })
      .catch((err: any) => {
        if (seq !== seqRef.current) return;
        setError(err?.message || '读取证据详情失败');
      })
      .finally(() => {
        if (seq === seqRef.current) setLoading(false);
      });
  }, [projectId, conversationId, evidenceId, runId]);

  const handleCopyCitation = async () => {
    if (!detail) return;
    try {
      await navigator.clipboard.writeText(detail.citation_text);
      setCopied(true);
      onShowToast?.(`已复制引用：${detail.evidence_id}`);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      onShowToast?.(detail.citation_text);
    }
  };

  const badge = detail ? VERIFY_BADGE[detail.verification_status] || VERIFY_BADGE.unverified_legacy : null;

  return (
    <div
      data-testid="evidence-inspector-backdrop"
      className="fixed inset-0 z-50 bg-black/45 flex items-end sm:items-center justify-center p-2 sm:p-4 dl-overlay-in"
      onClick={handleClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="evidence-inspector-title"
        data-testid="evidence-inspector-dialog"
        onClick={(e) => e.stopPropagation()}
        className="dl-card w-full max-w-2xl max-h-[88vh] flex flex-col rounded-2xl overflow-hidden shadow-2xl"
        style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border-strong)' }}
      >
        {/* Top bar */}
        <div
          className="px-4 py-3 border-b flex items-center justify-between gap-2 shrink-0"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <div className="flex items-center gap-2 min-w-0">
            <FileCheck2 className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
            <h2 id="evidence-inspector-title" className="text-[14.5px] font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
              证据回看 · [{evidenceId}]
            </h2>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {detail && (
              <button
                type="button"
                data-testid="copy-evidence-citation-btn"
                onClick={() => void handleCopyCitation()}
                className="dl-interactive inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12px] hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
              >
                {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{copied ? '已复制' : '复制引用'}</span>
              </button>
            )}
            <button
              ref={closeBtnRef}
              type="button"
              data-testid="close-evidence-inspector-btn"
              aria-label="返回原位置并关闭证据回看"
              onClick={handleClose}
              className="dl-interactive inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12px] hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
              style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              <span>返回</span>
              <X className="h-3.5 w-3.5 ml-0.5" />
            </button>
          </div>
        </div>

        {/* Scrollable body */}
        <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-3.5 text-[12.5px]">
          {loading ? (
            <div className="py-10 flex items-center justify-center gap-2" style={{ color: 'var(--dl-text-muted)' }}>
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>正在实时重算文件校验和并读取只读证据…</span>
            </div>
          ) : error ? (
            <div
              role="alert"
              data-testid="evidence-inspector-error"
              className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 space-y-1 text-rose-500 dark:text-rose-300"
            >
              <div className="font-semibold flex items-center gap-1.5">
                <ShieldAlert className="h-4 w-4 shrink-0" />
                <span>无法读取该证据</span>
              </div>
              <p className="break-words">{error}</p>
            </div>
          ) : detail ? (
            <>
              {/* Live Integrity Verification Header */}
              <div
                data-testid="evidence-verification-status"
                data-status={detail.verification_status}
                className="rounded-xl border p-3 flex flex-wrap items-center justify-between gap-2"
                style={{ borderColor: badge?.border, backgroundColor: badge?.bg }}
              >
                <div className="flex items-center gap-2 font-semibold" style={{ color: 'var(--dl-text)' }}>
                  {badge?.icon === 'ok' ? (
                    <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-500" />
                  ) : badge?.icon === 'warn' ? (
                    <AlertTriangle className="h-4 w-4 shrink-0 text-amber-500" />
                  ) : (
                    <ShieldAlert className="h-4 w-4 shrink-0 text-rose-500" />
                  )}
                  <span>{detail.verification_label}</span>
                </div>
                <span className="font-mono text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                  工具：{detail.tool} · 第 {detail.round} 轮
                </span>
              </div>

              {/* Source & Checksum Metadata */}
              <div
                className="rounded-xl border p-3 grid grid-cols-1 sm:grid-cols-2 gap-2 text-[12px]"
                style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
              >
                <div className="min-w-0">
                  <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>来源文件（白名单相对路径）</div>
                  <div className="font-mono break-all" style={{ color: 'var(--dl-text)' }}>
                    {detail.source_file || '（非文件型工具记录）'}
                  </div>
                </div>
                <div className="min-w-0">
                  <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>实时 SHA-256 / 字节</div>
                  <div className="font-mono break-all" style={{ color: 'var(--dl-text)' }}>
                    {detail.actual_sha256 ? `${detail.actual_sha256.slice(0, 16)}…` : '—'}
                    {detail.actual_bytes != null ? ` (${detail.actual_bytes.toLocaleString()} B)` : ''}
                  </div>
                </div>
                {(detail.anchors.pages.length > 0 || detail.anchors.columns.length > 0) && (
                  <div className="sm:col-span-2 min-w-0">
                    <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>页码 / 列定位</div>
                    <div className="font-mono break-words" style={{ color: 'var(--dl-text)' }}>
                      {detail.anchors.pages.length > 0 && `页码：${detail.anchors.pages.join('、')}`}
                      {detail.anchors.pages.length > 0 && detail.anchors.columns.length > 0 && ' · '}
                      {detail.anchors.columns.length > 0 && `列：${detail.anchors.columns.join(', ')}`}
                    </div>
                  </div>
                )}
                {Object.keys(detail.input_summary).length > 0 && (
                  <div className="sm:col-span-2 min-w-0">
                    <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>已记录工具输入摘要</div>
                    <div className="font-mono break-all text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      {JSON.stringify(detail.input_summary)}
                    </div>
                  </div>
                )}
              </div>

              {/* Bounded Excerpt */}
              <div className="space-y-1">
                <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text)' }}>
                  受限只读短摘录（已脱敏）
                </div>
                <pre
                  className="rounded-xl border p-3 text-[11.5px] leading-relaxed whitespace-pre-wrap break-words font-mono max-h-52 overflow-y-auto"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text)' }}
                >
                  {detail.excerpt || '（无可用摘录）'}
                </pre>
              </div>

              {/* Review Disagreements referencing this E# */}
              {detail.citing_checks.length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text)' }}>
                    引用 [{detail.evidence_id}] 的独立复核条款（引用存在不等于语义成立）
                  </div>
                  <div className="space-y-1.5">
                    {detail.citing_checks.map((chk) => (
                      <div
                        key={chk.index}
                        className="rounded-lg border px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-[12px]"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                      >
                        <span className="break-words min-w-0 flex-1" style={{ color: 'var(--dl-text)' }}>
                          CHECK {chk.index}：{chk.item}
                          {chk.fact_ids && chk.fact_ids.length > 0 && (
                            <span className="ml-1.5 font-mono text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                              (事实 {chk.fact_ids.join(', ')})
                            </span>
                          )}
                        </span>
                        <span className="font-mono font-semibold shrink-0" style={{ color: 'var(--dl-text)' }}>
                          [{chk.verdict_label} / {chk.verdict}]
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Evidence Gaps */}
              {detail.evidence_gaps.length > 0 && (
                <div
                  className="rounded-xl border p-3 space-y-1"
                  style={{ borderColor: 'rgba(245, 158, 11, 0.35)', backgroundColor: 'rgba(245, 158, 11, 0.08)' }}
                >
                  <div className="font-medium text-[12px]" style={{ color: 'var(--dl-text)' }}>
                    证据缺口与核验提醒
                  </div>
                  <ul className="list-disc pl-4 space-y-0.5 text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                    {detail.evidence_gaps.map((g, i) => (
                      <li key={i} className="break-words">
                        {g}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Citation Preview */}
              <div className="text-[11.5px] font-mono break-all" style={{ color: 'var(--dl-text-muted)' }}>
                标准引用：{detail.citation_text}
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
};
