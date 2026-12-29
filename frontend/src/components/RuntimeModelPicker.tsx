import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, Loader2, RefreshCw, Search, Settings, Users } from 'lucide-react';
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
  preferredSide?: 'bottom' | 'top';
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  refreshingCli: boolean;
  onRefreshCli: () => void;
  selection: ActiveRuntimeSelection;
  onChangeSelection: (next: ActiveRuntimeSelection) => void;
  onClose: () => void;
  onOpenSettings: (tab: 'chat' | 'pool' | 'cli' | 'privacy') => void;
  roundtableEnabled: boolean;
  onToggleRoundtable: (enabled: boolean) => void;
  roundtableParticipants: string[];
  onChangeRoundtableParticipants: (ids: string[]) => void;
  roundtableCritique: boolean;
  onChangeRoundtableCritique: (v: boolean) => void;
}

const EFFORT_STOPS: { id: ReasoningEffort; label: string; tip: string }[] = [
  { id: 'low', label: '低', tip: '快速响应，适合简单查询与格式转换' },
  { id: 'medium', label: '中', tip: '平衡速度与推理质量，适合常规科研对话' },
  { id: 'high', label: '高', tip: '深入推演与交叉核验，适合复杂实验分析' },
  { id: 'max', label: '极高', tip: '最大推理预算，适合疑难推导与严格复核' },
];

/**
 * Uniform SVG brand emblems for execution runtimes.
 */
