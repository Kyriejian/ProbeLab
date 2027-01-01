import React, { useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Cpu,
  Download,
  ExternalLink,
  FileArchive,
  FileCheck2,
  FlaskConical,
  Info,
  Layers,
  Loader2,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { api } from '../../api';
import type { ReplicationRunItem, ResearchRunSummary, RunDiagnosisStep } from '../../types';
import { EmptyState } from '../ui';
import { LinkedResearchPanel } from './LinkedResearchPanel';
import { VERDICT_META, formatNum, formatTimestamp, shortHash, shortPaperName } from './replicationUiHelpers';

interface Props {
  projectId: string;
  run: ReplicationRunItem | null;
  hasModelKey?: boolean;
  cacheReady?: boolean;
  researchRuns?: ResearchRunSummary[];
  researchLoading?: boolean;
  researchError?: string;
  onInspectEvidence?: (conversationId: string, evidenceId: string, runId: string, triggerEl: HTMLElement | null) => void;
  onDiagnosisAction?: (run: ResearchRunSummary | null, step: RunDiagnosisStep) => void;
  onOpenSettings?: (tab?: 'chat' | 'appearance') => void;
  onOpenConversation: (cid: string) => void;
  onShowToast: (msg: string) => void;
}

export const ReplicationRunDetail: React.FC<Props> = ({
  projectId,
  run,
  hasModelKey = false,
  cacheReady = true,
  researchRuns = [],
  researchLoading = false,
  researchError = '',
  onInspectEvidence,
  onDiagnosisAction,
  onOpenSettings,
  onOpenConversation,
  onShowToast,
}) => {
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState('');
  const [launchingResearch, setLaunchingResearch] = useState(false);
  const [metaExpanded, setMetaExpanded] = useState(false);

  if (!run) {
    return (
      <div className="h-full flex items-center justify-center p-6">
        <EmptyState
          icon={<FlaskConical className="h-6 w-6" />}
          title="选择左侧一条复算记录查看原文锚点、双路结果与核查包"
          description="所有记录严格按项目隔离，支持一键下载离线核查包并与同项目其他运行对照。"
        />
      </div>
    );
  }

  const rec = run.record;
  const meta = rec.run_meta;
  const tgt = rec.paper_target;
  const inp = rec.inputs_and_method;
  const prim = rec.primary_calculation;
  const chk = rec.independent_check;
  const comp = rec.comparison_summary;
  const extra = rec.extra_analyses || {};
  const env = rec.environment;
  const verdict = VERDICT_META[run.status] || VERDICT_META.partial;
  const unit = inp.effective_method === 'pearson' ? '' : tgt.unit || '';
  const diffUnit = unit === '%' ? '百分点' : unit;
  const hasTarget = tgt.target_value != null && String(tgt.target_value).trim() !== '';
  const valueIssues = run.value_integrity_issues || [];

  const handleDownloadPack = async () => {
    if (downloading) return;
    setDownloading(true);
    setDownloadError('');
    try {
      const url = api.replicationAuditPackUrl(projectId, run.id);
      const resp = await fetch(url);
      if (!resp.ok) {
        const text = await resp.text();
        let detail = `导出失败（HTTP ${resp.status}）`;
        try {
          const parsed = JSON.parse(text);
          if (parsed?.detail) detail = String(parsed.detail);
        } catch {
          if (text) detail = text;
        }
        setDownloadError(detail);
        onShowToast(detail);
        return;
      }
      const blob = await resp.blob();
      const cd = resp.headers.get('content-disposition') || '';
      const match = cd.match(/filename="?([^"]+)"?/i);
      const filename = match ? match[1] : `probelab-audit-pack-${run.id}.zip`;
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objectUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
      onShowToast(`已导出离线核查包：${filename}`);
    } catch (err: any) {
      const msg = err?.message || '导出离线核查包失败';
      setDownloadError(msg);
      onShowToast(msg);
    } finally {
      setDownloading(false);
    }
  };

  const canLaunchResearch = Boolean(
    hasModelKey && run.audit_pack_available && !['failed', 'stopped', 'read_only'].includes(run.status),
  );
  const disabledResearchReason = !hasModelKey
    ? '尚未配置对话模型：请在「设置 → 模型配置」填写云端 API Key，或连接本机 OpenAI 兼容服务（如 llama.cpp / Ollama）。离线复算与导出核查包无需模型。'
    : !run.audit_pack_available
      ? '当前记录缺少完整校验证据清单或存在异常数值，暂不可启动多角色证据研究。'
      : ['failed', 'stopped', 'read_only'].includes(run.status)
        ? '当前复算未完成有效双路复算，暂不可启动多角色证据研究。'
        : '';

  const handleLaunchResearch = async () => {
    if (launchingResearch || !canLaunchResearch) return;
    setLaunchingResearch(true);
    setDownloadError('');
    try {
      const res = await api.launchReplicationResearchLoop(projectId, run.id, {
        max_rounds: 2,
        max_calls: 12,
        parallelism: 2,
      });
      onShowToast('已基于本轮核查证据启动多角色闭环研究');
      onOpenConversation(res.conversation_id);
    } catch (err: any) {
      const msg = err?.message || '启动多角色证据研究失败';
      setDownloadError(msg);
      onShowToast(msg);
    } finally {
      setLaunchingResearch(false);
    }
  };

  const diagnosisSteps =
    run.diagnosis && run.diagnosis.code !== 'passed_verified' && Array.isArray(run.diagnosis.next_steps)
      ? run.diagnosis.next_steps
      : [];

  return (
    <div data-testid="replication-run-detail" className="space-y-3.5 min-w-0">
      {/* Compact Top Title & Action Bar (no bloated gray notice wall) */}
      <div className="flex flex-wrap items-start justify-between gap-2.5 min-w-0">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              data-testid="detail-verdict-badge"
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-[5px] border text-[12px] font-semibold leading-tight ${verdict.badgeClass}`}
            >
              {run.status === 'passed_exact' ? (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
              ) : run.status === 'discrepancy_rounding_explained' ? (
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              ) : (
                <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>{verdict.label}</span>
            </span>
            {meta.offline_cache && (
              <span
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-[5px] border text-[11.5px] leading-tight ${
                  cacheReady ? 'dl-status-ok' : 'dl-pill-quiet border-[var(--dl-border)]'
                }`}
              >
                <ShieldCheck className="h-3 w-3 shrink-0" />
                {cacheReady ? '离线已验证缓存（未联网）' : '历史离线复算（当时未联网）'}
              </span>
            )}
            {run.legacy && (
              <span className="dl-pill-quiet inline-flex items-center px-2 py-0.5 rounded-[5px] text-[11.5px] leading-tight">
                旧版只读兼容
              </span>
            )}
          </div>
          <h2 className="text-[16px] font-semibold break-words" style={{ color: 'var(--dl-text)' }}>
            {shortPaperName(tgt.paper_identifier)}
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          <button
            type="button"
            data-testid="download-audit-pack-btn"
            disabled={downloading || !run.audit_pack_available}
            title={!run.audit_pack_available ? '当前记录缺少完整校验清单或未通过文件核查，不可导出核查包' : '下载可离线核验的 ZIP 核查包'}
            onClick={() => void handleDownloadPack()}
            className="dl-btn dl-btn-primary dl-btn-sm"
          >
            {downloading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
            <span>下载核查包 (.zip)</span>
          </button>
          <button
            type="button"
            data-testid="launch-grounded-research-btn"
            disabled={launchingResearch || !canLaunchResearch}
            title={
              disabledResearchReason ||
              '基于本轮白名单核查文件启动有界多角色规划、并行分析、独立评审与综合'
            }
            onClick={() => void handleLaunchResearch()}
            className="dl-btn dl-btn-outline dl-btn-sm"
          >
            {launchingResearch ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FlaskConical className="h-3.5 w-3.5" />}
            <span>发起多角色研究</span>
          </button>
          {run.conversation_id && (
            <button
              type="button"
              onClick={() => onOpenConversation(run.conversation_id)}
              className="dl-btn dl-btn-ghost dl-btn-sm"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              <span>回看会话</span>
            </button>
          )}
        </div>
      </div>

      {downloadError && (
        <div role="alert" className="dl-status-err rounded-lg border px-3 py-2 text-[12.5px] flex items-start gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
          <span className="break-words">{downloadError}</span>
        </div>
      )}

      {/* HERO SECTION (Top of Fold!): 1. Paper Target · Primary · Independent Check + Single Unified Verdict Bar */}
      <section
        className="dl-card rounded-xl p-4 space-y-3 min-w-0 scroll-mt-4"
        style={{ borderColor: verdict.borderColor }}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-[14px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
            <FileCheck2 className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
            <span>1. 论文目标 · 主算 · 独立核对</span>
          </h3>
          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
            {inp.metric_description}
          </span>
        </div>

        {valueIssues.length > 0 && (
          <div
            role="alert"
            data-testid="detail-value-integrity-alert"
            className="dl-status-err rounded-lg border p-3 text-[12px] space-y-1"
          >
            <div className="font-semibold flex items-center gap-1.5">
              <ShieldAlert className="h-4 w-4 shrink-0" />
              <span>历史记录存在异常数值，已阻止展示为有效结果与导出</span>
            </div>
            <ul className="list-disc pl-4 space-y-0.5">
              {valueIssues.map((iss, idx) => (
                <li key={idx}>{iss}</li>
              ))}
            </ul>
          </div>
        )}

        {prim && chk && prim.value != null && chk.value != null ? (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
              <div
                className="rounded-lg px-3.5 py-3 space-y-1 min-w-0 border"
                style={{ backgroundColor: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border-soft)' }}
              >
                <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  {hasTarget ? `论文宣称目标（精度 ${tgt.precision_digits} 位）` : '论文宣称目标'}
                </div>
                <div className="text-[22px] font-semibold font-mono dl-tabular leading-tight" style={{ color: 'var(--dl-text)' }}>
                  {hasTarget ? `${tgt.target_value}${unit}` : '未登记'}
                </div>
                <div className="text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                  原文锚定：{tgt.anchored ? `已定位（第 ${tgt.anchor_pages.join('、')} 页）` : '未定位'}
                </div>
              </div>

              <div
                className="rounded-lg px-3.5 py-3 space-y-1 min-w-0 border"
                style={{ backgroundColor: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border-soft)' }}
              >
                <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  主算（Path A）
                </div>
                <div
                  className="text-[22px] font-semibold font-mono dl-tabular leading-tight"
                  style={{ color: comp.matches_printed_direct ? 'var(--dl-status-ok)' : 'var(--dl-status-warn)' }}
                >
                  {formatNum(prim.value, 6)}
                  {unit}
                </div>
                <div className="text-[11.5px] break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                  {prim.algorithm} · n={prim.used_rows}
                </div>
              </div>

              <div
                className="rounded-lg px-3.5 py-3 space-y-1 min-w-0 border"
                style={{ backgroundColor: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border-soft)' }}
              >
                <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  独立核对（Path B）
                </div>
                <div className="text-[22px] font-semibold font-mono dl-tabular leading-tight" style={{ color: 'var(--dl-text)' }}>
                  {formatNum(chk.value, 6)}
                  {unit}
                </div>
                <div className="text-[11.5px] break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                  {chk.algorithm} · 两路差{' '}
                  <span className="font-mono">
                    {chk.method_difference != null ? chk.method_difference.toExponential(2) : '—'}
                  </span>
                </div>
              </div>
            </div>

            {/* Precision & Component breakdown */}
            <div
              className="rounded-lg px-3 py-2 text-[12px] flex flex-wrap items-center justify-between gap-2"
              style={{ backgroundColor: 'var(--dl-wash-bg)' }}
            >
              <div className="flex flex-wrap gap-x-4 gap-y-1 dl-tabular">
                {hasTarget && comp.delta_unrounded != null && (
                  <span>
                    未舍入差值（主算 - 目标）：
                    <strong className="font-mono">
                      {comp.delta_unrounded >= 0 ? '+' : ''}
                      {comp.delta_unrounded.toFixed(6)}
                      {diffUnit ? ` ${diffUnit}` : ''}
                    </strong>
                  </span>
                )}
                <span>
                  直接舍入：
                  <strong className="font-mono">
                    {prim.rounded_direct ?? '—'}
                    {prim.rounded_direct != null ? unit : ''}
                  </strong>
                </span>
                {prim.rounded_by_parts != null && (
                  <span>
                    分项舍入相加：<strong className="font-mono">{prim.rounded_by_parts}{unit}</strong>
                  </span>
                )}
              </div>
              {prim.components.length > 0 && (
                <div className="flex flex-wrap gap-1 font-mono text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                  {prim.components.map((v, idx) => (
                    <span key={idx} className="dl-pill-quiet px-2 py-0.5 rounded-[5px]">
                      PC{idx + 1}: {v.toFixed(4)}%
                    </span>
                  ))}
                </div>
              )}
            </div>
          </>
        ) : (
          <div className="rounded-lg p-3.5 text-[12.5px]" style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-muted)' }}>
            本次运行未产出双路数值对照（状态：{verdict.label}）。
          </div>
        )}

        {/* Single Unified Verdict & Discrepancy Callout Bar */}
        <div
          data-testid="discrepancy-callout"
          className={`rounded-lg border px-3.5 py-2.5 space-y-2 text-[12.5px] ${
            run.status === 'passed_exact'
              ? 'dl-status-ok'
              : run.status === 'discrepancy_rounding_explained'
                ? 'dl-status-warn'
                : 'dl-status-err'
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-semibold flex items-center gap-1.5">
              {run.status === 'passed_exact' ? (
                <CheckCircle2 className="h-4 w-4 shrink-0" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0" />
              )}
              <span>
                核查裁定：{run.diagnosis && run.diagnosis.code !== 'passed_verified' ? (run.diagnosis.category_label || verdict.label) : verdict.label}
              </span>
            </div>
            {diagnosisSteps.length > 0 && onDiagnosisAction && (
              <div className="flex flex-wrap items-center gap-1.5">
                {diagnosisSteps.slice(0, 2).map((step, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => onDiagnosisAction(null, step)}
                    className="dl-btn dl-btn-outline dl-btn-sm"
                  >
                    {step.label}
                  </button>
                ))}
              </div>
            )}
          </div>
          <p className="leading-relaxed break-words" style={{ color: 'var(--dl-text)' }}>
            {comp.discrepancy_explanation}
          </p>
          {comp.remaining_gaps.length > 0 && (
            <div className="pt-1.5 border-t space-y-1" style={{ borderColor: 'var(--dl-border)' }}>
              <div className="text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                剩余缺口（未验证范围）：
              </div>
              <ul className="list-disc pl-4 space-y-0.5 text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                {comp.remaining_gaps.map((g, i) => (
                  <li key={i} className="break-words">
                    {g}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </section>

      {/* Collapsible Single-Line Secondary Run Metadata & Environment Verification Strip */}
      <section className="dl-card rounded-xl overflow-hidden min-w-0">
        <button
          type="button"
          aria-expanded={metaExpanded}
          onClick={() => setMetaExpanded((v) => !v)}
          className="w-full px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-left text-[12px] hover:bg-[var(--dl-hover)] transition"
        >
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 min-w-0 flex-1" style={{ color: 'var(--dl-text-secondary)' }}>
            <span className="inline-flex items-center gap-1 font-medium" style={{ color: 'var(--dl-text)' }}>
              <Cpu className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
              运行元数据与环境校验
            </span>
            <span className="font-mono text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              {run.id}
            </span>
            <span className="dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
              {formatTimestamp(run.created_at)}
            </span>
            <span className="font-mono text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              Python {env.python_version} · NumPy {env.numpy_version}
            </span>
            {rec.artifacts_manifest.length > 0 && (
              <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                核查清单 {rec.artifacts_manifest.length} 项
              </span>
            )}
          </div>
          <span className="inline-flex items-center gap-1 text-[11.5px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
            {metaExpanded ? '收起' : '展开详情'}
            {metaExpanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          </span>
        </button>

        {metaExpanded && (
          <div
            className="px-4 py-3 border-t space-y-3 text-[12px] dl-fade-up"
            style={{ borderColor: 'var(--dl-border-soft)' }}
          >
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1" style={{ color: 'var(--dl-text-secondary)' }}>
              <span>
                模型参与：
                {meta.model_participation === 'none'
                  ? '未调用大模型（纯确定性文本检索与本机计算）'
                  : meta.model_participation}
              </span>
              <span className="font-mono">pypdf {env.pypdf_version}</span>
              <span>{env.platform_system}</span>
            </div>

            {rec.artifacts_manifest.length > 0 && (
              <div className="rounded-lg px-3 py-2 space-y-1.5" style={{ backgroundColor: 'var(--dl-wash-bg)' }}>
                <div className="font-medium flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                  <FileArchive className="h-3.5 w-3.5 shrink-0" />
                  <span>服务端允许清单文件（{rec.artifacts_manifest.length} 项 · 导出前强制逐项复验 SHA-256）</span>
                </div>
                <div className="space-y-1 font-mono text-[11.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                  {rec.artifacts_manifest.map((f) => (
                    <div
                      key={f.name}
                      className="flex flex-wrap items-center justify-between gap-2 border-t pt-1"
                      style={{ borderColor: 'var(--dl-border-soft)' }}
                    >
                      <span>{f.name}</span>
                      <span>
                        {f.bytes} B · {shortHash(f.sha256, 16)}…
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {rec.limitations.length > 0 && (
              <ul className="list-disc pl-4 space-y-1 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                {rec.limitations.map((l, idx) => (
                  <li key={idx} className="break-words">
                    {l}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>

      {/* Section 2: Paper Source & Bounded Original Excerpts */}
      <section className="dl-card rounded-xl p-4 space-y-3 min-w-0">
        <h3 className="text-[14px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
          <BookOpen className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
          <span>2. 来源与原文定位（有限片段）</span>
        </h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
          <div className="rounded-lg px-3 py-2 break-all" style={{ backgroundColor: 'var(--dl-wash-bg)' }}>
            <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              论文标识 & PDF SHA-256
            </div>
            <div className="font-medium mt-0.5 break-all" style={{ color: 'var(--dl-text)' }}>
              {tgt.paper_identifier}
            </div>
            <div className="font-mono text-[11.5px] mt-0.5">
              SHA-256: {shortHash(tgt.paper_sha256, 20)}… · {tgt.pages_total} 页 /{' '}
              {tgt.characters_extracted.toLocaleString()} 字符
            </div>
          </div>
          <div className="rounded-lg px-3 py-2 break-all" style={{ backgroundColor: 'var(--dl-wash-bg)' }}>
            <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              数据版本 & 样本摘要
            </div>
            <div className="font-medium mt-0.5 break-all" style={{ color: 'var(--dl-text)' }}>
              {inp.data_label || '无数据表'}
            </div>
            <div className="font-mono text-[11.5px] mt-0.5">
              SHA-256: {shortHash(inp.data_sha256, 20)}… · 总 {inp.input_summary.rows_total} 行 / 有效 n=
              {inp.input_summary.used_rows} / 缺失 {inp.input_summary.missing_cells} 格
            </div>
          </div>
        </div>

        <div className="text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
          <span>分析列：</span>
          <span className="font-mono">{inp.columns.join(', ') || '无'}</span>
          <span className="mx-2 opacity-40">|</span>
          <span>缺失处理：{inp.missing_policy_label}</span>
        </div>

        {tgt.evidence_excerpts.length > 0 && (
          <div className="space-y-1.5">
            <div className="text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
              物理页码证据片段（仅保留受限窗口，不导出全文）：
            </div>
            {tgt.evidence_excerpts.map((ex, i) => (
              <div
                key={`${ex.page}-${i}`}
                className="rounded-lg px-3 py-2 text-[12px] space-y-1"
                style={{ backgroundColor: 'var(--dl-wash-bg)' }}
              >
                <div className="flex items-center gap-2">
                  <span className="font-mono font-semibold" style={{ color: 'var(--dl-text)' }}>
                    PDF 第 {ex.page} 页
                  </span>
                  <span
                    className={`text-[11.5px] px-1.5 py-0.5 rounded-[5px] border leading-none ${
                      ex.exact_match ? 'dl-status-ok' : 'dl-pill-quiet border-[var(--dl-border)]'
                    }`}
                  >
                    {ex.exact_match ? '精确命中' : '候选窗口'}
                  </span>
                </div>
                <p className="leading-relaxed break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                  {ex.snippet}
                </p>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Section 3: Extra Analyses (explicitly separated from primary target) */}
      {(extra.grouped_correlations || extra.sensitivity_all_complete) && (
        <section className="dl-card rounded-xl p-4 space-y-3 min-w-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-[14px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
              <Info className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
              <span>3. 额外分析（独立于论文主目标）</span>
            </h3>
            <span className="dl-pill-quiet text-[11.5px] px-2 py-0.5 rounded-[5px] leading-tight">
              辅助诊断 · 不替代主目标
            </span>
          </div>

          {extra.grouped_correlations && (
            <div className="space-y-2">
              <div className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
                {extra.grouped_correlations.label}
              </div>
              <div className="overflow-x-auto">
                <table className="dl-table text-[12px]">
                  <thead>
                    <tr>
                      <th>组别</th>
                      <th style={{ textAlign: 'right' }}>样本量 n</th>
                      <th style={{ textAlign: 'right' }}>Pearson r</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td className="font-medium">合并总体</td>
                      <td className="text-right font-mono">{inp.input_summary.used_rows}</td>
                      <td className="text-right font-mono" style={{ color: 'var(--dl-status-warn)' }}>
                        {extra.grouped_correlations.overall_r >= 0 ? '+' : ''}
                        {extra.grouped_correlations.overall_r.toFixed(5)}
                      </td>
                    </tr>
                    {extra.grouped_correlations.groups.map((g) => (
                      <tr key={g.name}>
                        <td>{g.name}</td>
                        <td className="text-right font-mono">{g.n}</td>
                        <td className="text-right font-mono" style={{ color: 'var(--dl-status-ok)' }}>
                          {g.value >= 0 ? '+' : ''}
                          {g.value.toFixed(5)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                {extra.grouped_correlations.sign_reversal ? '存在总体负相关而分组全正相关的方向反转；' : ''}
                {extra.grouped_correlations.note}
              </p>
            </div>
          )}

          {extra.sensitivity_all_complete && (
            <div
              className="rounded-lg px-3 py-2.5 text-[12px] space-y-1"
              style={{ backgroundColor: 'var(--dl-wash-bg)' }}
            >
              <div className="font-medium" style={{ color: 'var(--dl-text)' }}>
                {extra.sensitivity_all_complete.label}
              </div>
              <div className="dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
                全列完整样本量 <strong className="font-mono">n = {extra.sensitivity_all_complete.n}</strong> · 估计值{' '}
                <strong className="font-mono">
                  {extra.sensitivity_all_complete.value != null
                    ? `${extra.sensitivity_all_complete.value.toFixed(6)}${unit}`
                    : '不可计算'}
                </strong>
                {extra.sensitivity_all_complete.delta_from_primary != null && (
                  <span className="ml-2 font-mono">
                    （相对主算 {extra.sensitivity_all_complete.delta_from_primary >= 0 ? '+' : ''}
                    {extra.sensitivity_all_complete.delta_from_primary.toFixed(6)}
                    {unit ? ' pp' : ''}）
                  </span>
                )}
              </div>
            </div>
          )}
        </section>
      )}

      {/* Linked Multi-Role Research: Hidden/collapsed to slim single-line trigger when empty! */}
      {onInspectEvidence &&
        (researchRuns.length > 0 || researchLoading || researchError ? (
          <LinkedResearchPanel
            projectId={projectId}
            runs={researchRuns}
            loading={researchLoading}
            error={researchError}
            onInspectEvidence={onInspectEvidence}
            onOpenConversation={onOpenConversation}
            onDiagnosisAction={(r, step) => onDiagnosisAction?.(r, step)}
            onShowToast={onShowToast}
          />
        ) : (
          <div
            data-testid="linked-research-collapsed"
            className="rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12px]"
            style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
          >
            <div className="flex items-center gap-2 min-w-0">
              <Layers className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
              <span style={{ color: 'var(--dl-text-secondary)' }}>
                关联多角色证据研究：暂无记录
              </span>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              {canLaunchResearch ? (
                <button
                  type="button"
                  disabled={launchingResearch}
                  onClick={() => void handleLaunchResearch()}
                  className="dl-btn dl-btn-outline dl-btn-sm"
                >
                  {launchingResearch ? <Loader2 className="h-3 w-3 animate-spin" /> : <FlaskConical className="h-3 w-3" />}
                  发起多角色研究
                </button>
              ) : !hasModelKey && onOpenSettings ? (
                <button
                  type="button"
                  data-testid="open-model-settings-from-replication"
                  onClick={() => onOpenSettings('chat')}
                  className="dl-btn dl-btn-ghost dl-btn-sm"
                  title="在「设置 → 模型配置」填写模型后即可发起多角色证据研究"
                >
                  前往设置 › 模型配置
                </button>
              ) : null}
            </div>
          </div>
        ))}
    </div>
  );
};
