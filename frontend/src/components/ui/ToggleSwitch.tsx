import React from 'react';

export interface ToggleSwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  size?: 'sm' | 'md';
  disabled?: boolean;
  id?: string;
  name?: string;
  ariaLabel?: string;
  ariaLabelledBy?: string;
  ariaDescribedBy?: string;
  label?: React.ReactNode;
  className?: string;
}

export const ToggleSwitch: React.FC<ToggleSwitchProps> = ({
  checked,
  onChange,
  size = 'sm',
  disabled = false,
  id,
  name,
  ariaLabel,
  ariaLabelledBy,
  ariaDescribedBy,
  label,
  className = '',
}) => {
  const isSm = size === 'sm';
  // sm: 32x18 track, 14px knob, 2px inset -> 14px travel
  // md: 36x20 track, 16px knob, 2px inset -> 16px travel
  const trackSize = isSm ? 'w-[32px] h-[18px]' : 'w-[36px] h-[20px]';
  const knobSize = isSm ? 'w-[14px] h-[14px]' : 'w-[16px] h-[16px]';
  const translateX = checked
    ? isSm
      ? 'translate-x-[14px]'
      : 'translate-x-[16px]'
    : 'translate-x-0';

  const switchEl = (
    <button
      id={id}
      name={name}
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      aria-labelledby={ariaLabelledBy}
      aria-describedby={ariaDescribedBy}
      disabled={disabled}
      onClick={() => {
        if (!disabled) onChange(!checked);
      }}
      className={`dl-interactive relative inline-flex shrink-0 items-center rounded-full p-[2px] select-none disabled:opacity-45 disabled:cursor-not-allowed cursor-pointer ${trackSize} ${
        !label ? className : ''
      }`}
      style={{
        backgroundColor: checked ? 'var(--dl-accent)' : 'var(--dl-switch-off)',
      }}
    >
      <span
        aria-hidden="true"
        className={`pointer-events-none block rounded-full shadow-[0_1px_2px_rgba(0,0,0,0.22)] transition-transform duration-[120ms] ease-out ${knobSize} ${translateX} ${
          checked ? '' : 'bg-white dark:bg-[#ececf0]'
        }`}
        style={checked ? { backgroundColor: 'var(--dl-accent-fg)' } : undefined}
      />
    </button>
  );

  if (!label) return switchEl;

  return (
    <label
      className={`inline-flex items-center gap-2 select-none ${
        disabled ? 'opacity-60 cursor-not-allowed' : 'cursor-pointer'
      } ${className}`}
    >
      {switchEl}
      <span className="text-[13px] leading-snug" style={{ color: 'var(--dl-text)' }}>
        {label}
      </span>
    </label>
  );
};
