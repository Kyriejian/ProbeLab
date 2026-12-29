import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  CheckCircle2,
  KeyRound,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Server,
  ShieldCheck,
  Trash2,
  Webhook,
  Wrench,
  XCircle,
  Zap,
} from 'lucide-react';
import { api } from '../api';
import { useDialog } from './ui';
import type {
  HookEventMeta,
  LifecycleHookItem,
  McpPresetItem,
  McpServerItem,
  ModelProfileInput,
  SecretMetaItem,
  ToolModelSettings,
  UsageDashboardData,
} from '../types';

const inputCls =
  'w-full rounded-xl border px-3 py-2 text-[13px] outline-none transition bg-[var(--dl-subtle)] border-[var(--dl-border-strong)] text-[var(--dl-text)] focus:border-[var(--dl-accent)]';

// ---- 1. Lightweight Tool Model Routing & Token/Cost Usage Dashboard ----

export const ToolModelUsagePanel: React.FC<{
  toolModel: ToolModelSettings;
  onChangeToolModel: (next: ToolModelSettings) => void;
  modelPool: ModelProfileInput[];
  primaryModel: string;
  onFeedback: (fb: { ok: boolean; text: string }) => void;
}> = ({ toolModel, onChangeToolModel, modelPool, primaryModel, onFeedback }) => {
  const { confirm } = useDialog();
  const [days, setDays] = useState<7 | 30>(30);
  const [data, setData] = useState<UsageDashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');

  const loadUsage = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const res = await api.getUsageDashboard(days);
      setData(res);
    } catch (e: any) {
      setLoadError(e?.message || '用量数据加载失败');
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    void loadUsage();
  }, [loadUsage]);

  const handleClear = async () => {
    const ok = await confirm({
      title: '清空本地用量统计？',
      description: '将清除本地 Token 与估算费用统计日志，不影响会话与工作区文件。',
      confirmLabel: '确认清空',
      danger: true,
    });
    if (!ok) return;
    try {
      await api.clearUsageLogs();
      await loadUsage();
      onFeedback({ ok: true, text: '已清空本地用量统计记录。' });
    } catch (e: any) {
      onFeedback({ ok: false, text: e.message || '清空失败' });
    }
  };

  const maxModelTokens = Math.max(1, ...(data?.by_model || []).map((m) => m.total_tokens));

  return (
    <div className="space-y-6">
      {/* Lightweight Tool Model Routing */}
      <section className="rounded-2xl border p-4 space-y-4" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-[14.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
              <Zap className="h-4 w-4 text-amber-500" />
              <span>轻量 Tool Model 成本分流</span>
            </div>
            <p className="text-[12.5px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
              为知识代谢提炼、旁白问答、实验方案修订等轻任务指定低成本/本机高速模型（仍严格受隐私护盾监管），修改后点击右下角「保存设置」生效。
            </p>
          </div>
          <label className="inline-flex items-center gap-2 text-[13px] cursor-pointer shrink-0">
            <input
              type="checkbox"
              checked={toolModel.enabled}
              onChange={(e) => onChangeToolModel({ ...toolModel, enabled: e.target.checked })}
              className="accent-[var(--dl-accent)] h-4 w-4"
            />
            <span className="font-medium">{toolModel.enabled ? '已启用分流' : '未启用'}</span>
          </label>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="space-y-1">
            <label className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              轻量任务专用模型（来自多模型池）
            </label>
            <select
              value={toolModel.profile_id}
              onChange={(e) => onChangeToolModel({ ...toolModel, profile_id: e.target.value })}
              className={inputCls}
            >
              <option value="primary">跟随主对话模型 ({primaryModel})</option>
              {modelPool
                .filter((m) => m.enabled)
                .map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} ({m.model}){m.is_local ? ' · 本机零费用' : ''}
                  </option>
                ))}
            </select>
          </div>

          <div className="space-y-1.5 pt-1">
            <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              启用分流的科研场景
            </div>
            <div className="grid grid-cols-2 gap-2 text-[12.5px]">
              {(
                [
                  ['use_for_knowledge_distill', '知识代谢提炼'],
                  ['use_for_side_chat', '旁白追问'],
                  ['use_for_plan_revise', '方案批注修订'],
                  ['use_for_titles', '会话自动摘要'],
                ] as const
              ).map(([key, label]) => (
                <label key={key} className="inline-flex items-center gap-1.5 cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
                  <input
                    type="checkbox"
                    checked={Boolean(toolModel[key])}
                    onChange={(e) => onChangeToolModel({ ...toolModel, [key]: e.target.checked })}
                    className="accent-[var(--dl-accent)]"
                  />
                  <span>{label}</span>
                </label>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Usage Telemetry Dashboard */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[14.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            <Activity className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
            <span>本机 Token 与估算费用仪表盘</span>
          </div>
          <div className="flex items-center gap-2">
            <div
              className="inline-flex rounded-xl p-0.5 border text-[12px]"
              style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
            >
              {([7, 30] as const).map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setDays(d)}
                  className="px-2.5 py-0.5 rounded-lg transition"
                  style={{
                    backgroundColor: days === d ? 'var(--dl-card)' : 'transparent',
                    color: days === d ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                  }}
                >
                  近 {d} 天
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => void loadUsage()}
              className="p-1.5 rounded-lg border hover:bg-[var(--dl-hover)]"
              style={{ borderColor: 'var(--dl-border)' }}
              title="刷新统计"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              onClick={() => void handleClear()}
              className="px-2.5 py-1 rounded-lg border text-[12px] hover:text-rose-500"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
            >
              清空
            </button>
          </div>
        </div>

        {/* 4 KPI Cards */}
        {loadError && (
          <div className="rounded-lg border px-3 py-2 text-[12.5px] dl-status-warn flex items-center justify-between gap-2" role="status">
            <span>{loadError}</span>
            <button type="button" onClick={() => void loadUsage()} className="underline text-[12px] shrink-0">重试</button>
          </div>
        )}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
          {[
            ['总调用次数', String(data?.summary.calls ?? 0), `本机零外发 ${data?.summary.local_calls ?? 0} 次`],
            ['总 Token 消耗', (data?.summary.total_tokens ?? 0).toLocaleString(), `入 ${(data?.summary.prompt_tokens ?? 0).toLocaleString()}`],
            ['估算费用 (USD)', `$${(data?.summary.estimated_cost_usd ?? 0).toFixed(4)}`, '本地模型按 $0 计'],
            ['隐私护盾脱敏', `${data?.summary.shield_masked_total ?? 0} 处`, '全链路本地脱敏'],
          ].map(([title, big, sub]) => (
            <div
              key={title}
              className="rounded-2xl border p-3.5 space-y-1"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
            >
              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                {title}
              </div>
              <div className="text-[18px] font-semibold font-mono" style={{ color: 'var(--dl-text)' }}>
                {big}
              </div>
              <div className="text-[11px]" style={{ color: 'var(--dl-text-secondary)' }}>
                {sub}
              </div>
            </div>
          ))}
        </div>

        {/* Model Breakdown Bars */}
        <div className="rounded-2xl border p-4 space-y-2.5" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
          <div className="text-[13px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            按模型 / CLI 引擎分布
          </div>
          {!data?.by_model.length ? (
            <div className="py-5 text-center text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              暂无调用记录。进行对话、知识提炼或 CLI 调度后将自动在此实时统计。
            </div>
          ) : (
            <div className="space-y-2.5">
              {data.by_model.map((m) => (
                <div key={m.model} className="space-y-1">
                  <div className="flex items-center justify-between text-[12.5px]">
                    <span className="font-mono font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                      {m.model}
                      {m.is_local && (
                        <span className="ml-1.5 px-1.5 py-0.5 rounded text-[10px] bg-emerald-500/14 text-emerald-700 dark:text-emerald-300">
                          本机
                        </span>
                      )}
                    </span>
                    <span className="font-mono text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      {m.calls} 次 · {m.total_tokens.toLocaleString()} tok · ${m.estimated_cost_usd.toFixed(4)}
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--dl-subtle)' }}>
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: `${Math.max(4, Math.round((m.total_tokens / maxModelTokens) * 100))}%`,
                        backgroundColor: m.is_local ? '#10b981' : 'var(--dl-accent)',
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
};

// ---- 2. MCP Server Manager Panel (stdio + HTTP/SSE, Privacy Shield Governed) ----

export const McpServersPanel: React.FC<{
  onFeedback: (fb: { ok: boolean; text: string }) => void;
}> = ({ onFeedback }) => {
  const [servers, setServers] = useState<McpServerItem[]>([]);
  const [presets, setPresets] = useState<McpPresetItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [probingId, setProbingId] = useState<string | null>(null);

  const [name, setName] = useState('');
  const [desc, setDesc] = useState('');
  const [transport, setTransport] = useState<'stdio' | 'http' | 'sse'>('stdio');
  const [command, setCommand] = useState('python');
  const [argsText, setArgsText] = useState('');
  const [url, setUrl] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listMcpServers();
      setServers(res.servers);
      setPresets(res.presets);
    } catch {
      // ignore
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    try {
      const args = argsText.trim() ? argsText.trim().split(/\s+/) : [];
      const res = await api.createMcpServer({
        name: name.trim(),
        description: desc.trim(),
        transport,
        command: transport === 'stdio' ? command.trim() : '',
        args: transport === 'stdio' ? args : [],
        url: transport !== 'stdio' ? url.trim() : '',
      });
      setServers((prev) => [res.server, ...prev]);
      setAdding(false);
      setName('');
      setDesc('');
      setArgsText('');
      setUrl('');
      onFeedback({ ok: true, text: `已添加 MCP 服务「${res.server.name}」，点击「探测工具」即可自动注入原生科研智能体。` });
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message || '添加 MCP 服务失败' });
    }
  };

  const handleDiscover = async (srv: McpServerItem) => {
    setProbingId(srv.id);
    try {
      const res = await api.discoverMcpTools(srv.id);
      setServers((prev) => prev.map((s) => (s.id === srv.id ? res.server : s)));
      if (res.ok) {
        onFeedback({ ok: true, text: `MCP「${srv.name}」连接成功，已发现并注入 ${res.tool_count} 个工具！` });
      } else {
        onFeedback({ ok: false, text: `MCP「${srv.name}」探测失败：${res.error || '请检查命令或地址'}` });
      }
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message || 'MCP 探测被拦截或失败' });
      void load();
    } finally {
      setProbingId(null);
    }
  };

  const handleToggle = async (srv: McpServerItem) => {
    try {
      const res = await api.updateMcpServer(srv.id, { enabled: !srv.enabled });
      setServers((prev) => prev.map((s) => (s.id === srv.id ? res.server : s)));
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message });
    }
  };

  const handleDelete = async (srv: McpServerItem) => {
    try {
      await api.deleteMcpServer(srv.id);
      setServers((prev) => prev.filter((s) => s.id !== srv.id));
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message });
    }
  };

  return (
    <div className="space-y-4">
      <div
        className="rounded-2xl border p-3.5 flex items-start gap-2.5 text-[12.5px]"
        style={{ borderColor: 'rgba(16,185,129,0.3)', backgroundColor: 'rgba(16,185,129,0.08)', color: 'var(--dl-text-secondary)' }}
      >
        <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
        <div>
          标准 <strong>MCP (JSON-RPC 2.0 `stdio` / `HTTP·SSE`)</strong> 管理器：发现的工具自动以 <code>mcp__服务名__工具名</code> 注入 ProbeLab 原生智能体。支持 <code>{'${SECRET:NAME}'}</code> 占位符引用保险箱密钥；所有非本机 HTTP/SSE 地址严格受「科研数据隐私护盾」监管。
        </div>
      </div>

      {/* Presets + Add Trigger */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {presets.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => {
                setName(p.name);
                setDesc(p.description);
                setTransport(p.transport);
                setCommand(p.command);
                setArgsText((p.args || []).join(' '));
                setUrl(p.url);
                setAdding(true);
              }}
              className="text-[12px] px-2.5 py-1 rounded-full border hover:bg-[var(--dl-hover)] transition"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
            >
              + 预设：{p.name}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={() => setAdding((v) => !v)}
          className="dl-interactive dl-btn-primary inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-[12.5px] font-medium"
        >
          <Plus className="h-3.5 w-3.5" /> 新增 MCP 服务
        </button>
      </div>

      {adding && (
        <form onSubmit={handleCreate} className="rounded-2xl border p-4 space-y-3 dl-fade-up" style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)' }}>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="服务名称（如：Lab SQLite MCP）" className={inputCls} />
            <select value={transport} onChange={(e) => setTransport(e.target.value as 'stdio' | 'http' | 'sse')} className={inputCls}>
              <option value="stdio">stdio（本机进程，零外发推荐）</option>
              <option value="http">Streamable HTTP（支持 JSON/SSE）</option>
              <option value="sse">SSE 远程端点</option>
            </select>
          </div>
          {transport === 'stdio' ? (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <input value={command} onChange={(e) => setCommand(e.target.value)} placeholder="命令（python / npx / uvx）" className={`${inputCls} font-mono`} />
              <input
                value={argsText}
                onChange={(e) => setArgsText(e.target.value)}
                placeholder="参数（空格分隔，如 -u my_mcp.py）"
                className={`${inputCls} sm:col-span-2 font-mono`}
              />
            </div>
          ) : (
            <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="服务地址（如 http://127.0.0.1:8080/mcp）" className={`${inputCls} font-mono`} />
          )}
          <input value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="科研用途简介（可选）" className={inputCls} />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setAdding(false)} className="px-3 py-1.5 text-[12.5px]">
              取消
            </button>
            <button type="submit" className="dl-btn-primary rounded-xl px-4 py-1.5 text-[12.5px] font-medium">
              保存 MCP 服务
            </button>
          </div>
        </form>
      )}

      {/* Server Cards */}
      <div className="space-y-2.5">
        {loading ? (
          <div className="py-6 flex items-center justify-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 加载 MCP 服务…
          </div>
        ) : servers.length === 0 ? (
          <div className="rounded-2xl border border-dashed py-8 text-center text-[13px]" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}>
            尚未挂载 MCP 科研工具服务。点击上方预设模板或「新增 MCP 服务」即可接入外部数据库/计算工具。
          </div>
        ) : (
          servers.map((srv) => (
            <div key={srv.id} className="rounded-2xl border p-4 space-y-2.5" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <Server className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                  <span className="text-[14px] font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
                    {srv.name}
                  </span>
                  <span className="font-mono text-[11px] px-2 py-0.5 rounded-full" style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}>
                    {srv.transport}
                  </span>
                  <span
                    className="text-[11px] px-2 py-0.5 rounded-full font-medium"
                    style={{
                      backgroundColor:
                        srv.status === 'connected'
                          ? 'rgba(16,185,129,0.14)'
                          : srv.status === 'blocked' || srv.status === 'error'
                            ? 'rgba(244,63,94,0.14)'
                            : 'var(--dl-subtle)',
                      color:
                        srv.status === 'connected'
                          ? '#059669'
                          : srv.status === 'blocked' || srv.status === 'error'
                            ? '#e11d48'
                            : 'var(--dl-text-muted)',
                    }}
                  >
                    {srv.status === 'connected'
                      ? `已连接 · ${srv.tools.length} 工具`
                      : srv.status === 'blocked'
                        ? '隐私拦截'
                        : srv.status === 'error'
                          ? '连接异常'
                          : '未探测'}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={probingId === srv.id}
                    onClick={() => void handleDiscover(srv)}
                    className="inline-flex items-center gap-1 rounded-xl border px-2.5 py-1 text-[12px] hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    {probingId === srv.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Wrench className="h-3 w-3" />}
                    <span>探测工具</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleToggle(srv)}
                    className="rounded-xl border px-2.5 py-1 text-[12px]"
                    style={{ borderColor: 'var(--dl-border)', color: srv.enabled ? '#059669' : 'var(--dl-text-muted)' }}
                  >
                    {srv.enabled ? '启用中' : '已停用'}
                  </button>
                  <button type="button" onClick={() => void handleDelete(srv)} className="p-1.5 rounded hover:text-rose-500">
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <div className="font-mono text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                {srv.transport === 'stdio' ? `$ ${srv.command} ${(srv.args || []).join(' ')}` : srv.url}
              </div>

              {srv.last_error && (
                <div className="text-[12px] text-rose-600 dark:text-rose-400">错误：{srv.last_error}</div>
              )}

              {srv.tools.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {srv.tools.map((t) => (
                    <span
                      key={t.name}
                      title={t.description}
                      className="font-mono text-[11px] px-2 py-0.5 rounded-lg border"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                    >
                      {t.name}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
};

// ---- 3. Write-Only Secrets Vault Panel ----

export const SecretsVaultPanel: React.FC<{
  onFeedback: (fb: { ok: boolean; text: string }) => void;
}> = ({ onFeedback }) => {
  const [secrets, setSecrets] = useState<SecretMetaItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [name, setName] = useState('');
  const [value, setValue] = useState('');
  const [note, setNote] = useState('');
  const [scope, setScope] = useState<'all' | 'mcp' | 'hooks' | 'tools'>('all');
  const [injectEnv, setInjectEnv] = useState(true);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listSecrets();
      setSecrets(res.secrets);
    } catch {
      // ignore
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !value.trim() || saving) return;
    setSaving(true);
    try {
      const res = await api.saveSecret({
        name: name.trim().toUpperCase(),
        value: value.trim(),
        note: note.trim(),
        scope,
        inject_env: injectEnv,
      });
      setSecrets((prev) => [...prev.filter((s) => s.name !== res.secret.name), res.secret].sort((a, b) => a.name.localeCompare(b.name)));
      setName('');
      setValue('');
      setNote('');
      onFeedback({ ok: true, text: `密钥「${res.secret.name}」已加密存入保险箱（只写不回显）。` });
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message || '写入密钥失败' });
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (secretName: string) => {
    try {
      await api.deleteSecret(secretName);
      setSecrets((prev) => prev.filter((s) => s.name !== secretName));
      onFeedback({ ok: true, text: `已销毁密钥「${secretName}」。` });
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message });
    }
  };

  return (
    <div className="space-y-4">
      <div
        className="rounded-2xl border p-3.5 flex items-start gap-2.5 text-[12.5px]"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
      >
        <KeyRound className="h-4 w-4 shrink-0 mt-0.5 text-amber-500" />
        <div>
          <strong>只写不回显（Write-Only）科研凭据保险箱</strong>：使用本机独立随机密钥加密存储（<code>runtime/.vault.key</code>），前端与 API 永不回显明文；可在 MCP / Hooks 中使用 <code>{'${SECRET:NAME}'}</code> 安全引用，且任何工具输出若意外包含密钥值将被自动打码为 <code>[REDACTED]</code>。
        </div>
      </div>

      <form onSubmit={handleSave} className="rounded-2xl border p-4 space-y-3" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value.toUpperCase())}
            placeholder="密钥变量名（如 NCBI_API_KEY / WANDB_API_KEY）"
            className={`${inputCls} font-mono`}
          />
          <input
            required
            type="password"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder="密钥明文值（保存后立即清空，不再回显）"
            className={`${inputCls} font-mono`}
          />
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 items-center">
          <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="用途说明（可选）" className={inputCls} />
          <select value={scope} onChange={(e) => setScope(e.target.value as 'all' | 'mcp' | 'hooks' | 'tools')} className={inputCls}>
            <option value="all">全局可用 (all)</option>
            <option value="mcp">仅 MCP 服务</option>
            <option value="hooks">仅生命周期 Hooks</option>
            <option value="tools">仅本地脚本工具</option>
          </select>
          <label className="inline-flex items-center gap-2 text-[12.5px] cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
            <input type="checkbox" checked={injectEnv} onChange={(e) => setInjectEnv(e.target.checked)} className="accent-[var(--dl-accent)]" />
            <span>注入进程环境变量</span>
          </label>
        </div>
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving || !name.trim() || !value.trim()}
            className="dl-interactive dl-btn-primary rounded-xl px-4 py-1.5 text-[13px] font-medium disabled:opacity-50"
          >
            {saving ? '加密写入中…' : '加密写入 / 轮换密钥'}
          </button>
        </div>
      </form>

      <div className="space-y-2">
        {loading ? (
          <div className="py-5 text-center text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
            加载保险箱…
          </div>
        ) : secrets.length === 0 ? (
          <div className="rounded-2xl border border-dashed py-7 text-center text-[13px]" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}>
            保险箱为空。可安全存放 NCBI / PubChem / Materials Project / W&B / 实验室数据库密钥。
          </div>
        ) : (
          secrets.map((s) => (
            <div
              key={s.name}
              className="rounded-2xl border px-4 py-3 flex items-center justify-between gap-3"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <div className="min-w-0 space-y-0.5">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-mono text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    {s.name}
                  </span>
                  <span className="font-mono text-[11px] px-2 py-0.5 rounded-full" style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}>
                    •••••••• ({s.value_length} 字符 · 不回显)
                  </span>
                  <span className="text-[11px] px-2 py-0.5 rounded-full bg-indigo-500/12 text-indigo-700 dark:text-indigo-300">
                    {s.scope}
                  </span>
                </div>
                {s.note && (
                  <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                    {s.note}
                  </div>
                )}
              </div>
              <button type="button" onClick={() => void handleDelete(s.name)} className="p-1.5 rounded-lg hover:text-rose-500 shrink-0" title="销毁密钥">
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
};

// ---- 4. Lifecycle Hooks Engine Panel ----

export const LifecycleHooksPanel: React.FC<{
  onFeedback: (fb: { ok: boolean; text: string }) => void;
}> = ({ onFeedback }) => {
  const [hooks, setHooks] = useState<LifecycleHookItem[]>([]);
  const [events, setEvents] = useState<HookEventMeta[]>([]);
  const [loading, setLoading] = useState(true);
  const [testingId, setTestingId] = useState<string | null>(null);

  const [name, setName] = useState('');
  const [event, setEvent] = useState<LifecycleHookItem['event']>('post_turn');
  const [command, setCommand] = useState('');
  const [matcher, setMatcher] = useState('');
  const [failOpen, setFailOpen] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listHooks();
      setHooks(res.hooks);
      setEvents(res.events);
    } catch {
      // ignore
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !command.trim()) return;
    try {
      const res = await api.createHook({
        name: name.trim(),
        event,
        command: command.trim(),
        matcher: matcher.trim(),
        fail_open: failOpen,
      });
      setHooks((prev) => [res.hook, ...prev]);
      setName('');
      setCommand('');
      setMatcher('');
      onFeedback({ ok: true, text: `已创建生命周期钩子「${res.hook.name}」。` });
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message || '创建钩子失败' });
    }
  };

  const handleTest = async (hook: LifecycleHookItem) => {
    setTestingId(hook.id);
    try {
      const res = await api.testHook(hook.id);
      setHooks((prev) => prev.map((h) => (h.id === hook.id ? res.hook : h)));
      onFeedback({
        ok: res.result.ok,
        text: `钩子「${hook.name}」试跑${res.result.ok ? '成功' : '失败'} (exit ${res.result.exit_code}, ${res.result.elapsed_ms}ms)：${res.result.output.slice(0, 120) || '无输出'}`,
      });
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message || '试跑失败' });
    } finally {
      setTestingId(null);
    }
  };

  const handleToggle = async (hook: LifecycleHookItem) => {
    try {
      const res = await api.updateHook(hook.id, { enabled: !hook.enabled });
      setHooks((prev) => prev.map((h) => (h.id === hook.id ? res.hook : h)));
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message });
    }
  };

  const handleDelete = async (hook: LifecycleHookItem) => {
    try {
      await api.deleteHook(hook.id);
      setHooks((prev) => prev.filter((h) => h.id !== hook.id));
    } catch (err: any) {
      onFeedback({ ok: false, text: err.message });
    }
  };

  return (
    <div className="space-y-4">
      <div
        className="rounded-2xl border p-3.5 flex items-start gap-2.5 text-[12.5px]"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
      >
        <Webhook className="h-4 w-4 shrink-0 mt-0.5" style={{ color: 'var(--dl-accent)' }} />
        <div>
          在科研任务与工具执行的关键节点自动触发本机脚本（JSON 上下文通过 <code>stdin</code> 传入，所有输出自动剥离 Secrets 保险箱明文）。将 <code>pre_tool</code> 设为「门控模式」即可实现自定义科研合规拦截。
        </div>
      </div>

      <form onSubmit={handleCreate} className="rounded-2xl border p-4 space-y-3" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="钩子名称（如：数据哈希校验 / 禁删保护）" className={inputCls} />
          <select value={event} onChange={(e) => setEvent(e.target.value as LifecycleHookItem['event'])} className={inputCls}>
            {(events.length ? events : [{ id: 'post_turn', label: '会话完成后 (post_turn)', desc: '' }]).map((ev) => (
              <option key={ev.id} value={ev.id}>
                {ev.label}
              </option>
            ))}
          </select>
        </div>
        <input
          required
          value={command}
          onChange={(e) => setCommand(e.target.value)}
          placeholder="执行命令（如：python -c &quot;print('ok')&quot; 或 powershell 脚本路径）"
          className={`${inputCls} font-mono`}
        />
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-center">
          <input
            value={matcher}
            onChange={(e) => setMatcher(e.target.value)}
            placeholder="可选正则过滤（如 run_shell|run_python，留空全匹配）"
            className={`${inputCls} font-mono`}
          />
          <label className="inline-flex items-center gap-2 text-[12.5px] cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
            <input type="checkbox" checked={!failOpen} onChange={(e) => setFailOpen(!e.target.checked)} className="accent-rose-600" />
            <span>门控拦截模式（脚本返回非 0 时阻断本次操作）</span>
          </label>
        </div>
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={!name.trim() || !command.trim()}
            className="dl-interactive dl-btn-primary rounded-xl px-4 py-1.5 text-[13px] font-medium disabled:opacity-50"
          >
            + 添加生命周期钩子
          </button>
        </div>
      </form>

      <div className="space-y-2.5">
        {loading ? (
          <div className="py-5 text-center text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
            加载钩子列表…
          </div>
        ) : hooks.length === 0 ? (
          <div className="rounded-2xl border border-dashed py-7 text-center text-[13px]" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}>
            尚未配置生命周期钩子。可在任务前后自动触发数据校验、Git 快照或合规门控脚本。
          </div>
        ) : (
          hooks.map((h) => (
            <div key={h.id} className="rounded-2xl border p-4 space-y-2" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="text-[14px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    {h.name}
                  </span>
                  <span className="font-mono text-[11px] px-2 py-0.5 rounded-full bg-sky-500/12 text-sky-700 dark:text-sky-300">
                    {h.event}
                  </span>
                  {!h.fail_open && (
                    <span className="text-[11px] px-2 py-0.5 rounded-full bg-rose-500/12 text-rose-700 dark:text-rose-300">
                      门控拦截
                    </span>
                  )}
                  {h.last_status && (
                    <span className="inline-flex items-center gap-1 text-[11px] font-mono">
                      {h.last_status === 'ok' ? (
                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                      ) : (
                        <XCircle className="h-3.5 w-3.5 text-rose-500" />
                      )}
                      {h.last_status}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={testingId === h.id}
                    onClick={() => void handleTest(h)}
                    className="inline-flex items-center gap-1 rounded-xl border px-2.5 py-1 text-[12px] hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    {testingId === h.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}
                    <span>试跑</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleToggle(h)}
                    className="rounded-xl border px-2.5 py-1 text-[12px]"
                    style={{ borderColor: 'var(--dl-border)', color: h.enabled ? '#059669' : 'var(--dl-text-muted)' }}
                  >
                    {h.enabled ? '启用' : '停用'}
                  </button>
                  <button type="button" onClick={() => void handleDelete(h)} className="p-1.5 rounded hover:text-rose-500">
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
              <div className="font-mono text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                $ {h.command} {h.matcher ? `  [matcher: ${h.matcher}]` : ''}
              </div>
              {h.last_output && (
                <pre
                  className="text-[11.5px] font-mono rounded-xl p-2 max-h-24 overflow-auto"
                  style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                >
                  {h.last_output}
                </pre>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
};
