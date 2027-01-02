import React, { useEffect, useRef, useState } from 'react';
import {
  Archive,
  BarChart3,
  Check,
  ChevronDown,
  ChevronRight,
  FolderOpen,
  FolderPlus,
  Gem,
  Loader2,
  Minimize2,
  Monitor,
  MoreHorizontal,
  RefreshCw,
  Search,
  Settings,
  Table2,
} from 'lucide-react';
import { api } from '../api';
import {
  getConversationUsageSummary,
  getProjectBudget,
  probeR8Capabilities,
  updateProjectBudget,
} from '../apiR8Platform';
import { exportProjectArchive, getDesktopBridge } from '../apiCommercial';
import { THREE_THEME_OPTIONS } from '../theme';
import type {
  ContextUsageInfo,
  PaperThemePresetId,
  SidebarTreeMode,
} from '../types';
import type {
  ConversationUsageSummary,
  ProjectBudget,
  TokenCostBucket,
} from '../types/r8Platform';

export interface SidebarBottomDockProps {
  activeProjectId: string;
  activeProjectName: string;
  activeConvId: string | null;
  messageCount: number;
  sidebarTreeMode: SidebarTreeMode;
  onSidebarTreeModeChange: (mode: SidebarTreeMode) => void;
  activeThemeId: PaperThemePresetId;
  onSelectThemePreset: (preset: PaperThemePresetId) => void;
  disabled?: boolean;
  onOpenSettings: () => void;
  onOpenCommand: () => void;
  onCreateProject: () => void;
  onOpenLibraryMatrix: () => void;
  onOpenPaperFigures: () => void;
  onOpenCrystals?: () => void;
  onCompactContext?: () => void;
  onShowToast: (msg: string, variant?: 'info' | 'success' | 'warning' | 'error') => void;
}

type DockMenuKind = null | 'more' | 'context' | 'theme';

const SIDEBAR_MODE_ITEMS: Array<{
  id: SidebarTreeMode;
  label: string;
}> = [
  { id: 'compact', label: '简洁' },
  { id: 'project', label: '项目' },
  { id: 'stage', label: '阶段' },
  { id: 'category', label: '分类' },
];

