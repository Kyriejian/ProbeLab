import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeftRight, GitCompare, Info, Layers, Loader2 } from 'lucide-react';
import { api } from '../../api';
import type { ResearchRunCompareResponse, ResearchRunSummary } from '../../types';

interface Props {
  projectId: string;
  researchRuns: ResearchRunSummary[];
  onInspectEvidence?: (conversationId: string, evidenceId: string, runId: string, triggerEl: HTMLElement | null) => void;
}

export const ResearchCompareSection: React.FC<Props> = ({
  projectId,
  researchRuns,
  onInspectEvidence,
}) => {
  const [cidA, setCidA] = useState('');
  const [cidB, setCidB] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<ResearchRunCompareResponse | null>(null);

  const seqRef = useRef(0);
  const pidRef = useRef(projectId);
  pidRef.current = projectId;

  useEffect(() => {
    seqRef.current += 1;
    setResult(null);
    setError('');
    setCidA(researchRuns[0]?.conversation_id || '');
    setCidB(researchRuns[1]?.conversation_id || '');
  }, [projectId, researchRuns]);

  const executeCompare = useCallback(
    async (a: string, b: string) => {
      if (!a || !b || a === b) return;
      const seq = ++seqRef.current;
      const reqPid = pidRef.current;
      setLoading(true);
      setError('');
      try {
        const res = await api.compareProjectResearchRuns(reqPid, a, b);
        if (seq !== seqRef.current || pidRef.current !== reqPid) return;
        setResult(res);
      } catch (err: any) {
        if (seq !== seqRef.current || pidRef.current !== reqPid) return;
        setResult(null);
        setError(err?.message || '多角色研究对照失败');
      } finally {
        if (seq === seqRef.current && pidRef.current === reqPid) {
          setLoading(false);
        }
      }
    },
    [],
  );

  useEffect(() => {
    if (cidA && cidB && cidA !== cidB) {
      void executeCompare(cidA, cidB);
    }
  }, [cidA, cidB, executeCompare]);

  if (researchRuns.length < 2) {
    return (
      <section
        data-testid="research-compare-empty"
        className="dl-card rounded-2xl p-4 space-y-1.5 min-w-0"
      >
        <div className="text-[13.5px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
          <Layers className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
          <span>多角色研究过程对照（与数值复算严格分列）</span>
        </div>
        <p className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
          同项目至少有 2 条多角色研究记录时，可在此并排对照源复算 ID、角色、轮次、裁定、证据覆盖、失败诊断与耗时（不把模型推理当作新的数值实验）。
        </p>
      </section>
    );
  }

  return (
    <section
      data-testid="research-compare-section"
      className="dl-card rounded-2xl p-4 space-y-3.5 min-w-0"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[14px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
          <Layers className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
          <span>多角色研究过程对照（非数值实验对比）</span>
        </h3>
        <button
          type="button"
          data-testid="swap-research-compare-btn"
          disabled={!cidA || !cidB || loading}
          onClick={() => {
            const nextA = cidB;
            const nextB = cidA;
            setCidA(nextA);
            setCidB(nextB);
          }}
          className="dl-interactive inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12px] hover:bg-[var(--dl-hover)] disabled:opacity-45"
          style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
        >
          <ArrowLeftRight className="h-3.5 w-3.5" />
          <span>交换 A ⇄ B</span>
        </button>
      </div>

      <div
        className="rounded-xl border px-3 py-2 text-[12px] flex items-start gap-2"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
      >
        <Info className="h-3.5 w-3.5 shrink-0 mt-0.5" style={{ color: 'var(--dl-accent)' }} />
        <span>模型多角色研究对照仅展示流程、证据覆盖、独立复核与诊断差异，不构成新的数值复算实验，亦不生成模型排名。</span>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-end">
        <label className="sm:col-span-5 block space-y-1 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
          <span>研究 A（基线）</span>
          <select
            aria-label="对照多角色研究 A"
            value={cidA}
            onChange={(e) => setCidA(e.target.value)}
            className="w-full rounded-xl border px-3 py-2 text-[12.5px] outline-none"
            style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          >
            {researchRuns.map((r) => (
              <option key={r.conversation_id} value={r.conversation_id}>
                {r.title} · {r.status}/{r.reviews[r.reviews.length - 1]?.verdict || r.outcome || '无裁定'}
              </option>
            ))}
          </select>
        </label>

        <label className="sm:col-span-5 block space-y-1 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
          <span>研究 B（对照）</span>
          <select
            aria-label="对照多角色研究 B"
            value={cidB}
            onChange={(e) => setCidB(e.target.value)}
            className="w-full rounded-xl border px-3 py-2 text-[12.5px] outline-none"
            style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          >
            {researchRuns.map((r) => (
              <option key={r.conversation_id} value={r.conversation_id}>
                {r.title} · {r.status}/{r.reviews[r.reviews.length - 1]?.verdict || r.outcome || '无裁定'}
              </option>
            ))}
          </select>
        </label>

        <div className="sm:col-span-2">
          <button
            type="button"
            data-testid="execute-research-compare-btn"
            disabled={loading || !cidA || !cidB || cidA === cidB}
            onClick={() => void executeCompare(cidA, cidB)}
            className="w-full dl-interactive dl-btn-primary inline-flex items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-[12.5px] font-medium disabled:opacity-45"
          >
            {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <GitCompare className="h-3.5 w-3.5" />}
            <span>对照</span>
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-3 py-2 text-[12px] text-rose-500 dark:text-rose-300">
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-3">
          {result.differences.length > 0 && (
            <ul className="list-disc pl-4 space-y-1 text-[12px]" style={{ color: 'var(--dl-text)' }}>
              {result.differences.map((d, i) => (
                <li key={i} className="break-words">
                  {d}
                </li>
              ))}
            </ul>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-[12px] border-collapse tabular-nums">
              <thead>
                <tr className="border-b text-left" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}>
                  <th className="py-2 pr-3">研究维度</th>
                  <th className="py-2 pr-3">研究 A（基线）</th>
                  <th className="py-2">研究 B（对照）</th>
                </tr>
              </thead>
              <tbody style={{ color: 'var(--dl-text)' }}>
                <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                  <td className="py-2 pr-3" style={{ color: 'var(--dl-text-muted)' }}>源复算 ID</td>
                  <td className="py-2 pr-3 font-mono">{result.run_a.source_replication_run_id || '未绑定'}</td>
                  <td className="py-2 font-mono">{result.run_b.source_replication_run_id || '未绑定'}</td>
                </tr>
                <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                  <td className="py-2 pr-3" style={{ color: 'var(--dl-text-muted)' }}>模型与角色</td>
                  <td className="py-2 pr-3 break-words">
                    <div className="font-mono">{result.run_a.model || '未知'}</div>
                    <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                      {result.run_a.roles.join(' / ') || '无角色记录'}
                    </div>
                  </td>
                  <td className="py-2 break-words">
                    <div className="font-mono">{result.run_b.model || '未知'}</div>
                    <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                      {result.run_b.roles.join(' / ') || '无角色记录'}
                    </div>
                  </td>
                </tr>
                <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                  <td className="py-2 pr-3" style={{ color: 'var(--dl-text-muted)' }}>轮次与调用</td>
                  <td className="py-2 pr-3 font-mono">
                    {result.run_a.rounds_executed} 轮 / {result.run_a.calls} 次
                  </td>
                  <td className="py-2 font-mono">
                    {result.run_b.rounds_executed} 轮 / {result.run_b.calls} 次
                  </td>
                </tr>
                <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                  <td className="py-2 pr-3" style={{ color: 'var(--dl-text-muted)' }}>独立复核裁定</td>
                  <td className="py-2 pr-3 font-semibold">
                    {result.run_a.review_verdict_label} ({result.run_a.review_verdict})
                  </td>
                  <td className="py-2 font-semibold">
                    {result.run_b.review_verdict_label} ({result.run_b.review_verdict})
                  </td>
                </tr>
                <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                  <td className="py-2 pr-3" style={{ color: 'var(--dl-text-muted)' }}>证据覆盖</td>
                  <td className="py-2 pr-3">
                    <div>
                      引用 {result.run_a.evidence_cited} / 已登记 {result.run_a.evidence_registered} 条
                    </div>
                    {onInspectEvidence && result.run_a.evidence_cited_ids.length > 0 && (
                      <div className="flex flex-wrap gap-1 mt-1">
                        {result.run_a.evidence_cited_ids.map((eid) => (
                          <button
                            key={`a-${eid}`}
                            type="button"
                            onClick={(e) => onInspectEvidence(result.run_a.conversation_id, eid, result.run_a.run_id, e.currentTarget)}
                            className="rounded border px-1.5 py-0.5 text-[11px] font-mono hover:bg-[var(--dl-hover)]"
                            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-accent)' }}
                          >
                            [{eid}]
                          </button>
                        ))}
                      </div>
                    )}
                  </td>
                  <td className="py-2">
                    <div>
                      引用 {result.run_b.evidence_cited} / 已登记 {result.run_b.evidence_registered} 条
                    </div>
                    {onInspectEvidence && result.run_b.evidence_cited_ids.length > 0 && (
                      <div className="flex flex-wrap gap-1 mt-1">
                        {result.run_b.evidence_cited_ids.map((eid) => (
                          <button
                            key={`b-${eid}`}
                            type="button"
                            onClick={(e) => onInspectEvidence(result.run_b.conversation_id, eid, result.run_b.run_id, e.currentTarget)}
                            className="rounded border px-1.5 py-0.5 text-[11px] font-mono hover:bg-[var(--dl-hover)]"
                            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-accent)' }}
                          >
                            [{eid}]
                          </button>
                        ))}
                      </div>
                    )}
                  </td>
                </tr>
                <tr className="border-b" style={{ borderColor: 'var(--dl-border)' }}>
                  <td className="py-2 pr-3" style={{ color: 'var(--dl-text-muted)' }}>诊断分类</td>
                  <td className="py-2 pr-3 break-words">
                    <div>{result.run_a.diagnosis_label}</div>
                    <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                      {result.run_a.diagnosis_domain}
                    </div>
                  </td>
                  <td className="py-2 break-words">
                    <div>{result.run_b.diagnosis_label}</div>
                    <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                      {result.run_b.diagnosis_domain}
                    </div>
                  </td>
                </tr>
                <tr>
                  <td className="py-2 pr-3" style={{ color: 'var(--dl-text-muted)' }}>耗时与 HTTP 并发</td>
                  <td className="py-2 pr-3 font-mono">
                    {result.run_a.elapsed_seconds.toFixed(1)}s · 并发 {result.run_a.max_concurrent_http}
                    {result.run_a.http_overlap_detected ? ` (重叠 ${Math.round(result.run_a.max_overlap_ms)}ms)` : ''}
                  </td>
                  <td className="py-2 font-mono">
                    {result.run_b.elapsed_seconds.toFixed(1)}s · 并发 {result.run_b.max_concurrent_http}
                    {result.run_b.http_overlap_detected ? ` (重叠 ${Math.round(result.run_b.max_overlap_ms)}ms)` : ''}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
};
