import React, {
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useMemo,
  useState,
} from 'react';
import { createPortal } from 'react-dom';

export interface WorkspaceHeaderSlotProps {
  leading?: React.ReactNode;
  title?: React.ReactNode;
  subtitle?: React.ReactNode;
  badge?: React.ReactNode;
  center?: React.ReactNode;
  actions?: React.ReactNode;
}

interface WorkspaceChromeContextValue {
  hasHeaderSlot: boolean;
  leftSlotEl: HTMLElement | null;
  centerSlotEl: HTMLElement | null;
  rightSlotEl: HTMLElement | null;
  setLeftSlotEl: (el: HTMLElement | null) => void;
  setCenterSlotEl: (el: HTMLElement | null) => void;
  setRightSlotEl: (el: HTMLElement | null) => void;
  acquireSlot: () => () => void;
}

const WorkspaceChromeContext = createContext<WorkspaceChromeContextValue | null>(null);

export const WorkspaceChromeProvider: React.FC<{ children: React.ReactNode }> = ({
  children,
}) => {
  const [leftSlotEl, setLeftSlotEl] = useState<HTMLElement | null>(null);
  const [centerSlotEl, setCenterSlotEl] = useState<HTMLElement | null>(null);
  const [rightSlotEl, setRightSlotEl] = useState<HTMLElement | null>(null);
  const [slotCount, setSlotCount] = useState(0);

  const acquireSlot = useCallback(() => {
    setSlotCount((c) => c + 1);
    return () => {
      setSlotCount((c) => Math.max(0, c - 1));
    };
  }, []);

  const value = useMemo<WorkspaceChromeContextValue>(
    () => ({
      hasHeaderSlot: slotCount > 0,
      leftSlotEl,
      centerSlotEl,
      rightSlotEl,
      setLeftSlotEl,
      setCenterSlotEl,
      setRightSlotEl,
      acquireSlot,
    }),
    [slotCount, leftSlotEl, centerSlotEl, rightSlotEl, acquireSlot],
  );

  return (
    <WorkspaceChromeContext.Provider value={value}>
      {children}
    </WorkspaceChromeContext.Provider>
  );
};

export function useWorkspaceChrome(): WorkspaceChromeContextValue | null {
  return useContext(WorkspaceChromeContext);
}

/**
 * Portals a studio's contextual title, badges, center switcher, and actions
 * directly into the unified 42px global top bar (#dl-header-left-slot /
 * #dl-header-center-slot / #dl-header-right-slot), eliminating double headers.
 * Safely renders nothing when mounted outside <WorkspaceChromeProvider>.
 */
export const WorkspaceHeaderSlot: React.FC<WorkspaceHeaderSlotProps> = ({
  leading,
  title,
  subtitle,
  badge,
  center,
  actions,
}) => {
  const ctx = useContext(WorkspaceChromeContext);
  const hasLeftContent =
    leading !== undefined ||
    title !== undefined ||
    subtitle !== undefined ||
    badge !== undefined;

  useLayoutEffect(() => {
    if (!ctx) return;
    if (!hasLeftContent && center === undefined && actions === undefined) return;
    return ctx.acquireSlot();
  }, [ctx, hasLeftContent, center !== undefined, actions !== undefined]);

  if (!ctx) return null;

  const leftNode = hasLeftContent ? (
    <div className="flex items-center gap-2 min-w-0">
      {leading && <span className="flex items-center shrink-0">{leading}</span>}
      {title !== undefined && title !== null && (
        <span
          className="text-[13.5px] font-medium tracking-[-0.01em] truncate"
          style={{ color: 'var(--dl-text)' }}
        >
          {title}
        </span>
      )}
      {badge && <span className="flex items-center shrink-0">{badge}</span>}
      {subtitle && (
        <span
          className="hidden lg:inline text-[12px] truncate"
          style={{ color: 'var(--dl-text-muted)' }}
        >
          {subtitle}
        </span>
      )}
    </div>
  ) : null;

  const centerNode =
    center !== undefined && center !== null ? (
      <div className="flex items-center gap-1 min-w-0">{center}</div>
    ) : null;

  const actionsNode =
    actions !== undefined && actions !== null ? (
      <div className="flex items-center gap-1 shrink-0">{actions}</div>
    ) : null;

  return (
    <>
      {ctx.leftSlotEl && leftNode ? createPortal(leftNode, ctx.leftSlotEl) : null}
      {ctx.centerSlotEl && centerNode ? createPortal(centerNode, ctx.centerSlotEl) : null}
      {ctx.rightSlotEl && actionsNode ? createPortal(actionsNode, ctx.rightSlotEl) : null}
    </>
  );
};
