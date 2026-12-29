import React from 'react';
import { AlertTriangle, ArrowLeftRight, CheckCircle2, GitCompare, Loader2, ShieldAlert } from 'lucide-react';
import type { ReplicationCompareResponse, ReplicationCompareSummary, ReplicationRunItem, ResearchRunSummary } from '../../types';
import { ResearchCompareSection } from './ResearchCompareSection';
import { VERDICT_META, formatNum, shortHash, shortPaperName } from './replicationUiHelpers';

interface Props {
  projectId: string;
  runs: ReplicationRunItem[];
  researchRuns?: ResearchRunSummary[];
  runIdA: string;
  runIdB: string;
  loading: boolean;
  error: string;
  result: ReplicationCompareResponse | null;
  onChangeRunA: (id: string) => void;
  onChangeRunB: (id: string) => void;
  onSwapDirection: () => void;
  onRunCompare: () => void;
  onInspectEvidence?: (conversationId: string, evidenceId: string, runId: string, triggerEl: HTMLElement | null) => void;
}

function resolveDiffUnit(side: ReplicationCompareSummary): string {
  if (side.diff_unit !== undefined) return side.diff_unit;
  if (side.effective_method === 'pearson') return '';
  return side.unit === '%' ? '百分点' : side.unit || '';
}

function hasValidTarget(side: ReplicationCompareSummary): boolean {
  return side.target_value != null && String(side.target_value).trim() !== '';
}

function formatLevel(value: number | null | undefined, side: ReplicationCompareSummary): string {
  if (side.value_integrity_issues && side.value_integrity_issues.length > 0 && value == null) {
    return '数值异常（已拦截）';
  }
  if (value == null || Number.isNaN(value)) return '—';
  const unit = side.effective_method === 'pearson' ? '' : side.unit || '';
  return `${formatNum(value, 6)}${unit}`;
}

function resolveIncomparableHeading(reasons: string[]): string {
  const joined = reasons.join(' ');
  if (/异常|越界|拦截|缺失有效数值|未产出/.test(joined)) {
    return '存在异常或缺失数值，仅展示各自结果';
  }
  const diffMethod = /方法不同|指标口径不同/.test(joined);
  const diffData = /数据版本|SHA-256/.test(joined);
  if (diffMethod && diffData) {
    return '计算方法与数据版本不同，仅展示各自结果';
  }
  if (diffMethod) {
    return '计算方法不同，仅展示各自结果';
  }
  if (diffData) {
    return '数据版本不同，仅展示各自结果';
  }
  if (/缺失值|分析列/.test(joined)) {
    return '分析列或缺失处理方式不同，仅展示各自结果';
  }
  return '条件不一致，仅展示各自结果';
}

function formatSignedDiff(value: number | null | undefined, diffUnit = '', digits = 6): string {
  if (value == null || Number.isNaN(value)) return '—';
  const uSuffix = diffUnit ? ` ${diffUnit}` : '';
  if (Math.abs(value) < 1e-12) return `0${uSuffix}`;
  const sign = value > 0 ? '+' : '';
  if (Math.abs(value) < 1e-4) return `${sign}${value.toExponential(2)}${uSuffix}`;
  return `${sign}${value.toFixed(digits)}${uSuffix}`;
}

