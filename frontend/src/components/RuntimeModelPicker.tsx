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
  // Roundtable controls
  roundtableEnabled: boolean;
  onToggleRoundtable: (enabled: boolean) => void;
  roundtableParticipants: string[];
  onChangeRoundtableParticipants: (ids: string[]) => void;
  roundtableCritique: boolean;
  onChangeRoundtableCritique: (v: boolean) => void;
}

const EFFORT_STOPS: { id: ReasoningEffort; label: string; shortLabel: string }[] = [
  { id: 'low', label: 'Low', shortLabel: 'Low' },
  { id: 'medium', label: 'Medium', shortLabel: 'Med' },
  { id: 'high', label: 'High', shortLabel: 'High' },
  { id: 'max', label: 'Max', shortLabel: 'Max' },
];

// Traycer's exact 11-sparkle constellation for Max thinking mode
const MAX_SPARKLES: { left: number; top: number; size: number | null; phase: number }[] = [
  { left: 8, top: 30, size: 1.5, phase: 0 },
  { left: 15, top: 64, size: 1.2, phase: 0.19 },
  { left: 22, top: 24, size: null, phase: 0.42 },
  { left: 34, top: 54, size: 2, phase: 0.12 },
  { left: 41, top: 26, size: 1.2, phase: 0.62 },
  { left: 49, top: 60, size: null, phase: 0.31 },
  { left: 57, top: 34, size: 1.5, phase: 0.77 },
  { left: 63, top: 66, size: 1.2, phase: 0.5 },
  { left: 71, top: 40, size: 2, phase: 0.08 },
  { left: 78, top: 24, size: null, phase: 0.69 },
  { left: 85, top: 58, size: 1.2, phase: 0.35 },
];

/**
 * Crisp, uniform SVG brand emblems modeled 1:1 after Traycer's harness icon set.
 */