export const CliKindGlyph: React.FC<{ kind: CliAgentKind | 'api'; className?: string }> = ({
  kind,
  className = 'h-[17px] w-[17px]',
}) => {
  if (kind === 'codex') {
    return (
      <svg viewBox="0 0 24 24" fill="currentColor" fillRule="evenodd" className={className} aria-hidden="true">
        <path
          clipRule="evenodd"
          d="M8.086.457a6.105 6.105 0 013.046-.415c1.333.153 2.521.72 3.564 1.7a.117.117 0 00.107.029c1.408-.346 2.762-.224 4.061.366l.063.03.154.076c1.357.703 2.33 1.77 2.918 3.198.278.679.418 1.388.421 2.126a5.655 5.655 0 01-.18 1.631.167.167 0 00.04.155 5.982 5.982 0 011.578 2.891c.385 1.901-.01 3.615-1.183 5.14l-.182.22a6.063 6.063 0 01-2.934 1.851.162.162 0 00-.108.102c-.255.736-.511 1.364-.987 1.992-1.199 1.582-2.962 2.462-4.948 2.451-1.583-.008-2.986-.587-4.21-1.736a.145.145 0 00-.14-.032c-.518.167-1.04.191-1.604.185a5.924 5.924 0 01-2.595-.622 6.058 6.058 0 01-2.146-1.781c-.203-.269-.404-.522-.551-.821a7.74 7.74 0 01-.495-1.283 6.11 6.11 0 01-.017-3.064.166.166 0 00.008-.074.115.115 0 00-.037-.064 5.958 5.958 0 01-1.38-2.202 5.196 5.196 0 01-.333-1.589 6.915 6.915 0 01.188-2.132c.45-1.484 1.309-2.648 2.577-3.493.282-.188.55-.334.802-.438.286-.12.573-.22.861-.304a.129.129 0 00.087-.087A6.016 6.016 0 015.635 2.31C6.315 1.464 7.132.846 8.086.457zm-.804 7.85a.848.848 0 00-1.473.842l1.694 2.965-1.688 2.848a.849.849 0 001.46.864l1.94-3.272a.849.849 0 00.007-.854l-1.94-3.393zm5.446 6.24a.849.849 0 000 1.695h4.848a.849.849 0 000-1.696h-4.848z"
        />
      </svg>
    );
  }
  if (kind === 'claude') {
    return (
      <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
        <path
          fill="#D97757"
          fillRule="nonzero"
          d="M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 01-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z"
        />
      </svg>
    );
  }
  if (kind === 'opencode') {
    return (
      <svg viewBox="0 0 24 24" fill="currentColor" fillRule="evenodd" className={className} aria-hidden="true">
        <path d="M16 6H8v12h8V6zm4 16H4V2h16v20z" />
      </svg>
    );
  }
  if (kind === 'pi') {
    return (
      <svg viewBox="0 0 800 800" fill="none" className={className} aria-hidden="true">
        <rect width="800" height="800" rx="140" fill="currentColor" />
        <path
          fill="var(--dl-card, #ffffff)"
          fillRule="evenodd"
          d="M165.29 165.29H517.36V400H400V517.36H282.65V634.72H165.29ZM282.65 282.65V400H400V282.65Z"
        />
        <path fill="var(--dl-card, #ffffff)" d="M517.36 400H634.72V634.72H517.36Z" />
      </svg>
    );
  }
  if (kind === 'agy') {
    return (
      <svg viewBox="0 0 24 24" fill="currentColor" fillRule="evenodd" className={className} aria-hidden="true">
        <path d="M21.2 21.4c1.2.9 2.9.25 1.3-1.35C17.4 14.95 18.4 1.5 12 1.5 5.6 1.5 6.6 14.95 1.5 20.05c-1.6 1.6.1 2.25 1.3 1.35 4.7-3.2 4.4-8.8 9.2-8.8 4.8 0 4.5 5.6 9.2 8.8z" />
      </svg>
    );
  }
  if (kind === 'gemini') {
    return (
      <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
        <path d="M12 1.5C12.8 7.2 16.8 11.2 22.5 12c-5.7.8-9.7 4.8-10.5 10.5C11.2 16.8 7.2 12.8 1.5 12 7.2 11.2 11.2 7.2 12 1.5z" />
      </svg>
    );
  }
  if (kind === 'api') {
    return (
      <svg viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
        <path
          d="M12 2.5L20.2 7.25V16.75L12 21.5L3.8 16.75V7.25L12 2.5Z"
          stroke="currentColor"
          strokeWidth="2.1"
          strokeLinejoin="round"
        />
        <circle cx="12" cy="12" r="2.75" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
      <rect x="2.5" y="4" width="19" height="16" rx="3.5" stroke="currentColor" strokeWidth="2" />
      <path d="M7.5 9.5L10.5 12L7.5 14.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M13 14.5H16.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
};

/**
 * Clean, restrained segmented control for reasoning effort (低 / 中 / 高 / 极高).
 */
const ReasoningEffortControl: React.FC<{
  value: ReasoningEffort;
  onChange: (next: ReasoningEffort) => void;
}> = ({ value, onChange }) => {
  const activeStop = EFFORT_STOPS.find((s) => s.id === value) || EFFORT_STOPS[2];

  return (
    <div
      className="flex shrink-0 items-center justify-between gap-3 border-t px-3 py-2.5 select-none"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
    >
      <div className="min-w-0">
        <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
          推理强度
        </span>
      </div>
      <div
        role="radiogroup"
        aria-label="推理强度"
        className="inline-flex items-center rounded-lg border p-0.5 gap-0.5"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
      >
        {EFFORT_STOPS.map((stop) => {
          const active = stop.id === value;
          return (
            <button
              key={stop.id}
              type="button"
              role="radio"
              aria-checked={active}
              title={stop.tip}
              onClick={() => onChange(stop.id)}
              className="dl-interactive px-2.5 py-1 rounded-md text-[12px] font-medium whitespace-nowrap"
              style={{
                backgroundColor: active ? 'var(--dl-accent)' : 'transparent',
                color: active ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
              }}
            >
              {stop.label}
            </button>
          );
        })}
      </div>
      <span
        className="hidden sm:inline text-[11.5px] truncate max-w-[140px]"
        style={{ color: 'var(--dl-text-muted)' }}
        title={activeStop.tip}
      >
        {activeStop.tip.split('，')[0]}
      </span>
    </div>
  );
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
  preferredSide = 'bottom',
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
  const initialRail = roundtableEnabled
    ? 'roundtable'
    : selection.kind === 'cli'
      ? `cli:${selection.engineId}`
      : 'api';

  const [railEngine, setRailEngine] = useState<string>(initialRail);
  const [search, setSearch] = useState('');
  const [activeRowIdx, setActiveRowIdx] = useState(0);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const rowRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  const [coords, setCoords] = useState<{
    side: 'bottom' | 'top';
    top?: number;
    bottom?: number;
    left: number;
    width: number;
    maxHeight: number;
    ready: boolean;
  }>({
    side: preferredSide,
    left: 12,
    width: 460,
    maxHeight: 388,
    ready: false,
  });

  const computePosition = useCallback(() => {
    const anchor = anchorRef.current;
    if (!anchor) return;
    const rect = anchor.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const sideOffset = 8;
    const collisionPad = 12;

    const width = Math.min(Math.round(vw * 0.9), 468);
    const spaceBelow = Math.max(0, vh - rect.bottom - sideOffset - collisionPad);
    const rawSpaceAbove = Math.max(0, rect.top - sideOffset - collisionPad);

    // Avoid covering the home hero heading when opening upward on centered empty stage
    const heroEl = document.querySelector<HTMLElement>('[data-testid="home-hero-heading"]');
    const heroRect = heroEl ? heroEl.getBoundingClientRect() : null;
    const safeSpaceAbove =
      heroRect && heroRect.height > 0 && heroRect.bottom < rect.top
        ? Math.max(0, rect.top - sideOffset - Math.max(collisionPad, heroRect.bottom + 12))
        : rawSpaceAbove;

    let side: 'bottom' | 'top' = preferredSide;
    if (side === 'top') {
      if (safeSpaceAbove < 280 && spaceBelow > safeSpaceAbove) {
        side = 'bottom';
      }
    } else {
      if (spaceBelow < 260 && safeSpaceAbove > spaceBelow) {
        side = 'top';
      }
    }

    const availableHeight = side === 'bottom' ? spaceBelow : safeSpaceAbove;
    const maxHeight = Math.max(220, Math.min(424, Math.floor(availableHeight)));

    // Keep popover safely anchored without going offscreen
    const idealLeft = rect.right - width;
    const left = Math.max(collisionPad, Math.min(idealLeft, vw - width - collisionPad));

    if (side === 'bottom') {
      setCoords({
        side: 'bottom',
        top: Math.round(rect.bottom + sideOffset),
        bottom: undefined,
        left: Math.round(left),
        width,
        maxHeight,
        ready: true,
      });
    } else {
      setCoords({
        side: 'top',
        top: undefined,
        bottom: Math.round(vh - rect.top + sideOffset),
        left: Math.round(left),
        width,
        maxHeight,
        ready: true,
      });
    }
  }, [anchorRef, preferredSide]);

  useLayoutEffect(() => {
    computePosition();
    const onViewportChange = () => computePosition();
    window.addEventListener('resize', onViewportChange);
    window.addEventListener('scroll', onViewportChange, true);
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(onViewportChange) : null;
    if (ro) {
      if (anchorRef.current) ro.observe(anchorRef.current);
      ro.observe(document.documentElement);
    }
    return () => {
      window.removeEventListener('resize', onViewportChange);
      window.removeEventListener('scroll', onViewportChange, true);
      ro?.disconnect();
    };
  }, [computePosition, anchorRef]);

  useEffect(() => {
    const id = window.requestAnimationFrame(() => searchRef.current?.focus());
    return () => window.cancelAnimationFrame(id);
  }, [railEngine]);

  const enabledCliAgents = useMemo(
    () =>
      [...cliAgents]
        .filter((a) => a.enabled)
        .sort((a, b) => Number(b.detected) - Number(a.detected)),
    [cliAgents],
  );
  const detectedCliCount = useMemo(
    () => enabledCliAgents.filter((a) => a.detected).length,
    [enabledCliAgents],
  );

  const activeCliAgent = useMemo(
    () =>
      railEngine.startsWith('cli:')
        ? enabledCliAgents.find((a) => `cli:${a.id}` === railEngine) || null
        : null,
    [railEngine, enabledCliAgents],
  );

  const groups: RowGroup[] = useMemo(() => {
    if (railEngine === 'roundtable') return [];
    const q = search.trim().toLowerCase();

    if (railEngine === 'api') {
      const apiRows: SelectableRow[] = [];
      if (config) {
        const primaryLocal =
          /^(https?:\/\/)?(127\.0\.0\.1|localhost|\[::1\])/i.test(config.chat.base_url || '');
        apiRows.push({
          rowKey: 'api:primary',
          kind: 'api',
          engineId: 'primary',
          model: config.chat.model,
          label: config.chat.model || '未配置默认模型',
          badge: primaryLocal
            ? '本机零外发 · 主模型'
            : config.chat.has_api_key
              ? `${Math.round((config.chat.context_window || 128000) / 1000)}k · 主模型`
              : '未配置密钥',
          isSelected: !roundtableEnabled && selection.kind === 'api' && selection.engineId === 'primary',
        });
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
              : `${Math.round((mp.context_window || 128000) / 1000)}k · ${mp.vendor}`,
            isSelected: !roundtableEnabled && selection.kind === 'api' && selection.engineId === mp.id,
          });
        }
      }
      const filtered = q
        ? apiRows.filter((r) => `${r.label} ${r.model} ${r.badge}`.toLowerCase().includes(q))
        : apiRows;
      const out: RowGroup[] = [];
      if (filtered.length > 0) {
        out.push({ header: '内置 API 模型池', rows: filtered });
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
      const rawGroups =
        activeCliAgent.model_groups && activeCliAgent.model_groups.length > 0
          ? activeCliAgent.model_groups
          : [
              {
                provider: activeCliAgent.name,
                models: [
                  ...(activeCliAgent.default_model
                    ? [
                        {
                          id: activeCliAgent.default_model,
                          label: activeCliAgent.default_model,
                          badge: '默认',
                          is_default: true,
                        },
                      ]
                    : [
                        {
                          id: '',
                          label: `${activeCliAgent.name} 本机默认模型`,
                          badge: '跟随本机',
                          is_default: true,
                        },
                      ]),
                  ...(activeCliAgent.models || [])
                    .filter((m) => m && m !== activeCliAgent.default_model)
                    .map((m) => ({
                      id: m,
                      label: m,
                      badge: activeCliAgent.model_hints?.[m] || '',
                    })),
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
          out.push({ header: grp.provider, rows });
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
      if (search.trim()) {
        setSearch('');
      } else {
        onClose();
      }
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

  const toggleParticipant = (pid: string) => {
    onChangeRoundtableParticipants(
      roundtableParticipants.includes(pid)
        ? roundtableParticipants.filter((x) => x !== pid)
        : [...roundtableParticipants, pid],
    );
  };

  const searchPlaceholder =
    railEngine === 'roundtable'
      ? '搜索可加入圆桌的模型或 CLI…'
      : activeCliAgent
        ? `搜索 ${activeCliAgent.name} 模型…`
        : '搜索 API 模型…';

  const statusInfo = useMemo(() => {
    if (railEngine === 'api') {
      const poolN = (config?.model_pool || []).filter((m) => m.enabled).length;
      return {
        pill: `${poolN + 1} 个 API 模型`,
        detail: `${detectedCliCount} 个本机 CLI 已就绪`,
        ok: true,
      };
    }
    if (!activeCliAgent) return { pill: '', detail: '', ok: false };
    if (!activeCliAgent.detected) {
      return {
        pill: '未安装',
        detail: '点击左下角设置图标配置路径或密钥',
        ok: false,
      };
    }
    if (activeCliAgent.status_note && activeCliAgent.status_note.includes('·')) {
      const [first, ...rest] = activeCliAgent.status_note.split('·');
      return {
        pill: first.trim(),
        detail: rest.join('·').trim(),
        ok: true,
      };
    }
    return {
      pill: activeCliAgent.version ? `本机就绪 ${activeCliAgent.version}` : '本机就绪',
      detail: activeCliAgent.status_note || (activeCliAgent.has_api_key ? '独立密钥' : '本机环境'),
      ok: true,
    };
  }, [railEngine, config, detectedCliCount, activeCliAgent]);

  const dialogNode = (
    <div
      role="dialog"
      aria-label="选择执行引擎与模型"
      data-dl-popover-anchor="true"
      data-side={coords.side}
      onKeyDown={handleKeyDown}
      style={{
        position: 'fixed',
        top: coords.top,
        bottom: coords.bottom,
        left: coords.left,
        width: coords.width,
        maxHeight: coords.maxHeight,
        zIndex: 60,
        opacity: coords.ready ? 1 : 0,
      }}
      className="dl-popover dl-pop-in rounded-xl overflow-hidden flex flex-col"
    >
      {/* Search Bar */}
      <div className="p-2 border-b shrink-0" style={{ borderColor: 'var(--dl-border-soft)' }}>
        <div
          className="flex items-center gap-2 rounded-lg border px-2.5 h-8 transition focus-within:border-[var(--dl-border-strong)]"
          style={{
            borderColor: 'var(--dl-border)',
            backgroundColor: 'var(--dl-bg)',
          }}
        >
          <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          <input
            ref={searchRef}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={searchPlaceholder}
            className="dl-input-bare flex-1 bg-transparent text-[13px] outline-none placeholder:text-[var(--dl-text-muted)]"
            style={{ color: 'var(--dl-text)' }}
          />
          {search && (
            <button
              type="button"
              onClick={() => setSearch('')}
              className="text-[11.5px] px-1.5 py-0.5 rounded hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              清空
            </button>
          )}
        </div>
      </div>

      {/* Left Engine Icon Rail + Right Model List */}
      <div className="flex flex-1 min-h-0 overflow-hidden">
        <div
          className="w-[46px] shrink-0 border-r py-1 flex flex-col items-center justify-between select-none"
          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <div className="flex flex-col items-center gap-0.5 overflow-y-auto no-scrollbar px-1 w-full">
            <button
              type="button"
              onClick={() => {
                setRailEngine('api');
                setSearch('');
              }}
              title="内置智能体与 API 模型池"
              className="h-7 w-7 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
              style={{
                backgroundColor: railEngine === 'api' ? 'var(--dl-accent-soft)' : 'transparent',
                color: railEngine === 'api' ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                boxShadow: railEngine === 'api' ? 'inset 0 0 0 1px var(--dl-accent-border)' : undefined,
              }}
            >
              <CliKindGlyph kind="api" className="h-[16px] w-[16px]" />
            </button>

            <div className="w-5 border-t my-0.5 shrink-0" style={{ borderColor: 'var(--dl-border-soft)' }} />

            {enabledCliAgents.map((agent) => {
              const key = `cli:${agent.id}`;
              const active = railEngine === key;
              return (
                <button
                  key={agent.id}
                  type="button"
                  onClick={() => {
                    setRailEngine(key);
                    setSearch('');
                  }}
                  title={`${agent.name} · ${agent.detected ? `本机就绪 ${agent.version || ''}` : '未检测到安装'}`}
                  className="h-7 w-7 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
                  style={{
                    backgroundColor: active ? 'var(--dl-accent-soft)' : 'transparent',
                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    boxShadow: active ? 'inset 0 0 0 1px var(--dl-accent-border)' : undefined,
                    opacity: agent.detected ? 1 : 0.38,
                  }}
                >
                  <CliKindGlyph kind={agent.kind} className="h-[16px] w-[16px]" />
                </button>
              );
            })}

            <div className="w-5 border-t my-0.5 shrink-0" style={{ borderColor: 'var(--dl-border-soft)' }} />

            <button
              type="button"
              onClick={() => {
                setRailEngine('roundtable');
                setSearch('');
              }}
              title="多模型 / 多智能体圆桌讨论"
              className="h-7 w-7 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
              style={{
                backgroundColor:
                  railEngine === 'roundtable' || roundtableEnabled ? 'var(--dl-accent-soft)' : 'transparent',
                color:
                  railEngine === 'roundtable' || roundtableEnabled ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                boxShadow:
                  railEngine === 'roundtable' || roundtableEnabled
                    ? 'inset 0 0 0 1px var(--dl-accent-border)'
                    : undefined,
              }}
            >
              <Users className="h-[15px] w-[15px]" />
            </button>
          </div>

          <div
            className="flex flex-col items-center gap-1 pt-1.5 border-t w-full px-1 shrink-0"
            style={{ borderColor: 'var(--dl-border)' }}
          >
            <button
              type="button"
              onClick={onRefreshCli}
              disabled={refreshingCli}
              title="重新探测本机 CLI 与模型清单"
              className="h-7 w-7 rounded-md flex items-center justify-center transition hover:bg-[var(--dl-hover)] disabled:opacity-50"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              {refreshingCli ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
            </button>
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenSettings(railEngine === 'api' ? 'pool' : 'cli');
              }}
              title="配置模型池、CLI 路径与独立密钥"
              className="h-7 w-7 rounded-md flex items-center justify-center transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <Settings className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Model List */}
        <div
          role="listbox"
          className="flex-1 min-w-0 overflow-y-auto px-2.5 py-2 space-y-1.5"
          style={{ backgroundColor: 'var(--dl-card)' }}
        >
          {railEngine === 'roundtable' ? (
            <div className="space-y-3 py-0.5">
              <div className="flex items-center justify-between gap-2 px-1">
                <div>
                  <div className="text-[13px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    多模型 / 多智能体圆桌
                  </div>
                  <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    组合 API 模型与本机 CLI 并行交叉评审
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => onToggleRoundtable(!roundtableEnabled)}
                  className="px-2.5 py-1 rounded-md text-[12px] font-medium border transition shrink-0"
                  style={{
                    backgroundColor: roundtableEnabled ? 'var(--dl-accent)' : 'var(--dl-subtle)',
                    borderColor: roundtableEnabled ? 'var(--dl-accent)' : 'var(--dl-border)',
                    color: roundtableEnabled ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                  }}
                >
                  {roundtableEnabled ? '已开启' : '启用'}
                </button>
              </div>

              <div className="space-y-1">
                <div className="px-1.5 text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                  API 模型池
                </div>
                {config && (
                  <button
                    type="button"
                    onClick={() => toggleParticipant('primary')}
                    className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)] transition"
                    style={{
                      backgroundColor: roundtableParticipants.includes('primary') ? 'var(--dl-subtle)' : undefined,
                    }}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <CliKindGlyph kind="api" className="h-3.5 w-3.5 shrink-0" />
                      <span className="text-[13px] truncate" style={{ color: 'var(--dl-text)' }}>
                        默认主模型 ({config.chat.model})
                      </span>
                    </div>
                    {roundtableParticipants.includes('primary') && (
                      <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                    )}
                  </button>
                )}
                {(config?.model_pool || [])
                  .filter((m) => m.enabled)
                  .map((m) => {
                    const checked = roundtableParticipants.includes(m.id);
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => toggleParticipant(m.id)}
                        className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)] transition"
                        style={{ backgroundColor: checked ? 'var(--dl-subtle)' : undefined }}
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <CliKindGlyph kind="api" className="h-3.5 w-3.5 shrink-0" />
                          <span className="text-[13px] truncate" style={{ color: 'var(--dl-text)' }}>
                            {m.name}
                          </span>
                          <span className="text-[11.5px] font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                            {m.model}
                          </span>
                        </div>
                        {checked && <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                      </button>
                    );
                  })}
              </div>

              <div className="space-y-1">
                <div className="px-1.5 text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                  本机 CLI 工具
                </div>
                {enabledCliAgents.map((agent) => {
                  const pid = `cli:${agent.id}`;
                  const checked = roundtableParticipants.includes(pid);
                  return (
                    <button
                      key={agent.id}
                      type="button"
                      disabled={!agent.detected}
                      onClick={() => toggleParticipant(pid)}
                      className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)] transition disabled:opacity-40"
                      style={{ backgroundColor: checked ? 'var(--dl-subtle)' : undefined }}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <CliKindGlyph kind={agent.kind} className="h-4 w-4 shrink-0" />
                        <span className="text-[13px] truncate" style={{ color: 'var(--dl-text)' }}>
                          {agent.name}
                        </span>
                        <span className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                          {agent.detected ? agent.default_model || '本机默认' : '未安装'}
                        </span>
                      </div>
                      {checked && <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                    </button>
                  );
                })}
              </div>

              <div
                className="flex items-center justify-between px-2 pt-2 border-t text-[12px]"
                style={{ borderColor: 'var(--dl-border)' }}
              >
                <label className="inline-flex items-center gap-1.5 cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
                  <input
                    type="checkbox"
                    checked={roundtableCritique}
                    onChange={(e) => onChangeRoundtableCritique(e.target.checked)}
                    style={{ accentColor: 'var(--dl-accent)' }}
                  />
                  启用第二轮交叉质询
                </label>
                <button
                  type="button"
                  onClick={() => {
                    onToggleRoundtable(true);
                    onClose();
                  }}
                  className="dl-btn-primary px-2.5 py-1 rounded-md font-medium"
                >
                  应用圆桌
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between gap-2 px-1 pb-1">
                <div className="flex items-center gap-1.5 min-w-0">
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-[5px] px-1.5 py-0.5 text-[11.5px] font-medium shrink-0 dl-tabular ${
                      statusInfo.ok ? 'dl-pill-quiet' : 'border dl-status-warn'
                    }`}
                  >
                    {statusInfo.ok && (
                      <span
                        aria-hidden="true"
                        className="h-1.5 w-1.5 rounded-full shrink-0"
                        style={{ backgroundColor: 'var(--dl-status-ok)' }}
                      />
                    )}
                    <span>{statusInfo.pill}</span>
                  </span>
                  {statusInfo.detail && (
                    <span className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                      {statusInfo.detail}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onOpenSettings(railEngine === 'api' ? 'pool' : 'cli');
                  }}
                  className="text-[11.5px] hover:underline shrink-0"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  配置
                </button>
              </div>

              {groups.map((group) => (
                <div key={group.header} className="space-y-0.5 pb-1">
                  <div
                    className="px-2 pt-1 pb-0.5 text-[11.5px] font-medium"
                    style={{ color: 'var(--dl-text-muted)' }}
                  >
                    {group.header}
                  </div>
                  {group.rows.map((row) => {
                    const flatIdx = flatRows.findIndex((x) => x.rowKey === row.rowKey);
                    const isFocused = flatIdx === activeRowIdx;
                    return (
                      <button
                        key={row.rowKey}
                        ref={(el) => {
                          rowRefs.current[row.rowKey] = el;
                        }}
                        type="button"
                        role="option"
                        aria-selected={row.isSelected}
                        onMouseEnter={() => {
                          if (flatIdx >= 0) setActiveRowIdx(flatIdx);
                        }}
                        onClick={() => commitRow(row)}
                        className="w-full flex items-center justify-between gap-2.5 px-2.5 py-1.5 rounded-lg text-left transition-colors"
                        style={{
                          backgroundColor: row.isSelected || isFocused ? 'var(--dl-subtle)' : 'transparent',
                        }}
                      >
                        <span className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                          {row.label}
                        </span>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {row.badge && (
                            <span
                              className="dl-pill-quiet text-[11.5px] font-mono px-1.5 py-0.5 rounded-[5px] dl-tabular"
                              style={{
                                backgroundColor: row.isSelected || isFocused ? 'var(--dl-card)' : undefined,
                                color: 'var(--dl-text-muted)',
                              }}
                            >
                              {row.badge}
                            </span>
                          )}
                          {row.isSelected && (
                            <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                          )}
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

      {/* Reasoning Effort Segmented Control */}
      <ReasoningEffortControl
        value={selection.effort}
        onChange={(next) => onChangeSelection({ ...selection, effort: next })}
      />
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(dialogNode, document.body) : dialogNode;
};
