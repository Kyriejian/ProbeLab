import React, { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Cpu,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import type { ResearchRunSummary } from '../../types';

interface Props {
  run: ResearchRunSummary;
  onInspectEvidence: (
    conversationId: string,
    evidenceId: string,
    runId: string,
    triggerEl: HTMLElement | null,
  ) => void;
}

const GAP_CODE_ZH: Record<string, string> = {
  missing_all_col_sensitivity: '缺少全列完整敏感性独立实测',
  missing_precision_audit: '缺少十进制舍入精度审计',
  model_uncertainty_or_refusal: '模型自判证据不足或存在分歧',
  title_echo_or_off_topic: '复述标题或缺少可核查依据',
  numeric_conflict: '独立数值核对发现数值冲突',
  evidence_missing: '缺少有效工具证据绑定',
  truncated_column_name: '测量列名称被截断或不完整',
  missing_column_coverage: '测量列未完整覆盖全部适用列',
  wrong_column_name: '测量列包含错误或未登记列名',
  duplicate_column_name: '测量列清单存在重复列名',
  missing_column_spec_fact: '缺少输入与方法列定义事实支撑',
  missing_boundary_disclosure_fact: '缺少未核实缺口与边界披露依据',
  statement_off_topic_for_boundary: '正文未直接回答条款要求的边界/缺口问题',
  missing_rounding_evidence: '提及舍入或印刷值差异但缺少精度/比较证据',
  rounding_diff_mismatch: '未舍入差值与显示舍入差值混淆或数值不符',
  unverified_limitation_claim: '限制说明包含未经所引证据核实的数值或陈述',
  unverified_author_intent: '包含未经作者原始脚本证实的作者意图断定',
  correlation_as_causation: '将统计相关性推论为因果关系',
  irrelevant_citation: '所引证据与当前条款核查内容不对应',
  derived_evidence_only: '仅引用派生摘要文件，缺少独立主证据',
  insufficient_facts: '所选事实未覆盖条款全部必需维度',
  explicit_blocked: '模型明确判为受阻，系统保留否决',
};

const REMEDIATION_KIND_ZH: Record<string, { label: string; color: string; bg: string; border: string }> = {
  raw_input_recomputation: {
    label: '原始数据独立重算',
    color: 'var(--dl-status-info)',
    bg: 'var(--dl-status-info-bg)',
    border: 'var(--dl-status-info-border)',
  },
  same_round_fact_relocation: {
    label: '同轮事实重新定位（非原始重算）',
    color: 'var(--dl-text-secondary)',
    bg: 'var(--dl-subtle)',
    border: 'var(--dl-border-strong)',
  },
  same_project_file_relocation: {
    label: '同项目只读文件补齐',
    color: 'var(--dl-status-ok)',
    bg: 'var(--dl-status-ok-bg)',
    border: 'var(--dl-status-ok-border)',
  },
  stop_for_researcher: {
    label: '停止并移交研究者',
    color: 'var(--dl-status-warn)',
    bg: 'var(--dl-status-warn-bg)',
    border: 'var(--dl-status-warn-border)',
  },
};

const STOP_REASON_ZH: Record<string, string> = {
  no_new_evidence: '受控只读范围内无新增独立证据，已主动停止避免无效重复',
  budget_exhausted: '调用预算已用尽，已停止并保留当前已完成产物',
  budget_insufficient: '剩余调用预算不足以完成局部返工、独立复审与交付，已安全停止',
  max_extra_rounds_reached: '已达到本轮允许的最大补证返工轮次上限',
  round_limit_reached: '已达到最大轮次或追加返工上限',
  explicit_blocked: '模型明确判为受阻（含单条否决），已保留原裁定并停下',
  duplicate_or_no_progress: '相同输入与缺口已尝试补证但无新增进展，已停止防止空转',
  source_file_corrupted: '检测到证据文件损坏或校验和不一致，已停止并移交研究者',
  unverified_author_intent: '涉及未经作者原始脚本证实的推断，已停止并移交研究者',
  passed: '补证与复核已完成',
  none: '无需自动补证',
};

const PHASE_ZH: Record<string, string> = {
  plan: '规划',
  work: '分析',
  review: '复核',
  deliver: '汇总',
  remediate: '补证',
};

function describeGapCodes(codes?: string[]): string {
  if (!codes || codes.length === 0) return '常规复核检查';
  return codes.map((c) => GAP_CODE_ZH[c] || '核查条款存在未满足的证据要求').join('；');
}

export const RemediationTracePanel: React.FC<Props> = ({ run, onInspectEvidence }) => {
  const [traceOpen, setTraceOpen] = useState(false);
  const [contextOpen, setContextOpen] = useState(false);

  const rem = run.remediation;
  const actions = rem?.actions || [];
  const ctxEntries = run.context_guard || [];
  const telemetry = run.call_telemetry || [];
  const tasks = run.tasks || [];

  const maxCalls = run.max_calls || 0;
  const usedCalls = run.calls || 0;
  const remainingCalls = maxCalls > 0 ? Math.max(0, maxCalls - usedCalls) : null;
  const budgetExhausted =
    run.outcome === 'call_limit' ||
    rem?.stop_reason === 'budget_exhausted' ||
    (maxCalls > 0 && usedCalls >= maxCalls && run.outcome !== 'passed');

  const addedEvIds = Array.from(
    new Set(actions.flatMap((a) => a.added_evidence_ids || [])),
  );
  const reusedWorkers = rem?.reused_workers || [];
  const rerunWorkers = rem?.rerun_workers || [];

  const recoveredTasks = tasks.filter(
    (t) => t.status === 'done' && (t.reworked || (t.prior_failures && t.prior_failures.length > 0)),
  );
  const failedTasks = tasks.filter((t) => t.status && t.status !== 'done');

  const hasRemediationData = Boolean(rem && (rem.triggered || actions.length > 0 || rem.stop_reason));
  const hasContextData = ctxEntries.length > 0 || telemetry.length > 0;

  if (!hasRemediationData && !hasContextData && tasks.length === 0) {
    return null;
  }

  const stopReasonText = rem?.stop_reason
    ? STOP_REASON_ZH[rem.stop_reason] || rem.stop_reason
    : budgetExhausted
      ? STOP_REASON_ZH.budget_exhausted
      : hasRemediationData
        ? '已结束补证流程'
        : '本轮未触发自动补证';

  return (
    <div data-testid="remediation-trace-panel" className="space-y-2 min-w-0">
      {/* Compact Remediation Summary Toggle */}
      {(hasRemediationData || tasks.length > 0) && (
        <div
          className="rounded-xl border overflow-hidden min-w-0"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
        >
          <button
            type="button"
            data-testid="remediation-trace-toggle"
            aria-expanded={traceOpen}
            onClick={() => setTraceOpen((v) => !v)}
            className="w-full px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-left hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
          >
            <div className="flex items-center gap-2 min-w-0 flex-1">
              <span className="shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                {traceOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              </span>
              <RefreshCw className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />
              <span className="text-[12px] font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
                补证与局部返工过程
              </span>
              {rem?.triggered ? (
                <span className="dl-status-info text-[11.5px] rounded-[5px] px-1.5 py-0.5 border shrink-0 leading-tight">
                  {addedEvIds.length > 0 ? `新增 ${addedEvIds.join(', ')}` : '已检查补证'}
                </span>
              ) : (
                <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  未触发自动补证
                </span>
              )}
              {budgetExhausted && (
                <span className="dl-status-warn text-[11.5px] rounded-[5px] px-1.5 py-0.5 border shrink-0 leading-tight">
                  预算已耗尽
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11.5px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
              {reusedWorkers.length > 0 && <span>复用：{reusedWorkers.join(', ')}</span>}
              {rerunWorkers.length > 0 && <span>局部重跑：{rerunWorkers.join(', ')}</span>}
              {remainingCalls !== null && (
                <span className="font-mono">
                  调用 {usedCalls}/{maxCalls}（余 {remainingCalls}）
                </span>
              )}
            </div>
          </button>

          {traceOpen && (
            <div
              data-testid="remediation-trace-body"
              className="px-3 pb-3 pt-2 border-t space-y-2.5 text-[12px] min-w-0"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
            >
              {/* Status & Budget Strip */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11.5px]">
                <div
                  className="rounded-lg border px-2.5 py-2 space-y-0.5"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                >
                  <div style={{ color: 'var(--dl-text-muted)' }}>停止原因与当前状态</div>
                  <div className="font-medium break-words" style={{ color: 'var(--dl-text)' }}>
                    {stopReasonText}
                  </div>
                </div>
                <div
                  className="rounded-lg border px-2.5 py-2 space-y-0.5"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                >
                  <div style={{ color: 'var(--dl-text-muted)' }}>调用预算与返工配额</div>
                  <div className="font-mono break-words" style={{ color: 'var(--dl-text)' }}>
                    已调用 {usedCalls} 次{maxCalls > 0 ? ` / 上限 ${maxCalls} 次（剩余 ${remainingCalls} 次）` : ''}
                    {rem?.max_extra_rounds != null
                      ? ` · 额外补证轮次 ${rem.extra_rounds_used ?? 0}/${rem.max_extra_rounds}`
                      : ''}
                  </div>
                </div>
              </div>

              {/* Remediation Actions Timeline */}
              {actions.length > 0 ? (
                <div className="space-y-2">
                  <div className="text-[11.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    补证动作明细（{actions.length} 步）
                  </div>
                  {actions.map((act, idx) => {
                    const beforeIds = act.before_evidence_ids || [];
                    const afterIds = act.after_evidence_ids || [];
                    const addedIds = act.added_evidence_ids || [];
                    return (
                      <div
                        key={act.action_id || idx}
                        data-testid={`remediation-action-${act.action_id || idx}`}
                        className="rounded-lg border p-2.5 space-y-1.5 min-w-0"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-1.5">
                          <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                            <span className="font-medium break-words" style={{ color: 'var(--dl-text)' }}>
                              触发原因：{describeGapCodes(act.gap_codes)}
                            </span>
                            {(() => {
                              const rkKey =
                                act.remediation_kind ||
                                (act.action_type === 'recompute_controlled_evidence'
                                  ? 'raw_input_recomputation'
                                  : act.action_type === 'relocate_same_round_facts'
                                    ? 'same_round_fact_relocation'
                                    : act.action_type === 'relocate_readonly_evidence'
                                      ? 'same_project_file_relocation'
                                      : act.action_type === 'stop_for_researcher'
                                        ? 'stop_for_researcher'
                                        : '');
                              const rk = REMEDIATION_KIND_ZH[rkKey];
                              if (!rk) return null;
                              return (
                                <span
                                  data-testid={`remediation-kind-${act.action_id || idx}`}
                                  className="inline-flex items-center rounded-[5px] border px-1.5 py-0.5 text-[11.5px] font-medium shrink-0 leading-tight"
                                  style={{ borderColor: rk.border, backgroundColor: rk.bg, color: rk.color }}
                                >
                                  {rk.label}
                                </span>
                              );
                            })()}
                          </div>
                          <span className="text-[11.5px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                            {act.stage === 'pre_review' ? '审前检查' : act.stage === 'post_review' ? '审后评估' : act.stage || '补证'} · 第 {act.round || 1} 轮
                          </span>
                        </div>

                        {act.detail && (
                          <p className="text-[11.5px] leading-relaxed break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                            {act.detail}
                          </p>
                        )}

                        {(beforeIds.length > 0 || afterIds.length > 0) && (
                          <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
                            <span style={{ color: 'var(--dl-text-muted)' }}>证据变化：</span>
                            <span className="font-mono" style={{ color: 'var(--dl-text-secondary)' }}>
                              {beforeIds.join(', ') || '无'}
                            </span>
                            <ArrowRight className="h-3 w-3 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                            <span className="font-mono font-medium" style={{ color: 'var(--dl-text)' }}>
                              {afterIds.join(', ') || '无'}
                            </span>
                            {addedIds.map((eid) => (
                              <button
                                key={`rem-ev-${eid}`}
                                type="button"
                                data-testid={`remediation-added-evidence-${eid}`}
                                onClick={(e) => onInspectEvidence(run.conversation_id, eid, run.run_id, e.currentTarget)}
                                className="dl-interactive rounded border px-1.5 py-0.5 font-mono font-semibold hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                                style={{ borderColor: 'var(--dl-status-info-border)', color: 'var(--dl-status-info)' }}
                              >
                                新增 [{eid}]
                              </button>
                            ))}
                          </div>
                        )}

                        {((act.reused_workers && act.reused_workers.length > 0) ||
                          (act.rerun_workers && act.rerun_workers.length > 0) ||
                          (act.failed_rework_workers && act.failed_rework_workers.length > 0)) && (
                          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                            {act.reused_workers && act.reused_workers.length > 0 && (
                              <span>直接复用分析角色：{act.reused_workers.join('、')}</span>
                            )}
                            {act.rerun_workers && act.rerun_workers.length > 0 && (
                              <span>仅局部重跑受影响角色：{act.rerun_workers.join('、')}</span>
                            )}
                            {act.failed_rework_workers && act.failed_rework_workers.length > 0 && (
                              <span style={{ color: 'var(--dl-status-err)' }}>返工未完成角色：{act.failed_rework_workers.join('、')}</span>
                            )}
                          </div>
                        )}

                        {((act.added_facts && act.added_facts.length > 0) ||
                          (act.relocated_facts && act.relocated_facts.length > 0)) && (
                          <div className="space-y-1 pt-0.5">
                            {(act.added_facts || []).map((af) => (
                              <div
                                key={`add-${af.fact_id}`}
                                className="rounded px-2 py-1 text-[11.5px] break-words"
                                style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' }}
                              >
                                <span className="font-mono font-semibold mr-1" style={{ color: 'var(--dl-text)' }}>
                                  新增事实 {af.fact_id}
                                </span>
                                {af.evidence_id && <span className="font-mono mr-1">[{af.evidence_id}]</span>}
                                {af.summary}
                              </div>
                            ))}
                            {(act.relocated_facts || []).map((rf) => (
                              <div
                                key={`reloc-${rf.fact_id}`}
                                className="rounded px-2 py-1 text-[11.5px] break-words"
                                style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' }}
                              >
                                <span className="font-mono font-semibold mr-1" style={{ color: 'var(--dl-text)' }}>
                                  同轮重定位 {rf.fact_id}
                                </span>
                                {rf.evidence_id && (
                                  <button
                                    type="button"
                                    onClick={(e) => onInspectEvidence(run.conversation_id, rf.evidence_id!, run.run_id, e.currentTarget)}
                                    className="dl-interactive rounded border px-1 py-0.2 mr-1 font-mono font-semibold hover:bg-[var(--dl-hover)]"
                                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-accent)' }}
                                  >
                                    [{rf.evidence_id}]
                                  </button>
                                )}
                                {rf.summary}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  本轮未执行程序自动补证动作。
                </div>
              )}

              {/* Worker Task Status: clearly distinguish prior failure + rework recovery vs current failure */}
              {tasks.length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[11.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    角色执行与返工状态（{tasks.length} 个分析任务
                    {recoveredTasks.length > 0 ? ` · 含 ${recoveredTasks.length} 个局部返工/恢复` : ''}
                    {failedTasks.length > 0 ? ` · ${failedTasks.length} 个当前未完成` : ''}）
                  </div>
                  <div className="space-y-1">
                    {tasks.map((t) => {
                      const hasPriorFailures = Boolean(t.prior_failures && t.prior_failures.length > 0);
                      const isDone = t.status === 'done';
                      let statusBadge = '已完成（复用）';
                      let badgeColor = 'var(--dl-status-ok)';
                      if (!isDone) {
                        statusBadge = `当前未通过（${t.status || 'failed'}）`;
                        badgeColor = 'var(--dl-status-err)';
                      } else if (hasPriorFailures && t.reworked) {
                        statusBadge = '历史首次失败 → 返工后已恢复';
                        badgeColor = 'var(--dl-status-info)';
                      } else if (t.reworked) {
                        statusBadge = '补证后局部返工完成';
                        badgeColor = 'var(--dl-status-info)';
                      } else if (hasPriorFailures) {
                        statusBadge = '曾发生失败 → 重试后完成';
                        badgeColor = 'var(--dl-status-warn)';
                      }

                      return (
                        <div
                          key={`${t.round}-${t.task_id}`}
                          data-testid={`worker-task-status-${t.task_id}`}
                          className="rounded-lg border px-2.5 py-1.5 space-y-1 text-[11.5px] min-w-0"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-medium break-words min-w-0 flex-1" style={{ color: 'var(--dl-text)' }}>
                              <span className="font-mono mr-1.5">任务 {t.task_id}</span>
                              {t.name}
                            </span>
                            <span className="inline-flex items-center gap-1 text-[11.5px] font-semibold shrink-0" style={{ color: badgeColor }}>
                              {isDone ? (
                                <CheckCircle2 className="h-3 w-3 shrink-0" />
                              ) : (
                                <ShieldAlert className="h-3 w-3 shrink-0" />
                              )}
                              <span>{statusBadge}</span>
                            </span>
                          </div>
                          {(t.rework_reason || (!isDone && t.reason)) && (
                            <div className="text-[11.5px] break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                              {!isDone && t.reason ? `当前失败原因：${t.reason}` : `返工说明：${t.rework_reason}`}
                            </div>
                          )}
                          {hasPriorFailures && (
                            <div
                              className="dl-status-warn rounded border px-2 py-1 text-[11.5px] break-words"
                            >
                              历史首次失败记录（已通过后续返工恢复，不代表当前失败）：
                              {t.prior_failures!.map((pf) => pf.reason || pf.status || '执行失败').join('；')}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* On-Demand Expandable Context Guard (Estimated vs Actual Tokens) */}
      {hasContextData && (
        <div
          className="rounded-xl border overflow-hidden min-w-0"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
        >
          <button
            type="button"
            data-testid="context-guard-toggle"
            aria-expanded={contextOpen}
            onClick={() => setContextOpen((v) => !v)}
            className="w-full px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-left hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
          >
            <div className="flex items-center gap-2 min-w-0">
              <span className="shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                {contextOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              </span>
              <Cpu className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />
              <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text)' }}>
                上下文保护与 Token 观测（区分估算值与实测值）
              </span>
            </div>
            <span className="text-[11.5px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
              预算检查 {ctxEntries.length} 次 · 模型调用 {telemetry.length} 次
            </span>
          </button>

          {contextOpen && (
            <div
              data-testid="context-guard-body"
              className="px-3 pb-3 pt-2 border-t space-y-2.5 text-[11.5px] min-w-0"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
            >
              {/* Estimated Context Guard Entries */}
              <div className="space-y-1.5">
                <div className="font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-warn)' }} />
                  <span>程序发送前上下文估算（估算 tokens，非服务端账单实测）</span>
                </div>
                {ctxEntries.length > 0 ? (
                  <div className="space-y-1">
                    {ctxEntries.map((cg, idx) => (
                      <div
                        key={idx}
                        data-testid={`context-guard-entry-${idx}`}
                        className="rounded-lg border px-2.5 py-1.5 flex flex-wrap items-center justify-between gap-2"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                      >
                        <div className="break-words" style={{ color: 'var(--dl-text)' }}>
                          <span className="font-medium mr-2">
                            {PHASE_ZH[cg.phase || ''] || cg.phase || '阶段'}
                          </span>
                          <span className="font-mono">
                            估算输入 {cg.estimated_tokens_before ?? '—'} → {cg.estimated_tokens_after ?? '—'} / 窗口 {cg.context_limit ?? '—'} · 输出上限 {cg.max_tokens ?? '—'}
                          </span>
                        </div>
                        <span
                          className="text-[11.5px] font-medium shrink-0"
                          style={{ color: cg.degraded ? 'var(--dl-status-warn)' : 'var(--dl-status-ok)' }}
                        >
                          {cg.degraded
                            ? `已降级裁剪（${(cg.degradation_steps || []).join('、') || '压缩上下文'}）`
                            : '未超窗（未触发裁剪）'}
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div style={{ color: 'var(--dl-text-muted)' }}>
                    该记录未包含上下文窗口估算明细（可能为旧版记录）。
                  </div>
                )}
              </div>

              {/* Actual Server-Reported Tokens */}
              <div className="space-y-1.5">
                <div className="font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                  <Activity className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />
                  <span>模型服务端返回实测 Token（实测 prompt / completion tokens）</span>
                </div>
                {telemetry.length > 0 ? (
                  <div className="space-y-1">
                    {telemetry.map((t, idx) => {
                      const hasActual = t.prompt_tokens != null || t.completion_tokens != null;
                      return (
                        <div
                          key={t.seq || idx}
                          data-testid={`telemetry-actual-entry-${idx}`}
                          className="rounded-lg border px-2.5 py-1.5 flex flex-wrap items-center justify-between gap-2"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <span className="break-words" style={{ color: 'var(--dl-text)' }}>
                            #{t.seq ?? idx + 1} · {t.role || PHASE_ZH[t.phase || ''] || t.phase || '调用'}
                          </span>
                          <span className="font-mono" style={{ color: 'var(--dl-text-secondary)' }}>
                            {hasActual
                              ? `实测输入 ${t.prompt_tokens ?? '—'} / 实测输出 ${t.completion_tokens ?? '—'}`
                              : '服务端未返回实测 token'}
                            {t.finish_reason ? ` · ${t.finish_reason}` : ''}
                            {t.duration_s != null ? ` · ${Number(t.duration_s).toFixed(1)}s` : ''}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div style={{ color: 'var(--dl-text-muted)' }}>
                    无服务端实测调用遥测（旧版记录或未到达模型调用）。
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
