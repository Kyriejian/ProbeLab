import { useEffect, useState } from 'react';
import { Check, ChevronDown, ChevronRight, Circle, CircleDashed, Pause, Play, Repeat2, Settings, Timer } from 'lucide-react';
import { api } from '../api';
import { Scheduling, TaskTimeline, defaultPolicy, type Policy, type Work } from './Parallel';
import { EvidenceInspectorDrawer } from './replication/EvidenceInspectorDrawer';
import type { MessagePart } from '../types';

export type LoopOptions = Policy & {
  max_rounds: number; max_calls: number; criteria: string; pause_after_plan: boolean; review_model: string;
};

export const initialOptions: LoopOptions = {
  ...defaultPolicy,
  max_rounds: 3, max_calls: 40, criteria: '', pause_after_plan: false, review_model: '',
};

export type Progress = MessagePart & LoopOptions & {
  graph?: ({task_id:string}&Omit<Work,'id'>)[];
  run_id: string; mode: string; phase: string; round: number; calls: number;
  activity: string; elapsed: number; updated: number; model: string; outcome: string;
  pause_requested: boolean; guidance?: string;
  transport?:string; wait_until?:number; backoffs?:{code:string;phase:string;attempt:number;until:number;retry_after?:number;category?:string}[];
  audit_doi?:string;
  replication?:{method:string;offline_cache?:boolean}; routes?:string[];
  replication_audit_id?:string;
  verdict_status?:string;
  verdict_label?:string;
  document?:{pages:number;characters:number;empty:number[];windows:{page:number;text:string}[];confirmed_page?:number;exact_pages?:number[];ocr_pages?:number[]};
  protocol_summary?:string;
  scan_summary?:string;
  scan_preview?:{tables:{page:number;csv:string;rows:number;cols:number;cells:string[][]}[];
    formulas:{page:number;text:string;latex:string;status:string;alternative?:string;consistent?:boolean;balanced?:boolean}[]};
  training_runs?: Record<string,{result?:{gpu:string;device:string;metric:string;trials:{seed:number;scores:{model:string;value:number;macro_f1?:number;mae?:number;loss:[number,number][]}[]}[]}}>;
  comparison?:{target:number;observed:number;matches_printed:boolean;method_difference:number;methods_agree:boolean;rounded:number;separate_rounding?:number|null;percent?:boolean};
  reviews: { round: number; verdict: string; evidence: string[]; note: string;
    checks?: {item:string;verdict:string;evidence:string[]}[] }[];
  last_error?: string;
  plan_error?: string;
};

