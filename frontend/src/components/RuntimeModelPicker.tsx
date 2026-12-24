import React, { useMemo, useState } from 'react';
import {
  Check,
  ChevronDown,
  ChevronUp,
  Cpu,
  GitBranch,
  Loader2,
  RefreshCw,
  Search,
  Settings,
  Shield,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  Users,
  Zap,
} from 'lucide-react';
import type {
  CliAgentKind,
  CliAgentPublic,
  CliPermissionMode,
  PublicConfig,
  ReasoningEffort,
} from '../types';

export interface ActiveRuntimeSelection {
  kind: 'api' | 'cli';
  /** For api: 'primary' or model_pool profile id; for cli: cli_agent id */
  engineId: string;
  /** Model id override or selected model */
  model: string;
  effort: ReasoningEffort;
  permissionMode: CliPermissionMode;
  useWorktree: boolean;
}

interface RuntimeModelPickerProps {
  compact: boolean;
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  refreshingCli: boolean;
  onRefreshCli: () => void;
  selection: ActiveRuntimeSelection;
  onChangeSelection: (next: ActiveRuntimeSelection) => void;
  onClose: () => void;
  onOpenSettings: (tab: 'chat' | 'pool' | 'cli' | 'privacy') => void;
  // Roundtable controls
  roundtableEnabled: boolean;
  onToggleRoundtable: (enabled: boolean) => void;
  roundtableParticipants: string[];
  onChangeRoundtableParticipants: (ids: string[]) => void;
  roundtableCritique: boolean;
  onChangeRoundtableCritique: (v: boolean) => void;
  // Advanced ProbeLab research strategy controls
  viewIsDiscovery: boolean;
  executionStyle: 'auto' | 'discuss' | 'task' | 'loop';
  onChangeExecutionStyle: (s: 'auto' | 'discuss' | 'task' | 'loop') => void;
  topology: 'single' | 'master_worker' | 'novix_5_agent';
  onChangeTopology: (t: 'single' | 'master_worker' | 'novix_5_agent') => void;
  computeTarget: 'cpu' | 'gpu';
  onToggleCompute: () => void;
  sources: string[];
  onChangeSources: (sources: string[]) => void;
  showLoopConfig: boolean;
  loopMaxRounds: number;
  onToggleLoopDrawer: () => void;
}

const EFFORT_STOPS: { id: ReasoningEffort; label: string; pct: number }[] = [
  { id: 'low', label: 'Low', pct: 0 },
  { id: 'medium', label: 'Med', pct: 33.3 },
  { id: 'high', label: 'High', pct: 66.6 },
  { id: 'max', label: 'Max', pct: 100 },
];

export const CliKindGlyph: React.FC<{ kind: CliAgentKind | 'api'; className?: string }> = ({
  kind,
  className = 'h-4 w-4',
}) => {
  if (kind === 'api') return <Zap className={className} />;
  if (kind === 'claude') {
    return (
      <span className="font-bold text-[15px] leading-none select-none" style={{ color: '#d97757' }}>
        ✳
      </span>
    );
  }
  if (kind === 'codex') {
    return (
      <span className="font-bold text-[15px] leading-none select-none">◎</span>
    );
  }
  if (kind === 'opencode') {
    return (
      <span className="inline-flex items-center justify-center w-4 h-4 rounded-[4px] border-[1.8px] border-current text-[9px] font-mono font-bold leading-none select-none">
        O
      </span>
    );
  }
  if (kind === 'agy') {
    return <Sparkles className={className} />;
  }
  if (kind === 'pi') {
    return <span className="font-serif font-bold text-[16px] leading-none select-none">π</span>;
  }
  if (kind === 'gemini') {
    return <span className="font-bold text-[14px] leading-none select-none">✦</span>;
  }
  return <Terminal className={className} />;
};