export const SidebarBottomDock: React.FC<SidebarBottomDockProps> = ({
  activeProjectId,
  activeProjectName,
  activeConvId,
  messageCount,
  sidebarTreeMode,
  onSidebarTreeModeChange,
  activeThemeId,
  onSelectThemePreset,
  disabled = false,
  onOpenSettings,
  onOpenCommand,
  onCreateProject,
  onOpenLibraryMatrix,
  onOpenPaperFigures,
  onOpenCrystals,
  onCompactContext,
  onShowToast,
}) => {
  const [openMenu, setOpenMenu] = useState<DockMenuKind>(null);
  const [crystalHover, setCrystalHover] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [ctxInfo, setCtxInfo] = useState<ContextUsageInfo | null>(null);
  const [ctxError, setCtxError] = useState(false);
  const [usageSummary, setUsageSummary] = useState<ConversationUsageSummary | null>(null);
  const [usageLedgerReady, setUsageLedgerReady] = useState<boolean>(false);
  const [budgetOpen, setBudgetOpen] = useState(false);
  const [projectBudget, setProjectBudget] = useState<ProjectBudget | null>(null);
  const [budgetLoading, setBudgetLoading] = useState(false);
  const [budgetSaving, setBudgetSaving] = useState(false);
  const [budgetSoftDraft, setBudgetSoftDraft] = useState('');
  const [budgetHardDraft, setBudgetHardDraft] = useState('');
  const [budgetError, setBudgetError] = useState('');
  const rootRef = useRef<HTMLDivElement>(null);

  const effectiveProjectId =
    activeProjectId && activeProjectId !== 'all' ? activeProjectId : 'default';

  const shortcutModLabel =
    typeof navigator !== 'undefined' && /mac|iphone|ipad|ipod/i.test(navigator.platform || navigator.userAgent || '')
      ? '⌘K'
      : 'Ctrl+K';

  const formatUsdEstimate = (cost: number | null) => {
    if (cost === null || !Number.isFinite(cost)) return '未知单价';
    return `$${cost < 0.01 ? cost.toFixed(4) : cost.toFixed(3)}`;
  };

  const renderLedgerBucket = (label: string, bucket: TokenCostBucket) => {
    const measurementLabel =
      bucket.measurement === 'provider_reported'
        ? '服务商实测'
        : bucket.measurement === 'estimated'
          ? '估算值'
          : bucket.measurement === 'mixed'
            ? '实测+估算混合'
            : '暂无记录';
    return (
      <div
        className="rounded-lg border px-2 py-1.5 space-y-1 text-[11.5px]"
        style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
      >
        <div className="flex items-center justify-between gap-2">
          <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
            {label}
          </span>
          <span style={{ color: 'var(--dl-text-muted)' }}>{measurementLabel}</span>
        </div>
        <div className="space-y-0.5 font-mono dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
          <div className="flex justify-between gap-2">
            <span>实测 Token</span>
            <span>{bucket.provider_tokens.toLocaleString()}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span>估算 Token</span>
            <span>{bucket.estimated_tokens.toLocaleString()}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span>估算费用</span>
            <span className="text-right">
              {bucket.estimated_cost_usd !== null
                ? `${formatUsdEstimate(bucket.estimated_cost_usd)}`
                : '未知单价'}
              {bucket.unknown_price_calls > 0 ? `（${bucket.unknown_price_calls}次未定价）` : ''}
            </span>
          </div>
        </div>
      </div>
    );
  };

  useEffect(() => {
    if (!openMenu) return;
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpenMenu(null);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpenMenu(null);
    };
    window.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [openMenu]);

  useEffect(() => {
    setProjectBudget(null);
    setBudgetError('');
    setBudgetSoftDraft('');
    setBudgetHardDraft('');
  }, [effectiveProjectId]);

  useEffect(() => {
    if (openMenu !== 'context' || !usageLedgerReady) return;
    let cancelled = false;
    setBudgetLoading(true);
    setBudgetError('');
    void getProjectBudget(effectiveProjectId)
      .then((res) => {
        if (cancelled) return;
        setProjectBudget(res);
        if (res.available) {
          const softVal =
            res.soft_usd !== undefined
              ? res.soft_usd
              : res.monthly_limit_usd != null
                ? Number((res.monthly_limit_usd * (res.warn_ratio || 0.8)).toFixed(2))
                : 0;
          const hardVal = res.hard_usd !== undefined ? res.hard_usd : (res.monthly_limit_usd ?? 0);
          setBudgetSoftDraft(softVal > 0 ? String(softVal) : '');
          setBudgetHardDraft(hardVal > 0 ? String(hardVal) : '');
        }
      })
      .finally(() => {
        if (!cancelled) setBudgetLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [openMenu, usageLedgerReady, effectiveProjectId]);

  const handleSaveProjectBudget = async () => {
    if (budgetSaving) return;
    const rawSoft = budgetSoftDraft.trim();
    const rawHard = budgetHardDraft.trim();
    const softVal = rawSoft === '' ? 0 : Number(rawSoft);
    const hardVal = rawHard === '' ? 0 : Number(rawHard);
    if (!Number.isFinite(softVal) || softVal < 0 || !Number.isFinite(hardVal) || hardVal < 0) {
      setBudgetError('预算阈值必须为非负数字（留空或 0 表示不限制）。');
      return;
    }
    if (softVal > 0 && hardVal > 0 && softVal > hardVal) {
      setBudgetError('软预警阈值不能高于硬上限阈值。');
      return;
    }
    setBudgetError('');
    setBudgetSaving(true);
    try {
      const updated = await updateProjectBudget(effectiveProjectId, {
        period: 'monthly',
        soft_usd: softVal,
        hard_usd: hardVal,
      });
      setProjectBudget(updated);
      if (!updated.available) {
        setBudgetError(updated.message || '当前服务尚未启用项目预算控制接口。');
      } else {
        onShowToast(
          softVal > 0 || hardVal > 0
            ? `已保存项目月度预算：软预警 $${softVal.toFixed(2)} / 硬上限 $${hardVal.toFixed(2)}`
            : '已清除当前项目月度预算限制',
          'success',
        );
      }
    } finally {
      setBudgetSaving(false);
    }
  };

  useEffect(() => {
    if (!activeConvId) {
      setCtxInfo(null);
      setCtxError(false);
      setUsageSummary(null);
      return;
    }
    let cancelled = false;
    api
      .getContextUsage(activeConvId)
      .then((res) => {
        if (!cancelled) {
          setCtxInfo(res);
          setCtxError(false);
        }
      })
      .catch(() => {
        if (!cancelled) setCtxError(true);
      });
    void probeR8Capabilities().then((caps) => {
      if (cancelled) return;
      setUsageLedgerReady(caps.usageLedger);
      if (caps.usageLedger) {
        void getConversationUsageSummary(activeConvId).then((res) => {
          if (!cancelled) setUsageSummary(res);
        });
      } else {
        setUsageSummary(null);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [activeConvId, messageCount]);

  const handleOpenCrystals = () => {
    setOpenMenu(null);
    setCrystalHover(false);
    window.dispatchEvent(
      new CustomEvent('probelab:open-crystals', {
        detail: { projectId: activeProjectId },
      }),
    );
    onOpenCrystals?.();
  };

  const handleExportArchive = async () => {
    setOpenMenu(null);
    if (exporting) return;
    setExporting(true);
    try {
      const res = await exportProjectArchive(activeProjectId, activeProjectName);
      onShowToast(`已导出项目归档：${res.filename}`, 'success');
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : '导出失败';
      onShowToast(`项目归档导出暂不可用：${msg}`, 'warning');
    } finally {
      setExporting(false);
    }
  };

  const handleOpenDataDir = async () => {
    setOpenMenu(null);
    const bridge = getDesktopBridge();
    if (bridge?.getRuntimeInfo && bridge.revealPath) {
      try {
        const info = await bridge.getRuntimeInfo();
        if (info?.dataDir) {
          bridge.revealPath(info.dataDir);
          onShowToast('已打开本地数据目录');
          return;
        }
      } catch {
        // fall through to web guidance
      }
    }
    if (bridge?.openLogDir) {
      bridge.openLogDir();
      onShowToast('已打开本地日志目录');
      return;
    }
    onShowToast('当前为浏览器预览态，桌面客户端中可直接打开本地数据目录', 'info');
  };

  const rawPct = ctxInfo ? Math.max(0, Math.min(100, Math.round(ctxInfo.percent))) : null;
  const ringR = 5.5;
  const ringCirc = 2 * Math.PI * ringR;
  const ringOffset = rawPct !== null ? ringCirc * (1 - Math.max(2, rawPct) / 100) : ringCirc;
  const ringColor =
    rawPct !== null && rawPct >= 82
      ? 'var(--dl-status-err)'
      : rawPct !== null && rawPct >= 65
        ? 'var(--dl-status-warn)'
        : 'var(--dl-text-secondary)';

  return (
    <div
      ref={rootRef}
      data-testid="sidebar-bottom-dock"
      className="relative h-[36px] min-h-[36px] px-1.5 border-t flex items-center justify-between gap-1 shrink-0 select-none"
      style={{
        borderColor: 'var(--dl-border-soft)',
        backgroundColor: 'var(--dl-sidebar)',
      }}
    >
      {/* Left controls: [...] mode & tools menu + Settings button */}
      <div className="flex items-center gap-0.5 min-w-0 shrink-0">
        <div className="relative">
          <button
            type="button"
            data-testid="sidebar-dock-more-btn"
            aria-label="侧边栏模式与更多工具"
            aria-haspopup="menu"
            aria-expanded={openMenu === 'more'}
            onClick={() => setOpenMenu((cur) => (cur === 'more' ? null : 'more'))}
            className="dl-interactive h-[26px] w-[26px] rounded-md inline-flex items-center justify-center cursor-pointer hover:bg-[var(--dl-hover)]"
            style={{
              backgroundColor: openMenu === 'more' ? 'var(--dl-sel)' : 'transparent',
              color: openMenu === 'more' ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
            }}
            title="侧边栏模式与更多工具"
          >
            <MoreHorizontal className="h-[15px] w-[15px]" strokeWidth={1.8} />
          </button>

          {openMenu === 'more' && (
            <div
              role="menu"
              data-testid="sidebar-dock-more-menu"
              className="dl-popover dl-pop-in absolute left-0 bottom-[38px] z-50 w-[224px] rounded-[14px] p-2 text-[12.5px]"
              style={{
                backgroundColor: 'var(--dl-elevated)',
                borderColor: 'var(--dl-border)',
              }}
            >
              {/* 4-state sidebar mode segmented control */}
              <div className="pb-2">
                <div
                  className="px-1.5 pb-1.5 text-[11.5px] font-medium"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  侧边栏模式
                </div>
                <div
                  role="radiogroup"
                  aria-label="侧边栏模式"
                  className="grid grid-cols-4 gap-0.5 p-0.5 rounded-[9px]"
                  style={{ backgroundColor: 'var(--dl-subtle)' }}
                >
                  {SIDEBAR_MODE_ITEMS.map((item) => {
                    const active = sidebarTreeMode === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        role="radio"
                        aria-checked={active}
                        data-testid={`sidebar-mode-option-${item.id}`}
                        onClick={() => onSidebarTreeModeChange(item.id)}
                        title={`按${item.label}视图组织会话`}
                        className="dl-interactive h-[26px] rounded-[7px] inline-flex items-center justify-center text-[12px] cursor-pointer px-1 whitespace-nowrap"
                        style={{
                          backgroundColor: active ? 'var(--dl-card)' : 'transparent',
                          color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                          fontWeight: active ? 500 : 400,
                          border: active ? '1px solid var(--dl-border)' : '1px solid transparent',
                          boxShadow: active ? '0 1px 2px rgba(20, 18, 14, 0.06)' : 'none',
                        }}
                      >
                        <span>{item.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }} />

              <div className="space-y-0.5">
                <button
                  type="button"
                  role="menuitem"
                  onClick={handleOpenCrystals}
                  className="dl-interactive w-full h-[30px] px-2 rounded-lg flex items-center gap-2 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <Gem className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} style={{ color: 'var(--dl-text-secondary)' }} />
                  <span>科研结晶区</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpenMenu(null);
                    onOpenLibraryMatrix();
                  }}
                  className="dl-interactive w-full h-[30px] px-2 rounded-lg flex items-center gap-2 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <Table2 className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} style={{ color: 'var(--dl-text-secondary)' }} />
                  <span>多篇文献矩阵</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpenMenu(null);
                    onOpenPaperFigures();
                  }}
                  className="dl-interactive w-full h-[30px] px-2 rounded-lg flex items-center gap-2 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <BarChart3 className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} style={{ color: 'var(--dl-text-secondary)' }} />
                  <span>统计与期刊出图</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  disabled={exporting}
                  onClick={() => void handleExportArchive()}
                  className="dl-interactive w-full h-[30px] px-2 rounded-lg flex items-center gap-2 text-left cursor-pointer hover:bg-[var(--dl-hover)] disabled:opacity-50"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <Archive className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} style={{ color: 'var(--dl-text-secondary)' }} />
                  <span>{exporting ? '正在导出归档…' : '项目归档导出'}</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpenMenu(null);
                    onOpenSettings();
                  }}
                  className="dl-interactive w-full h-[30px] px-2 rounded-lg flex items-center gap-2 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <Settings className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} style={{ color: 'var(--dl-text-secondary)' }} />
                  <span>系统设置</span>
                </button>
              </div>

              <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }} />

              <div className="space-y-0.5">
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpenMenu(null);
                    onCreateProject();
                  }}
                  className="dl-interactive w-full h-[28px] px-2 rounded-lg flex items-center gap-2 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  <FolderPlus className="h-[13.5px] w-[13.5px] shrink-0" strokeWidth={1.75} />
                  <span>新建科研项目</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpenMenu(null);
                    onOpenCommand();
                  }}
                  className="dl-interactive w-full h-[28px] px-2 rounded-lg flex items-center justify-between gap-2 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  <span className="flex items-center gap-2">
                    <Search className="h-[13.5px] w-[13.5px] shrink-0" strokeWidth={1.75} />
                    <span>快捷命令面板</span>
                  </span>
                  <span className="dl-kbd">{shortcutModLabel}</span>
                </button>
              </div>

              <span aria-hidden="true" className="dl-menu-caret left-[9px]" />
            </div>
          )}
        </div>

        <button
          type="button"
          data-testid="sidebar-settings-btn"
          onClick={onOpenSettings}
          className="dl-interactive h-[26px] px-1.5 rounded-md inline-flex items-center gap-1 text-[12px] cursor-pointer hover:bg-[var(--dl-hover)] shrink-0 whitespace-nowrap"
          style={{ color: 'var(--dl-text-secondary)' }}
          title="系统设置 (Ctrl+,)"
        >
          <Settings className="h-[13.5px] w-[13.5px] shrink-0" strokeWidth={1.75} />
          <span>设置</span>
        </button>
      </div>

      {/* Right controls: Context %, Crystal Zone, Theme/Workspace switcher */}
      <div className="flex items-center gap-0.5 shrink-0">
        {activeConvId && (
          <div className="relative">
            <button
              type="button"
              data-testid="sidebar-dock-context-btn"
              aria-label={
                rawPct !== null
                  ? `估算上下文占比 ${rawPct}%（含活跃结晶预算）`
                  : '估算上下文占比暂不可用'
              }
              onClick={() => setOpenMenu((cur) => (cur === 'context' ? null : 'context'))}
              className="dl-interactive h-[26px] px-1 rounded-md inline-flex items-center gap-1 cursor-pointer hover:bg-[var(--dl-hover)]"
              style={{
                backgroundColor: openMenu === 'context' ? 'var(--dl-sel)' : 'transparent',
                color: 'var(--dl-text-muted)',
              }}
              title={
                rawPct !== null
                  ? `估算上下文占比（含活跃结晶预算）：${rawPct}%`
                  : ctxError
                    ? '估算上下文占比暂不可用'
                    : '正在读取估算上下文占比…'
              }
            >
              <svg width="14" height="14" viewBox="0 0 16 16" className="-rotate-90 shrink-0" aria-hidden="true">
                <circle
                  cx="8"
                  cy="8"
                  r={ringR}
                  fill="none"
                  stroke="var(--dl-border-strong)"
                  strokeWidth="1.8"
                  opacity="0.55"
                />
                {rawPct !== null && (
                  <circle
                    cx="8"
                    cy="8"
                    r={ringR}
                    fill="none"
                    stroke={ringColor}
                    strokeWidth="1.8"
                    strokeDasharray={ringCirc}
                    strokeDashoffset={ringOffset}
                    strokeLinecap="round"
                  />
                )}
              </svg>
              <span className="text-[11.5px] font-mono dl-tabular leading-none">
                {rawPct !== null ? `${rawPct}%` : '—'}
              </span>
            </button>

            {openMenu === 'context' && (
              <div
                data-testid="sidebar-dock-context-popover"
                className="dl-popover dl-pop-in fixed left-[12px] bottom-[48px] z-[60] w-[272px] max-w-[calc(100vw-24px)] max-h-[calc(100vh-80px)] overflow-y-auto rounded-[12px] p-3 space-y-2.5 text-[12px]"
                style={{
                  backgroundColor: 'var(--dl-elevated)',
                  borderColor: 'var(--dl-border)',
                }}
              >
                {/* Section 1: Context window estimate */}
                <div className="space-y-0.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                      本轮上下文窗口
                    </span>
                    <span className="font-mono dl-tabular font-medium" style={{ color: ringColor }}>
                      {rawPct !== null ? `${rawPct}%` : '未知'}
                    </span>
                  </div>
                  <p className="text-[11.5px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
                    字符估算占比（含活跃结晶预算，非精确账单）
                  </p>
                </div>

                {ctxInfo ? (
                  <>
                    <div
                      className="h-1.5 w-full rounded-full overflow-hidden"
                      style={{ backgroundColor: 'var(--dl-subtle)' }}
                    >
                      <div
                        className="h-full rounded-full transition-all"
                        style={{
                          width: `${Math.max(2, Math.min(100, ctxInfo.percent))}%`,
                          backgroundColor: ringColor,
                        }}
                      />
                    </div>
                    <div
                      className="space-y-1 font-mono text-[11.5px] dl-tabular"
                      style={{ color: 'var(--dl-text-secondary)' }}
                    >
                      <div className="flex justify-between">
                        <span>字符估算总量</span>
                        <span>
                          {ctxInfo.used_tokens.toLocaleString()} / {ctxInfo.context_window.toLocaleString()}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span>记忆与结晶</span>
                        <span>{ctxInfo.system_and_memory_tokens.toLocaleString()}</span>
                      </div>
                      <div className="flex justify-between">
                        <span>会话与工具</span>
                        <span>{(ctxInfo.conversation_tokens + ctxInfo.tool_tokens).toLocaleString()}</span>
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    {ctxError ? '暂无法获取当前会话上下文估算。' : '正在加载上下文估算…'}
                  </p>
                )}

                <div className="border-t pt-2 space-y-1.5" style={{ borderColor: 'var(--dl-border-soft)' }}>
                  <div className="text-[11.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
                    Token 与费用账本
                  </div>
                  {usageLedgerReady && usageSummary?.available ? (
                    <div className="space-y-1.5">
                      {renderLedgerBucket('本会话累计', usageSummary.session)}
                      {renderLedgerBucket(usageSummary.today_scope === 'global' ? '今日全站' : '本会话今日', usageSummary.today)}
                      <p className="text-[11.5px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
                        {usageSummary.pricing_note ||
                          '费用按内置参考价目估算，仅供预算参考，不代表服务商精确账单。'}
                      </p>
                    </div>
                  ) : (
                    <p className="text-[11.5px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
                      当前服务未启用实测 Token 账本，以上仅展示字符估算；不会伪造精确费用。
                    </p>
                  )}
                </div>

                {/* Collapsible Project Budget Limit Control inside Context/Ledger Popover */}
                <div className="border-t pt-2 space-y-1.5" style={{ borderColor: 'var(--dl-border-soft)' }}>
                  <button
                    type="button"
                    data-testid="sidebar-dock-budget-toggle"
                    aria-expanded={budgetOpen}
                    onClick={() => setBudgetOpen((v) => !v)}
                    className="dl-interactive w-full flex items-center justify-between gap-2 rounded-md px-1 py-1 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                  >
                    <span className="inline-flex items-center gap-1 text-[11.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
                      {budgetOpen ? (
                        <ChevronDown className="h-3.5 w-3.5 shrink-0" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5 shrink-0" />
                      )}
                      <span>项目预算上限</span>
                    </span>
                    <span
                      className="text-[11.5px] font-mono dl-tabular shrink-0"
                      style={{
                        color: projectBudget?.hard_exceeded
                          ? 'var(--dl-status-err)'
                          : projectBudget?.soft_exceeded
                            ? 'var(--dl-status-warn)'
                            : projectBudget?.configured
                              ? 'var(--dl-text-secondary)'
                              : 'var(--dl-text-muted)',
                      }}
                    >
                      {projectBudget?.hard_exceeded
                        ? '已超硬限'
                        : projectBudget?.soft_exceeded
                          ? '已超软预警'
                          : projectBudget?.configured
                            ? `$${Number(projectBudget.spent_usd ?? projectBudget.spent_month_usd ?? 0).toFixed(2)}`
                            : '未设限'}
                    </span>
                  </button>

                  {budgetOpen && (
                    <div
                      data-testid="sidebar-dock-budget-panel"
                      className="rounded-lg border p-2 space-y-2 text-[11.5px]"
                      style={{
                        borderColor: 'var(--dl-border-soft)',
                        backgroundColor: 'var(--dl-wash-bg)',
                      }}
                    >
                      {budgetLoading && !projectBudget ? (
                        <div className="flex items-center gap-1.5" style={{ color: 'var(--dl-text-muted)' }}>
                          <Loader2 className="h-3 w-3 animate-spin" />
                          <span>正在读取预算状态…</span>
                        </div>
                      ) : !usageLedgerReady || (projectBudget && !projectBudget.available) ? (
                        <p className="leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
                          当前服务暂未启用项目预算控制接口。
                        </p>
                      ) : (
                        <>
                          <div className="flex items-center justify-between gap-2 font-mono dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
                            <span>本月已计费估算</span>
                            <span>
                              ${Number(projectBudget?.spent_usd ?? projectBudget?.spent_month_usd ?? 0).toFixed(4)}
                            </span>
                          </div>

                          {(projectBudget?.hard_exceeded || projectBudget?.soft_exceeded) && (
                            <div
                              data-testid="sidebar-dock-budget-warning"
                              className="rounded-md border px-2 py-1.5 leading-snug"
                              style={{
                                backgroundColor: projectBudget.hard_exceeded
                                  ? 'var(--dl-status-err-bg)'
                                  : 'var(--dl-status-warn-bg)',
                                borderColor: projectBudget.hard_exceeded
                                  ? 'var(--dl-status-err-border)'
                                  : 'var(--dl-status-warn-border)',
                                color: projectBudget.hard_exceeded
                                  ? 'var(--dl-status-err)'
                                  : 'var(--dl-status-warn)',
                              }}
                            >
                              {projectBudget.warning ||
                                (projectBudget.hard_exceeded
                                  ? '已触发硬预算上限，建议调整上限或暂停高消耗任务。'
                                  : '已超过软预警阈值，请注意控制调用频率。')}
                            </div>
                          )}

                          <div className="grid grid-cols-2 gap-1.5">
                            <label className="space-y-0.5 block">
                              <span className="block text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                软预警 (USD)
                              </span>
                              <input
                                type="number"
                                min="0"
                                step="0.5"
                                value={budgetSoftDraft}
                                onChange={(e) => setBudgetSoftDraft(e.target.value)}
                                placeholder="0"
                                aria-label="项目预算软预警 USD"
                                data-testid="sidebar-dock-budget-soft-input"
                                className="w-full rounded-md border px-2 py-1 text-[11.5px] font-mono dl-tabular outline-none"
                                style={{
                                  backgroundColor: 'var(--dl-card)',
                                  borderColor: 'var(--dl-border)',
                                  color: 'var(--dl-text)',
                                }}
                              />
                            </label>
                            <label className="space-y-0.5 block">
                              <span className="block text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                硬上限 (USD)
                              </span>
                              <input
                                type="number"
                                min="0"
                                step="0.5"
                                value={budgetHardDraft}
                                onChange={(e) => setBudgetHardDraft(e.target.value)}
                                placeholder="0"
                                aria-label="项目预算硬上限 USD"
                                data-testid="sidebar-dock-budget-hard-input"
                                className="w-full rounded-md border px-2 py-1 text-[11.5px] font-mono dl-tabular outline-none"
                                style={{
                                  backgroundColor: 'var(--dl-card)',
                                  borderColor: 'var(--dl-border)',
                                  color: 'var(--dl-text)',
                                }}
                              />
                            </label>
                          </div>

                          {budgetError && (
                            <p className="leading-snug" style={{ color: 'var(--dl-status-err)' }}>
                              {budgetError}
                            </p>
                          )}

                          <button
                            type="button"
                            data-testid="sidebar-dock-budget-save-btn"
                            disabled={budgetSaving}
                            onClick={() => void handleSaveProjectBudget()}
                            className="dl-interactive w-full h-[26px] rounded-md border inline-flex items-center justify-center gap-1 text-[11.5px] font-medium cursor-pointer disabled:opacity-50"
                            style={{
                              backgroundColor: 'var(--dl-card)',
                              borderColor: 'var(--dl-border)',
                              color: 'var(--dl-text)',
                            }}
                          >
                            {budgetSaving ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <Check className="h-3 w-3" />
                            )}
                            <span>保存预算上限</span>
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </div>

                {onCompactContext && ctxInfo && ctxInfo.message_count >= 2 && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => {
                      setOpenMenu(null);
                      onCompactContext();
                    }}
                    className="dl-btn dl-btn-sm dl-btn-outline w-full rounded-lg"
                  >
                    <Minimize2 className="h-3 w-3" />
                    <span>压缩上下文</span>
                  </button>
                )}
              </div>
            )}
          </div>
        )}

        {/* Crystal Zone Diamond Trigger with Floating Warm-Paper Bubble */}
        <div
          className="relative"
          onMouseEnter={() => setCrystalHover(true)}
          onMouseLeave={() => setCrystalHover(false)}
        >
          {crystalHover && openMenu === null && (
            <div
              role="tooltip"
              className="dl-dock-bubble dl-pop-in absolute left-1/2 -translate-x-1/2 bottom-[34px] z-50"
            >
              结晶区
            </div>
          )}
          <button
            type="button"
            data-testid="sidebar-dock-crystal-btn"
            aria-label="打开科研结晶区"
            onFocus={() => setCrystalHover(true)}
            onBlur={() => setCrystalHover(false)}
            onClick={handleOpenCrystals}
            className="dl-interactive h-[26px] w-[26px] rounded-md inline-flex items-center justify-center cursor-pointer hover:bg-[var(--dl-hover)]"
            style={{
              backgroundColor: crystalHover ? 'var(--dl-sel)' : 'transparent',
              color: crystalHover ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
            }}
          >
            <Gem className="h-[14.5px] w-[14.5px]" strokeWidth={1.75} />
          </button>
        </div>

        {/* Theme & Desktop Workspace Quick Switcher */}
        <div className="relative">
          <button
            type="button"
            data-testid="sidebar-dock-theme-btn"
            aria-label="主题外观与工作区快捷切换"
            aria-haspopup="menu"
            aria-expanded={openMenu === 'theme'}
            onClick={() => setOpenMenu((cur) => (cur === 'theme' ? null : 'theme'))}
            className="dl-interactive h-[26px] px-1 rounded-md inline-flex items-center gap-0.5 cursor-pointer hover:bg-[var(--dl-hover)]"
            style={{
              backgroundColor: openMenu === 'theme' ? 'var(--dl-sel)' : 'transparent',
              color: openMenu === 'theme' ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
            }}
            title="切换暖纸书房 / 纯白科研 / 深曜夜间主题或打开工作区"
          >
            <Monitor className="h-[14px] w-[14px]" strokeWidth={1.75} />
            <ChevronDown className="h-[11px] w-[11px] opacity-70" strokeWidth={1.8} />
          </button>

          {openMenu === 'theme' && (
            <div
              role="menu"
              data-testid="sidebar-dock-theme-menu"
              className="dl-popover dl-pop-in absolute right-0 bottom-[38px] z-50 w-[212px] rounded-[13px] p-1.5 text-[12.5px]"
              style={{
                backgroundColor: 'var(--dl-elevated)',
                borderColor: 'var(--dl-border)',
              }}
            >
              <div
                className="px-2 py-1 text-[11.5px] font-medium"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                主题外观
              </div>
              <div className="space-y-0.5">
                {THREE_THEME_OPTIONS.map((opt) => {
                  const active = activeThemeId === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      role="menuitemradio"
                      aria-checked={active}
                      data-testid={`dock-theme-option-${opt.id}`}
                      onClick={() => {
                        onSelectThemePreset(opt.id);
                        setOpenMenu(null);
                      }}
                      className="dl-interactive w-full px-2 py-1.5 rounded-lg flex items-center gap-2.5 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                      style={{
                        backgroundColor: active ? 'var(--dl-sel)' : 'transparent',
                        color: 'var(--dl-text)',
                      }}
                    >
                      <span
                        aria-hidden="true"
                        className="h-4 w-4 rounded-full border shrink-0 flex items-center justify-center overflow-hidden"
                        style={{
                          backgroundColor: opt.swatches[0],
                          borderColor: active ? 'var(--dl-text)' : 'var(--dl-border-strong)',
                        }}
                      >
                        <span
                          className="h-2 w-2 rounded-full"
                          style={{ backgroundColor: opt.swatches[2] }}
                        />
                      </span>
                      <span className="flex-1 min-w-0">
                        <span className="block text-[12.5px] font-medium leading-tight">
                          {opt.label}
                        </span>
                        <span
                          className="block text-[11.5px] leading-tight truncate"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          {opt.desc}
                        </span>
                      </span>
                      {active && <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text)' }} />}
                    </button>
                  );
                })}
              </div>

              <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }} />

              <div
                className="px-2 py-1 text-[11.5px] font-medium"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                桌面工作区
              </div>
              <div className="space-y-0.5">
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => void handleOpenDataDir()}
                  className="dl-interactive w-full h-[28px] px-2 rounded-lg flex items-center gap-2 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  <FolderOpen className="h-[13.5px] w-[13.5px] shrink-0" strokeWidth={1.75} />
                  <span>打开本地数据目录</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpenMenu(null);
                    window.location.reload();
                  }}
                  className="dl-interactive w-full h-[28px] px-2 rounded-lg flex items-center gap-2 text-left cursor-pointer hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  <RefreshCw className="h-[13.5px] w-[13.5px] shrink-0" strokeWidth={1.75} />
                  <span>刷新工作台</span>
                </button>
              </div>

              <span aria-hidden="true" className="dl-menu-caret right-[11px]" />
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
