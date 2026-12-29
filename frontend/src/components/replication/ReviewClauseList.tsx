import React, { useState } from 'react';
import {
  AlertTriangle,
  Calculator,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  HelpCircle,
  ShieldAlert,
} from 'lucide-react';
import type {
  IndependentNumericCheck,
  IndependentNumericFieldCheck,
  ResearchReviewCheckItem,
} from '../../types';

interface Props {
  conversationId: string;
  runId: string;
  round: number;
  verdict: string;
  verdictLabel: string;
  modelVerdict?: string;
  ruleVerdict?: string;
  historicalReaudit?: {
    is_historical_replay?: boolean;
    changed_clause_count?: number;
    unaudited_clause_count?: number;
  };
  checks: ResearchReviewCheckItem[];
  isLegacyIncomplete?: boolean;
  onInspectEvidence: (
    conversationId: string,
    evidenceId: string,
    runId: string,
    triggerEl: HTMLElement | null,
  ) => void;
}

const SAMPLE_POLICY_ZH: Record<string, string> = {
  complete_selected_columns: '所选分析列完整行',
  complete_all_columns: '全列完整行',
  all_rows: '全部样本行',
  unknown: '未指定策略',
};

const MODEL_JUDGMENT_ZH: Record<string, string> = {
  supported: '模型认为证据支持',
  unsupported: '模型认为证据不支持/冲突',
  insufficient: '模型认为证据不足',
  conflict: '模型判定存在冲突',
  PASS: '模型建议通过',
  REVISE: '模型建议修订',
  BLOCKED: '模型建议拦截',
  UNVERIFIED: '模型认为未核实',
};

const RULE_VERDICT_ZH: Record<string, string> = {
  PASS: '规则校验放行',
  REJECTED: '规则门控拦截（不允许放行）',
  HONORED_NON_PASS: '保留模型非通过判定',
};

const BINDING_MODE_ZH: Record<string, string> = {
  mapped_from_fact_ids: '由模型所选事实编号（F#）经程序映射至工具证据 [E#]',
  direct_model_evidence: '模型直接引用工具证据 [E#]',
  none: '未绑定有效工具证据',
};

const NUMERIC_STATUS_META: Record<string, { label: string; border: string; bg: string; text: string }> = {
  consistent: {
    label: '数值相符',
    border: 'var(--dl-status-ok-border)',
    bg: 'var(--dl-status-ok-bg)',
    text: 'var(--dl-status-ok)',
  },
  conflict: {
    label: '数值冲突',
    border: 'var(--dl-status-err-border)',
    bg: 'var(--dl-status-err-bg)',
    text: 'var(--dl-status-err)',
  },
  insufficient: {
    label: '资料不足',
    border: 'var(--dl-status-warn-border)',
    bg: 'var(--dl-status-warn-bg)',
    text: 'var(--dl-status-warn)',
  },
};

function verdictTone(verdict: string) {
  const v = (verdict || '').toUpperCase();
  if (v === 'PASS') {
    return {
      border: 'var(--dl-status-ok-border)',
      bg: 'var(--dl-status-ok-bg)',
      text: 'var(--dl-status-ok)',
      Icon: CheckCircle2,
    };
  }
  if (v === 'BLOCKED') {
    return {
      border: 'var(--dl-status-err-border)',
      bg: 'var(--dl-status-err-bg)',
      text: 'var(--dl-status-err)',
      Icon: ShieldAlert,
    };
  }
  if (v === 'REVISE' || v === 'UNAUDITED') {
    return {
      border: 'var(--dl-status-warn-border)',
      bg: 'var(--dl-status-warn-bg)',
      text: 'var(--dl-status-warn)',
      Icon: AlertTriangle,
    };
  }
  return {
    border: 'var(--dl-status-warn-border)',
    bg: 'var(--dl-status-warn-bg)',
    text: 'var(--dl-status-warn)',
    Icon: HelpCircle,
  };
}

function formatVal(val: number | null | undefined, unit?: string): string {
  if (val == null || Number.isNaN(val)) return '—';
  const rounded = Math.abs(val) >= 1000 ? val.toFixed(2) : Number.isInteger(val) ? String(val) : Number(val.toFixed(6)).toString();
  return unit ? `${rounded}${unit}` : rounded;
}

