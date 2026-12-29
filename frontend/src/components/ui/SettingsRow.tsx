import React from 'react';

export interface SettingsRowProps {
  title: React.ReactNode;
  description?: React.ReactNode;
  badge?: React.ReactNode;
  icon?: React.ReactNode;
  htmlFor?: string;
  control?: React.ReactNode;
  below?: React.ReactNode;
  error?: React.ReactNode;
  align?: 'center' | 'start';
  interactive?: boolean;
  disabled?: boolean;
  onClick?: () => void;
  className?: string;
}

export const SettingsRow: React.FC<SettingsRowProps> = ({
  title,
  description,
  badge,
  icon,
  htmlFor,
  control,
  below,
  error,
  align = 'center',
  interactive = false,
  disabled = false,
  onClick,
  className = '',
}) => {
  const isClickable = Boolean(onClick) && !disabled;
  const hoverable = interactive || isClickable;

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!isClickable) return;
    if (e.target !== e.currentTarget) return;
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      onClick?.();
    }
  };

  const titleNode = htmlFor ? (
    <label
      htmlFor={htmlFor}
      className={`text-[13px] font-medium leading-snug ${
        disabled ? 'cursor-not-allowed' : 'cursor-pointer'
      }`}
      style={{ color: 'var(--dl-text)' }}
    >
      {title}
    </label>
  ) : (
    <span
      className="text-[13px] font-medium leading-snug"
      style={{ color: 'var(--dl-text)' }}
    >
      {title}
    </span>
  );

  return (
    <div
      role={isClickable ? 'button' : undefined}
      tabIndex={isClickable ? 0 : undefined}
      aria-disabled={disabled || undefined}
      onClick={isClickable ? onClick : undefined}
      onKeyDown={isClickable ? handleKeyDown : undefined}
      className={`px-[14px] py-[10px] min-h-[var(--dl-row-min-h)] flex flex-col justify-center gap-2.5 ${
        hoverable && !disabled
          ? 'dl-interactive hover:bg-[var(--dl-hover)]'
          : ''
      } ${isClickable ? 'cursor-pointer select-none' : ''} ${
        disabled ? 'opacity-60' : ''
      } ${className}`}
    >
      <div
        className={`flex justify-between gap-5 ${
          align === 'start' ? 'items-start' : 'items-center'
        }`}
      >
        <div
          className={`flex gap-3 min-w-0 flex-1 ${
            align === 'start' ? 'items-start' : 'items-center'
          }`}
        >
          {icon && (
            <span
              className="flex shrink-0 items-center justify-center"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              {icon}
            </span>
          )}
          <div className="min-w-0 flex-1 space-y-0.5">
            <div className="flex items-center gap-1.5 flex-wrap">
              {titleNode}
              {badge}
            </div>
            {description && (
              <p
                className="text-[12px] leading-[1.45]"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                {description}
              </p>
            )}
            {error && (
              <p
                role="alert"
                className="text-[12px] leading-snug pt-0.5"
                style={{ color: 'var(--dl-status-err)' }}
              >
                {error}
              </p>
            )}
          </div>
        </div>

        {control && (
          <div
            className="flex items-center gap-1.5 shrink-0"
            onClick={isClickable ? (e) => e.stopPropagation() : undefined}
          >
            {control}
          </div>
        )}
      </div>

      {below && <div className="min-w-0">{below}</div>}
    </div>
  );
};