export function LoopSettings({ options, setOptions, discovery, limit, disabled, master, scheduling }: {
  master:boolean; scheduling:boolean;
  options: LoopOptions; setOptions: (next: LoopOptions) => void;
  discovery: boolean; limit: number; disabled: boolean;
}) {
  const update = (values: Partial<LoopOptions>) => setOptions({...options, ...values});
  return (
    <fieldset disabled={disabled} className="dl-card rounded-xl p-4 text-[13.5px] space-y-3">
      <div className="flex gap-2 items-center">
        <Repeat2 size={16} style={{ color: 'var(--dl-accent)' }} />
        <strong className="text-[14.5px]">{master ? 'Master-Worker · 主从协作' : discovery ? 'Auto-Discovery · 自主探索' : 'Loop · 迭代验证'}</strong>
        <span className="ml-auto text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>复核通过即停止</span>
      </div>
      <p className="leading-5" style={{ color: 'var(--dl-text-secondary)' }}>{discovery ? '先核对文献和已有材料，再制定方案、执行与复核。' : '围绕当前任务制定计划、执行、复核，根据问题继续修订。'}
        缺少证据或达到上限时保留已完成的结果。</p>
      <label className="block">
        <span style={{ color: 'var(--dl-text-secondary)' }}>验收标准</span>
        <textarea className="mt-1.5 block w-full rounded-lg border p-2.5 leading-5 outline-none"
          style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text)' }}
          rows={2} maxLength={1500} value={options.criteria} onChange={e => update({criteria: e.target.value})}
          placeholder="例如，对比两种基线，提供原始指标表、复现步骤和误差来源。"/>
      </label>
      <div className="flex flex-wrap gap-x-5 gap-y-3 items-center">
        <label>最多复核
          <select className="ml-2 rounded-lg border px-2 py-1.5" style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }} value={options.max_rounds}
            onChange={e => update({max_rounds: Number(e.target.value)})}>
            {[1,2,3,4,5,6].map(n => <option value={n} key={n}>{n} 轮</option>)}
          </select>
        </label>
        <label>模型调用上限
          <input type="number" min={1} max={limit} value={Math.min(limit,options.max_calls)}
            onChange={e => update({max_calls: Math.max(1, Math.min(limit, Math.trunc(Number(e.target.value))))})}
            className="ml-2 w-16 rounded-lg border px-2 py-1.5" style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}/>
        </label>
        <label className="flex gap-2 items-center"><input type="checkbox" style={{ accentColor: 'var(--dl-accent)' }}
          checked={options.pause_after_plan} onChange={e => update({pause_after_plan: e.target.checked})}/>计划完成后暂停</label>
      </div>
      {scheduling&&<Scheduling value={options} master={master} change={update}/>}
      <details style={{ color: 'var(--dl-text-muted)' }}>
        <summary className="cursor-pointer hover:underline">复核模型 · {options.review_model || '跟随当前模型'}</summary>
        <input className="mt-2 w-full rounded-lg border p-2 outline-none"
          style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text)' }}
          aria-label="复核模型 ID" value={options.review_model} maxLength={150}
          placeholder="可选，填写同一接口下的另一模型 ID，专用于只读复核"
          onChange={e => update({review_model:e.target.value})}/>
      </details>
      {Math.min(limit, options.max_calls) < (discovery ? 6 : 5) && <p style={{ color: 'var(--dl-status-warn)' }}>调用上限可能不足以完成一轮工具验证与交付。重试也会占用次数。</p>}
    </fieldset>
  );
}

const phases = [
  ['prepare','准备'], ['plan','计划'], ['work','执行'], ['review','复核'], ['deliver','交付']
];

const verdictNames: Record<string,string> = {
  PASS: '通过', REVISE: '待修订', BLOCKED: '受阻', UNVERIFIED: '证据不足',
};

const throttleLabels: Record<string,string> = {
  minute:'分钟配额',daily:'每日配额',parallel:'并发限制',capacity:'服务繁忙',
};

function inlineDiagnosisBanner(p: Progress, parts: MessagePart[]): { label: string; domain: string; detail: string; openSettings?: boolean } | null {
  const errPart = parts.find((x) => x.error && x.text)?.text || p.last_error || '';
  const low = errPart.toLowerCase();
  if (p.status === 'stopped') {
    return { label: '用户主动终止', domain: '用户操作', detail: '已保留停止前的阶段结果与文件，未自动重试。' };
  }
  if (low.includes('free models only') || low.includes('model_not_found')) {
    return { label: '网关模型不可用（仅免费限制）', domain: '程序停止 · 外部网关', detail: '所选模型在当前仅免费设置下不可用，系统未更改配置。', openSettings: true };
  }
  if (p.backoffs?.some((b) => b.code === '429') || low.includes('429') || low.includes('限流')) {
    const ra = p.backoffs?.find((b) => b.retry_after)?.retry_after;
    return { label: '接口限流 (HTTP 429)', domain: '程序停止 · 限流', detail: ra ? `请等待 Retry-After (${ra}s) 后手动重试。` : '触发供应商配额限流，请稍后重试。', openSettings: true };
  }
  if (low.includes('输出已达到上限') || low.includes('max_tokens')) {
    return { label: '模型输出截断', domain: '程序停止 · 协议上限', detail: '模型生成达到长度上限，拒绝将不完整文本映射为通过。', openSettings: true };
  }
  if (p.status === 'error') {
    return { label: '阶段执行中断', domain: '程序停止', detail: errPart ? errPart.slice(0, 180) : '当前阶段未能完成，请检查模型配置或重试。', openSettings: true };
  }
  if (p.outcome === 'changed') {
    return { label: '证据文件已变更', domain: '科研证据不足', detail: '复核引用的工作区文件在读取后发生变化，已阻止通过。' };
  }
  if (['blocked', 'unverified', 'round_limit'].includes(p.outcome || '')) {
    return { label: `独立复核未通过 (${p.outcome})`, domain: '科研证据不足', detail: '科研流程已交付，但部分或全部核对项未获通过，未写入已确认知识库。' };
  }
  return null;
}

