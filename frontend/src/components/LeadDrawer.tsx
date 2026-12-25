import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  Copy,
  Crown,
  ExternalLink,
  EyeOff,
  Loader2,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  Terminal,
  X,
} from 'lucide-react';
import { api } from '../api';
import type { CliAgentPublic, LeadStatusResponse, PublicConfig } from '../types';

interface Props {
  open: boolean;
  conversationId: string | null;
  conversationTitle: string;
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  onClose: () => void;
  onOpenChildConversation: (cid: string) => void;
  onInjectReportToComposer: (reportMd: string) => void;
  onRefreshConversations: () => void;
  onShowToast: (msg: string) => void;
}

const ROLE_PRESETS = [
  {
    label: '红队盲审审稿人',
    title: '红队盲审审稿人',
    isolated: true,
    brief: '请作为顶级期刊独立盲审专家，严格检查本方案的实验对照、统计显著性、潜在数据泄露与最脆弱假设，并给出可执行改进清单。',
  },
  {
    label: '对照实验执行员',
    title: '对照实验与代码验证',
    isolated: false,
    brief: '请设计并运行基线对照与消融实验脚本，记录定量指标与置信区间，并把图表与 CSV 保存到工作区。',
  },
  {
    label: '文献反例检索员',
    title: '反例与前沿文献核查',
    isolated: true,
    brief: '请检索近期相关论文，重点寻找与当前假说冲突的阴性结果、边界条件与更强基准方法，附 DOI 核验。',
  },
];