function formatSignedDiff(diff: number | null | undefined, unit?: string): string {
  if (diff == null || Number.isNaN(diff)) return '—';
  const sign = diff > 0 ? '+' : '';
  const body = Number.isInteger(diff) ? String(diff) : Number(diff.toFixed(6)).toString();
  const displayUnit = unit === '%' ? '百分点' : unit || '';
  return displayUnit ? `${sign}${body} ${displayUnit}` : `${sign}${body}`;
}

const NumericFieldCard: React.FC<{
  field: IndependentNumericFieldCheck;
  conversationId: string;
  runId: string;
  onInspectEvidence: Props['onInspectEvidence'];
}> = ({ field, conversationId, runId, onInspectEvidence }) => {
  const st = NUMERIC_STATUS_META[field.status] || NUMERIC_STATUS_META.insufficient;
  const policyLabel = SAMPLE_POLICY_ZH[field.sample_policy || 'unknown'] || field.sample_policy || '未指定策略';
  const hasValues = field.declared_value != null || field.observed_value != null;
  const hasSampleN = field.declared_n != null || field.observed_n != null;

  return (
    <div
      data-testid="numeric-check-field"
      data-numeric-status={field.status}
      className="rounded-lg border p-2.5 space-y-1.5 text-[11.5px] min-w-0"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span className="font-medium break-words min-w-0" style={{ color: 'var(--dl-text)' }}>
          {field.target || '未命名指标'}
        </span>
        <span
          className="inline-flex items-center rounded-md border px-1.5 py-0.5 text-[11.5px] font-semibold shrink-0"
          style={{ borderColor: st.border, backgroundColor: st.bg, color: st.text }}
        >
          {field.status_label || st.label}
        </span>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-3 gap-y-1 text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
        <div className="break-words">
          <span style={{ color: 'var(--dl-text-muted)' }}>样本策略：</span>
          {policyLabel}
        </div>
        {hasSampleN && (
          <div className="font-mono break-words">
            <span style={{ color: 'var(--dl-text-muted)' }}>样本量 n：</span>
            声称 {field.declared_n ?? '—'} · 实测 {field.observed_n ?? '—'}
          </div>
        )}
        {hasValues && (
          <div className="font-mono break-words">
            <span style={{ color: 'var(--dl-text-muted)' }}>声称 vs 实测：</span>
            {formatVal(field.declared_value, field.declared_unit)} vs {formatVal(field.observed_value, field.observed_unit)}
          </div>
        )}
        {field.difference != null && (
          <div className="font-mono break-words">
            <span style={{ color: 'var(--dl-text-muted)' }}>差异（声称 − 实测）：</span>
            {formatSignedDiff(field.difference, field.observed_unit || field.declared_unit)}
          </div>
        )}
        {field.comparison_direction && (
          <div className="break-words sm:col-span-2">
            <span style={{ color: 'var(--dl-text-muted)' }}>比较方向：</span>
            {field.comparison_direction}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
        {field.source_evidence_id && (
          <button
            type="button"
            data-testid={`numeric-evidence-btn-${field.source_evidence_id}`}
            onClick={(e) => onInspectEvidence(conversationId, field.source_evidence_id!, runId, e.currentTarget)}
            className="dl-interactive rounded border px-1.5 py-0.5 font-mono font-semibold hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-accent)' }}
          >
            [{field.source_evidence_id}]
          </button>
        )}
        {field.source_locator && <span className="font-mono break-all">{field.source_locator}</span>}
      </div>

      {field.detail && (
        <div className="break-words leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
          {field.detail}
        </div>
      )}
    </div>
  );
};

const IndependentNumericSection: React.FC<{
  check: IndependentNumericCheck;
  conversationId: string;
  runId: string;
  onInspectEvidence: Props['onInspectEvidence'];
}> = ({ check, conversationId, runId, onInspectEvidence }) => {
  const meta = NUMERIC_STATUS_META[check.overall_status] || NUMERIC_STATUS_META.insufficient;
  const fields = check.fields || [];
  const comparisons = check.comparisons || [];
  const limitations = check.limitations || [];

  return (
    <div
      data-testid="independent-numeric-check"
      data-overall-status={check.overall_status}
      className="rounded-lg border p-2.5 space-y-2 min-w-0"
      style={{ borderColor: meta.border, backgroundColor: meta.bg }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-[12px] font-semibold" style={{ color: 'var(--dl-text)' }}>
          <Calculator className="h-3.5 w-3.5 shrink-0" style={{ color: meta.text }} />
          <span>独立数值核对：{check.overall_label || meta.label}</span>
        </div>
        <span className="text-[11.5px] font-mono" style={{ color: 'var(--dl-text-secondary)' }}>
          核对 {check.fields_checked ?? fields.length} 项（相符 {check.fields_consistent ?? 0} · 冲突 {check.fields_conflict ?? 0} · 资料不足 {check.fields_insufficient ?? 0}）
        </span>
      </div>

      {fields.length > 0 ? (
        <div className="space-y-1.5">
          {fields.map((f, idx) => (
            <NumericFieldCard
              key={`${f.target}-${idx}`}
              field={f}
              conversationId={conversationId}
              runId={runId}
              onInspectEvidence={onInspectEvidence}
            />
          ))}
        </div>
      ) : (
        <div className="text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
          该条款未提取到可自动比对的结构化数值字段（资料不足或为定性边界陈述）。
        </div>
      )}

      {comparisons.length > 0 && (
        <div className="space-y-1">
          <div className="text-[11.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
            有方向对比
          </div>
          {comparisons.map((cmp, idx) => (
            <div
              key={idx}
              className="rounded border px-2 py-1 text-[11.5px] break-words"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-secondary)' }}
            >
              {cmp.direction ? `${cmp.direction}：` : ''}
              {cmp.left_label || '左项'} ({formatVal(cmp.left_value, cmp.unit)}) vs {cmp.right_label || '右项'} ({formatVal(cmp.right_value, cmp.unit)})
              {cmp.difference != null ? `，差值 ${formatSignedDiff(cmp.difference, cmp.unit)}` : ''}
              {cmp.detail ? ` — ${cmp.detail}` : ''}
            </div>
          ))}
        </div>
      )}

      {limitations.length > 0 && (
        <ul className="list-disc pl-4 space-y-0.5 text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
          {limitations.map((lim, i) => (
            <li key={i} className="break-words">
              {lim}
            </li>
          ))}
        </ul>
      )}

      <div
        data-testid="numeric-scope-disclaimer"
        className="rounded border px-2 py-1 text-[11.5px] leading-relaxed break-words"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-muted)' }}
      >
        边界声明：
        {check.scope_disclaimer ||
          '独立数值核对仅验证指定字段在当前本地数据与样本策略下的数值/口径一致性，不替代独立模型评审，也不代表完整科研结论已通过。'}
      </div>
    </div>
  );
};

export const ReviewClauseList: React.FC<Props> = ({
  conversationId,
  runId,
  round,
  verdict,
  verdictLabel,
  modelVerdict,
  ruleVerdict,
  historicalReaudit,
  checks,
  isLegacyIncomplete = false,
  onInspectEvidence,
}) => {
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});

  const toggleClause = (idx: number) => {
    setExpanded((prev) => ({ ...prev, [idx]: !prev[idx] }));
  };

  if (!checks || checks.length === 0) {
    return (
      <div
        className="rounded-lg border px-3 py-2 text-[12px]"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-muted)' }}
      >
        {isLegacyIncomplete
          ? '旧版历史记录未包含逐条核查明细，请查看已登记证据或回看原会话。'
          : '本轮尚未生成逐条独立复核明细。'}
      </div>
    );
  }

  return (
    <div data-testid="review-clause-list" className="space-y-2 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
        <div className="font-medium" style={{ color: 'var(--dl-text)' }}>
          第 {round} 轮逐条结论核查（总裁定：{verdictLabel}）
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
          {modelVerdict && modelVerdict !== verdict && (
            <span>
              模型原判 {modelVerdict} → 规则门控后 {verdict}
            </span>
          )}
          {ruleVerdict && RULE_VERDICT_ZH[ruleVerdict] && <span>· {RULE_VERDICT_ZH[ruleVerdict]}</span>}
          <span>· 点击条款展开已核实部分、仍缺材料与数值核对</span>
        </div>
      </div>

      {historicalReaudit?.is_historical_replay && (
        <div
          data-testid="historical-reaudit-banner"
          className="rounded-lg border px-3 py-2 text-[11.5px] leading-relaxed break-words"
          style={{
            borderColor: 'var(--dl-status-warn-border)',
            backgroundColor: 'var(--dl-status-warn-bg)',
            color: 'var(--dl-text)',
          }}
        >
          {historicalReaudit.changed_clause_count && historicalReaudit.changed_clause_count > 0
            ? `历史记录只读复核提示：原始历史记录未改动；按当前复合条款规则只读复核后，有 ${historicalReaudit.changed_clause_count} 条历史条款与原判不同（已标出历史原判与新版复核结论，不再以绿色通过误导）。`
            : historicalReaudit.unaudited_clause_count && historicalReaudit.unaudited_clause_count > 0
              ? '历史记录提示：该记录保存于旧版规则下且缺少事实目录，以下条款标为「历史记录 · 未经新版核对」（原始记录未改动）。'
              : '历史记录只读复核提示：已按当前复合条款规则只读复核（原始记录未改动）。'}
        </div>
      )}

      <div className="space-y-1.5">
        {checks.map((chk) => {
          const isOpen = Boolean(expanded[chk.index]);
          const isReauditedChanged = chk.reaudit_status === 'reaudited_changed';
          const isLegacyUnaudited = chk.reaudit_status === 'legacy_unaudited';
          const effectiveDisplayVerdict = isReauditedChanged
            ? (chk.reaudit_verdict || 'UNVERIFIED')
            : isLegacyUnaudited
              ? 'UNAUDITED'
              : chk.verdict;
          const effectiveDisplayLabel = isReauditedChanged
            ? `新版复核：${chk.reaudit_verdict_label || '未通过（发现缺口）'}`
            : isLegacyUnaudited
              ? '历史记录 · 未经新版核对'
              : chk.verdict_label;
          const tone = verdictTone(effectiveDisplayVerdict);
          const ToneIcon = tone.Icon;
          const inc = chk.independent_numeric_check;
          const incMeta = inc ? NUMERIC_STATUS_META[inc.overall_status] || NUMERIC_STATUS_META.insufficient : null;
          const modelFacts = chk.model_fact_ids || chk.fact_ids || [];
          const mappedEvs = chk.mapped_evidence_ids && chk.mapped_evidence_ids.length > 0 ? chk.mapped_evidence_ids : chk.evidence;
          const verifiedParts = chk.verified_parts || [];
          const missingParts = chk.missing_parts || [];
          const combinedIssues = isReauditedChanged
            ? Array.from(new Set([...(chk.reaudit_issues || []), ...(chk.issues || [])]))
            : (chk.issues || []);
          const bindingText =
            BINDING_MODE_ZH[chk.evidence_binding_mode || ''] ||
            (modelFacts.length > 0 ? BINDING_MODE_ZH.mapped_from_fact_ids : chk.evidence.length > 0 ? BINDING_MODE_ZH.direct_model_evidence : BINDING_MODE_ZH.none);

          return (
            <div
              key={chk.index}
              data-testid={`review-clause-${chk.index}`}
              data-clause-verdict={effectiveDisplayVerdict}
              data-historical-verdict={chk.historical_verdict || chk.verdict}
              data-reaudit-status={chk.reaudit_status || 'current_g4'}
              className="rounded-lg border overflow-hidden min-w-0"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              {/* Compact Default Row */}
              <div className="px-3 py-2.5 flex flex-col sm:flex-row sm:items-center gap-2 min-w-0">
                <button
                  type="button"
                  data-testid={`review-clause-toggle-${chk.index}`}
                  aria-expanded={isOpen}
                  aria-controls={`clause-detail-${conversationId}-${chk.index}`}
                  onClick={() => toggleClause(chk.index)}
                  className="flex-1 min-w-0 flex items-start gap-2 text-left rounded-md focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                >
                  <span className="mt-0.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                    {isOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                  </span>
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="text-[12.5px] leading-snug break-words" style={{ color: 'var(--dl-text)' }}>
                      <span className="font-mono font-semibold mr-1.5">第 {chk.index} 条</span>
                      <span>{chk.item}</span>
                    </div>
                    {!isOpen && effectiveDisplayVerdict !== 'PASS' && (
                      <div className="text-[11.5px] break-words" style={{ color: 'var(--dl-text-muted)' }}>
                        {isReauditedChanged
                          ? `历史原判为「${chk.historical_verdict_label || chk.verdict_label}」，新版复核发现 ${missingParts.length || combinedIssues.length || 1} 处证据缺口 · 点击展开详情`
                          : isLegacyUnaudited
                            ? '历史记录未经新版复合条款核对 · 展开查看原始依据与说明'
                            : `需人工复核 · 已核实 ${verifiedParts.length} 项，仍缺 ${missingParts.length} 项 · 展开查看详情`}
                      </div>
                    )}
                  </div>
                </button>

                <div className="flex flex-wrap items-center gap-1.5 shrink-0 pl-5 sm:pl-0">
                  {isReauditedChanged && (
                    <span
                      data-testid={`clause-historical-badge-${chk.index}`}
                      className="inline-flex items-center rounded-md border px-1.5 py-0.5 text-[11.5px] line-through"
                      style={{
                        borderColor: 'var(--dl-border)',
                        backgroundColor: 'var(--dl-subtle)',
                        color: 'var(--dl-text-muted)',
                      }}
                      title="原始历史记录中保存的旧判定（未修改原件）"
                    >
                      历史原判：{chk.historical_verdict_label || chk.verdict_label}
                    </span>
                  )}
                  <span
                    data-testid={`clause-verdict-badge-${chk.index}`}
                    className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11.5px] font-semibold"
                    style={{ borderColor: tone.border, backgroundColor: tone.bg, color: tone.text }}
                  >
                    <ToneIcon className="h-3 w-3 shrink-0" />
                    <span>{effectiveDisplayLabel}</span>
                  </span>
                  {inc && incMeta && (
                    <span
                      data-testid={`clause-numeric-badge-${chk.index}`}
                      className="inline-flex items-center rounded-md border px-1.5 py-0.5 text-[11.5px] font-medium"
                      style={{ borderColor: incMeta.border, backgroundColor: incMeta.bg, color: incMeta.text }}
                      title="仅反映字段级数值一致性，不代表完整研究已通过"
                    >
                      {inc.overall_label || incMeta.label}
                    </span>
                  )}
                  {chk.evidence.length > 0 ? (
                    chk.evidence.map((eid) => (
                      <button
                        key={`${chk.index}-${eid}`}
                        type="button"
                        data-testid={`review-cite-${chk.index}-${eid}`}
                        onClick={(e) => onInspectEvidence(conversationId, eid, runId, e.currentTarget)}
                        className="dl-interactive rounded-md border px-1.5 py-0.5 text-[11.5px] font-mono font-semibold hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                        style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-accent)' }}
                      >
                        [{eid}]
                      </button>
                    ))
                  ) : (
                    <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                      无证据引用
                    </span>
                  )}
                </div>
              </div>

              {/* Expanded Clause Detail */}
              {isOpen && (
                <div
                  id={`clause-detail-${conversationId}-${chk.index}`}
                  data-testid={`review-clause-detail-${chk.index}`}
                  className="px-3 pb-3 pt-2 border-t space-y-2.5 text-[12px] min-w-0"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                >
                  {/* 1. Statement & Unverified Boundaries */}
                  <div className="space-y-1">
                    <div className="text-[11.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                      待核查陈述与适用边界
                    </div>
                    <p className="break-words leading-relaxed" style={{ color: 'var(--dl-text)' }}>
                      {chk.statement || chk.item || '（该记录未保留独立陈述文本）'}
                    </p>
                    {chk.limitation && (
                      <div
                        className="rounded-lg border px-2.5 py-1.5 text-[11.5px] break-words"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-secondary)' }}
                      >
                        <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                          未验证边界：
                        </span>
                        {chk.limitation}
                      </div>
                    )}
                    {chk.missing_dimensions && chk.missing_dimensions.length > 0 && (
                      <div className="text-[11.5px] break-words" style={{ color: 'var(--dl-status-warn)' }}>
                        缺失核查维度：{chk.missing_dimensions.join('、')}
                      </div>
                    )}
                  </div>

                  {/* 1b. Verified Parts vs Missing Materials (G4) */}
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-2 min-w-0">
                    <div
                      data-testid={`clause-verified-parts-${chk.index}`}
                      className="rounded-lg border p-2.5 space-y-1.5 min-w-0"
                      style={{
                        borderColor: 'var(--dl-status-ok-border)',
                        backgroundColor: 'var(--dl-status-ok-bg)',
                      }}
                    >
                      <div className="text-[11.5px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-status-ok)' }}>
                        <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                        <span>已核实的部分（{verifiedParts.length} 项）</span>
                      </div>
                      {verifiedParts.length > 0 ? (
                        <div className="space-y-1.5">
                          {verifiedParts.map((vp, vi) => (
                            <div
                              key={`${vp.dimension || vi}-${vi}`}
                              className="rounded border px-2 py-1.5 space-y-1 text-[11.5px] min-w-0"
                              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                            >
                              <div className="font-medium break-words" style={{ color: 'var(--dl-text)' }}>
                                {vp.label}
                              </div>
                              <div className="break-words leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                                {vp.detail}
                              </div>
                              <div className="flex flex-wrap items-center gap-1 text-[11.5px]">
                                {(vp.evidence_ids || []).map((eid) => (
                                  <button
                                    key={`vp-${chk.index}-${vi}-${eid}`}
                                    type="button"
                                    data-testid={`verified-part-cite-${chk.index}-${eid}`}
                                    onClick={(e) => onInspectEvidence(conversationId, eid, runId, e.currentTarget)}
                                    className="dl-interactive rounded border px-1.5 py-0.5 font-mono font-semibold hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-accent)' }}
                                  >
                                    [{eid}]
                                  </button>
                                ))}
                                {(vp.locators || []).map((loc, li) => (
                                  <span
                                    key={`vploc-${li}`}
                                    className="font-mono break-all"
                                    style={{ color: 'var(--dl-text-muted)' }}
                                  >
                                    {loc}
                                  </span>
                                ))}
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                          当前所选证据未能独立核实该条款的必需子项。
                        </div>
                      )}
                    </div>

                    <div
                      data-testid={`clause-missing-parts-${chk.index}`}
                      className="rounded-lg border p-2.5 space-y-1.5 min-w-0"
                      style={{
                        borderColor: missingParts.length > 0 ? 'var(--dl-status-warn-border)' : 'var(--dl-border)',
                        backgroundColor: missingParts.length > 0 ? 'var(--dl-status-warn-bg)' : 'var(--dl-card)',
                      }}
                    >
                      <div
                        className="text-[11.5px] font-semibold flex items-center gap-1.5"
                        style={{ color: missingParts.length > 0 ? 'var(--dl-status-warn)' : 'var(--dl-text)' }}
                      >
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                        <span>仍缺的材料（{missingParts.length} 项）</span>
                      </div>
                      {missingParts.length > 0 ? (
                        <div className="space-y-1.5">
                          {missingParts.map((mp, mi) => (
                            <div
                              key={`${mp.dimension || mi}-${mi}`}
                              className="rounded border px-2 py-1.5 space-y-0.5 text-[11.5px] min-w-0"
                              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                            >
                              <div className="font-medium break-words" style={{ color: 'var(--dl-text)' }}>
                                {mp.label}
                              </div>
                              <div className="break-words leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                                {mp.detail}
                              </div>
                              {mp.required_material && (
                                <div className="break-words text-[11.5px]" style={{ color: 'var(--dl-status-warn)' }}>
                                  待补材料与核对方向：{mp.required_material}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                          {effectiveDisplayVerdict === 'PASS'
                            ? '该条款必需核查子项均已找到对应只读依据（仍请结合上方边界人工抽检）。'
                            : '请结合下方模型原判与规则门控理由人工确认所需补充材料。'}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* 2. Raw Model Opinion & Evidence Binding (F# vs E#) */}
                  <div
                    className="rounded-lg border p-2.5 space-y-1.5 min-w-0"
                    style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                        模型原始意见与证据绑定
                      </span>
                      <span className="text-[11.5px] font-mono" style={{ color: 'var(--dl-text-secondary)' }}>
                        模型原判：{MODEL_JUDGMENT_ZH[chk.model_judgment || chk.model_verdict || ''] || chk.model_verdict || '未记录'}
                        {chk.model_verdict ? ` (${chk.model_verdict})` : ''}
                      </span>
                    </div>

                    <div className="text-[11.5px] break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                      <span style={{ color: 'var(--dl-text-muted)' }}>绑定方式：</span>
                      {bindingText}
                    </div>

                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px]">
                      <div className="break-words">
                        <span style={{ color: 'var(--dl-text-muted)' }}>模型选定事实：</span>
                        <span className="font-mono" style={{ color: 'var(--dl-text)' }}>
                          {modelFacts.length > 0 ? modelFacts.join(', ') : '未选择具体事实编号'}
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-1">
                        <span style={{ color: 'var(--dl-text-muted)' }}>程序映射证据：</span>
                        {mappedEvs.length > 0 ? (
                          mappedEvs.map((eid) => (
                            <button
                              key={`map-${chk.index}-${eid}`}
                              type="button"
                              onClick={(e) => onInspectEvidence(conversationId, eid, runId, e.currentTarget)}
                              className="dl-interactive rounded border px-1.5 py-0.5 text-[11.5px] font-mono font-semibold hover:bg-[var(--dl-hover)] focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                              style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-accent)' }}
                            >
                              [{eid}]
                            </button>
                          ))
                        ) : (
                          <span style={{ color: 'var(--dl-text-muted)' }}>无</span>
                        )}
                      </div>
                    </div>

                    {chk.fact_details && chk.fact_details.length > 0 && (
                      <div className="space-y-1 pt-1">
                        {chk.fact_details.map((fd) => (
                          <div
                            key={fd.fact_id}
                            className="rounded border px-2 py-1 text-[11.5px] break-words"
                            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                          >
                            <span className="font-mono font-semibold mr-1" style={{ color: 'var(--dl-text)' }}>
                              {fd.fact_id}
                            </span>
                            {fd.evidence_id && <span className="font-mono mr-1">→ [{fd.evidence_id}]</span>}
                            {fd.locator && <span className="font-mono mr-1">({fd.locator})</span>}
                            <span>{fd.summary}</span>
                          </div>
                        ))}
                      </div>
                    )}

                    {chk.locators && chk.locators.length > 0 && (
                      <div className="text-[11.5px] font-mono break-all" style={{ color: 'var(--dl-text-muted)' }}>
                        证据定位：{chk.locators.join(' · ')}
                      </div>
                    )}
                  </div>

                  {/* 3. Independent Numeric Check */}
                  {inc ? (
                    <IndependentNumericSection
                      check={inc}
                      conversationId={conversationId}
                      runId={runId}
                      onInspectEvidence={onInspectEvidence}
                    />
                  ) : (
                    <div
                      className="rounded-lg border px-2.5 py-1.5 text-[11.5px]"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-muted)' }}
                    >
                      独立数值核对：该记录未生成独立数值核对明细（旧版记录或纯文本条款）。
                    </div>
                  )}

                  {/* 4. Rule Gate Final Verdict & Reasons */}
                  <div
                    className="rounded-lg border p-2.5 space-y-1.5 min-w-0"
                    style={{ borderColor: tone.border, backgroundColor: tone.bg }}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
                      <span className="font-semibold" style={{ color: 'var(--dl-text)' }}>
                        {isReauditedChanged
                          ? `新版规则只读复核：${chk.reaudit_verdict_label || '未通过（发现缺口）'}（历史保存原判：${chk.historical_verdict_label || chk.verdict_label}，原件未改动）`
                          : isLegacyUnaudited
                            ? `历史记录状态：${effectiveDisplayLabel}（历史原判：${chk.historical_verdict_label || chk.verdict_label}，未经新版核对）`
                            : `规则门控最终裁定：${chk.verdict_label}`}
                      </span>
                      {chk.rule_verdict && !isReauditedChanged && !isLegacyUnaudited && (
                        <span className="text-[11.5px]" style={{ color: tone.text }}>
                          {RULE_VERDICT_ZH[chk.rule_verdict] || chk.rule_verdict}
                        </span>
                      )}
                    </div>

                    {combinedIssues.length > 0 && (
                      <ul className="list-disc pl-4 space-y-0.5 text-[11.5px]" style={{ color: 'var(--dl-text)' }}>
                        {combinedIssues.map((iss, i) => (
                          <li key={i} className="break-words">
                            {iss}
                          </li>
                        ))}
                      </ul>
                    )}

                    {chk.gaps && chk.gaps.length > 0 && !isReauditedChanged && (
                      <div className="space-y-1">
                        {chk.gaps.map((g, i) => (
                          <div
                            key={i}
                            className="rounded border px-2 py-1 text-[11.5px] space-y-0.5 break-words"
                            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-secondary)' }}
                          >
                            {g.detail && <div style={{ color: 'var(--dl-text)' }}>{g.detail}</div>}
                            {g.actionable_hint && <div>处理提示：{g.actionable_hint}</div>}
                          </div>
                        ))}
                      </div>
                    )}

                    {combinedIssues.length === 0 && (!chk.gaps || chk.gaps.length === 0) && (
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        {effectiveDisplayVerdict === 'PASS'
                          ? '该条款通过了证据存在性、事实映射与复合条款规则门控；仍请结合上方未验证边界做人工复核。'
                          : '该条款保留非通过结论，需研究者人工审阅或补充材料。'}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};