export function LoopProgress({ progress: p, cid, latest, parts, projectId, onOpenReplication, onOpenSettings }: {
  progress: Progress; cid: string; latest: boolean; parts: MessagePart[]; projectId?: string;
  onOpenReplication?: (runId?: string) => void; onOpenSettings?: (tab?: 'chat' | 'appearance') => void;
}) {
  const [now, setNow] = useState(Date.now());
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [inspectEv, setInspectEv] = useState<{ eid: string; el: HTMLElement | null } | null>(null);
  const running = p.status === 'running';
  const resume = latest && ['error','interrupted','paused'].includes(p.status || '');
  const diag = !running ? inlineDiagnosisBanner(p, parts) : null;

  useEffect(() => {
    if (!latest || (!running && !(p.wait_until && p.wait_until>Date.now()/1000))) return;
    const clock = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(clock);
  }, [running,latest,p.wait_until, !!p.wait_until && now/1000<p.wait_until]);

  async function control(action: 'pause'|'continue'|'resume') {
    setBusy(true);
    setError('');
    try {
      await api.researchControl(cid, p.run_id, action, note);
      setNote('');
    } catch (e) {
      setError(String(e));
    } finally { setBusy(false); }
  }

  const seconds = Math.floor(p.elapsed + (running ? Math.max(0,now/1000 - p.updated) : 0));
  const steps = p.mode === 'discovery' ? phases : phases.slice(1);
  const current = steps.findIndex(([key]) => key === p.phase);
  const finished = (key: string) => parts.some(part => part.type === 'agent_stage' && part.status === 'done'
    && part.id === `stage_${key}_${key === 'prepare' || key === 'plan' ? 1 : p.round}_`);
  const observations = parts.filter(part => part.evidence_id);
  const hasExpandableDetails = Boolean(
    p.document ||
    p.backoffs?.length ||
    p.parallel ||
    p.reviews.length > 0 ||
    p.criteria ||
    p.guidance,
  );

  return (
    <section
      data-testid="loop-progress-strip"
      className="rounded-xl border px-3 py-2.5 space-y-2 text-[12px] dl-card"
      style={{ borderColor: 'var(--dl-border)' }}
    >
      {/* Slim Top Phase Strip + Core Verdict */}
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5 font-medium" style={{ color: 'var(--dl-text)' }}>
          <Repeat2 size={14} style={{ color: 'var(--dl-text-secondary)' }} />
          <span>{p.replication ? '全文与实验复现' : p.mode === 'master' ? '主从协作' : p.mode === 'loop' ? '迭代验证' : '自主探索'}</span>
        </span>

        {/* Compact Inline Phase Pills */}
        <div className="flex items-center gap-1 flex-wrap">
          {steps.map(([key, name], i) => {
            const isDone = finished(key);
            const isCurrent = i === current;
            return (
              <span
                key={key}
                className="inline-flex items-center gap-1 rounded-[5px] px-1.5 py-0.5 text-[11.5px]"
                style={{
                  backgroundColor: isCurrent ? 'var(--dl-subtle)' : 'transparent',
                  color: isCurrent ? 'var(--dl-text)' : isDone ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)',
                  fontWeight: isCurrent ? 500 : 400,
                }}
              >
                {isDone ? (
                  <Check size={11} />
                ) : isCurrent && running ? (
                  <CircleDashed className="animate-spin" size={11} />
                ) : (
                  <Circle size={8} />
                )}
                <span>{name}</span>
              </span>
            );
          })}
        </div>

        <div className="ml-auto flex items-center gap-2 shrink-0 text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
          <span>第 {p.round}/{p.max_rounds} 轮</span>
          <span className="inline-flex items-center gap-1">
            <Timer size={12} />
            {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}
          </span>
          {hasExpandableDetails && (
            <button
              type="button"
              aria-expanded={detailsOpen}
              onClick={() => setDetailsOpen((v) => !v)}
              className="inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-secondary)' }}
            >
              <span>{detailsOpen ? '收起明细' : '展开明细'}</span>
              {detailsOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
            </button>
          )}
        </div>
      </div>

      {/* Core Verdict & Quick Actions Row */}
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5 text-[12px]">
        <strong
          style={{
            color:
              p.verdict_status === 'discrepancy_rounding_explained'
                ? 'var(--dl-status-warn)'
                : p.status === 'completed'
                  ? 'var(--dl-status-ok)'
                  : running
                    ? 'var(--dl-status-info)'
                    : 'var(--dl-status-warn)',
          }}
        >
          {p.verdict_label || p.activity}
        </strong>
        <span className="text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
          调用 {p.calls}/{p.max_calls} · {observations.length} 条工具证据
          {p.reviews.length > 0 ? ` · ${p.reviews.length} 轮复核` : ''}
          {p.transport === 'cpu' ? ' · 本机 CPU' : p.transport === 'json' ? ' · 非流式' : p.transport === 'stream' ? ' · 流式' : ''}
        </span>
        {p.replication_audit_id && onOpenReplication && (
          <button
            type="button"
            onClick={() => onOpenReplication(p.replication_audit_id)}
            className="ml-auto inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11.5px] dl-status-info hover:opacity-85"
          >
            打开复算追溯与核查包
          </button>
        )}
        {latest && running && !['deliver', 'done'].includes(p.phase) && (
          <button
            disabled={busy}
            onClick={() => control(p.pause_requested ? 'continue' : 'pause')}
            className="ml-auto inline-flex items-center gap-1 px-2 py-0.5 border rounded-md text-[11.5px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          >
            <Pause size={11} />
            {p.pause_requested ? '取消暂停' : '阶段结束后暂停'}
          </button>
        )}
      </div>

      {/* Live Backoff / Wait Indicator (always visible when actively waiting) */}
      {!!p.wait_until && p.wait_until * 1000 > now && (
        <div className="text-[11.5px]" style={{ color: 'var(--dl-status-warn)' }} role="status">
          下次模型请求最早于 {new Date(p.wait_until * 1000).toLocaleTimeString('zh-CN')}{' '}
          {running ? ` · 还需 ${Math.ceil(p.wait_until - now / 1000)} 秒` : ''}
        </div>
      )}

      {/* Compact Numeric Comparison Summary (always visible when present, 1 line) */}
      {p.comparison && (
        <div
          className="rounded-lg px-2.5 py-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] dl-tabular"
          style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' }}
        >
          <span>
            论文目标 <strong style={{ color: 'var(--dl-text)' }}>{p.comparison.target}{p.comparison.percent || p.comparison.separate_rounding != null ? '%' : ''}</strong>
          </span>
          <span>
            直接复算 <strong style={{ color: p.comparison.matches_printed ? 'var(--dl-status-ok)' : 'var(--dl-status-warn)' }}>{+p.comparison.observed.toFixed(6)}{p.comparison.percent || p.comparison.separate_rounding != null ? '%' : ''}</strong>
          </span>
          <span>差值 {p.comparison.method_difference.toExponential(1)}</span>
          {!p.comparison.matches_printed && (
            <span style={{ color: 'var(--dl-status-warn)' }}>
              直接舍入 {p.comparison.rounded}{p.comparison.separate_rounding != null ? `%，分项舍入 ${p.comparison.separate_rounding}%` : ''}
            </span>
          )}
        </div>
      )}

      {/* Inline Diagnosis Banner (always visible when tripped) */}
      {diag && (
        <div
          data-testid="loop-inline-diagnosis"
          className="rounded-lg border px-3 py-2 flex flex-wrap items-center justify-between gap-2 dl-status-warn"
        >
          <div className="min-w-0 space-y-0.5">
            <div className="font-semibold">
              {diag.label} <span className="font-normal opacity-80">[{diag.domain}]</span>
            </div>
            <div className="opacity-90 break-words">{diag.detail}</div>
          </div>
          {diag.openSettings && onOpenSettings && (
            <button
              type="button"
              onClick={() => onOpenSettings('chat')}
              className="inline-flex items-center gap-1 rounded-md border px-2 py-1 hover:bg-[var(--dl-hover)] shrink-0"
              style={{ borderColor: 'currentColor', backgroundColor: 'var(--dl-card)', color: 'var(--dl-text)' }}
            >
              <Settings size={12} /> 模型配置
            </button>
          )}
        </div>
      )}

      {/* Collapsible Detailed Process, Document Scan, Reviews & Parallel Timeline */}
      {detailsOpen && (
        <div className="border-t pt-2.5 space-y-2.5" style={{ borderColor: 'var(--dl-border-soft)' }}>
          {p.document && (
            <div className="rounded-lg px-3 py-2 space-y-2" style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' }}>
              <div>
                PDF 共 {p.document.pages} 页　提取 {p.document.characters.toLocaleString()} 个字符
                {!!p.document.ocr_pages?.length && <span className="ml-2" style={{ color: 'var(--dl-status-ok)' }}>OCR {p.document.ocr_pages.length} 页</span>}
                {p.document.empty.length > 0 && <span className="ml-2" style={{ color: 'var(--dl-status-warn)' }}>{p.document.empty.length} 页无文字</span>}
              </div>
              {p.protocol_summary && (
                <details>
                  <summary className="cursor-pointer font-medium" style={{ color: 'var(--dl-status-info)' }}>自动提取的实验方案</summary>
                  <p className="whitespace-pre-wrap mt-1">{p.protocol_summary}</p>
                </details>
              )}
              {p.scan_summary && (
                <details className="min-w-0">
                  <summary className="cursor-pointer font-medium" style={{ color: 'var(--dl-status-ok)' }}>扫描识别 · 核对公式与数值表</summary>
                  <p className="whitespace-pre-wrap my-2" style={{ color: 'var(--dl-text-muted)' }}>{p.scan_summary.replace(/^## .+\n+/, '')}</p>
                  {p.scan_preview?.tables.map((t) => (
                    <div key={t.csv} className="overflow-auto max-h-72 my-2">
                      <table className="w-full text-right tabular-nums">
                        <caption className="text-left pb-2">第 {t.page} 页 · {t.csv} · {t.rows} 行 × {t.cols} 列（最多预览 15 行 × 12 列）</caption>
                        <thead><tr><th>行</th>{t.cells[0]?.map((_, i) => <th className="px-2" key={i}>c{i + 1}</th>)}</tr></thead>
                        <tbody>{t.cells.map((row, i) => <tr key={i} className="border-t" style={{ borderColor: 'var(--dl-border)' }}><th>{i + 1}</th>{row.map((cell, j) => <td key={j} className="p-1.5">{cell || <span style={{ color: 'var(--dl-status-warn)' }}>待核</span>}</td>)}</tr>)}</tbody>
                      </table>
                    </div>
                  ))}
                  {p.scan_preview?.formulas.map((f, i) => (
                    <div key={i} className="border-t py-2" style={{ borderColor: 'var(--dl-border)' }}>
                      第 {f.page} 页 · <span style={{ color: f.status === 'same' ? 'var(--dl-status-ok)' : 'var(--dl-status-warn)' }}>{f.status === 'same' ? '两路一致，仍需核实' : f.status === 'disagree' ? '两路有差异' : '需核实'}</span>
                      <p className="py-1 break-all">{f.text}</p>
                      <code className="block rounded border p-2 break-all select-all" style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}>{f.latex || '未取得 LaTeX 结果'}</code>
                      {f.balanced === false && f.latex && <p style={{ color: 'var(--dl-status-warn)' }}>分组符号不完整或结果过长，请核实原图。</p>}
                      {f.consistent && <p className="mt-1" style={{ color: 'var(--dl-status-ok)' }}>原图与去边识别一致</p>}
                      {f.alternative && (
                        <details>
                          <summary className="cursor-pointer mt-1" style={{ color: 'var(--dl-status-info)' }}>查看去边识别候选</summary>
                          <code className="block rounded border p-2 break-all select-all" style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}>{f.alternative}</code>
                        </details>
                      )}
                    </div>
                  ))}
                </details>
              )}
              {Object.values(p.training_runs || {}).map(({ result: r }, idx) => r && (
                <div key={idx} className="border-t pt-2" style={{ borderColor: 'var(--dl-border)' }}>
                  <p>{r.gpu || r.device} · 种子 {r.trials[0].seed} · {r.metric}</p>
                  {r.trials[0].scores.map((s) => (
                    <div key={s.model} className="grid grid-cols-3 items-center">
                      <span>{({ mlp: '单隐层 MLP', resnet: '残差网络', transformer: 'Transformer', linear: '线性模型', imagecnn: '残差 CNN', textcnn: 'TextCNN' } as Record<string, string>)[s.model] || s.model}</span>
                      <strong className="tabular-nums" style={{ color: 'var(--dl-status-ok)' }}>{s.value.toFixed(4)}{r.metric === 'accuracy_pct' ? '%' : ''}</strong>
                      <span>{s.macro_f1 != null ? 'Macro F1 ' + s.macro_f1.toFixed(4) : s.mae != null ? 'MAE ' + s.mae.toFixed(4) : '损失 ' + s.loss[s.loss.length - 1][1].toFixed(4)}</span>
                    </div>
                  ))}
                </div>
              ))}
              {p.document.windows.length > 0 && (
                <details>
                  <summary className="cursor-pointer" style={{ color: 'var(--dl-status-info)' }}>原文定位 {p.document.exact_pages?.length ? '· 完整短语在第 ' + p.document.exact_pages.join('、') + ' 页' : ''}</summary>
                  {p.document.windows.map((w) => <div className="mt-2 leading-5 break-words" style={{ color: 'var(--dl-text-muted)' }} key={w.page}>第 {w.page} 页　{w.text}</div>)}
                </details>
              )}
              {p.routes?.map((line, i) => <p style={{ color: 'var(--dl-text-muted)' }} key={i}>{line}</p>)}
            </div>
          )}

          {!!p.backoffs?.length && (
            <details style={{ color: 'var(--dl-status-warn)' }}>
              <summary className="cursor-pointer">模型退避记录 · {p.backoffs.length} 次</summary>
              {p.backoffs.map((b, i) => (
                <p key={i}>
                  {phases.find((a) => a[0] === b.phase)?.[1]} · 第 {b.attempt} 次 · {b.code === '429' ? 'HTTP 429 限流' : b.code}
                  {b.category && throttleLabels[b.category] ? ' · ' + throttleLabels[b.category] : ''}
                  {b.retry_after ? ' · 接口建议等待 ' + b.retry_after + ' 秒' : ''} · 等待至 {new Date(b.until * 1000).toLocaleTimeString('zh-CN')}
                </p>
              ))}
            </details>
          )}

          <details style={{ color: 'var(--dl-text-muted)' }}>
            <summary className="cursor-pointer">验收标准 · {p.model}</summary>
            <p className="pt-2">只读复核 · {p.review_model || p.model}</p>
            <p className="whitespace-pre-wrap pt-2">{p.criteria}</p>
            {p.guidance && <p className="pt-1">补充意见　{p.guidance}</p>}
          </details>

          {p.parallel && <TaskTimeline parts={parts} now={now} round={p.round} count={p.parallelism} graph={p.graph || []} />}

          {p.reviews.map((r) => (
            <details className="border-t pt-2" style={{ borderColor: 'var(--dl-border-soft)' }} key={r.round}>
              <summary className="cursor-pointer flex items-center gap-2 flex-wrap">
                <ChevronDown size={13} />第 {r.round} 轮
                <span style={{ color: r.verdict === 'PASS' ? 'var(--dl-status-ok)' : 'var(--dl-status-warn)' }}>{verdictNames[r.verdict] || r.verdict}</span>
                <span style={{ color: 'var(--dl-text-muted)' }}>{r.evidence.join(' · ') || '无引用'}</span>
              </summary>
              <p className="whitespace-pre-wrap leading-5 pt-2" style={{ color: 'var(--dl-text-secondary)' }}>{r.note}</p>
              {r.checks?.map((c, i) => (
                <div key={i} className="pt-2 flex flex-wrap items-center gap-1.5" style={{ color: 'var(--dl-text-muted)' }}>
                  <span>{i + 1}. {c.item} · [{verdictNames[c.verdict] || c.verdict}]</span>
                  {c.evidence.map((eid) =>
                    projectId ? (
                      <button
                        key={`${i}-${eid}`}
                        type="button"
                        onClick={(e) => setInspectEv({ eid, el: e.currentTarget })}
                        className="rounded-[5px] border px-1.5 py-0.5 font-mono text-[11.5px] dl-status-info hover:opacity-85"
                      >
                        [{eid}]
                      </button>
                    ) : (
                      <span key={`${i}-${eid}`} className="font-mono">[{eid}]</span>
                    ),
                  )}
                </div>
              ))}
            </details>
          ))}
        </div>
      )}

      {inspectEv && projectId && (
        <EvidenceInspectorDrawer
          projectId={projectId}
          conversationId={cid}
          evidenceId={inspectEv.eid}
          runId={p.run_id}
          returnFocusTo={inspectEv.el}
          onClose={() => setInspectEv(null)}
        />
      )}

      {resume && (
        <div className="space-y-2 border-t pt-2" style={{ borderColor: 'var(--dl-border-soft)' }}>
          {p.status !== 'paused' && <p style={{ color: 'var(--dl-status-warn)' }}>恢复会重新执行未完成的阶段。请先检查该阶段可能已写入的文件。命令需要再次确认。</p>}
          {p.replication ? (
            <p>继续时会核对 PDF 和数据版本。调整指标请新建复现任务。</p>
          ) : (
            <textarea
              rows={2}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              maxLength={1500}
              placeholder="可给下一阶段补充意见或调整研究方向"
              className="w-full rounded-lg p-2 border outline-none"
              style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
            />
          )}
          <button
            className="px-3 py-1.5 rounded-lg inline-flex gap-1 items-center dl-btn-primary font-medium"
            disabled={busy}
            onClick={() => control('resume')}
          >
            <Play size={13} />继续研究
          </button>
        </div>
      )}
      {error && <span style={{ color: 'var(--dl-status-err)' }}>{error}</span>}
    </section>
  );
}