export const ReplicationCompareView: React.FC<Props> = ({
  projectId,
  runs,
  researchRuns = [],
  runIdA,
  runIdB,
  loading,
  error,
  result,
  onChangeRunA,
  onChangeRunB,
  onSwapDirection,
  onRunCompare,
  onInspectEvidence,
}) => {
  const diffUnit = result
    ? result.numeric_comparison?.diff_unit ?? resolveDiffUnit(result.run_a)
    : '';
  const hasTargetA = result ? hasValidTarget(result.run_a) : false;
  const hasTargetB = result ? hasValidTarget(result.run_b) : false;

  return (
    <div data-testid="replication-compare-view" className="space-y-4 min-w-0">
      {runs.length < 2 ? (
        <div className="dl-card rounded-2xl p-6 text-center space-y-2">
          <GitCompare className="h-6 w-6 mx-auto opacity-50" style={{ color: 'var(--dl-text-muted)' }} />
          <div className="text-[14px] font-medium" style={{ color: 'var(--dl-text)' }}>
            至少需要同项目的 2 次复算记录才可做数值对照
          </div>
          <p className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            可再运行一次离线已验证案例验证一致性，或添加另一方法记录检验不可比提示。
          </p>
        </div>
      ) : (
        <>
          {/* Selector Bar with Baseline & Direction Swap */}
          <section className="dl-card rounded-2xl p-4 space-y-3 scroll-mt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[14px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                <GitCompare className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                <span>同项目数值复算对照（方向：B − A）</span>
              </h3>
              <button
                type="button"
                data-testid="swap-compare-btn"
                disabled={loading || !runIdA || !runIdB || runIdA === runIdB}
                onClick={onSwapDirection}
                className="dl-interactive inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[12px] hover:bg-[var(--dl-hover)] disabled:opacity-45 focus:outline-none focus:ring-2 focus-visible:ring-[var(--dl-focus-ring)]"
                style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
              >
                <ArrowLeftRight className="h-3.5 w-3.5" />
                <span>交换基线与方向 (A ⇄ B)</span>
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-end">
              <label className="sm:col-span-5 block space-y-1 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                <span>基线 A</span>
                <select
                  aria-label="对比运行 A"
                  value={runIdA}
                  onChange={(e) => onChangeRunA(e.target.value)}
                  className="w-full rounded-xl border px-3 py-2 text-[12.5px] outline-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                >
                  {runs.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.id} · {r.effective_method.toUpperCase()} · {shortPaperName(r.paper_ref)}
                    </option>
                  ))}
                </select>
              </label>

              <label className="sm:col-span-5 block space-y-1 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                <span>对照 B</span>
                <select
                  aria-label="对比运行 B"
                  value={runIdB}
                  onChange={(e) => onChangeRunB(e.target.value)}
                  className="w-full rounded-xl border px-3 py-2 text-[12.5px] outline-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                >
                  {runs.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.id} · {r.effective_method.toUpperCase()} · {shortPaperName(r.paper_ref)}
                    </option>
                  ))}
                </select>
              </label>

              <div className="sm:col-span-2">
                <button
                  type="button"
                  data-testid="execute-compare-btn"
                  disabled={loading || !runIdA || !runIdB || runIdA === runIdB}
                  onClick={onRunCompare}
                  className="w-full dl-interactive dl-btn-primary inline-flex items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-[12.5px] font-medium disabled:opacity-45"
                >
                  {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <GitCompare className="h-3.5 w-3.5" />}
                  <span>对照</span>
                </button>
              </div>
            </div>

            {runIdA && runIdA === runIdB && (
              <div className="text-[12px] text-amber-600 dark:text-amber-300">请选择两条不同的运行记录进行对照。</div>
            )}
            {error && (
              <div role="alert" className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-3 py-2 text-[12.5px] text-rose-600 dark:text-rose-300">
                {error}
              </div>
            )}
          </section>

          {/* Comparison Output */}
          {result && (
            <section className="dl-card rounded-2xl p-4 space-y-3.5 min-w-0 scroll-mt-4">
              {!result.comparable ? (
                <div
                  data-testid="incomparable-notice"
                  className="rounded-xl border border-rose-500/40 bg-rose-500/12 p-3.5 space-y-1.5"
                >
                  <div
                    data-testid="incomparable-heading"
                    className="flex items-center gap-1.5 text-[13.5px] font-semibold text-rose-700 dark:text-rose-200"
                  >
                    <ShieldAlert className="h-4 w-4 shrink-0" />
                    <span>{resolveIncomparableHeading(result.incomparable_reasons)}</span>
                  </div>
                  <ul className="list-disc pl-4 space-y-1 text-[12px]" style={{ color: 'var(--dl-text)' }}>
                    {result.incomparable_reasons.map((reason, idx) => (
                      <li key={idx} className="break-words">
                        {reason}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <div
                  data-testid="comparable-summary"
                  className={`rounded-xl border p-3.5 space-y-1 ${
                    result.identical_reproduction
                      ? 'border-emerald-500/35 bg-emerald-500/10'
                      : 'border-amber-500/35 bg-amber-500/10'
                  }`}
                >
                  <div
                    className={`flex items-center gap-1.5 text-[13.5px] font-semibold ${
                      result.identical_reproduction
                        ? 'text-emerald-700 dark:text-emerald-300'
                        : 'text-amber-700 dark:text-amber-300'
                    }`}
                  >
                    {result.identical_reproduction ? (
                      <CheckCircle2 className="h-4 w-4 shrink-0" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 shrink-0" />
                    )}
                    <span>
                      {result.identical_reproduction ? '两次独立复算数值完全一致' : '两次运行可比但存在有方向差异'}
                    </span>
                  </div>
                  <p className="text-[12.5px]" style={{ color: 'var(--dl-text)' }}>
                    {result.summary}
                  </p>
                </div>
              )}

              {/* Concise non-duplicate explanations & metadata gaps */}
              {((result.metadata_gaps && result.metadata_gaps.length > 0) ||
                (result.comparable && result.inconsistency_explanations && result.inconsistency_explanations.length > 0)) && (
                <div
                  data-testid="compare-explanations"
                  className="rounded-xl border px-3.5 py-2.5 space-y-1.5 text-[12px]"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                >
                  {result.comparable && result.inconsistency_explanations && result.inconsistency_explanations.length > 0 && (
                    <div className="space-y-1">
                      {result.inconsistency_explanations.map((ex, idx) => (
                        <div key={idx} className="break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                          <strong style={{ color: 'var(--dl-text)' }}>[{ex.dimension}]</strong> {ex.detail}
                        </div>
                      ))}
                    </div>
                  )}
                  {result.metadata_gaps && result.metadata_gaps.length > 0 && (
                    <div className="space-y-0.5">
                      <div className="font-medium" style={{ color: 'var(--dl-text)' }}>
                        元数据缺口
                      </div>
                      <ul className="list-disc pl-4 space-y-0.5" style={{ color: 'var(--dl-text-secondary)' }}>
                        {result.metadata_gaps.map((g, idx) => (
                          <li key={idx} className="break-words">
                            {g}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {/* Wide-friendly Side-by-side Metadata & Directional Numeric Table */}
              <div className="overflow-x-auto">
                <table className="w-full text-[12px] border-collapse tabular-nums">
                  <thead>
                    <tr className="border-b text-left" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}>
                      <th className="py-2 pr-4 whitespace-nowrap w-36">核对维度</th>
                      <th className="py-2 pr-4">基线 A ({result.run_a.id})</th>
                      <th className="py-2 pr-4">对照 B ({result.run_b.id})</th>
                      {result.comparable && <th className="py-2 text-right whitespace-nowrap">方向变化 (B − A)</th>}
                    </tr>
                  </thead>
                  <tbody style={{ color: 'var(--dl-text)' }}>
                    <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                      <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>核查结论</td>
                      <td className="py-2 pr-4">
                        <span className={`inline-block px-2 py-0.5 rounded-full border text-[11px] ${(VERDICT_META[result.run_a.verdict_status] || VERDICT_META.partial).badgeClass}`}>
                          {result.run_a.verdict_label}
                        </span>
                      </td>
                      <td className="py-2 pr-4">
                        <span className={`inline-block px-2 py-0.5 rounded-full border text-[11px] ${(VERDICT_META[result.run_b.verdict_status] || VERDICT_META.partial).badgeClass}`}>
                          {result.run_b.verdict_label}
                        </span>
                      </td>
                      {result.comparable && <td className="py-2 text-right font-mono">—</td>}
                    </tr>
                    <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                      <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>方法 / 单位</td>
                      <td className="py-2 pr-4 font-mono">
                        {result.run_a.effective_method} ({result.run_a.unit ? `水平 ${result.run_a.unit} / 差值 ${resolveDiffUnit(result.run_a)}` : '无单位'})
                      </td>
                      <td className="py-2 pr-4 font-mono">
                        {result.run_b.effective_method} ({result.run_b.unit ? `水平 ${result.run_b.unit} / 差值 ${resolveDiffUnit(result.run_b)}` : '无单位'})
                      </td>
                      {result.comparable && <td className="py-2 text-right font-mono">一致</td>}
                    </tr>
                    <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                      <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>数据 SHA-256</td>
                      <td className="py-2 pr-4 font-mono">{result.run_a.data_sha256 ? `${shortHash(result.run_a.data_sha256, 14)}…` : '缺失'}</td>
                      <td className="py-2 pr-4 font-mono">{result.run_b.data_sha256 ? `${shortHash(result.run_b.data_sha256, 14)}…` : '缺失'}</td>
                      {result.comparable && <td className="py-2 text-right font-mono">一致</td>}
                    </tr>
                    <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                      <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>缺失策略与列</td>
                      <td className="py-2 pr-4 break-words">
                        <div className="font-mono text-[11px]">{(result.run_a.columns || []).join(', ') || '—'}</div>
                        <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                          {result.run_a.missing_policy_label || '未记录'}
                        </div>
                      </td>
                      <td className="py-2 pr-4 break-words">
                        <div className="font-mono text-[11px]">{(result.run_b.columns || []).join(', ') || '—'}</div>
                        <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                          {result.run_b.missing_policy_label || '未记录'}
                        </div>
                      </td>
                      {result.comparable && <td className="py-2 text-right font-mono">一致</td>}
                    </tr>
                    <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                      <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>有效样本 n</td>
                      <td className="py-2 pr-4 font-mono">{result.run_a.used_rows}</td>
                      <td className="py-2 pr-4 font-mono">{result.run_b.used_rows}</td>
                      {result.comparable && (
                        <td data-testid="compare-used-rows-diff" className="py-2 text-right font-mono">
                          {result.numeric_comparison!.used_rows_diff > 0 ? '+' : ''}
                          {result.numeric_comparison!.used_rows_diff}
                        </td>
                      )}
                    </tr>
                    <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                      <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>论文宣称目标</td>
                      <td data-testid="compare-target-a" className="py-2 pr-4 font-mono">
                        {hasTargetA ? `${result.run_a.target_value}${result.run_a.unit}` : '未登记'}
                      </td>
                      <td data-testid="compare-target-b" className="py-2 pr-4 font-mono">
                        {hasTargetB ? `${result.run_b.target_value}${result.run_b.unit}` : '未登记'}
                      </td>
                      {result.comparable && <td className="py-2 text-right font-mono">{result.target_same ? '一致' : '不同'}</td>}
                    </tr>
                    <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                      <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>主算 (Path A)</td>
                      <td data-testid="compare-primary-a" className="py-2 pr-4 font-mono">
                        {formatLevel(result.run_a.primary_value, result.run_a)}
                      </td>
                      <td data-testid="compare-primary-b" className="py-2 pr-4 font-mono">
                        {formatLevel(result.run_b.primary_value, result.run_b)}
                      </td>
                      {result.comparable && (
                        <td data-testid="compare-primary-diff" className="py-2 text-right font-mono">
                          {formatSignedDiff(result.numeric_comparison!.primary_diff, diffUnit)}
                        </td>
                      )}
                    </tr>
                    <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                      <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>独立核对 (Path B)</td>
                      <td data-testid="compare-check-a" className="py-2 pr-4 font-mono">
                        {formatLevel(result.run_a.check_value, result.run_a)}
                      </td>
                      <td data-testid="compare-check-b" className="py-2 pr-4 font-mono">
                        {formatLevel(result.run_b.check_value, result.run_b)}
                      </td>
                      {result.comparable && (
                        <td data-testid="compare-check-diff" className="py-2 text-right font-mono">
                          {formatSignedDiff(result.numeric_comparison!.check_diff, diffUnit)}
                        </td>
                      )}
                    </tr>
                    {(hasTargetA || hasTargetB) && (
                      <tr className="border-b last:border-b-0" style={{ borderColor: 'var(--dl-border)' }}>
                        <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>相对论文偏差</td>
                        <td data-testid="compare-target-delta-a" className="py-2 pr-4 font-mono">
                          {hasTargetA && result.run_a.delta_to_target != null
                            ? formatSignedDiff(result.run_a.delta_to_target, resolveDiffUnit(result.run_a))
                            : '—'}
                        </td>
                        <td data-testid="compare-target-delta-b" className="py-2 pr-4 font-mono">
                          {hasTargetB && result.run_b.delta_to_target != null
                            ? formatSignedDiff(result.run_b.delta_to_target, resolveDiffUnit(result.run_b))
                            : '—'}
                        </td>
                        {result.comparable && (
                          <td data-testid="compare-target-delta-diff" className="py-2 text-right font-mono">
                            {hasTargetA && hasTargetB && result.numeric_comparison!.delta_to_target_diff != null
                              ? formatSignedDiff(result.numeric_comparison!.delta_to_target_diff, diffUnit)
                              : '—'}
                          </td>
                        )}
                      </tr>
                    )}
                    {result.comparable &&
                      result.numeric_comparison!.component_diffs.map((cd) => (
                        <tr key={cd.label} className="border-b last:border-b-0" style={{ borderColor: 'var(--dl-border)' }}>
                          <td className="py-2 pr-4 whitespace-nowrap" style={{ color: 'var(--dl-text-muted)' }}>主成分 {cd.label}</td>
                          <td className="py-2 pr-4 font-mono">{cd.value_a.toFixed(6)}%</td>
                          <td className="py-2 pr-4 font-mono">{cd.value_b.toFixed(6)}%</td>
                          <td className="py-2 text-right font-mono">{formatSignedDiff(cd.diff, cd.diff_unit || '百分点')}</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}

      {/* Strictly Separated Multi-Role Research Comparison */}
      <ResearchCompareSection
        projectId={projectId}
        researchRuns={researchRuns}
        onInspectEvidence={onInspectEvidence}
      />
    </div>
  );
};