export const RuntimeModelPicker: React.FC<RuntimeModelPickerProps> = ({
  compact,
  config,
  cliAgents,
  refreshingCli,
  onRefreshCli,
  selection,
  onChangeSelection,
  onClose,
  onOpenSettings,
  roundtableEnabled,
  onToggleRoundtable,
  roundtableParticipants,
  onChangeRoundtableParticipants,
  roundtableCritique,
  onChangeRoundtableCritique,
  viewIsDiscovery,
  executionStyle,
  onChangeExecutionStyle,
  topology,
  onChangeTopology,
  computeTarget,
  onToggleCompute,
  sources,
  onChangeSources,
  showLoopConfig,
  loopMaxRounds,
  onToggleLoopDrawer,
}) => {
  const [railEngine, setRailEngine] = useState<string>(() =>
    selection.kind === 'cli' ? `cli:${selection.engineId}` : 'api',
  );
  const [search, setSearch] = useState('');
  const [showAdvanced, setShowAdvanced] = useState(false);

  const enabledCliAgents = useMemo(() => cliAgents.filter((a) => a.enabled), [cliAgents]);
  const detectedCliCount = useMemo(() => enabledCliAgents.filter((a) => a.detected).length, [enabledCliAgents]);

  const activeCliAgent = useMemo(() => {
    if (!railEngine.startsWith('cli:')) return null;
    const id = railEngine.slice(4);
    return enabledCliAgents.find((a) => a.id === id) || null;
  }, [railEngine, enabledCliAgents]);

  // Build selectable models for currently viewed rail engine
  const apiModels = useMemo(() => {
    const items: {
      id: string;
      engineId: string;
      model: string;
      label: string;
      badge: string;
      isLocal?: boolean;
      ready: boolean;
    }[] = [];
    if (config) {
      const primaryLocal =
        config.chat.base_url.startsWith('http://127.0.0.1') || config.chat.base_url.startsWith('http://localhost');
      items.push({
        id: 'primary',
        engineId: 'primary',
        model: config.chat.model,
        label: config.chat.model || '主对话模型',
        badge: `${Math.round((config.chat.context_window || 128000) / 1000)}k ctx · 主模型`,
        isLocal: primaryLocal,
        ready: config.chat.has_api_key || primaryLocal,
      });
      for (const mp of config.model_pool || []) {
        if (!mp.enabled) continue;
        items.push({
          id: mp.id,
          engineId: mp.id,
          model: mp.model,
          label: mp.name,
          badge: mp.is_local
            ? `本机零外发 · ${mp.model}`
            : `${Math.round((mp.context_window || 128000) / 1000)}k ctx · ${mp.vendor}`,
          isLocal: mp.is_local,
          ready: mp.has_api_key || mp.is_local,
        });
      }
    }
    if (!search.trim()) return items;
    const q = search.toLowerCase();
    return items.filter((m) => `${m.label} ${m.model} ${m.badge}`.toLowerCase().includes(q));
  }, [config, search]);

  const cliModels = useMemo(() => {
    if (!activeCliAgent) return [];
    const seen = new Set<string>();
    const rawList = [activeCliAgent.default_model, ...(activeCliAgent.models || [])].filter((m) => {
      const k = (m || '').trim();
      if (!k || seen.has(k)) return false;
      seen.add(k);
      return true;
    });
    const list = rawList.map((m) => ({
      model: m,
      badge: activeCliAgent.model_hints?.[m] || (m === activeCliAgent.default_model ? '默认模型' : ''),
    }));
    // Always include a "跟随 CLI 默认配置" option if agent has no explicit default model (e.g. AGY)
    if (list.length === 0 || !activeCliAgent.default_model) {
      list.unshift({ model: '', badge: '跟随本机 CLI 默认模型' });
    }
    if (!search.trim()) return list;
    const q = search.toLowerCase();
    return list.filter((x) => `${x.model} ${x.badge}`.toLowerCase().includes(q));
  }, [activeCliAgent, search]);

  const effortIdx = Math.max(
    0,
    EFFORT_STOPS.findIndex((s) => s.id === selection.effort),
  );
  const effortStop = EFFORT_STOPS[effortIdx] || EFFORT_STOPS[2];

  const toggleParticipant = (pid: string) => {
    onChangeRoundtableParticipants(
      roundtableParticipants.includes(pid)
        ? roundtableParticipants.filter((x) => x !== pid)
        : [...roundtableParticipants, pid],
    );
  };

  return (
    <div
      className={`dl-popover dl-pop-in absolute right-0 z-40 w-[370px] sm:w-[448px] max-w-[calc(100vw-32px)] rounded-[20px] overflow-hidden flex flex-col ${
        compact ? 'bottom-11' : 'top-11'
      }`}
    >
      {/* Top Search Bar (matching screenshot teal/accent framed search box) */}
      <div className="p-2.5 border-b" style={{ borderColor: 'var(--dl-border)' }}>
        <div
          className="flex items-center gap-2 rounded-xl border-[1.5px] px-3 py-2 transition"
          style={{
            borderColor: 'var(--dl-accent-border)',
            backgroundColor: 'var(--dl-bg)',
          }}
        >
          <Search className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={
              railEngine === 'roundtable'
                ? '搜索可加入圆桌的 API 模型或 CLI 智能体…'
                : activeCliAgent
                  ? `Search ${activeCliAgent.name} models…`
                  : 'Search API models (DeepSeek / GPT / Claude / Ollama)…'
            }
            className="flex-1 bg-transparent text-[13.5px] outline-none placeholder:text-[var(--dl-text-muted)]"
            style={{ color: 'var(--dl-text)' }}
          />
          {search && (
            <button
              type="button"
              onClick={() => setSearch('')}
              className="text-[12px] px-1.5 py-0.5 rounded hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              清空
            </button>
          )}
        </div>
      </div>

      {/* Middle Split: Left Engine Icon Rail + Right Model List */}
      <div className="flex min-h-[215px] max-h-[272px]">
        {/* Left Vertical Icon Rail */}
        <div
          className="w-[50px] shrink-0 border-r py-2 flex flex-col items-center justify-between gap-2 select-none"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <div className="flex flex-col items-center gap-1 overflow-y-auto px-1.5 w-full">
            {/* Built-in API Pool Engine */}
            <button
              type="button"
              onClick={() => {
                setRailEngine('api');
                setSearch('');
              }}
              title="内置 API 模型池 (DeepSeek / GPT / Claude / Ollama)"
              className="relative h-9 w-9 rounded-xl flex items-center justify-center transition hover:bg-[var(--dl-hover)]"
              style={{
                backgroundColor: railEngine === 'api' ? 'var(--dl-accent-soft)' : 'transparent',
                color: railEngine === 'api' ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
              }}
            >
              <CliKindGlyph kind="api" />
              {selection.kind === 'api' && !roundtableEnabled && (
                <span
                  className="absolute -right-0.5 top-1.5 h-2 w-2 rounded-full"
                  style={{ backgroundColor: 'var(--dl-accent)' }}
                />
              )}
            </button>

            <div className="w-6 border-t my-0.5" style={{ borderColor: 'var(--dl-border)' }} />

            {/* External CLI Agents */}
            {enabledCliAgents.map((agent) => {
              const key = `cli:${agent.id}`;
              const active = railEngine === key;
              const selectedNow = selection.kind === 'cli' && selection.engineId === agent.id && !roundtableEnabled;
              return (
                <button
                  key={agent.id}
                  type="button"
                  onClick={() => {
                    setRailEngine(key);
                    setSearch('');
                  }}
                  title={`${agent.name} (${agent.detected ? `已探测 ${agent.version || ''}` : '未探测到本机安装'})`}
                  className="relative h-9 w-9 rounded-xl flex items-center justify-center transition hover:bg-[var(--dl-hover)]"
                  style={{
                    backgroundColor: active ? 'var(--dl-accent-soft)' : 'transparent',
                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    opacity: agent.detected ? 1 : 0.55,
                  }}
                >
                  <CliKindGlyph kind={agent.kind} />
                  {agent.detected && (
                    <span
                      className="absolute bottom-1 right-1 h-1.5 w-1.5 rounded-full bg-emerald-500"
                      title="本机已安装"
                    />
                  )}
                  {selectedNow && (
                    <span
                      className="absolute -left-0.5 top-2 bottom-2 w-[3px] rounded-full"
                      style={{ backgroundColor: 'var(--dl-accent)' }}
                    />
                  )}
                </button>
              );
            })}

            <div className="w-6 border-t my-0.5" style={{ borderColor: 'var(--dl-border)' }} />

            {/* Multi-Model / Multi-Agent Roundtable Rail Tab */}
            <button
              type="button"
              onClick={() => {
                setRailEngine('roundtable');
                setSearch('');
              }}
              title="多模型 / 多 CLI 智能体圆桌讨论"
              className="relative h-9 w-9 rounded-xl flex items-center justify-center transition hover:bg-[var(--dl-hover)]"
              style={{
                backgroundColor: railEngine === 'roundtable' || roundtableEnabled ? 'var(--dl-accent-soft)' : 'transparent',
                color: railEngine === 'roundtable' || roundtableEnabled ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
              }}
            >
              <Users className="h-4 w-4" />
              {roundtableEnabled && (
                <span
                  className="absolute bottom-1 right-1 h-1.5 w-1.5 rounded-full"
                  style={{ backgroundColor: 'var(--dl-accent)' }}
                />
              )}
            </button>
          </div>

          {/* Bottom Rail Actions: Refresh & Settings */}
          <div className="flex flex-col items-center gap-1 pt-1 border-t w-full" style={{ borderColor: 'var(--dl-border)' }}>
            <button
              type="button"
              onClick={onRefreshCli}
              disabled={refreshingCli}
              title="重新扫描本机 CLI 智能体"
              className="h-8 w-8 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              {refreshingCli ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
            </button>
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenSettings(railEngine.startsWith('cli:') ? 'cli' : 'pool');
              }}
              title="配置 API 密钥、多模型池与 CLI 智能体"
              className="h-8 w-8 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <Settings className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Right Model / Roundtable List Panel */}
        <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
          {railEngine === 'roundtable' ? (
            <div className="flex-1 overflow-y-auto p-3 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <label className="inline-flex items-center gap-2 text-[13.5px] font-semibold cursor-pointer" style={{ color: 'var(--dl-text)' }}>
                  <input
                    type="checkbox"
                    checked={roundtableEnabled}
                    onChange={(e) => {
                      const next = e.target.checked;
                      onToggleRoundtable(next);
                      if (next && roundtableParticipants.length === 0) {
                        const defaults = [
                          ...(config?.chat.has_api_key ? ['primary'] : []),
                          ...(config?.model_pool || []).filter((m) => m.enabled).map((m) => m.id),
                          ...enabledCliAgents.filter((a) => a.detected).map((a) => `cli:${a.id}`),
                        ];
                        onChangeRoundtableParticipants(defaults.slice(0, 4));
                      }
                    }}
                    style={{ accentColor: 'var(--dl-accent)' }}
                  />
                  <span>启用多模型 / 多 Agent 圆桌讨论</span>
                </label>
              </div>
              <p className="text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
                可自由混搭 API 模型（DeepSeek/GPT/Claude）与本机 CLI 智能体（Claude Code / Codex / AGY / Pi）并发研讨与交叉质询。
              </p>

              {/* API Models group */}
              <div className="space-y-1.5">
                <div className="text-[11.5px] font-medium uppercase tracking-wider" style={{ color: 'var(--dl-text-muted)' }}>
                  API 模型
                </div>
                <div className="space-y-1">
                  {apiModels.map((m) => {
                    const picked = roundtableParticipants.includes(m.id);
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => {
                          if (!roundtableEnabled) onToggleRoundtable(true);
                          toggleParticipant(m.id);
                        }}
                        className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left text-[13px] transition hover:bg-[var(--dl-hover)]"
                        style={{ backgroundColor: picked ? 'var(--dl-accent-soft)' : undefined }}
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <Zap className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                          <span className="truncate font-medium" style={{ color: 'var(--dl-text)' }}>
                            {m.label}
                          </span>
                        </div>
                        {picked && <Check className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* CLI Agents group */}
              <div className="space-y-1.5">
                <div className="text-[11.5px] font-medium uppercase tracking-wider" style={{ color: 'var(--dl-text-muted)' }}>
                  本机 CLI 智能体 ({detectedCliCount} 已就绪)
                </div>
                <div className="space-y-1">
                  {enabledCliAgents
                    .filter((a) => !search.trim() || `${a.name} ${a.kind} ${a.default_model}`.toLowerCase().includes(search.toLowerCase()))
                    .map((a) => {
                      const pid = `cli:${a.id}`;
                      const picked = roundtableParticipants.includes(pid);
                      return (
                        <button
                          key={a.id}
                          type="button"
                          onClick={() => {
                            if (!roundtableEnabled) onToggleRoundtable(true);
                            toggleParticipant(pid);
                          }}
                          className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left text-[13px] transition hover:bg-[var(--dl-hover)]"
                          style={{
                            backgroundColor: picked ? 'var(--dl-accent-soft)' : undefined,
                            opacity: a.detected ? 1 : 0.6,
                          }}
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <CliKindGlyph kind={a.kind} className="h-3.5 w-3.5 shrink-0" />
                            <span className="truncate font-medium" style={{ color: 'var(--dl-text)' }}>
                              {a.name}
                            </span>
                            <span
                              className="text-[11.5px] px-1.5 py-0.5 rounded-md shrink-0"
                              style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}
                            >
                              {a.detected ? a.version || 'CLI' : '未安装'}
                            </span>
                          </div>
                          {picked && <Check className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                        </button>
                      );
                    })}
                </div>
              </div>

              <label className="inline-flex items-center gap-2 text-[12.5px] pt-1 cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
                <input
                  type="checkbox"
                  checked={roundtableCritique}
                  onChange={(e) => onChangeRoundtableCritique(e.target.checked)}
                  style={{ accentColor: 'var(--dl-accent)' }}
                />
                <span>启用多智能体间交叉质询与互评</span>
              </label>
            </div>
          ) : railEngine === 'api' ? (
            <div className="flex-1 overflow-y-auto p-2.5 space-y-2">
              <div className="px-2 py-1 flex items-center justify-between gap-2 text-[12px]">
                <span
                  className="px-2 py-0.5 rounded-md"
                  style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                >
                  {apiModels.length} 个 API 模型 · {detectedCliCount} 个 CLI 就绪
                </span>
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onOpenSettings('pool');
                  }}
                  className="hover:underline"
                  style={{ color: 'var(--dl-accent)' }}
                >
                  + 配置密钥
                </button>
              </div>

              <div className="px-2 pt-0.5 text-[11px] font-semibold uppercase tracking-wider" style={{ color: 'var(--dl-text-muted)' }}>
                PROBELAB API MODELS
              </div>

              <div className="space-y-0.5">
                {apiModels.map((m) => {
                  const isSelected =
                    !roundtableEnabled &&
                    selection.kind === 'api' &&
                    selection.engineId === m.engineId &&
                    (selection.model === m.model || (!selection.model && m.engineId === 'primary'));
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => {
                        onToggleRoundtable(false);
                        onChangeSelection({
                          ...selection,
                          kind: 'api',
                          engineId: m.engineId,
                          model: m.model,
                        });
                        onClose();
                      }}
                      className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left transition hover:bg-[var(--dl-hover)]"
                      style={{ backgroundColor: isSelected ? 'var(--dl-subtle)' : undefined }}
                    >
                      <span className="text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                        {m.label}
                      </span>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <span
                          className="text-[11.5px] px-2 py-0.5 rounded-md"
                          style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}
                        >
                          {m.badge}
                        </span>
                        {isSelected && <Check className="h-4 w-4 text-teal-600 dark:text-teal-400" />}
                      </div>
                    </button>
                  );
                })}

                {search.trim() && !apiModels.some((m) => m.model === search.trim()) && (
                  <button
                    type="button"
                    onClick={() => {
                      onToggleRoundtable(false);
                      onChangeSelection({
                        ...selection,
                        kind: 'api',
                        engineId: 'primary',
                        model: search.trim(),
                      });
                      onClose();
                    }}
                    className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left text-[13px] transition hover:bg-[var(--dl-hover)]"
                    style={{ color: 'var(--dl-accent)' }}
                  >
                    <span>使用自定义模型 ID「{search.trim()}」</span>
                  </button>
                )}
              </div>
            </div>
          ) : activeCliAgent ? (
            <div className="flex-1 overflow-y-auto p-2.5 space-y-2">
              <div className="px-2 py-1 flex items-center justify-between gap-2 text-[12px]">
                <span
                  className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md truncate"
                  style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                      activeCliAgent.detected ? 'bg-emerald-500' : 'bg-amber-500'
                    }`}
                  />
                  {activeCliAgent.detected
                    ? `本机就绪 ${activeCliAgent.version || ''} · ${activeCliAgent.has_api_key ? '自定义密钥' : '本机登录/环境'}`
                    : '未在 PATH 中检测到'}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onOpenSettings('cli');
                  }}
                  className="hover:underline shrink-0"
                  style={{ color: 'var(--dl-accent)' }}
                >
                  配置密钥/路径
                </button>
              </div>

              <div className="px-2 pt-0.5 text-[11px] font-semibold uppercase tracking-wider" style={{ color: 'var(--dl-text-muted)' }}>
                {activeCliAgent.name} · CLI AGENT
              </div>

              {!activeCliAgent.detected && activeCliAgent.install_hint && (
                <div
                  className="mx-2 rounded-xl p-2.5 text-[12px] border"
                  style={{
                    backgroundColor: 'var(--dl-subtle)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text-secondary)',
                  }}
                >
                  安装命令：<code className="font-mono">{activeCliAgent.install_hint}</code>
                </div>
              )}

              <div className="space-y-0.5">
                {cliModels.map((item) => {
                  const isSelected =
                    !roundtableEnabled &&
                    selection.kind === 'cli' &&
                    selection.engineId === activeCliAgent.id &&
                    selection.model === item.model;
                  return (
                    <button
                      key={item.model || '__default__'}
                      type="button"
                      onClick={() => {
                        onToggleRoundtable(false);
                        onChangeSelection({
                          ...selection,
                          kind: 'cli',
                          engineId: activeCliAgent.id,
                          model: item.model,
                          permissionMode: activeCliAgent.permission_mode,
                        });
                        onClose();
                      }}
                      className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left transition hover:bg-[var(--dl-hover)]"
                      style={{ backgroundColor: isSelected ? 'var(--dl-subtle)' : undefined }}
                    >
                      <span className="text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                        {item.model || `${activeCliAgent.name} 默认模型`}
                      </span>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {item.badge && (
                          <span
                            className="text-[11.5px] px-2 py-0.5 rounded-md"
                            style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}
                          >
                            {item.badge}
                          </span>
                        )}
                        {isSelected && <Check className="h-4 w-4 text-teal-600 dark:text-teal-400" />}
                      </div>
                    </button>
                  );
                })}

                {search.trim() && !cliModels.some((m) => m.model === search.trim()) && (
                  <button
                    type="button"
                    onClick={() => {
                      onToggleRoundtable(false);
                      onChangeSelection({
                        ...selection,
                        kind: 'cli',
                        engineId: activeCliAgent.id,
                        model: search.trim(),
                        permissionMode: activeCliAgent.permission_mode,
                      });
                      onClose();
                    }}
                    className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left text-[13px] transition hover:bg-[var(--dl-hover)]"
                    style={{ color: 'var(--dl-accent)' }}
                  >
                    <span>在 {activeCliAgent.name} 中指定模型「{search.trim()}」</span>
                  </button>
                )}
              </div>

              {/* Bridge Note */}
              <div
                className="mx-2 mt-1 rounded-xl px-2.5 py-2 text-[11.5px] leading-relaxed"
                style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}
              >
                通过 ProbeLab Bridge 自动注入工作区与文献接口，该 CLI 可直接调用本机 DFT / MD / PyMOL / Python，产物自动同步至分屏工作台。
              </div>
            </div>
          ) : null}

          {/* Collapsible Advanced Strategy Bar */}
          <div className="border-t px-3 py-1.5" style={{ borderColor: 'var(--dl-border)' }}>
            <button
              type="button"
              onClick={() => setShowAdvanced((v) => !v)}
              className="w-full flex items-center justify-between text-[12px] py-0.5 transition hover:opacity-80"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <span className="inline-flex items-center gap-1.5">
                <SlidersHorizontal className="h-3.5 w-3.5" />
                {selection.kind === 'cli' ? 'CLI 权限 / Worktree 隔离' : '科研策略 / 算力 / 文献库'}
              </span>
              {showAdvanced ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
            </button>

            {showAdvanced && (
              <div className="pt-2 pb-1 space-y-2.5 text-[12.5px]">
                {selection.kind === 'cli' ? (
                  <div className="space-y-2">
                    <div className="grid grid-cols-3 gap-1 p-1 rounded-xl" style={{ backgroundColor: 'var(--dl-subtle)' }}>
                      {(
                        [
                          ['ask', '只读规划'],
                          ['workspace', '工作区自主'],
                          ['full_access', '完全权限'],
                        ] as const
                      ).map(([val, lbl]) => {
                        const active = selection.permissionMode === val;
                        return (
                          <button
                            key={val}
                            type="button"
                            onClick={() => onChangeSelection({ ...selection, permissionMode: val })}
                            className="py-1 rounded-lg transition"
                            style={{
                              backgroundColor: active ? 'var(--dl-card)' : 'transparent',
                              color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                              fontWeight: active ? 500 : 400,
                            }}
                          >
                            {lbl}
                          </button>
                        );
                      })}
                    </div>
                    <label className="inline-flex items-center gap-2 cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
                      <input
                        type="checkbox"
                        checked={selection.useWorktree}
                        onChange={(e) => onChangeSelection({ ...selection, useWorktree: e.target.checked })}
                        style={{ accentColor: 'var(--dl-accent)' }}
                      />
                      <GitBranch className="h-3.5 w-3.5" />
                      <span>ORCA 风格 Git Worktree 独立隔离目录运行</span>
                    </label>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <div className="grid grid-cols-4 gap-1 p-1 rounded-xl" style={{ backgroundColor: 'var(--dl-subtle)' }}>
                      {(
                        [
                          ['auto', '自动'],
                          ['discuss', '探讨'],
                          ['task', '执行'],
                          ['loop', '迭代'],
                        ] as const
                      ).map(([val, lbl]) => {
                        const cur = viewIsDiscovery ? 'loop' : executionStyle;
                        const active = cur === val;
                        return (
                          <button
                            key={val}
                            type="button"
                            disabled={viewIsDiscovery}
                            onClick={() => onChangeExecutionStyle(val)}
                            className="py-1 rounded-lg transition disabled:opacity-50"
                            style={{
                              backgroundColor: active ? 'var(--dl-card)' : 'transparent',
                              color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                              fontWeight: active ? 500 : 400,
                            }}
                          >
                            {lbl}
                          </button>
                        );
                      })}
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <select
                        disabled={viewIsDiscovery || executionStyle === 'loop'}
                        value={viewIsDiscovery ? 'novix_5_agent' : executionStyle === 'loop' ? 'single' : topology}
                        onChange={(e) => onChangeTopology(e.target.value as 'single' | 'master_worker' | 'novix_5_agent')}
                        className="rounded-lg px-2 py-1.5 border outline-none"
                        style={{
                          backgroundColor: 'var(--dl-subtle)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        <option value="single">单智能体</option>
                        <option value="master_worker">主从并行</option>
                        <option value="novix_5_agent">五角色闭环</option>
                      </select>
                      <button
                        type="button"
                        onClick={onToggleCompute}
                        className="inline-flex items-center justify-center gap-1 rounded-lg px-2 py-1.5 border font-mono"
                        style={{
                          backgroundColor: computeTarget === 'gpu' ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                          borderColor: computeTarget === 'gpu' ? 'var(--dl-accent-border)' : 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        <Cpu className="h-3.5 w-3.5" />
                        {computeTarget.toUpperCase()}
                      </button>
                    </div>

                    <div className="flex flex-wrap gap-2">
                      {['OpenAlex', 'arXiv', 'PubMed', 'Crossref'].map((name) => (
                        <label key={name} className="inline-flex items-center gap-1 cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
                          <input
                            type="checkbox"
                            checked={sources.includes(name)}
                            onChange={(e) =>
                              onChangeSources(e.target.checked ? [...sources, name] : sources.filter((s) => s !== name))
                            }
                            style={{ accentColor: 'var(--dl-accent)' }}
                          />
                          <span>{name}</span>
                        </label>
                      ))}
                    </div>

                    {showLoopConfig && (
                      <button
                        type="button"
                        onClick={() => {
                          onClose();
                          onToggleLoopDrawer();
                        }}
                        className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg border hover:bg-[var(--dl-hover)]"
                        style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                      >
                        <span className="inline-flex items-center gap-1.5">
                          <Shield className="h-3.5 w-3.5" />
                          迭代轮次与验收标准
                        </span>
                        <span style={{ color: 'var(--dl-text-muted)' }}>最多 {loopMaxRounds} 轮</span>
                      </button>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Bottom Gradient Effort / Reasoning Slider (signature visual from user screenshot!) */}
      <div
        className="px-3.5 py-2.5 border-t flex items-center gap-3 select-none"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
      >
        <div className="relative flex-1 h-4 flex items-center">
          <div
            className="w-full h-3 rounded-full relative overflow-hidden"
            style={{
              background: 'linear-gradient(90deg, #1b6b68 0%, #4b7fb9 48%, #9b7fe6 100%)',
            }}
          >
            {/* Subtle sparkle dots along gradient track */}
            <span className="absolute left-[18%] top-1 h-1 w-1 rounded-full bg-white/50" />
            <span className="absolute left-[46%] top-1.5 h-1 w-1 rounded-full bg-white/60" />
            <span className="absolute left-[74%] top-1 h-1 w-1 rounded-full bg-white/70" />
          </div>
          <input
            type="range"
            min={0}
            max={3}
            step={1}
            aria-label="推理深度"
            value={effortIdx}
            onChange={(e) => {
              const stop = EFFORT_STOPS[Number(e.target.value)] || EFFORT_STOPS[2];
              onChangeSelection({ ...selection, effort: stop.id });
            }}
            className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
          />
          <div
            className="pointer-events-none absolute top-1/2 -translate-y-1/2 -translate-x-1/2 h-5 w-5 rounded-full shadow-md border-2 border-white"
            style={{
              left: `calc(${effortStop.pct}% * 0.92 + 4%)`,
              backgroundColor: '#111114',
            }}
          />
        </div>
        <button
          type="button"
          onClick={() => {
            const next = EFFORT_STOPS[(effortIdx + 1) % EFFORT_STOPS.length];
            onChangeSelection({ ...selection, effort: next.id });
          }}
          className="text-[12.5px] font-semibold w-10 text-right shrink-0"
          style={{ color: '#7c5ce6' }}
          title="点击切换推理深度 (Low / Med / High / Max)"
        >
          {effortStop.label}
        </button>
      </div>
    </div>
  );
};
