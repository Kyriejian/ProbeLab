import React, { forwardRef } from 'react';

export type IconButtonSize = 'xs' | 'sm' | 'md';
export type IconButtonVariant = 'ghost' | 'outline' | 'subtle';

export interface IconButtonProps
  extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'aria-label' | 'children'> {
  icon: React.ReactNode;
  label: string;
  size?: IconButtonSize;
  variant?: IconButtonVariant;
  active?: boolean;
  danger?: boolean;
  showTooltip?: boolean;
}

const SIZE_CLASSES: Record<IconButtonSize, string> = {
  xs: 'h-[22px] w-[22px] rounded-[5px]',
  sm: 'h-[26px] w-[26px] rounded-md',
  md: 'h-[30px] w-[30px] rounded-lg',
};

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(
  (
    {
      icon,
      label,
      size = 'sm',
      variant = 'ghost',
      active = false,
      danger = false,
      showTooltip = true,
      type = 'button',
      title,
      className = '',
      style,
      disabled,
      ...rest
    },
    ref,
  ) => {
    const hoverClass = danger
      ? 'hover:bg-[var(--dl-status-err-bg)] hover:text-[var(--dl-status-err)]'
      : variant === 'subtle'
        ? 'hover:bg-[var(--dl-sel)] hover:text-[var(--dl-text)]'
        : 'hover:bg-[var(--dl-hover)] hover:text-[var(--dl-text)]';

    const borderClass = variant === 'outline' ? 'border' : '';

    const resolvedStyle: React.CSSProperties = {
      backgroundColor: active
        ? 'var(--dl-sel)'
        : variant === 'subtle'
          ? 'var(--dl-subtle)'
          : 'transparent',
      borderColor:
        variant === 'outline'
          ? active
            ? 'var(--dl-border-strong)'
            : 'var(--dl-border)'
          : undefined,
      color: danger
        ? 'var(--dl-status-err)'
        : active
          ? 'var(--dl-text)'
          : 'var(--dl-text-secondary)',
      ...style,
    };

    return (
      <button
        ref={ref}
        type={type}
        aria-label={label}
        aria-pressed={active || undefined}
        title={title ?? (showTooltip ? label : undefined)}
        disabled={disabled}
        className={`dl-interactive inline-flex shrink-0 items-center justify-center select-none cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed active:opacity-80 ${SIZE_CLASSES[size]} ${borderClass} ${!disabled ? hoverClass : ''} ${className}`}
        style={resolvedStyle}
        {...rest}
      >
        {icon}
      </button>
    );
  },
);

IconButton.displayName = 'IconButton';
