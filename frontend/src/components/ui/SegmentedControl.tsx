import React, { useRef } from 'react';

export interface SegmentedOption<T extends string = string> {
  value: T;
  label: React.ReactNode;
  icon?: React.ReactNode;
  count?: number;
  disabled?: boolean;
  title?: string;
  ariaLabel?: string;
}

export interface SegmentedControlProps<T extends string = string> {
  options: SegmentedOption<T>[];
  value: T;
  onChange: (value: T) => void;
  mode?: 'tablist' | 'radiogroup';
  size?: 'sm' | 'md';
  appearance?: 'track' | 'quiet';
  fullWidth?: boolean;
  ariaLabel?: string;
  className?: string;
}

export function SegmentedControl<T extends string = string>({
  options,
  value,
  onChange,
  mode = 'tablist',
  size = 'sm',
  appearance = 'track',
  fullWidth = false,
  ariaLabel,
  className = '',
}: SegmentedControlProps<T>): React.ReactElement {
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const isRadio = mode === 'radiogroup';
  const isQuiet = appearance === 'quiet';
  const isSm = size === 'sm';

  const firstEnabledIndex = options.findIndex((o) => !o.disabled);
  const activeIndex = options.findIndex((o) => o.value === value && !o.disabled);

  const moveFocus = (fromIndex: number, step: 1 | -1 | 'home' | 'end') => {
    const enabledIndices = options
      .map((opt, idx) => (opt.disabled ? -1 : idx))
      .filter((idx) => idx >= 0);
    if (!enabledIndices.length) return;

    let targetIndex: number;
    if (step === 'home') {
      targetIndex = enabledIndices[0];
    } else if (step === 'end') {
      targetIndex = enabledIndices[enabledIndices.length - 1];
    } else {
      const pos = enabledIndices.indexOf(fromIndex);
      const nextPos =
        pos === -1
          ? 0
          : (pos + step + enabledIndices.length) % enabledIndices.length;
      targetIndex = enabledIndices[nextPos];
    }

    const nextOpt = options[targetIndex];
    if (nextOpt) {
      onChange(nextOpt.value);
      itemRefs.current[targetIndex]?.focus();
    }
  };

  const handleKeyDown = (
    e: React.KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
      e.preventDefault();
      moveFocus(index, 1);
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
      e.preventDefault();
      moveFocus(index, -1);
    } else if (e.key === 'Home') {
      e.preventDefault();
      moveFocus(index, 'home');
    } else if (e.key === 'End') {
      e.preventDefault();
      moveFocus(index, 'end');
    }
  };

  return (
    <div
      role={isRadio ? 'radiogroup' : 'tablist'}
      aria-label={ariaLabel}
      className={`inline-flex items-center gap-0.5 rounded-lg p-[2px] ${
        fullWidth ? 'flex w-full' : ''
      } ${isQuiet ? '' : 'border'} ${className}`}
      style={{
        backgroundColor: isQuiet ? 'transparent' : 'var(--dl-subtle)',
        borderColor: isQuiet ? undefined : 'var(--dl-border-soft)',
      }}
    >
      {options.map((opt, idx) => {
        const selected = opt.value === value;
        const tabIndex =
          opt.disabled
            ? -1
            : selected || (activeIndex === -1 && idx === firstEnabledIndex)
              ? 0
              : -1;

        return (
          <button
            key={opt.value}
            ref={(el) => {
              itemRefs.current[idx] = el;
            }}
            type="button"
            role={isRadio ? 'radio' : 'tab'}
            aria-selected={isRadio ? undefined : selected}
            aria-checked={isRadio ? selected : undefined}
            aria-label={opt.ariaLabel}
            title={opt.title}
            disabled={opt.disabled}
            tabIndex={tabIndex}
            onClick={() => {
              if (!opt.disabled && opt.value !== value) {
                onChange(opt.value);
              }
            }}
            onKeyDown={(e) => handleKeyDown(e, idx)}
            className={`dl-interactive inline-flex items-center justify-center gap-1.5 rounded-[6px] font-medium whitespace-nowrap select-none disabled:opacity-45 disabled:cursor-not-allowed ${
              fullWidth ? 'flex-1 min-w-0' : 'shrink-0'
            } ${
              isSm
                ? 'h-[26px] px-2.5 text-[12px]'
                : 'h-[30px] px-3 text-[12.5px]'
            } ${
              selected && !isQuiet
                ? 'shadow-[0_0_0_1px_var(--dl-border)] dark:shadow-[0_1px_2px_rgba(0,0,0,0.28),inset_0_0.5px_0_rgba(255,255,255,0.06)]'
                : ''
            } ${!selected && !opt.disabled ? 'hover:bg-[var(--dl-hover)]' : ''}`}
            style={{
              backgroundColor: selected
                ? isQuiet
                  ? 'var(--dl-sel)'
                  : 'var(--dl-card)'
                : 'transparent',
              color: selected ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
            }}
          >
            {opt.icon && (
              <span
                className="flex items-center shrink-0"
                style={{
                  color: selected ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                }}
              >
                {opt.icon}
              </span>
            )}
            <span className="truncate">{opt.label}</span>
            {typeof opt.count === 'number' && (
              <span
                className="dl-tabular inline-flex items-center justify-center rounded-[5px] px-1.5 h-[18px] text-[11.5px] font-medium leading-none shrink-0"
                style={{
                  backgroundColor: selected
                    ? 'var(--dl-subtle)'
                    : 'var(--dl-hover)',
                  color: selected
                    ? 'var(--dl-text-secondary)'
                    : 'var(--dl-text-muted)',
                }}
              >
                {opt.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
