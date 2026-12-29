import React, { useCallback, useEffect, useState } from 'react';
import {
  KeyRound,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Server,
  Trash2,
  Webhook,
  Wrench,
} from 'lucide-react';
import { api } from '../api';
import {
  Badge,
  EmptyState,
  IconButton,
  SegmentedControl,
  SettingsGroup,
  SettingsRow,
  StatusBanner,
  ToggleSwitch,
  useDialog,
} from './ui';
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

const fieldCls =
  'h-[32px] w-full rounded-lg border px-2.5 text-[13px] outline-none dl-interactive bg-[var(--dl-subtle)] border-[var(--dl-border)] text-[var(--dl-text)] focus:border-[var(--dl-border-strong)]';

// ---- 1. Lightweight Tool Model Routing & Token/Cost Usage Dashboard ----

export const ToolModelUsagePanel: React.FC<{
  toolModel: ToolModelSettings;
  onChangeToolModel: (next: ToolModelSettings) => void;
  modelPool: ModelProfileInput[];
  primaryModel: string;
  onFeedback: (fb: { ok: boolean; text: string }) => void;
}> = ({ toolModel, onChangeToolModel, modelPool, primaryModel, onFeedback }) => {
  const { confirm } = useDialog();
  const [days, setDays] = useState<'7' | '30'>('30');
  const [data, setData] = useState<UsageDashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');

  const loadUsage = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const res = await api.getUsageDashboard(Number(days) as 7 | 30);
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
    <div className="space-y-5 pb-6">
      <SettingsGroup
        title="轻量 Tool Model 成本分流"
        note={toolModel.enabled ? '已启用' : '未启用'}
        description="为轻任务指定低成本或本机模型（仍受隐私护盾监管）；修改路由规则后，底部将出现「保存设置」按钮以提交生效；未修改时无需手动保存。"
      >
        <SettingsRow
          title="启用成本分流"
          description="将知识提炼、旁白追问与自动摘要路由到轻量模型"
          control={
            <ToggleSwitch
              checked={toolModel.enabled}
              onChange={(checked) => onChangeToolModel({ ...toolModel, enabled: checked })}
              ariaLabel="启用轻量 Tool Model 成本分流"
            />
          }
        />
        <SettingsRow
          title="轻量任务专用模型"
          description="从已启用的多模型池中选择"
          control={
            <select
              value={toolModel.profile_id}
              onChange={(e) => onChangeToolModel({ ...toolModel, profile_id: e.target.value })}
              className={`${fieldCls} w-[220px] sm:w-[260px]`}
            >
              <option value="primary">跟随主对话模型 ({primaryModel})</option>
              {modelPool
                .filter((m) => m.enabled)
                .map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} ({m.model}){m.is_local ? ' · 本机' : ''}
                  </option>
                ))}
            </select>
          }
        />
        <SettingsRow
          title="启用分流的科研场景"
          below={
            <div className="flex flex-wrap gap-x-5 gap-y-2 pt-0.5">
              {(
                [
                  ['use_for_knowledge_distill', '知识代谢提炼'],
                  ['use_for_side_chat', '旁白追问'],
                  ['use_for_plan_revise', '方案批注修订'],
                  ['use_for_titles', '会话自动摘要'],
                ] as const
              ).map(([key, label]) => (
                <label
                  key={key}
                  className="inline-flex items-center gap-2 text-[12.5px] cursor-pointer select-none"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  <input
                    type="checkbox"
                    checked={Boolean(toolModel[key])}
                    onChange={(e) => onChangeToolModel({ ...toolModel, [key]: e.target.checked })}
                    className="h-3.5 w-3.5"
                  />
                  <span>{label}</span>
                </label>
              ))}
            </div>
          }
        />
      </SettingsGroup>

      <SettingsGroup
        title="Token 与估算费用"
        note={`近 ${days} 天`}
        actions={
          <div className="flex items-center gap-1.5">
            <SegmentedControl
              size="sm"
              ariaLabel="统计时间范围"
              value={days}
              onChange={(v) => setDays(v as '7' | '30')}
              options={[
                { value: '7', label: '7 天' },
                { value: '30', label: '30 天' },
              ]}
            />
            <IconButton
              size="sm"
              label="刷新统计"
              icon={<RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />}
              onClick={() => void loadUsage()}
            />
            <button
              type="button"
              onClick={() => void handleClear()}
              className="dl-btn dl-btn-sm dl-btn-danger-ghost"
            >
              清空
            </button>
          </div>
        }
      >
        {loadError && (
          <div className="px-3.5 py-2.5">
            <StatusBanner
              appearance="inline"
              variant="warning"
              onRetry={() => void loadUsage()}
            >
              {loadError}
            </StatusBanner>
          </div>
        )}
        <div className="grid grid-cols-2 sm:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--dl-border-soft)]">
          {[
            ['总调用次数', String(data?.summary.calls ?? 0), `本机 ${data?.summary.local_calls ?? 0} 次`],
            ['总 Token', (data?.summary.total_tokens ?? 0).toLocaleString(), `入 ${(data?.summary.prompt_tokens ?? 0).toLocaleString()}`],
            ['估算费用', `$${(data?.summary.estimated_cost_usd ?? 0).toFixed(4)}`, '本机按 $0 计'],
            ['护盾脱敏', `${data?.summary.shield_masked_total ?? 0}`, '本地脱敏处数'],
          ].map(([title, big, sub]) => (
            <div key={title} className="px-4 py-3 space-y-0.5">
              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                {title}
              </div>
              <div className="text-[17px] font-semibold font-mono dl-tabular" style={{ color: 'var(--dl-text)' }}>
                {big}
              </div>
              <div className="text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                {sub}
              </div>
            </div>
          ))}
        </div>
      </SettingsGroup>

      <SettingsGroup
        title="按模型 / CLI 引擎分布"
        note={data?.by_model.length ? `${data.by_model.length} 项` : undefined}
      >
        {!data?.by_model.length ? (
          <EmptyState
            compact
            title="暂无调用记录"
            description="进行对话、知识提炼或 CLI 调度后将自动在此统计。"
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="dl-table">
              <thead>
                <tr>
                  <th>模型</th>
                  <th className="text-right">调用</th>
                  <th className="text-right">Tokens</th>
                  <th className="text-right">费用</th>
                  <th className="w-28">占比</th>
                </tr>
              </thead>
              <tbody>
                {data.by_model.map((m) => (
                  <tr key={m.model}>
                    <td>
                      <div className="flex items-center gap-1.5 min-w-0">
                        <span className="font-mono text-[12.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                          {m.model}
                        </span>
                        {m.is_local && (
                          <Badge variant="ok" size="sm">
                            本机
                          </Badge>
                        )}
                      </div>
                    </td>
                    <td className="text-right font-mono text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      {m.calls}
                    </td>
                    <td className="text-right font-mono text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      {m.total_tokens.toLocaleString()}
                    </td>
                    <td className="text-right font-mono text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      ${m.estimated_cost_usd.toFixed(4)}
                    </td>
                    <td>
                      <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--dl-subtle)' }}>
                        <div
                          className="h-full rounded-full"
                          style={{
                            width: `${Math.max(4, Math.round((m.total_tokens / maxModelTokens) * 100))}%`,
                            backgroundColor: m.is_local ? 'var(--dl-status-ok)' : 'var(--dl-accent)',
                          }}
                        />
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </SettingsGroup>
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
      onFeedback({ ok: true, text: `已添加 MCP 服务「${res.server.name}」，点击「探测工具」即可注入原生智能体。` });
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
        onFeedback({ ok: true, text: `MCP「${srv.name}」连接成功，已发现并注入 ${res.tool_count} 个工具。` });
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
    <div className="space-y-5 pb-6">
      <p className="px-[15px] text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
        支持 JSON-RPC 2.0 <code className="font-mono text-[12px]">stdio</code> 与 <code className="font-mono text-[12px]">HTTP/SSE</code>。发现的工具自动以 <code className="font-mono text-[12px]">mcp__服务名__工具名</code> 注入原生智能体；支持 <code className="font-mono text-[12px]">{'${SECRET:NAME}'}</code> 引用保险箱密钥，非本机地址受隐私护盾监管。
      </p>

      {presets.length > 0 && (
        <SettingsGroup title="快捷预设">
          <SettingsRow
            title="从预设模板添加"
            below={
              <div className="flex flex-wrap gap-1.5">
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
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    <Plus className="h-3 w-3" />
                    <span>{p.name}</span>
                  </button>
                ))}
              </div>
            }
          />
        </SettingsGroup>
      )}

      {adding && (
        <form onSubmit={handleCreate} className="dl-fade-up">
          <SettingsGroup
            title="新增 MCP 服务"
            actions={
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setAdding(false)}
                  className="dl-btn dl-btn-sm dl-btn-ghost"
                >
                  取消
                </button>
                <button type="submit" className="dl-btn dl-btn-sm dl-btn-primary">
                  保存服务
                </button>
              </div>
            }
          >
            <SettingsRow
              title="服务名称"
              control={
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="如 Lab SQLite MCP"
                  className={`${fieldCls} w-[220px] sm:w-[280px]`}
                />
              }
            />
            <SettingsRow
              title="传输协议"
              control={
                <SegmentedControl
                  size="sm"
                  ariaLabel="传输协议"
                  value={transport}
                  onChange={(v) => setTransport(v as 'stdio' | 'http' | 'sse')}
                  options={[
                    { value: 'stdio', label: 'stdio' },
                    { value: 'http', label: 'HTTP' },
                    { value: 'sse', label: 'SSE' },
                  ]}
                />
              }
            />
            {transport === 'stdio' ? (
              <>
                <SettingsRow
                  title="启动命令"
                  control={
                    <input
                      value={command}
                      onChange={(e) => setCommand(e.target.value)}
                      placeholder="python / npx / uvx"
                      className={`${fieldCls} font-mono w-[220px] sm:w-[280px]`}
                    />
                  }
                />
                <SettingsRow
                  title="命令参数"
                  description="多个参数以空格分隔"
                  control={
                    <input
                      value={argsText}
                      onChange={(e) => setArgsText(e.target.value)}
                      placeholder="-u my_mcp.py"
                      className={`${fieldCls} font-mono w-[220px] sm:w-[280px]`}
                    />
                  }
                />
              </>
            ) : (
              <SettingsRow
                title="服务地址"
                control={
                  <input
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    placeholder="http://127.0.0.1:8080/mcp"
                    className={`${fieldCls} font-mono w-[220px] sm:w-[320px]`}
                  />
                }
              />
            )}
            <SettingsRow
              title="用途说明"
              description="可选"
              control={
                <input
                  value={desc}
                  onChange={(e) => setDesc(e.target.value)}
                  placeholder="简要描述提供的科研工具"
                  className={`${fieldCls} w-[220px] sm:w-[280px]`}
                />
              }
            />
          </SettingsGroup>
        </form>
      )}

      <SettingsGroup
        title="已配置服务"
        note={servers.length > 0 ? `${servers.length} 个` : undefined}
        actions={
          <button
            type="button"
            onClick={() => setAdding((v) => !v)}
            className="dl-btn dl-btn-sm dl-btn-outline"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>新增服务</span>
          </button>
        }
      >
        {loading ? (
          <div className="py-6 flex items-center justify-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 加载 MCP 服务…
          </div>
        ) : servers.length === 0 ? (
          <EmptyState
            compact
            icon={<Server className="h-5 w-5" />}
            title="尚未挂载 MCP 服务"
            description="点击上方预设模板或「新增服务」接入外部数据库与计算工具。"
          />
        ) : (
          <div className="dl-hairline-list">
            {servers.map((srv) => {
              const statusVariant =
                srv.status === 'connected'
                  ? 'ok'
                  : srv.status === 'blocked' || srv.status === 'error'
                    ? 'err'
                    : 'neutral';
              const statusText =
                srv.status === 'connected'
                  ? `已连接 · ${srv.tools.length}`
                  : srv.status === 'blocked'
                    ? '隐私拦截'
                    : srv.status === 'error'
                      ? '异常'
                      : '未探测';

              return (
                <div key={srv.id} className="px-[14px] py-3 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                        {srv.name}
                      </span>
                      <Badge mono size="sm">
                        {srv.transport}
                      </Badge>
                      <Badge variant={statusVariant} dot size="sm">
                        {statusText}
                      </Badge>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={probingId === srv.id}
                        onClick={() => void handleDiscover(srv)}
                        className="dl-btn dl-btn-sm dl-btn-outline"
                      >
                        {probingId === srv.id ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <Wrench className="h-3 w-3" />
                        )}
                        <span>探测工具</span>
                      </button>
                      <ToggleSwitch
                        checked={srv.enabled}
                        onChange={() => void handleToggle(srv)}
                        ariaLabel={`启用 ${srv.name}`}
                      />
                      <IconButton
                        size="sm"
                        danger
                        label={`删除 ${srv.name}`}
                        icon={<Trash2 className="h-3.5 w-3.5" />}
                        onClick={() => void handleDelete(srv)}
                      />
                    </div>
                  </div>

                  <div className="font-mono text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                    {srv.transport === 'stdio' ? `$ ${srv.command} ${(srv.args || []).join(' ')}` : srv.url}
                  </div>

                  {srv.last_error && (
                    <div className="text-[12px]" style={{ color: 'var(--dl-status-err)' }}>
                      错误：{srv.last_error}
                    </div>
                  )}

                  {srv.tools.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-0.5">
                      {srv.tools.map((t) => (
                        <span
                          key={t.name}
                          title={t.description}
                          className="dl-pill-quiet font-mono text-[11.5px] px-2 py-0.5 rounded-md"
                        >
                          {t.name}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </SettingsGroup>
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
      setSecrets((prev) =>
        [...prev.filter((s) => s.name !== res.secret.name), res.secret].sort((a, b) => a.name.localeCompare(b.name)),
      );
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
    <div className="space-y-5 pb-6">
      <p className="px-[15px] text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
        使用本机随机密钥加密保存（<code className="font-mono text-[12px]">runtime/.vault.key</code>），保存后永不回显明文。可在 MCP / Hooks 中用 <code className="font-mono text-[12px]">{'${SECRET:NAME}'}</code> 引用，工具输出若包含明文将自动打码为 <code className="font-mono text-[12px]">[REDACTED]</code>。
      </p>

      <form onSubmit={handleSave}>
        <SettingsGroup
          title="加密写入 / 轮换密钥"
          actions={
            <button
              type="submit"
              disabled={saving || !name.trim() || !value.trim()}
              className="dl-btn dl-btn-sm dl-btn-primary"
            >
              {saving ? '写入中…' : '加密写入'}
            </button>
          }
        >
          <SettingsRow
            title="变量名"
            description="自动转为大写"
            control={
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value.toUpperCase())}
                placeholder="NCBI_API_KEY"
                className={`${fieldCls} font-mono w-[220px] sm:w-[280px]`}
              />
            }
          />
          <SettingsRow
            title="密钥明文值"
            description="写入后立即清空，不再回显"
            control={
              <input
                required
                type="password"
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder="••••••••"
                className={`${fieldCls} font-mono w-[220px] sm:w-[280px]`}
              />
            }
          />
          <SettingsRow
            title="作用域"
            control={
              <select
                value={scope}
                onChange={(e) => setScope(e.target.value as 'all' | 'mcp' | 'hooks' | 'tools')}
                className={`${fieldCls} w-[180px]`}
              >
                <option value="all">全局可用 (all)</option>
                <option value="mcp">仅 MCP 服务</option>
                <option value="hooks">仅生命周期 Hooks</option>
                <option value="tools">仅本地脚本工具</option>
              </select>
            }
          />
          <SettingsRow
            title="用途说明"
            description="可选备注"
            control={
              <input
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="例如 PubChem 检索接口"
                className={`${fieldCls} w-[220px] sm:w-[280px]`}
              />
            }
          />
          <SettingsRow
            title="注入进程环境变量"
            description="在子进程与工具运行时自动注入对应环境变量"
            control={
              <ToggleSwitch
                checked={injectEnv}
                onChange={setInjectEnv}
                ariaLabel="注入进程环境变量"
              />
            }
          />
        </SettingsGroup>
      </form>

      <SettingsGroup
        title="已存凭据"
        note={secrets.length > 0 ? `${secrets.length} 项` : undefined}
      >
        {loading ? (
          <div className="py-6 flex items-center justify-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 加载保险箱…
          </div>
        ) : secrets.length === 0 ? (
          <EmptyState
            compact
            icon={<KeyRound className="h-5 w-5" />}
            title="保险箱为空"
            description="可安全存放 NCBI、PubChem、Materials Project 或实验室数据库密钥。"
          />
        ) : (
          <div className="dl-hairline-list">
            {secrets.map((s) => (
              <div key={s.name} className="px-[14px] py-2.5 flex items-center justify-between gap-3">
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-mono text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
                      {s.name}
                    </span>
                    <span className="font-mono text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                      •••••••• ({s.value_length} 字符)
                    </span>
                    <Badge mono size="sm">
                      {s.scope}
                    </Badge>
                  </div>
                  {s.note && (
                    <div className="text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                      {s.note}
                    </div>
                  )}
                </div>
                <IconButton
                  size="sm"
                  danger
                  label={`销毁密钥 ${s.name}`}
                  icon={<Trash2 className="h-3.5 w-3.5" />}
                  onClick={() => void handleDelete(s.name)}
                />
              </div>
            ))}
          </div>
        )}
      </SettingsGroup>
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
    <div className="space-y-5 pb-6">
      <p className="px-[15px] text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
        在关键生命周期节点自动触发本机脚本，JSON 上下文通过 <code className="font-mono text-[12px]">stdin</code> 传入，输出自动剥离保险箱明文。将 <code className="font-mono text-[12px]">pre_tool</code> 设为门控拦截即可校验合规规则。
      </p>

      <form onSubmit={handleCreate}>
        <SettingsGroup
          title="新增生命周期钩子"
          actions={
            <button
              type="submit"
              disabled={!name.trim() || !command.trim()}
              className="dl-btn dl-btn-sm dl-btn-primary"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>添加钩子</span>
            </button>
          }
        >
          <SettingsRow
            title="钩子名称"
            control={
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="如 数据哈希校验"
                className={`${fieldCls} w-[220px] sm:w-[280px]`}
              />
            }
          />
          <SettingsRow
            title="触发事件"
            control={
              <select
                value={event}
                onChange={(e) => setEvent(e.target.value as LifecycleHookItem['event'])}
                className={`${fieldCls} w-[220px] sm:w-[280px]`}
              >
                {(events.length ? events : [{ id: 'post_turn', label: '会话完成后 (post_turn)', desc: '' }]).map((ev) => (
                  <option key={ev.id} value={ev.id}>
                    {ev.label}
                  </option>
                ))}
              </select>
            }
          />
          <SettingsRow
            title="执行命令"
            below={
              <input
                required
                value={command}
                onChange={(e) => setCommand(e.target.value)}
                placeholder={`python -c "print('ok')" 或脚本路径`}
                className={`${fieldCls} font-mono`}
              />
            }
          />
          <SettingsRow
            title="正则过滤"
            description="留空匹配全部（如 run_shell|run_python）"
            control={
              <input
                value={matcher}
                onChange={(e) => setMatcher(e.target.value)}
                placeholder="可选 matcher"
                className={`${fieldCls} font-mono w-[200px] sm:w-[240px]`}
              />
            }
          />
          <SettingsRow
            title="门控拦截模式"
            description="脚本返回非 0 退出码时阻断本次操作"
            control={
              <ToggleSwitch
                checked={!failOpen}
                onChange={(checked) => setFailOpen(!checked)}
                ariaLabel="门控拦截模式"
              />
            }
          />
        </SettingsGroup>
      </form>

      <SettingsGroup
        title="已配置钩子"
        note={hooks.length > 0 ? `${hooks.length} 条` : undefined}
      >
        {loading ? (
          <div className="py-6 flex items-center justify-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 加载钩子列表…
          </div>
        ) : hooks.length === 0 ? (
          <EmptyState
            compact
            icon={<Webhook className="h-5 w-5" />}
            title="尚未配置生命周期钩子"
            description="可在任务前后自动执行数据校验、Git 快照或合规门控脚本。"
          />
        ) : (
          <div className="dl-hairline-list">
            {hooks.map((h) => (
              <div key={h.id} className="px-[14px] py-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                      {h.name}
                    </span>
                    <Badge mono size="sm">
                      {h.event}
                    </Badge>
                    {!h.fail_open && (
                      <Badge variant="err" size="sm">
                        门控
                      </Badge>
                    )}
                    {h.last_status && (
                      <Badge variant={h.last_status === 'ok' ? 'ok' : 'err'} dot mono size="sm">
                        {h.last_status}
                      </Badge>
                    )}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      disabled={testingId === h.id}
                      onClick={() => void handleTest(h)}
                      className="dl-btn dl-btn-sm dl-btn-outline"
                    >
                      {testingId === h.id ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Play className="h-3 w-3" />
                      )}
                      <span>试跑</span>
                    </button>
                    <ToggleSwitch
                      checked={h.enabled}
                      onChange={() => void handleToggle(h)}
                      ariaLabel={`启用 ${h.name}`}
                    />
                    <IconButton
                      size="sm"
                      danger
                      label={`删除 ${h.name}`}
                      icon={<Trash2 className="h-3.5 w-3.5" />}
                      onClick={() => void handleDelete(h)}
                    />
                  </div>
                </div>
                <div className="font-mono text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                  $ {h.command}
                  {h.matcher ? `  [matcher: ${h.matcher}]` : ''}
                </div>
                {h.last_output && (
                  <pre
                    className="text-[11.5px] font-mono rounded-lg px-3 py-2 max-h-24 overflow-auto"
                    style={{ backgroundColor: 'var(--dl-code-bg)', color: 'var(--dl-text-secondary)' }}
                  >
                    {h.last_output}
                  </pre>
                )}
              </div>
            ))}
          </div>
        )}
      </SettingsGroup>
    </div>
  );
};
