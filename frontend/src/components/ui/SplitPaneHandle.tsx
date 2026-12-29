import React, { useEffect, useRef, useState } from 'react';

export interface SplitPaneHandleProps {
  orientation?: 'vertical' | 'horizontal';
  onDragDelta?: (deltaPx: number) => void;
  onDragStart?: () => void;
  onDragEnd?: (totalDeltaPx: number) => void;
  onReset?: () => void;
  onStep?: (deltaPx: number) => void;
  ariaLabel?: string;
  valueNow?: number;
  valueMin?: number;
  valueMax?: number;
  className?: string;
}

export const SplitPaneHandle: React.FC<SplitPaneHandleProps> = ({
  orientation = 'vertical',
  onDragDelta,
  onDragStart,
  onDragEnd,
  onReset,
  onStep,
  ariaLabel = '拖拽调整分栏大小',
  valueNow,
  valueMin,
  valueMax,
  className = '',
}) => {
  const isVertical = orientation === 'vertical';
  const [dragging, setDragging] = useState(false);
  const [hovered, setHovered] = useState(false);

  const dragRef = useRef<{
    pointerId: number;
    startPos: number;
    lastPos: number;
  } | null>(null);
  const prevCursorRef = useRef<string>('');
  const prevUserSelectRef = useRef<string>('');

  useEffect(() => {
    if (!dragging) return;
    prevCursorRef.current = document.body.style.cursor;
    prevUserSelectRef.current = document.body.style.userSelect;
    document.body.style.cursor = isVertical ? 'col-resize' : 'row-resize';
    document.body.style.userSelect = 'none';
    return () => {
      document.body.style.cursor = prevCursorRef.current;
      document.body.style.userSelect = prevUserSelectRef.current;
    };
  }, [dragging, isVertical]);

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const pos = isVertical ? e.clientX : e.clientY;
    dragRef.current = { pointerId: e.pointerId, startPos: pos, lastPos: pos };
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore synthetic events without capture support
    }
    setDragging(true);
    onDragStart?.();
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const state = dragRef.current;
    if (!state || state.pointerId !== e.pointerId) return;
    const pos = isVertical ? e.clientX : e.clientY;
    const delta = pos - state.lastPos;
    if (delta !== 0) {
      state.lastPos = pos;
      onDragDelta?.(delta);
    }
  };

  const finishDrag = (e: React.PointerEvent<HTMLDivElement>) => {
    const state = dragRef.current;
    if (!state || state.pointerId !== e.pointerId) return;
    const totalDelta = (isVertical ? e.clientX : e.clientY) - state.startPos;
    dragRef.current = null;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // ignore
    }
    setDragging(false);
    onDragEnd?.(totalDelta);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 32 : 16;
    const emit = (delta: number) => {
      e.preventDefault();
      if (onStep) {
        onStep(delta);
      } else {
        onDragDelta?.(delta);
      }
    };
    if (isVertical) {
      if (e.key === 'ArrowLeft') emit(-step);
      else if (e.key === 'ArrowRight') emit(step);
    } else {
      if (e.key === 'ArrowUp') emit(-step);
      else if (e.key === 'ArrowDown') emit(step);
    }
  };

  const activeColor = dragging
    ? 'var(--dl-accent)'
    : hovered
      ? 'var(--dl-border-strong)'
      : 'var(--dl-border)';
  const indicatorThickness = dragging || hovered ? '2px' : '1px';

  return (
    <div
      role="separator"
      aria-orientation={orientation}
      aria-label={ariaLabel}
      aria-valuenow={valueNow}
      aria-valuemin={valueMin}
      aria-valuemax={valueMax}
      tabIndex={0}
      title={onReset ? `${ariaLabel}（双击重置）` : ariaLabel}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={finishDrag}
      onPointerCancel={finishDrag}
      onDoubleClick={onReset}
      onKeyDown={handleKeyDown}
      onPointerEnter={() => setHovered(true)}
      onPointerLeave={() => setHovered(false)}
      className={`group relative shrink-0 select-none touch-none outline-none flex items-center justify-center ${
        isVertical
          ? 'w-[7px] -mx-[3px] h-full cursor-col-resize z-10'
          : 'h-[7px] -my-[3px] w-full cursor-row-resize z-10'
      } ${className}`}
    >
      <span
        aria-hidden="true"
        className="pointer-events-none block rounded-full transition-[width,height,background-color] duration-[100ms] ease-out"
        style={
          isVertical
            ? {
                width: indicatorThickness,
                height: '100%',
                backgroundColor: activeColor,
              }
            : {
                height: indicatorThickness,
                width: '100%',
                backgroundColor: activeColor,
              }
        }
      />
    </div>
  );
};