export const LeadDrawer: React.FC<Props> = ({
  open,
  conversationId,
  conversationTitle,
  config,
  cliAgents,
  onClose,
  onOpenChildConversation,
  onInjectReportToComposer,
  onRefreshConversations,
  onShowToast,
}) => {
  const [status, setStatus] = useState<LeadStatusResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [spawning, setSpawning] = useState(false);

  const [roleTitle, setRoleTitle] = useState('');
  const [brief, setBrief] = useState('');
  const [engineKey, setEngineKey] = useState('native:primary');
  const [isolated, setIsolated] = useState(false);

  const fetchStatus = useCallback(
    async (silent = false) => {
      if (!conversationId) return;
      if (!silent) setLoading(true);
      try {
        const res = await api.getLeadStatus(conversationId);
        setStatus(res);
      } catch {
        // ignore
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [conversationId],
  );

  useEffect(() => {
    if (open && conversationId) {
      void fetchStatus(false);
    }
  }, [open, conversationId, fetchStatus]);

  useEffect(() => {
    if (!open || !conversationId || !status?.counts.working) return;
    const t = window.setInterval(() => void fetchStatus(true), 3500);
    return () => window.clearInterval(t);
  }, [open, conversationId, status?.counts.working, fetchStatus]);

  const engineOptions = useMemo(() => {
    const opts: { key: string; label: string }[] = [
      { key: 'native:primary', label: `ProbeLab 主模型 (${config?.chat.model || '默认'})` },
    ];
    for (const p of (config?.model_pool || []).filter((m) => m.enabled)) {
      opts.push({ key: `native:${p.id}`, label: `模型池 · ${p.name}` });
    }
    for (const a of cliAgents.filter((x) => x.enabled)) {
      opts.push({
        key: `cli:${a.id}`,
        label: `CLI · ${a.name}${a.detected ? ' (本机就绪)' : ''}`,
      });
    }
    return opts;
  }, [config, cliAgents]);

  if (!open) return null;

  const handleSpawn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!conversationId || !roleTitle.trim() || !brief.trim() || spawning) return;
    const [rk, eid] = engineKey.split(':');
    setSpawning(true);
    try {
      const res = await api.spawnLeadChild(conversationId, {
        title: roleTitle.trim(),
        brief: brief.trim(),
        runtime_kind: rk === 'cli' ? 'cli' : 'native',
        engine_id: eid || 'primary',
        isolated,
        auto_run: true,
      });
      setStatus(res.lead);
      setRoleTitle('');
      setBrief('');
      onRefreshConversations();
      onShowToast(
        isolated
          ? `已派发独立盲审线程「${res.child.title}」（已隔离项目历史记忆）`
          : `已派发子智能体「${res.child.title}」并行执行`,
      );
    } catch (err: any) {
      onShowToast(err.message || '派发子线程失败');
    } finally {
      setSpawning(false);
    }
  };

  return (
    <aside
      className="w-[392px] max-w-[94vw] h-full shrink-0 border-l flex flex-col dl-slide-right"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
    >
      {/* Header */}
      <div className="px-4 py-3 border-b flex items-center justify-between gap-2" style={{ borderColor: 'var(--dl-border)' }}>
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[14px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            <Crown className="h-4 w-4 text-amber-500" />
            <span>统帅编排 (Lead Mode)</span>
          </div>
          <div className="text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
            当前主线程：{conversationTitle || '新会话'}
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={() => void fetchStatus(false)}
            className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-muted)' }}
            title="刷新子线程汇报"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-muted)' }}
            title="关闭统帅编排"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-3.5 space-y-4">
        {/* Status Summary Strip */}
        <div className="grid grid-cols-3 gap-2 text-center">
          {[
            ['待审批', status?.counts.needs_you || 0, '#d97706'],
            ['并行中', status?.counts.working || 0, '#2563eb'],
            ['已回报', status?.counts.finished || 0, '#059669'],
          ].map(([label, val, col]) => (
            <div
              key={String(label)}
              className="rounded-xl border py-2 px-2"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <div className="text-[16px] font-semibold font-mono" style={{ color: String(col) }}>
                {val}
              </div>
              <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                {label}
              </div>
            </div>
          ))}
        </div>

        {/* Spawn Child / Blind Reviewer Form */}
        <form
          onSubmit={handleSpawn}
          className="dl-card rounded-2xl p-3.5 space-y-2.5"
        >
          <div className="flex items-center justify-between">
            <span className="text-[13px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
              <Plus className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
              派发并发子智能体 / 独立盲审
            </span>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {ROLE_PRESETS.map((p) => (
              <button
                key={p.label}
                type="button"
                onClick={() => {
                  setRoleTitle(p.title);
                  setBrief(p.brief);
                  setIsolated(p.isolated);
                }}
                className="text-[11.5px] px-2 py-0.5 rounded-full border hover:bg-[var(--dl-hover)] transition"
                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
              >
                {p.isolated ? '盲审 · ' : ''}
                {p.label}
              </button>
            ))}
          </div>

          <input
            value={roleTitle}
            onChange={(e) => setRoleTitle(e.target.value)}
            placeholder="子线程角色 / 任务名（如：独立统计审稿人）"
            className="w-full rounded-xl border px-3 py-1.5 text-[13px] outline-none"
            style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
          />
          <textarea
            rows={3}
            value={brief}
            onChange={(e) => setBrief(e.target.value)}
            placeholder="任务简报：说明目标、数据范围与验收标准…"
            className="w-full rounded-xl border px-3 py-1.5 text-[12.5px] outline-none resize-none"
            style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
          />
          <select
            value={engineKey}
            onChange={(e) => setEngineKey(e.target.value)}
            className="w-full rounded-xl border px-2.5 py-1.5 text-[12.5px] outline-none"
            style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
          >
            {engineOptions.map((o) => (
              <option key={o.key} value={o.key}>
                {o.label}
              </option>
            ))}
          </select>

          <label className="flex items-center gap-2 text-[12px] cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
            <input
              type="checkbox"
              checked={isolated}
              onChange={(e) => setIsolated(e.target.checked)}
              className="accent-violet-600"
            />
            <EyeOff className="h-3.5 w-3.5 text-violet-500 shrink-0" />
            <span>启用 --isolated 盲审隔离（屏蔽项目记忆与父线程偏见）</span>
          </label>

          <button
            type="submit"
            disabled={spawning || !conversationId || !roleTitle.trim() || !brief.trim()}
            className="dl-interactive dl-btn-primary w-full inline-flex items-center justify-center gap-1.5 rounded-xl py-2 text-[13px] font-medium disabled:opacity-45"
          >
            {spawning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
            <span>{isolated ? '派发独立盲审线程' : '立即派发子线程执行'}</span>
          </button>
        </form>

        {/* Spawned Child Threads */}
        <div className="space-y-2">
          <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
            旗下子线程 ({status?.children.length || 0})
          </div>
          {!status?.children.length ? (
            <div
              className="rounded-xl border border-dashed p-4 text-center text-[12.5px]"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
            >
              还没有子线程。点击上方快捷角色即可并发开启盲审或对照实验。
            </div>
          ) : (
            status.children.map((ch) => (
              <div
                key={ch.conversation_id}
                className="dl-card rounded-2xl p-3 space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    {ch.state === 'working' ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-500 shrink-0" />
                    ) : ch.state === 'needs_you' ? (
                      <span className="h-2 w-2 rounded-full bg-amber-500 shrink-0" />
                    ) : (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                    )}
                    <span className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                      {ch.title}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => onOpenChildConversation(ch.conversation_id)}
                    className="inline-flex items-center gap-1 text-[11.5px] px-2 py-0.5 rounded-lg border hover:bg-[var(--dl-hover)] shrink-0"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                  >
                    <ExternalLink className="h-3 w-3" /> 进入
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  <span
                    className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full"
                    style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                  >
                    {ch.runtime_kind === 'cli' ? <Terminal className="h-3 w-3 text-indigo-500" /> : <Sparkles className="h-3 w-3" />}
                    {ch.agent_label}
                  </span>
                  {ch.isolated && (
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full bg-violet-500/14 text-violet-700 dark:text-violet-300">
                      <EyeOff className="h-3 w-3" /> 盲审隔离
                    </span>
                  )}
                  {ch.state === 'working' && (
                    <span className="font-mono text-sky-600 dark:text-sky-300">{ch.elapsed_s}s</span>
                  )}
                </div>

                {ch.last_summary && (
                  <p className="text-[12px] line-clamp-2" style={{ color: 'var(--dl-text-secondary)' }}>
                    {ch.last_summary}
                  </p>
                )}
              </div>
            ))
          )}
        </div>

        {/* Live <lead-report> Digest */}
        {status && status.children.length > 0 && (
          <div className="dl-card rounded-2xl p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[12px] font-semibold font-mono" style={{ color: 'var(--dl-text)' }}>
                &lt;lead-report&gt; 实时汇总
              </span>
              <button
                type="button"
                onClick={() => {
                  onInjectReportToComposer(status.report_markdown);
                  onShowToast('已将 <lead-report> 汇总带入主输入框');
                }}
                className="inline-flex items-center gap-1 text-[12px] font-medium hover:underline"
                style={{ color: 'var(--dl-accent)' }}
              >
                <Copy className="h-3 w-3" /> 带入主对话综合
              </button>
            </div>
            <pre
              className="text-[11.5px] leading-relaxed whitespace-pre-wrap max-h-44 overflow-y-auto rounded-xl p-2.5"
              style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
            >
              {status.report_markdown}
            </pre>
          </div>
        )}
      </div>
    </aside>
  );
};