export function Checklist({task,items,close,confirm}: {
  task:string; items:string[]; close:()=>void; confirm:(items:string[])=>void;
}) {
  const [draft,setDraft] = useState(items.join('\n'));
  const rows = draft.split('\n').map(t=>t.trim()).filter(Boolean);
  const valid = rows.length>0 && rows.length<=12 && rows.every(t=>t.length<=240) && new Set(rows).size===rows.length;
  return <div className="fixed inset-0 z-50 bg-black/40 p-4 flex items-center justify-center dl-overlay-in" onClick={close}>
    <section role="dialog" aria-modal="true" aria-label="Loop 执行前核对" onClick={e=>e.stopPropagation()} className="dl-popover dl-sheet-in max-w-xl w-full rounded-xl p-5 space-y-4">
      <h2 className="font-semibold text-[16px]">Loop · 执行前核对</h2>
      <p className="text-[13.5px] max-h-28 overflow-y-auto whitespace-pre-wrap" style={{ color: 'var(--dl-text-secondary)' }}>{task}</p>
      <label className="block space-y-2 text-[13.5px]"><span>自定义清单 · 每行一项</span>
        <textarea rows={6} className="w-full p-3 border rounded-lg leading-6 outline-none" style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text)' }} value={draft}
          onChange={e=>setDraft(e.target.value)}/></label>
      <p className="text-[12.5px]" style={{ color: valid ? 'var(--dl-text-muted)' : 'var(--dl-status-warn)' }}>{rows.length} / 12 项。每项 1 至 240 字，请勿重复。每轮复核将逐项检查，全部通过才能交付为完成。</p>
      <div className="flex justify-end gap-2.5 text-[13.5px]">
        <button onClick={close} className="dl-btn dl-btn-outline">返回修改任务</button>
        <button disabled={!valid} onClick={()=>confirm(rows)} className="dl-btn dl-btn-primary">确认清单并开始</button>
      </div>
    </section>
  </div>;
}