export const CliKindGlyph: React.FC<{ kind: CliAgentKind | 'api'; className?: string }> = ({
  kind,
  className = 'h-[17px] w-[17px]',
}) => {
  if (kind === 'codex') {
    return (
      <svg
        viewBox="0 0 24 24"
        fill="currentColor"
        fillRule="evenodd"
        className={className}
        aria-hidden="true"
      >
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
      <svg
        viewBox="0 0 24 24"
        fill="currentColor"
        fillRule="evenodd"
        className={className}
        aria-hidden="true"
      >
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
    // ProbeLab Native Agent geometric prism emblem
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
  // Custom CLI terminal prompt emblem
  return (
    <svg viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
      <rect x="2.5" y="4" width="19" height="16" rx="3.5" stroke="currentColor" strokeWidth="2" />
      <path d="M7.5 9.5L10.5 12L7.5 14.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M13 14.5H16.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
};

/**
 * 1:1 Traycer magnetic-detent continuous Reasoning Effort Slider.
 * Supports fluid pointer-capture dragging, sinusoidal magnetic resistance around stops,
 * clickable stop dots with tooltips, keyboard arrows, solid accent fill on normal levels,
 * and animated starry cosmic gradient on Max.
 */
const ReasoningEffortSlider: React.FC<{
  value: ReasoningEffort;
  onChange: (next: ReasoningEffort) => void;
  pickerOpen: boolean;
}> = ({ value, onChange, pickerOpen }) => {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const sparklesRef = useRef<HTMLSpanElement | null>(null);
  const pointerState = useRef({ active: false, down: false, moved: false, startX: 0, startY: 0 });

  const [dragging, setDragging] = useState(false);
  const [dragPos, setDragPos] = useState<number | null>(null);
  const [hoveredDot, setHoveredDot] = useState<number | null>(null);

  const maxIdx = EFFORT_STOPS.length - 1;
  const committedIdx = Math.max(
    0,
    EFFORT_STOPS.findIndex((s) => s.id === value),
  );
  const isMax = committedIdx === maxIdx;
  const pressed = dragPos !== null;

  // Traycer's exact sinusoidal magnetic detent easing while dragging continuously
  const visualPos = useMemo(() => {
    if (dragPos === null) return committedIdx;
    const delta = dragPos - Math.round(dragPos);
    const pull = 0.07 * Math.min(1, maxIdx / 5);
    return Math.max(0, Math.min(maxIdx, dragPos - Math.sin(delta * Math.PI * 2) * pull));
  }, [dragPos, committedIdx, maxIdx]);

  const pct = maxIdx === 0 ? 0 : (visualPos / maxIdx) * 100;
  // Exact Traycer visual range inset math so the circular thumb visually kisses the filled bar
  const fillMarginEndRem = ((2 * visualPos) / maxIdx - 1) * 0.75;

  // Live 60fps star twinkle & cosmic sheen animation when on Max
  useEffect(() => {
    const el = sparklesRef.current;
    if (!el || !isMax || !pickerOpen) return;
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduce) return;

    let rafId = 0;
    let lastTick = 0;
    const period = 2400;
    const tick = (ts: number) => {
      if (ts - lastTick >= 36) {
        lastTick = ts;
        const driftWave = Math.sin((ts / 6000) * Math.PI * 2);
        el.style.setProperty('--reasoning-drift', `${(driftWave * 3).toFixed(2)}px`);
        el.style.setProperty('--reasoning-sheen-x', `${(driftWave * 20).toFixed(2)}%`);
        for (let i = 0; i < MAX_SPARKLES.length; i++) {
          const phase = ((ts % period) / period + MAX_SPARKLES[i].phase) % 1;
          const opacity = 0.25 + (0.5 - 0.5 * Math.cos(phase * Math.PI * 2)) * 0.75;
          el.style.setProperty(`--reasoning-sparkle-${i}`, opacity.toFixed(3));
        }
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => {
      window.cancelAnimationFrame(rafId);
      el.style.removeProperty('--reasoning-drift');
      el.style.removeProperty('--reasoning-sheen-x');
      for (let i = 0; i < MAX_SPARKLES.length; i++) {
        el.style.removeProperty(`--reasoning-sparkle-${i}`);
      }
    };
  }, [isMax, pickerOpen]);

  const posFromClientX = useCallback(
    (clientX: number): number => {
      const track = trackRef.current;
      if (!track) return committedIdx;
      const rect = track.getBoundingClientRect();
      // Account for 12px thumb-center inset on both ends
      const inset = 12;
      const usableW = Math.max(1, rect.width - inset * 2);
      const ratio = (clientX - (rect.left + inset)) / usableW;
      return Math.max(0, Math.min(maxIdx, ratio * maxIdx));
    },
    [committedIdx, maxIdx],
  );

  const finishPointer = useCallback(() => {
    pointerState.current.down = false;
    setDragPos(null);
    setDragging(false);
  }, []);

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore synthetic pointer events
    }
    const nextPos = posFromClientX(e.clientX);
    pointerState.current = {
      active: true,
      down: true,
      moved: false,
      startX: e.clientX,
      startY: e.clientY,
    };
    setDragPos(nextPos);
    setDragging(false);
    const rounded = Math.round(nextPos);
    const stop = EFFORT_STOPS[rounded];
    if (stop && stop.id !== value) onChange(stop.id);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!pointerState.current.down) return;
    if (e.buttons === 0) {
      pointerState.current.active = false;
      pointerState.current.moved = false;
      finishPointer();
      return;
    }
    if (Math.hypot(e.clientX - pointerState.current.startX, e.clientY - pointerState.current.startY) > 3) {
      pointerState.current.moved = true;
      setDragging(true);
    }
    const nextPos = posFromClientX(e.clientX);
    setDragPos(nextPos);
    const rounded = Math.round(nextPos);
    const stop = EFFORT_STOPS[rounded];
    if (stop && stop.id !== value) onChange(stop.id);
  };

  const handleSliderKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowUp') {
      e.preventDefault();
      e.stopPropagation();
      const next = EFFORT_STOPS[Math.min(maxIdx, committedIdx + 1)];
      if (next) onChange(next.id);
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') {
      e.preventDefault();
      e.stopPropagation();
      const prev = EFFORT_STOPS[Math.max(0, committedIdx - 1)];
      if (prev) onChange(prev.id);
    } else if (e.key === 'Home') {
      e.preventDefault();
      e.stopPropagation();
      onChange(EFFORT_STOPS[0].id);
    } else if (e.key === 'End') {
      e.preventDefault();
      e.stopPropagation();
      onChange(EFFORT_STOPS[maxIdx].id);
    }
  };

  const activeStop = EFFORT_STOPS[committedIdx] || EFFORT_STOPS[2];

  return (
    <div
      className="flex shrink-0 items-center justify-between gap-2.5 border-t px-3 py-2 select-none"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      <div
        ref={trackRef}
        role="slider"
        tabIndex={0}
        aria-label="推理深度"
        aria-valuemin={0}
        aria-valuemax={maxIdx}
        aria-valuenow={committedIdx}
        aria-valuetext={activeStop.label}
        data-max={isMax ? 'true' : undefined}
        data-dragging={dragging ? 'true' : undefined}
        data-pressed={pressed ? 'true' : undefined}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={finishPointer}
        onLostPointerCapture={finishPointer}
        onPointerCancel={finishPointer}
        onKeyDown={handleSliderKeyDown}
        className="reasoning-effort-slider relative flex flex-1 min-w-0 items-center py-1.5 cursor-pointer touch-none outline-none focus-visible:ring-2 focus-visible:ring-[var(--dl-accent)] rounded-full"
      >
        {/* Pill Track */}
        <div
          className={`relative w-full h-4 rounded-full overflow-hidden transition-shadow ${
            isMax ? 'reasoning-effort-max-glow' : ''
          }`}
          style={{
            backgroundColor: 'var(--dl-subtle)',
            boxShadow: isMax ? undefined : 'inset 0 0 0 1px var(--dl-border)',
          }}
        >
          {/* Filled Range (smooth teal on Low/Med/High, cross-fades to cosmic gradient on Max) */}
          <div
            className={`reasoning-effort-range absolute inset-y-0 left-0 rounded-full overflow-hidden ${
              isMax ? 'reasoning-effort-max-range' : ''
            }`}
            style={{
              width: `calc(${pct}% - ${fillMarginEndRem.toFixed(3)}rem)`,
              minWidth: '14px',
            }}
          />

          {/* Starfield Sparkles Layer (only mounted on Max while picker is open) */}
          {isMax && (
            <span
              ref={sparklesRef}
              aria-hidden="true"
              className="reasoning-effort-max-sparkles pointer-events-none absolute inset-0"
            >
              {MAX_SPARKLES.map((sp, idx) => (
                <span
                  key={`${sp.left}-${sp.top}`}
                  className={
                    sp.size === null
                      ? 'reasoning-effort-sparkle-glint absolute'
                      : 'reasoning-effort-sparkle absolute rounded-full'
                  }
                  style={{
                    left: `${sp.left}%`,
                    top: `${sp.top}%`,
                    transform: 'translate(calc(-50% + var(--reasoning-drift, 0px)), -50%)',
                    opacity: `var(--reasoning-sparkle-${idx}, 0.65)`,
                    ...(sp.size === null ? {} : { width: sp.size, height: sp.size }),
                  }}
                >
                  {sp.size === null ? '✦' : null}
                </span>
              ))}
            </span>
          )}
        </div>

        {/* Clickable Stop Dots with Hover Tooltips */}
        <div className="pointer-events-none absolute inset-0 px-3 flex items-center">
          <div className="relative w-full h-full">
            {EFFORT_STOPS.map((stop, idx) => {
              const stopPct = maxIdx === 0 ? 0 : (idx / maxIdx) * 100;
              const isSelected = Math.round(visualPos) === idx;
              const overFill = idx < visualPos;
              return (
                <div
                  key={stop.id}
                  onMouseEnter={() => setHoveredDot(idx)}
                  onMouseLeave={() => setHoveredDot((h) => (h === idx ? null : h))}
                  onPointerDown={(e) => {
                    // Let track handle pointer capture smoothly while still snapping on quick click
                    if (e.button !== 0) return;
                  }}
                  style={{ left: `${stopPct}%` }}
                  className="pointer-events-auto absolute top-1/2 -translate-x-1/2 -translate-y-1/2 h-6 w-5 flex items-center justify-center"
                >
                  <span
                    className={`h-1 w-1 rounded-full transition-opacity ${
                      isSelected ? 'opacity-0' : 'opacity-100'
                    }`}
                    style={{
                      backgroundColor: overFill
                        ? 'rgba(255, 255, 255, 0.55)'
                        : 'color-mix(in srgb, var(--dl-text) 24%, transparent)',
                    }}
                  />
                  {hoveredDot === idx && !pressed && (
                    <span
                      className="pointer-events-none absolute -top-7 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-md px-1.5 py-0.5 text-[11px] font-medium shadow-sm"
                      style={{
                        backgroundColor: 'var(--dl-text)',
                        color: 'var(--dl-bg)',
                      }}
                    >
                      {stop.label}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Smooth Circular Thumb */}
        <div className="pointer-events-none absolute inset-0 px-3">
          <div className="relative w-full h-full">
            <div
              className="reasoning-effort-thumb-wrap absolute top-1/2"
              style={{ left: `${pct}%` }}
            >
              <div
                className="reasoning-effort-thumb h-6 w-6 rounded-full border-2 shadow-md"
                style={{
                  backgroundColor: 'var(--dl-text)',
                  borderColor: 'var(--dl-card)',
                }}
              />
            </div>
          </div>
        </div>
      </div>

      {/* Right Effort Label (click also cycles cleanly) */}
      <button
        type="button"
        onClick={() => {
          const next = EFFORT_STOPS[(committedIdx + 1) % EFFORT_STOPS.length];
          onChange(next.id);
        }}
        className="w-11 shrink-0 text-right text-[12.5px] font-medium transition-colors"
        style={{
          color: isMax
            ? 'var(--dl-reasoning-max)'
            : 'color-mix(in srgb, var(--dl-accent) 70%, var(--dl-text))',
        }}
        title="点击或拖动切换思考深度 (Low / Medium / High / Max)"
      >
        {activeStop.shortLabel}
      </button>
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

  // 1:1 Radix Popover / Floating-UI viewport-adaptive portal geometry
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
    const spaceAbove = Math.max(0, rect.top - sideOffset - collisionPad);

    // Traycer / Radix collision flip: honor preferredSide unless insufficient room (< 260px) and opposite side has more room
    let side: 'bottom' | 'top' = preferredSide;
    if (side === 'bottom' && spaceBelow < 260 && spaceAbove > spaceBelow) {
      side = 'top';
    } else if (side === 'top' && spaceAbove < 260 && spaceBelow > spaceAbove) {
      side = 'bottom';
    }

    const availableHeight = side === 'bottom' ? spaceBelow : spaceAbove;
    const maxHeight = Math.max(220, Math.min(424, Math.floor(availableHeight)));

    // Right-align to trigger pill (`align="end"`), clamped cleanly within [12, vw - width - 12]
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

  // Auto-focus search input on mount and rail switch (Traycer exact UX)
  useEffect(() => {
    const id = window.requestAnimationFrame(() => searchRef.current?.focus());
    return () => window.cancelAnimationFrame(id);
  }, [railEngine]);

  // Sort detected CLIs first so host-installed tools sit right at the top of the rail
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

  // Build grouped selectable rows for the active engine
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
              ? `${Math.round((config.chat.context_window || 128000) / 1000)}k ctx · 主模型`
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

  const railTitle =
    railEngine === 'roundtable'
      ? '搜索可加入圆桌的模型或 CLI…'
      : activeCliAgent
        ? `Search ${activeCliAgent.name} models`
        : 'Search ProbeLab API models';

  // Split status into crisp Traycer-style badge + secondary summary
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
        detail: '点左下角齿轮设置路径或密钥',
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
      detail: activeCliAgent.status_note || (activeCliAgent.has_api_key ? '独立密钥' : '本机登录/环境'),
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
        transformOrigin: coords.side === 'top' ? 'bottom right' : 'top right',
      }}
      className="dl-popover dl-pop-in rounded-[18px] overflow-hidden flex flex-col"
    >
      {/* Top Search Bar (1:1 Traycer crisp teal-accented focus frame) */}
      <div className="p-2 border-b shrink-0" style={{ borderColor: 'var(--dl-border)' }}>
        <div
          className="flex items-center gap-2 rounded-xl border-[1.5px] px-3 h-9 transition focus-within:ring-2"
          style={{
            borderColor: 'var(--dl-accent)',
            backgroundColor: 'var(--dl-bg)',
            boxShadow: '0 0 0 2px color-mix(in srgb, var(--dl-accent) 14%, transparent)',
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
      <div className="flex flex-1 min-h-0 overflow-hidden">
        {/* Left Vertical Engine Rail (clean Traycer rounded highlight, zero awkward bars/dots) */}
        <div
          className="w-[50px] shrink-0 border-r py-1.5 flex flex-col items-center justify-between select-none"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <div className="flex flex-col items-center gap-1 overflow-y-auto px-1 w-full">
            {/* ProbeLab Native Agent / API Engine */}
            <button
              type="button"
              onClick={() => {
                setRailEngine('api');
                setSearch('');
              }}
              title="ProbeLab 原生智能体 & API 模型池"
              className="h-8 w-8 rounded-[10px] flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
              style={{
                backgroundColor: railEngine === 'api' ? 'var(--dl-accent-soft)' : 'transparent',
                color: railEngine === 'api' ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                boxShadow: railEngine === 'api' ? 'inset 0 0 0 1px var(--dl-accent-border)' : undefined,
              }}
            >
              <CliKindGlyph kind="api" className="h-[17px] w-[17px]" />
            </button>

            <div className="w-5 border-t my-0.5 shrink-0" style={{ borderColor: 'var(--dl-border)' }} />

            {/* External CLI Harnesses */}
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
                  className="h-8 w-8 rounded-[10px] flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
                  style={{
                    backgroundColor: active ? 'var(--dl-accent-soft)' : 'transparent',
                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    boxShadow: active ? 'inset 0 0 0 1px var(--dl-accent-border)' : undefined,
                    opacity: agent.detected ? 1 : 0.35,
                  }}
                >
                  <CliKindGlyph kind={agent.kind} className="h-[17px] w-[17px]" />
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
              className="h-8 w-8 rounded-[10px] flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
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
              <Users className="h-[16px] w-[16px]" />
            </button>
          </div>

          {/* Bottom Utility Icons (Traycer exact: Refresh + Settings pinned cleanly) */}
          <div
            className="flex flex-col items-center gap-1 pt-1.5 border-t w-full px-1 shrink-0"
            style={{ borderColor: 'var(--dl-border)' }}
          >
            <button
              type="button"
              onClick={onRefreshCli}
              disabled={refreshingCli}
              title="重新探测本机 CLI 与动态模型清单"
              className="h-7 w-7 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)] disabled:opacity-50"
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
              className="h-7 w-7 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <Settings className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Right Model List Panel */}
        <div
          role="listbox"
          className="flex-1 min-w-0 overflow-y-auto px-2.5 py-2 space-y-1.5"
          style={{ backgroundColor: 'var(--dl-card)' }}
        >
          {railEngine === 'roundtable' ? (
            <div className="space-y-3 py-0.5">
              <div className="flex items-center justify-between gap-2 px-1">
                <div>
                  <div className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    多模型 / 多 Agent 圆桌讨论
                  </div>
                  <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    混排 API 模型池与本机 CLI 智能体并行交叉评审
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => onToggleRoundtable(!roundtableEnabled)}
                  className="px-2.5 py-1 rounded-full text-[12px] font-medium border transition shrink-0"
                  style={{
                    backgroundColor: roundtableEnabled ? 'var(--dl-accent)' : 'var(--dl-subtle)',
                    borderColor: roundtableEnabled ? 'var(--dl-accent)' : 'var(--dl-border)',
                    color: roundtableEnabled ? '#ffffff' : 'var(--dl-text-secondary)',
                  }}
                >
                  {roundtableEnabled ? '已开启' : '启用圆桌'}
                </button>
              </div>

              <div className="space-y-1">
                <div
                  className="px-1.5 text-[10.5px] font-semibold uppercase tracking-wider"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  API 模型池
                </div>
                {config && (
                  <button
                    type="button"
                    onClick={() => toggleParticipant('primary')}
                    className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)] transition"
                    style={{
                      backgroundColor: roundtableParticipants.includes('primary')
                        ? 'var(--dl-subtle)'
                        : undefined,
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
                          <span className="text-[11px] font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                            {m.model}
                          </span>
                        </div>
                        {checked && <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                      </button>
                    );
                  })}
              </div>

              <div className="space-y-1">
                <div
                  className="px-1.5 text-[10.5px] font-semibold uppercase tracking-wider"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  本机 CLI 智能体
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
                        <span className="text-[11px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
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
                <label
                  className="inline-flex items-center gap-1.5 cursor-pointer"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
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
                  className="px-2.5 py-1 rounded-lg font-medium"
                  style={{ backgroundColor: 'var(--dl-accent)', color: '#ffffff' }}
                >
                  应用圆桌
                </button>
              </div>
            </div>
          ) : (
            <>
              {/* Traycer-style Crisp Provider Connection Strip */}
              <div className="flex items-center justify-between gap-2 px-1 pb-1">
                <div className="flex items-center gap-1.5 min-w-0">
                  <span
                    className="inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11.5px] font-medium shrink-0"
                    style={{
                      backgroundColor: 'var(--dl-subtle)',
                      color: statusInfo.ok ? 'var(--dl-text-secondary)' : '#d97706',
                    }}
                  >
                    {statusInfo.pill}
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

              {/* Grouped Model Rows (1:1 Traycer typography & hover highlight) */}
              {groups.map((group) => (
                <div key={group.header} className="space-y-0.5 pb-1">
                  <div
                    className="px-2 pt-1 pb-0.5 text-[10.5px] font-semibold uppercase tracking-wider"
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
                        className="w-full flex items-center justify-between gap-2.5 px-2.5 py-2 rounded-lg text-left transition-colors"
                        style={{
                          backgroundColor:
                            row.isSelected || isFocused ? 'var(--dl-subtle)' : 'transparent',
                        }}
                      >
                        <span
                          className="text-[13.5px] font-medium truncate"
                          style={{ color: 'var(--dl-text)' }}
                        >
                          {row.label}
                        </span>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {row.badge && (
                            <span
                              className="text-[11px] font-mono px-1.5 py-0.5 rounded-md"
                              style={{
                                backgroundColor:
                                  row.isSelected || isFocused ? 'var(--dl-card)' : 'var(--dl-subtle)',
                                color: 'var(--dl-text-muted)',
                              }}
                            >
                              {row.badge}
                            </span>
                          )}
                          {row.isSelected && (
                            <Check className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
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

      {/* Bottom 1:1 Traycer Silky Reasoning Effort Slider */}
      <ReasoningEffortSlider
        value={selection.effort}
        onChange={(next) => onChangeSelection({ ...selection, effort: next })}
        pickerOpen={true}
      />
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(dialogNode, document.body) : dialogNode;
};
