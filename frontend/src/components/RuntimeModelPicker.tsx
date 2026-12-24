import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Check,
  Loader2,
  RefreshCw,
  Search,
  Settings,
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
  anchorRef: React.RefObject<HTMLElement | null>;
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
      <span className="font-bold text-[16px] leading-none select-none" style={{ color: '#d97757' }}>
        ✳
      </span>
    );
  }
  if (kind === 'codex') {
    return <span className="font-bold text-[15px] leading-none select-none">◎</span>;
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

interface SelectableRow {
  rowKey: string;
  kind: 'api' | 'cli';
  engineId: string;
  model: string;
  label: string;
  badge: string;
  isSelected: boolean;
  permissionMode?: CliPermissionMode;
}

interface RowGroup {
  header: string;
  rows: SelectableRow[];
}

export const RuntimeModelPicker: React.FC<RuntimeModelPickerProps> = ({
  anchorRef,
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
}) => {
  const [railEngine, setRailEngine] = useState<string>(() =>
    roundtableEnabled ? 'roundtable' : selection.kind === 'cli' ? `cli:${selection.engineId}` : 'api',
  );
  const [search, setSearch] = useState('');
  const [activeRowIdx, setActiveRowIdx] = useState(0);
  const [placement, setPlacement] = useState<{ openUp: boolean; listMaxH: number }>({
    openUp: false,
    listMaxH: 290,
  });

  const searchRef = useRef<HTMLInputElement>(null);
  const rowRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  // Auto-focus search input on mount & rail switch (Traycer UX)
  useEffect(() => {
    window.setTimeout(() => searchRef.current?.focus(), 20);
  }, [railEngine]);

  // Viewport-aware auto-flip & height clamping so Effort slider NEVER clips off-screen
  useLayoutEffect(() => {
    const compute = () => {
      const rect = anchorRef.current?.getBoundingClientRect();
      const vh = window.innerHeight || 900;
      if (!rect) return;
      const spaceBelow = vh - rect.bottom - 16;
      const spaceAbove = rect.top - 16;
      const chromeHeight = 122; // search header (~56px) + effort footer (~46px) + borders
      const openUp = spaceBelow < 340 && spaceAbove > spaceBelow;
      const avail = Math.max(240, (openUp ? spaceAbove : spaceBelow) - chromeHeight);
      setPlacement({
        openUp,
        listMaxH: Math.max(190, Math.min(340, Math.floor(avail))),
      });
    };
    compute();
    window.addEventListener('resize', compute);
    return () => window.removeEventListener('resize', compute);
  }, [anchorRef]);

  // Sort enabled CLI agents: host-detected first, uninstalled after
  const enabledCliAgents = useMemo(() => {
    const list = cliAgents.filter((a) => a.enabled);
    return [...list].sort((a, b) => Number(Boolean(b.detected)) - Number(Boolean(a.detected)));
  }, [cliAgents]);

  const detectedCliCount = useMemo(() => enabledCliAgents.filter((a) => a.detected).length, [enabledCliAgents]);

  const activeCliAgent = useMemo(() => {
    if (!railEngine.startsWith('cli:')) return null;
    const id = railEngine.slice(4);
    return enabledCliAgents.find((a) => a.id === id) || null;
  }, [railEngine, enabledCliAgents]);

  // Build grouped selectable rows for the currently active rail engine
  const groups: RowGroup[] = useMemo(() => {
    const q = search.trim().toLowerCase();

    if (railEngine === 'api') {
      const apiRows: SelectableRow[] = [];
      if (config) {
        const primaryLocal =
          config.chat.base_url.startsWith('http://127.0.0.1') || config.chat.base_url.startsWith('http://localhost');
        apiRows.push({
          rowKey: 'api:primary',
          kind: 'api',
          engineId: 'primary',
          model: config.chat.model,
          label: config.chat.model || '主对话模型',
          badge: `${Math.round((config.chat.context_window || 128000) / 1000)}k ctx · 主模型`,
          isSelected:
            !roundtableEnabled &&
            selection.kind === 'api' &&
            selection.engineId === 'primary' &&
            (selection.model === config.chat.model || !selection.model),
        });
        if (primaryLocal) {
          apiRows[0].badge = '本机零外发 · 主模型';
        }
        for (const mp of config.model_pool || []) {
          if (!mp.enabled) continue;
          apiRows.push({
            rowKey: `api:${mp.id}`,
            kind: 'api',
            engineId: mp.id,
            model: mp.model,
            label: mp.name,
            badge: mp.is_local
              ? `本机零外发 · ${mp.model}`
              : `${Math.round((mp.context_window || 128000) / 1000)}k ctx · ${mp.vendor}`,
            isSelected: !roundtableEnabled && selection.kind === 'api' && selection.engineId === mp.id,
          });
        }
      }
      const filtered = q
        ? apiRows.filter((r) => `${r.label} ${r.model} ${r.badge}`.toLowerCase().includes(q))
        : apiRows;
      const out: RowGroup[] = [];
      if (filtered.length > 0) {
        out.push({ header: 'PROBELAB NATIVE AGENT · API', rows: filtered });
      }
      if (q && !apiRows.some((r) => r.model.toLowerCase() === q)) {
        out.push({
          header: '自定义模型 ID',
          rows: [
            {
              rowKey: `api:custom:${search.trim()}`,
              kind: 'api',
              engineId: 'primary',
              model: search.trim(),
              label: `使用模型「${search.trim()}」`,
              badge: '临时覆盖',
              isSelected: false,
            },
          ],
        });
      }
      return out;
    }

    if (activeCliAgent) {
      const out: RowGroup[] = [];
      const rawGroups = activeCliAgent.model_groups && activeCliAgent.model_groups.length > 0
        ? activeCliAgent.model_groups
        : [
            {
              provider: activeCliAgent.name,
              models: [
                ...(activeCliAgent.default_model
                  ? [{ id: activeCliAgent.default_model, label: activeCliAgent.default_model, badge: '默认', is_default: true }]
                  : [{ id: '', label: `${activeCliAgent.name} 本机默认模型`, badge: '跟随本机', is_default: true }]),
                ...(activeCliAgent.models || [])
                  .filter((m) => m && m !== activeCliAgent.default_model)
                  .map((m) => ({ id: m, label: m, badge: activeCliAgent.model_hints?.[m] || '' })),
              ],
            },
          ];

      for (const grp of rawGroups) {
        const rows: SelectableRow[] = grp.models
          .filter((m) => !q || `${m.id} ${m.label} ${m.badge} ${grp.provider}`.toLowerCase().includes(q))
          .map((m) => ({
            rowKey: `cli:${activeCliAgent.id}:${grp.provider}:${m.id}`,
            kind: 'cli' as const,
            engineId: activeCliAgent.id,
            model: m.id,
            label: m.label || m.id || `${activeCliAgent.name} 默认模型`,
            badge: m.badge || '',
            permissionMode: activeCliAgent.permission_mode,
            isSelected:
              !roundtableEnabled &&
              selection.kind === 'cli' &&
              selection.engineId === activeCliAgent.id &&
              selection.model === m.id,
          }));
        if (rows.length > 0) {
          out.push({ header: grp.provider.toUpperCase(), rows });
        }
      }

      if (q && !out.some((g) => g.rows.some((r) => r.model.toLowerCase() === q))) {
        out.push({
          header: '自定义模型 ID',
          rows: [
            {
              rowKey: `cli:${activeCliAgent.id}:custom:${search.trim()}`,
              kind: 'cli',
              engineId: activeCliAgent.id,
              model: search.trim(),
              label: `在 ${activeCliAgent.name} 中指定「${search.trim()}」`,
              badge: '自定义',
              permissionMode: activeCliAgent.permission_mode,
              isSelected: false,
            },
          ],
        });
      }
      return out;
    }

    return [];
  }, [railEngine, config, activeCliAgent, search, selection, roundtableEnabled]);

  const flatRows = useMemo(() => groups.flatMap((g) => g.rows), [groups]);

  useEffect(() => {
    const selectedPos = flatRows.findIndex((r) => r.isSelected);
    setActiveRowIdx(selectedPos >= 0 ? selectedPos : 0);
  }, [railEngine, search]);

  const commitRow = (row: SelectableRow) => {
    onToggleRoundtable(false);
    onChangeSelection({
      ...selection,
      kind: row.kind,
      engineId: row.engineId,
      model: row.model,
      permissionMode: row.permissionMode ?? selection.permissionMode,
    });
    onClose();
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      onClose();
      return;
    }
    if (railEngine === 'roundtable' || flatRows.length === 0) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      const next = (activeRowIdx + 1) % flatRows.length;
      setActiveRowIdx(next);
      rowRefs.current[flatRows[next].rowKey]?.scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const next = (activeRowIdx - 1 + flatRows.length) % flatRows.length;
      setActiveRowIdx(next);
      rowRefs.current[flatRows[next].rowKey]?.scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'Home') {
      e.preventDefault();
      setActiveRowIdx(0);
      rowRefs.current[flatRows[0].rowKey]?.scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'End') {
      e.preventDefault();
      const last = flatRows.length - 1;
      setActiveRowIdx(last);
      rowRefs.current[flatRows[last].rowKey]?.scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const picked = flatRows[activeRowIdx];
      if (picked) commitRow(picked);
    }
  };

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

  const railTitle =
    railEngine === 'roundtable'
      ? '搜索可加入圆桌的模型或 CLI…'
      : activeCliAgent
        ? `Search ${activeCliAgent.name} models`
        : 'Search ProbeLab API models';

  // Status banner text matching Traycer's crisp "3 providers connected · Connected to ..." pill
  const statusPillText = useMemo(() => {
    if (railEngine === 'api') {
      const poolN = (config?.model_pool || []).filter((m) => m.enabled).length;
      return `${poolN + 1} 个 API 模型 · ${detectedCliCount} 个本机 CLI 就绪`;
    }
    if (!activeCliAgent) return '';
    if (!activeCliAgent.detected) return '未在 PATH 中检测到 · 点左下角齿轮配置';
    if (activeCliAgent.status_note) return activeCliAgent.status_note;
    return `本机就绪 ${activeCliAgent.version || ''} · ${activeCliAgent.has_api_key ? '独立密钥' : '本机登录/环境'}`;
  }, [railEngine, config, detectedCliCount, activeCliAgent]);

  return (
    <div
      role="dialog"
      aria-label="选择执行引擎与模型"
      onKeyDown={handleKeyDown}
      className={`dl-popover dl-pop-in absolute right-0 z-50 w-[396px] sm:w-[460px] max-w-[calc(100vw-28px)] rounded-[20px] overflow-hidden flex flex-col ${
        placement.openUp ? 'bottom-11' : 'top-11'
      }`}
    >
      {/* Top Search Bar (Traycer exact teal-framed search input) */}
      <div className="p-2.5 border-b shrink-0" style={{ borderColor: 'var(--dl-border)' }}>
        <div
          className="flex items-center gap-2 rounded-xl border-[1.5px] px-3 h-9 transition"
          style={{
            borderColor: 'var(--dl-accent-border)',
            backgroundColor: 'var(--dl-bg)',
          }}
        >
          <Search className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          <input
            ref={searchRef}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={railTitle}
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

      {/* Middle Split: Left Engine Icon Rail + Right Grouped Model List */}
      <div className="flex min-h-0" style={{ height: placement.listMaxH }}>
        {/* Left Vertical Engine Rail (Traycer ergonomics — crisp spacing, zero dot collision) */}
        <div
          className="w-[48px] shrink-0 border-r py-1.5 flex flex-col items-center justify-between select-none"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <div className="flex flex-col items-center gap-0.5 overflow-y-auto px-1 w-full">
            {/* ProbeLab Native Agent / API Engine */}
            <button
              type="button"
              onClick={() => {
                setRailEngine('api');
                setSearch('');
              }}
              title="ProbeLab 原生智能体 & API 模型池 (支持自主终端/工具调用)"
              className="relative h-8 w-8 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
              style={{
                backgroundColor: railEngine === 'api' ? 'var(--dl-accent-soft)' : 'transparent',
                color: railEngine === 'api' ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
              }}
            >
              <CliKindGlyph kind="api" />
              {selection.kind === 'api' && !roundtableEnabled && (
                <span
                  className="absolute left-0.5 top-1.5 bottom-1.5 w-[3px] rounded-full"
                  style={{ backgroundColor: 'var(--dl-accent)' }}
                />
              )}
            </button>

            <div className="w-5 border-t my-0.5 shrink-0" style={{ borderColor: 'var(--dl-border)' }} />

            {/* External CLI Harnesses */}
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
                  title={`${agent.name} · ${agent.detected ? `本机就绪 ${agent.version || ''}` : '未检测到安装'}`}
                  className="relative h-8 w-8 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
                  style={{
                    backgroundColor: active ? 'var(--dl-accent-soft)' : 'transparent',
                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    opacity: agent.detected ? 1 : 0.4,
                  }}
                >
                  <CliKindGlyph kind={agent.kind} />
                  {selectedNow && (
                    <span
                      className="absolute left-0.5 top-1.5 bottom-1.5 w-[3px] rounded-full"
                      style={{ backgroundColor: 'var(--dl-accent)' }}
                    />
                  )}
                </button>
              );
            })}

            <div className="w-5 border-t my-0.5 shrink-0" style={{ borderColor: 'var(--dl-border)' }} />

            {/* Multi-Model / Multi-Agent Roundtable Mode */}
            <button
              type="button"
              onClick={() => {
                setRailEngine('roundtable');
                setSearch('');
              }}
              title="多模型 / 多 CLI 智能体圆桌讨论"
              className="relative h-8 w-8 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
              style={{
                backgroundColor: railEngine === 'roundtable' || roundtableEnabled ? 'var(--dl-accent-soft)' : 'transparent',
                color: railEngine === 'roundtable' || roundtableEnabled ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
              }}
            >
              <Users className="h-4 w-4" />
              {roundtableEnabled && (
                <span
                  className="absolute left-0.5 top-1.5 bottom-1.5 w-[3px] rounded-full"
                  style={{ backgroundColor: 'var(--dl-accent)' }}
                />
              )}
            </button>
          </div>

          {/* Bottom Pinned Rail Utilities: Refresh & Settings */}
          <div className="flex flex-col items-center gap-1 pt-1.5 border-t w-full shrink-0" style={{ borderColor: 'var(--dl-border)' }}>
            <button
              type="button"
              onClick={onRefreshCli}
              disabled={refreshingCli}
              title="重新探测本机 CLI 与动态模型清单"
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
              title="配置模型池、CLI 路径与独立密钥"
              className="h-8 w-8 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <Settings className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Right Model List / Roundtable Selector (100% pure scrollable list, zero overflow clutter) */}
        <div className="flex-1 min-w-0 overflow-y-auto px-2.5 py-2 space-y-2.5">
          {railEngine === 'roundtable' ? (
            <div className="space-y-3 p-1">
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
                  <span>多模型 / 多 Agent 圆桌讨论</span>
                </label>
                <button
                  type="button"
                  onClick={onClose}
                  className="dl-btn-primary text-[12px] px-2.5 py-1 rounded-lg font-medium"
                >
                  完成
                </button>
              </div>

              <div className="space-y-1">
                <div className="px-1.5 text-[11px] font-semibold uppercase tracking-wider" style={{ color: 'var(--dl-text-muted)' }}>
                  API 模型
                </div>
                {[
                  ...(config ? [{ id: 'primary', label: `主模型 · ${config.chat.model}` }] : []),
                  ...(config?.model_pool || [])
                    .filter((m) => m.enabled)
                    .map((m) => ({ id: m.id, label: m.name })),
                ]
                  .filter((x) => !search.trim() || x.label.toLowerCase().includes(search.toLowerCase()))
                  .map((m) => {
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
                        <span className="truncate font-medium" style={{ color: 'var(--dl-text)' }}>
                          {m.label}
                        </span>
                        {picked && <Check className="h-4 w-4 shrink-0 text-teal-600 dark:text-teal-400" />}
                      </button>
                    );
                  })}
              </div>

              <div className="space-y-1">
                <div className="px-1.5 text-[11px] font-semibold uppercase tracking-wider" style={{ color: 'var(--dl-text-muted)' }}>
                  本机 CLI 智能体 ({detectedCliCount} 就绪)
                </div>
                {enabledCliAgents
                  .filter((a) => !search.trim() || `${a.name} ${a.kind}`.toLowerCase().includes(search.toLowerCase()))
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
                          opacity: a.detected ? 1 : 0.55,
                        }}
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <CliKindGlyph kind={a.kind} className="h-3.5 w-3.5 shrink-0" />
                          <span className="truncate font-medium" style={{ color: 'var(--dl-text)' }}>
                            {a.name}
                          </span>
                          <span
                            className="text-[11px] px-1.5 py-0.5 rounded-md shrink-0"
                            style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}
                          >
                            {a.detected ? a.version || 'CLI' : '未安装'}
                          </span>
                        </div>
                        {picked && <Check className="h-4 w-4 shrink-0 text-teal-600 dark:text-teal-400" />}
                      </button>
                    );
                  })}
              </div>

              <label className="inline-flex items-center gap-2 px-1.5 text-[12.5px] cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
                <input
                  type="checkbox"
                  checked={roundtableCritique}
                  onChange={(e) => onChangeRoundtableCritique(e.target.checked)}
                  style={{ accentColor: 'var(--dl-accent)' }}
                />
                <span>启用模型/Agent 间交叉质询</span>
              </label>
            </div>
          ) : (
            <>
              {/* Compact Provider Connection Banner (Traycer "3 providers connected..." style) */}
              <div className="px-1.5 pt-0.5 flex items-center justify-between gap-2 text-[12px]">
                <span
                  className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md truncate"
                  style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                  title={statusPillText}
                >
                  {activeCliAgent && (
                    <span
                      className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                        activeCliAgent.detected ? 'bg-emerald-500' : 'bg-amber-500'
                      }`}
                    />
                  )}
                  <span className="truncate">{statusPillText}</span>
                </span>
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onOpenSettings(railEngine.startsWith('cli:') ? 'cli' : 'pool');
                  }}
                  className="hover:underline shrink-0"
                  style={{ color: 'var(--dl-accent)' }}
                >
                  配置密钥
                </button>
              </div>

              {activeCliAgent && !activeCliAgent.detected && activeCliAgent.install_hint && (
                <div
                  className="mx-1.5 rounded-xl p-2.5 text-[12px] border"
                  style={{
                    backgroundColor: 'var(--dl-subtle)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text-secondary)',
                  }}
                >
                  安装命令：<code className="font-mono">{activeCliAgent.install_hint}</code>
                </div>
              )}

              {/* Grouped Model Lists */}
              {groups.map((grp) => (
                <div key={grp.header} className="space-y-0.5">
                  <div
                    className="px-2 pt-1 pb-0.5 text-[11px] font-semibold uppercase tracking-wider"
                    style={{ color: 'var(--dl-text-muted)' }}
                  >
                    {grp.header}
                  </div>
                  {grp.rows.map((row) => {
                    const flatIdx = flatRows.indexOf(row);
                    const isFocused = flatIdx === activeRowIdx;
                    return (
                      <button
                        key={row.rowKey}
                        ref={(el) => {
                          rowRefs.current[row.rowKey] = el;
                        }}
                        type="button"
                        onMouseEnter={() => setActiveRowIdx(flatIdx)}
                        onClick={() => commitRow(row)}
                        className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left transition"
                        style={{
                          backgroundColor: row.isSelected
                            ? 'var(--dl-subtle)'
                            : isFocused
                              ? 'var(--dl-hover)'
                              : 'transparent',
                        }}
                      >
                        <span className="text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                          {row.label}
                        </span>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {row.badge && (
                            <span
                              className="text-[11.5px] px-2 py-0.5 rounded-md whitespace-nowrap"
                              style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}
                            >
                              {row.badge}
                            </span>
                          )}
                          {row.isSelected && <Check className="h-4 w-4 text-teal-600 dark:text-teal-400 shrink-0" />}
                        </div>
                      </button>
                    );
                  })}
                </div>
              ))}

              {groups.length === 0 && (
                <div className="py-10 text-center text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                  未找到匹配「{search}」的模型
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Bottom Gradient Effort / Reasoning Slider (always visible, never clipped!) */}
      <div
        className="px-3.5 py-2.5 border-t flex items-center gap-3 select-none shrink-0"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
      >
        <div className="relative flex-1 h-4 flex items-center">
          <div
            className="w-full h-3 rounded-full relative overflow-hidden"
            style={{
              background: 'linear-gradient(90deg, #1b6b68 0%, #4b7fb9 48%, #9b7fe6 100%)',
            }}
          >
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
