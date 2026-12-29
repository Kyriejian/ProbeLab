import React from 'react';

export type BadgeVariant = 'neutral' | 'ok' | 'warn' | 'err' | 'info' | 'accent';

export interface BadgeProps {
  variant?: BadgeVariant;
  size?: 'sm' | 'md';
  dot?: boolean;
  icon?: React.ReactNode;
  mono?: boolean;
  title?: string;
  className?: string;
  children: React.ReactNode;
}

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  neutral: '',
  ok: 'dl-status-ok',
  warn: 'dl-status-warn',
  err: 'dl-status-err',
  info: 'dl-status-info',
  accent: '',
};

const VARIANT_DOT_COLORS: Record<BadgeVariant, string> = {
  neutral: 'var(--dl-text-muted)',
  ok: 'var(--dl-status-ok)',
  warn: 'var(--dl-status-warn)',
  err: 'var(--dl-status-err)',
  info: 'var(--dl-status-info)',
  accent: 'var(--dl-accent)',
};

export const Badge: React.FC<BadgeProps> = ({
  variant = 'neutral',
  size = 'sm',
  dot = false,
  icon,
  mono = false,
  title,
  className = '',
  children,
}) => {
  const inlineStyle: React.CSSProperties | undefined =
    variant === 'neutral'
      ? {
          backgroundColor: 'var(--dl-subtle)',
          borderColor: 'var(--dl-border)',
          color: 'var(--dl-text-secondary)',
        }
      : variant === 'accent'
        ? {
            backgroundColor: 'var(--dl-accent-soft)',
            borderColor: 'var(--dl-accent-border)',
            color: 'var(--dl-text)',
          }
        : undefined;

  return (
    <span
      title={title}
      className={`inline-flex items-center shrink-0 rounded-[5px] border font-medium whitespace-nowrap leading-none ${
        size === 'sm'
          ? 'h-[20px] px-1.5 gap-1 text-[11.5px]'
          : 'h-[22px] px-2 gap-1.5 text-[12px]'
      } ${
        mono
          ? 'font-mono dl-tabular'
          : 'dl-tabular'
      } ${VARIANT_CLASSES[variant]} ${className}`}
      style={inlineStyle}
    >
      {dot && (
        <span
          aria-hidden="true"
          className="h-[5.5px] w-[5.5px] rounded-full shrink-0"
          style={{ backgroundColor: VARIANT_DOT_COLORS[variant] }}
        />
      )}
      {icon && <span className="flex items-center shrink-0">{icon}</span>}
      <span>{children}</span>
    </span>
  );
};
