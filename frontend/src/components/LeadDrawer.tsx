import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Copy,
  Cpu,
  Crown,
  ExternalLink,
  Loader2,
  RefreshCw,
  Send,
  Terminal,
  X,
} from 'lucide-react';
import { api } from '../api';
import { Badge, EmptyState, IconButton, ToggleSwitch } from './ui';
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

const inputCls =
  'w-full rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none dl-interactive bg-[var(--dl-card)] border-[var(--dl-border)] text-[var(--dl-text)] focus:border-[var(--dl-border-strong)]';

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
        label: `CLI · ${a.name}${a.detected ? ' (就绪)' : ''}`,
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
      className="w-[384px] max-w-[94vw] h-full shrink-0 border-l flex flex-col dl-slide-right"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
    >
      {/* Header */}
      <div className="px-4 py-3 border-b flex items-center justify-between gap-2 shrink-0" style={{ borderColor: 'var(--dl-border)' }}>
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[14px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            <Crown className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
            <span>主从编排</span>
          </div>
          <div className="text-[12px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
            当前主线程：{conversationTitle || '新会话'}
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <IconButton
            size="sm"
            label="刷新子线程汇报"
            icon={<RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />}
            onClick={() => void fetchStatus(false)}
          />
          <IconButton
            size="sm"
            label="关闭主从编排"
            icon={<X className="h-4 w-4" />}
            onClick={onClose}
          />
        </div>
      </div>

      {/* Quiet Single-Line Status Strip */}
      <div
        className="px-4 py-2 border-b text-[12px] dl-tabular flex items-center gap-2 shrink-0"
        style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
      >
        <span>
          待审批 <strong className="font-semibold" style={{ color: 'var(--dl-text)' }}>{status?.counts.needs_you || 0}</strong>
        </span>
        <span aria-hidden="true">·</span>
        <span>
          并行中 <strong className="font-semibold" style={{ color: 'var(--dl-text)' }}>{status?.counts.working || 0}</strong>
        </span>
        <span aria-hidden="true">·</span>
        <span>
          已回报 <strong className="font-semibold" style={{ color: 'var(--dl-text)' }}>{status?.counts.finished || 0}</strong>
        </span>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-5">
        {/* Spawn Child Form (borderless hairline section) */}
        <form
          onSubmit={handleSpawn}
          className="space-y-2.5 pb-4 border-b"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <div className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
            派发并发子智能体 / 独立盲审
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
                className="dl-btn dl-btn-sm dl-btn-outline h-[24px] px-2 text-[11.5px]"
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
            className={`${inputCls} h-[32px]`}
          />
          <textarea
            rows={3}
            value={brief}
            onChange={(e) => setBrief(e.target.value)}
            placeholder="任务简报：说明目标、数据范围与验收标准…"
            className={`${inputCls} resize-none`}
          />
          <select
            value={engineKey}
            onChange={(e) => setEngineKey(e.target.value)}
            className={`${inputCls} h-[32px]`}
          >
            {engineOptions.map((o) => (
              <option key={o.key} value={o.key}>
                {o.label}
              </option>
            ))}
          </select>

          <div className="flex items-center justify-between gap-3 py-0.5">
            <span className="text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
              盲审隔离（<code className="font-mono text-[11.5px]">--isolated</code>）
            </span>
            <ToggleSwitch
              checked={isolated}
              onChange={setIsolated}
              ariaLabel="启用盲审隔离"
            />
          </div>

          <button
            type="submit"
            disabled={spawning || !conversationId || !roleTitle.trim() || !brief.trim()}
            className="dl-btn dl-btn-primary w-full h-[32px]"
          >
            {spawning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
            <span>{isolated ? '派发独立盲审线程' : '立即派发子线程执行'}</span>
          </button>
        </form>

        {/* Spawned Child Threads */}
        <div className="space-y-2">
          <div className="flex items-center justify-between text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
            <span className="font-medium">旗下子线程</span>
            <span className="dl-tabular">{status?.children.length || 0}</span>
          </div>
          {!status?.children.length ? (
            <EmptyState
              compact
              title="还没有子线程"
              description="选择上方预设角色或填写简报即可并发派发。"
            />
          ) : (
            <div
              className="rounded-xl border overflow-hidden dl-hairline-list"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              {status.children.map((ch) => (
                <div key={ch.conversation_id} className="px-3 py-2.5 space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <Badge
                        variant={ch.state === 'working' ? 'info' : ch.state === 'needs_you' ? 'warn' : 'ok'}
                        dot
                        size="sm"
                      >
                        {ch.state === 'working'
                          ? `${ch.elapsed_s}s`
                          : ch.state === 'needs_you'
                            ? '待批'
                            : '完成'}
                      </Badge>
                      <span className="text-[12.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                        {ch.title}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => onOpenChildConversation(ch.conversation_id)}
                      className="dl-btn dl-btn-sm dl-btn-ghost h-[24px] px-1.5 text-[11.5px] shrink-0"
                    >
                      <ExternalLink className="h-3 w-3" />
                      <span>进入</span>
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    <span className="inline-flex items-center gap-1">
                      {ch.runtime_kind === 'cli' ? <Terminal className="h-3 w-3" /> : <Cpu className="h-3 w-3" />}
                      {ch.agent_label}
                    </span>
                    {ch.isolated && (
                      <Badge size="sm">盲审隔离</Badge>
                    )}
                  </div>

                  {ch.last_summary && (
                    <p className="text-[12px] line-clamp-2" style={{ color: 'var(--dl-text-secondary)' }}>
                      {ch.last_summary}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Live <lead-report> Digest */}
        {status && status.children.length > 0 && (
          <div className="space-y-2 pt-2 border-t" style={{ borderColor: 'var(--dl-border)' }}>
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12px] font-medium font-mono" style={{ color: 'var(--dl-text)' }}>
                &lt;lead-report&gt; 实时汇总
              </span>
              <button
                type="button"
                onClick={() => {
                  onInjectReportToComposer(status.report_markdown);
                  onShowToast('已将 <lead-report> 汇总带入主输入框');
                }}
                className="dl-btn dl-btn-sm dl-btn-ghost h-[24px] px-2 text-[11.5px]"
              >
                <Copy className="h-3 w-3" />
                <span>带入主对话</span>
              </button>
            </div>
            <pre
              className="text-[11.5px] leading-relaxed whitespace-pre-wrap max-h-44 overflow-y-auto rounded-lg p-2.5"
              style={{ backgroundColor: 'var(--dl-code-bg)', color: 'var(--dl-text-secondary)' }}
            >
              {status.report_markdown}
            </pre>
          </div>
        )}
      </div>
    </aside>
  );
};
