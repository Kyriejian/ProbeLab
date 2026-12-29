import React, { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  ExternalLink,
  FileSearch,
  Layers,
  Loader2,
  ShieldAlert,
} from 'lucide-react';
import { api } from '../../api';
import type { ResearchRunSummary, RunDiagnosisStep } from '../../types';
import { DiagnosisCard } from './DiagnosisCard';
import { RemediationTracePanel } from './RemediationTracePanel';
import { ReviewClauseList } from './ReviewClauseList';
import { formatTimestamp } from './replicationUiHelpers';

interface Props {
  projectId: string;
  runs: ResearchRunSummary[];
  loading: boolean;
  error: string;
  onInspectEvidence: (conversationId: string, evidenceId: string, runId: string, triggerEl: HTMLElement | null) => void;
  onOpenConversation: (conversationId: string) => void;
  onDiagnosisAction: (run: ResearchRunSummary, step: RunDiagnosisStep, triggerEl?: HTMLElement | null) => void;
  onShowToast: (msg: string) => void;
}

export const LinkedResearchPanel: React.FC<Props> = ({
  projectId,
  runs,
  loading,
  error,
  onInspectEvidence,
  onOpenConversation,
  onDiagnosisAction,
  onShowToast,
}) => {
  const [exportingCid, setExportingCid] = useState('');

  const handleExportSummary = async (run: ResearchRunSummary) => {
    if (exportingCid) return;
    setExportingCid(run.conversation_id);
    try {
      const url = api.researchVerificationSummaryUrl(projectId, run.conversation_id, 'md', run.run_id);
      const resp = await fetch(url);
      if (!resp.ok) {
        const txt = await resp.text();
        onShowToast(`导出核验摘要失败（HTTP ${resp.status}）：${txt.slice(0, 120)}`);
        return;
      }
      const blob = await resp.blob();
      const cd = resp.headers.get('content-disposition') || '';
      const m = cd.match(/filename="?([^"]+)"?/i);
      const filename = m ? m[1] : `probelab-verification-summary-${run.run_id || 'run'}.md`;
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objectUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
      onShowToast(`已导出脱敏核验摘要：${filename}`);
    } catch (err: any) {
      onShowToast(err?.message || '导出核验摘要失败');
    } finally {
      setExportingCid('');
    }
  };

  return (
    <section
      data-testid="linked-research-panel"
      className="dl-card rounded-lg p-4 space-y-3 min-w-0"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[14px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
          <Layers className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
          <span>关联多角色研究、证据回看与自动诊断</span>
        </h3>
        <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
          点击任意 [E#] 查看实时校验和与短摘录
        </span>
      </div>

      {loading && runs.length === 0 ? (
        <div className="py-4 flex items-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          <span>正在加载关联研究记录…</span>
        </div>
      ) : error ? (
        <div role="alert" className="dl-status-err rounded-lg border p-3 text-[12.5px]">
          {error}
        </div>
      ) : runs.length === 0 ? (
        <p className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
          当前复算尚无关联的多角色研究记录。如已配置对话模型，可点击上方「发起多角色证据研究」生成带证据绑定的规划、分析与独立复核。
        </p>
      ) : (
        <div className="space-y-3">
          {runs.map((run) => {
            const lastRev = run.reviews[run.reviews.length - 1] || null;
            const cov = run.evidence_coverage;
            const checks = lastRev?.checks || [];
            const effectiveCheckVerdict = (c: (typeof checks)[number]) => {
              if (c.reaudit_status === 'reaudited_changed') return c.reaudit_verdict || 'UNVERIFIED';
              if (c.reaudit_status === 'legacy_unaudited') return 'UNAUDITED';
              return c.verdict;
            };
            const passCount = checks.filter((c) => effectiveCheckVerdict(c) === 'PASS').length;
            const manualReviewCount = checks.filter((c) => effectiveCheckVerdict(c) !== 'PASS').length;
            const todos = run.remediation?.researcher_todo || [];
            const summaryTone =
              run.outcome === 'passed' && manualReviewCount === 0 && !run.incomplete
                ? {
                    label: '自动证据门禁已通过（仍建议人工抽检边界）',
                    border: 'var(--dl-status-ok-border)',
                    bg: 'var(--dl-status-ok-bg)',
                    text: 'var(--dl-status-ok)',
                  }
                : run.status === 'error'
                  ? {
                      label: '运行受阻或异常中断（未通过）',
                      border: 'var(--dl-status-err-border)',
                      bg: 'var(--dl-status-err-bg)',
                      text: 'var(--dl-status-err)',
                    }
                  : {
                      label:
                        manualReviewCount > 0
                          ? `未自动放行：${manualReviewCount} 条结论需人工复核`
                          : '未自动放行：请人工核查证据与边界',
                      border: 'var(--dl-status-warn-border)',
                      bg: 'var(--dl-status-warn-bg)',
                      text: 'var(--dl-status-warn)',
                    };

            return (
              <article
                key={`${run.conversation_id}-${run.run_id}`}
                data-testid="linked-research-item"
                data-conversation-id={run.conversation_id}
                className="rounded-lg border p-3.5 space-y-3 min-w-0"
                style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-wash-bg)' }}
              >
                {/* Header */}
                <div className="flex flex-wrap items-start justify-between gap-2 min-w-0">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1 text-[12.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                        {run.outcome === 'passed' ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />
                        ) : run.status === 'error' ? (
                          <ShieldAlert className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-err)' }} />
                        ) : (
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-warn)' }} />
                        )}
                        <span className="break-words">{run.title}</span>
                      </span>
                      {run.is_legacy_incomplete && (
                        <span
                          data-testid="legacy-incomplete-badge"
                          className="dl-pill-quiet text-[11.5px] font-mono rounded-[5px] border px-1.5 py-0.5 leading-tight"
                          style={{ borderColor: 'var(--dl-border)' }}
                        >
                          旧记录字段不完整（只读兼容）
                        </span>
                      )}
                      {run.incomplete && (
                        <span
                          data-testid="incomplete-run-badge"
                          className="dl-status-err text-[11.5px] font-medium rounded-[5px] border px-1.5 py-0.5 leading-tight"
                        >
                          含未完成分析任务
                        </span>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                      <span className="font-mono break-all">模型：{run.model || '未知'}</span>
                      <span>
                        轮次 {run.rounds_executed}/{run.max_rounds} · 调用 {run.calls}
                        {run.max_calls > 0 ? `/${run.max_calls}` : ''} 次 · {run.elapsed_seconds.toFixed(1)}s
                      </span>
                      <span>
                        证据覆盖：{cov.cited_count}/{cov.registered_count} 条
                      </span>
                      {run.http_concurrency?.http_overlap_detected && (
                        <span className="font-mono">
                          HTTP 并发 {run.http_concurrency.max_concurrent_http}（重叠 {Math.round(run.http_concurrency.max_overlap_ms || 0)}ms）
                        </span>
                      )}
                      <span>{formatTimestamp(run.created_at)}</span>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      data-testid="export-verification-summary-btn"
                      disabled={exportingCid === run.conversation_id}
                      onClick={() => void handleExportSummary(run)}
                      className="dl-interactive inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12px] hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                      style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text)' }}
                    >
                      {exportingCid === run.conversation_id ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Download className="h-3 w-3" />
                      )}
                      <span>导出核验摘要</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => onOpenConversation(run.conversation_id)}
                      className="dl-interactive inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12px] hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                      style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text)' }}
                    >
                      <ExternalLink className="h-3 w-3" />
                      <span>原会话</span>
                    </button>
                  </div>
                </div>

                {/* First-Glance Pass/Block Summary + Concrete Researcher Todo */}
                <div
                  data-testid="review-outcome-summary"
                  className="rounded-xl border px-3 py-2.5 space-y-2 min-w-0"
                  style={{ borderColor: summaryTone.border, backgroundColor: summaryTone.bg }}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                    <span className="font-semibold break-words" style={{ color: summaryTone.text }}>
                      {summaryTone.label}
                    </span>
                    {checks.length > 0 && (
                      <span className="text-[11.5px] font-mono shrink-0" style={{ color: 'var(--dl-text-secondary)' }}>
                        条款通过 {passCount}/{checks.length} · 需人工复核 {manualReviewCount} 条
                      </span>
                    )}
                  </div>

                  {todos.length > 0 && (
                    <div
                      data-testid="researcher-todo-list"
                      className="rounded-lg border px-2.5 py-2 space-y-1 text-[12px]"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      <div className="font-semibold text-[11.5px]" style={{ color: 'var(--dl-text)' }}>
                        研究者待补材料与下一步建议
                      </div>
                      {todos.map((td, idx) => (
                        <div key={td.code || idx} className="space-y-0.5 break-words">
                          <div className="font-medium" style={{ color: 'var(--dl-text)' }}>
                            · {td.title || '需人工确认'}
                          </div>
                          {td.required_material && (
                            <div className="text-[11.5px] pl-3" style={{ color: 'var(--dl-text-secondary)' }}>
                              待补材料：{td.required_material}
                            </div>
                          )}
                          {td.detail && (
                            <div className="text-[11.5px] pl-3" style={{ color: 'var(--dl-text-muted)' }}>
                              说明：{td.detail}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Structured Automatic Diagnosis */}
                <DiagnosisCard
                  diagnosis={run.diagnosis}
                  onAction={(step) => onDiagnosisAction(run, step)}
                />

                {/* Registered Tool Evidence Chips */}
                <div className="space-y-1.5">
                  <div className="text-[12px] font-medium flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                    <FileSearch className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                    <span>本轮已登记工具证据（{run.evidence.length} 条）</span>
                  </div>
                  {run.evidence.length === 0 ? (
                    <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                      无已登记只读工具证据（不可通过自动证据门禁）。
                    </div>
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      {run.evidence.map((ev) => (
                        <button
                          key={ev.id}
                          type="button"
                          data-testid={`evidence-chip-${ev.id}`}
                          onClick={(e) => onInspectEvidence(run.conversation_id, ev.id, run.run_id, e.currentTarget)}
                          className="dl-interactive inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11.5px] font-mono hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                          style={{
                            borderColor:
                              ev.verification_status === 'changed' || ev.verification_status === 'missing'
                                ? 'var(--dl-status-err-border)'
                                : 'var(--dl-border-strong)',
                            backgroundColor: 'var(--dl-card)',
                            color: 'var(--dl-text)',
                          }}
                          title={`点击查看 [${ev.id}] ${ev.file || ev.tool} 校验详情`}
                        >
                          <span className="font-semibold">[{ev.id}]</span>
                          <span className="truncate max-w-[160px]">{ev.file ? ev.file.replace(/^evidence\//, '') : ev.tool}</span>
                          {ev.verification_status === 'changed' && <span style={{ color: 'var(--dl-status-err)' }}>·已变更</span>}
                          {ev.verification_status === 'missing' && <span style={{ color: 'var(--dl-status-err)' }}>·缺失</span>}
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                {/* Coverage Warnings (explicitly flags repeated E1 citation vs uncited E2..E5) */}
                {cov.warnings.length > 0 && (
                  <div
                    data-testid="evidence-coverage-warning"
                    className="dl-status-warn rounded-lg border px-3 py-2 text-[12px] space-y-0.5"
                  >
                    {cov.warnings.map((w, i) => (
                      <div key={i} className="break-words">
                        · {w}
                      </div>
                    ))}
                  </div>
                )}

                {/* Per-Clause Review Breakdown (compact by default, expandable per clause) */}
                {lastRev ? (
                  <ReviewClauseList
                    conversationId={run.conversation_id}
                    runId={run.run_id}
                    round={lastRev.round}
                    verdict={lastRev.verdict}
                    verdictLabel={lastRev.verdict_label}
                    modelVerdict={lastRev.model_verdict}
                    ruleVerdict={lastRev.rule_verdict}
                    historicalReaudit={lastRev.historical_reaudit}
                    checks={lastRev.checks}
                    isLegacyIncomplete={run.is_legacy_incomplete}
                    onInspectEvidence={onInspectEvidence}
                  />
                ) : run.is_legacy_incomplete ? (
                  <div
                    className="rounded-lg border px-3 py-2 text-[12px]"
                    style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-muted)' }}
                  >
                    该旧版历史记录缺少独立复核明细，请查看上方已登记证据或回看原会话。
                  </div>
                ) : null}

                {/* Remediation Trace & On-Demand Context Guard (Estimated vs Actual Tokens) */}
                <RemediationTracePanel run={run} onInspectEvidence={onInspectEvidence} />
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
};
