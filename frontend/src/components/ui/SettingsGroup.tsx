import React, { useId } from 'react';

export interface SettingsGroupProps {
  title?: React.ReactNode;
  note?: React.ReactNode;
  actions?: React.ReactNode;
  description?: React.ReactNode;
  id?: string;
  children: React.ReactNode;
  className?: string;
  bodyClassName?: string;
}

export const SettingsGroup: React.FC<SettingsGroupProps> = ({
  title,
  note,
  actions,
  description,
  id,
  children,
  className = '',
  bodyClassName = '',
}) => {
  const generatedId = useId();
  const headingId = title ? `${id || generatedId}-heading` : undefined;
  const hasHeader = Boolean(title || note || actions);

  return (
    <section
      id={id}
      aria-labelledby={headingId}
      className={`space-y-1.5 ${className}`}
    >
      {hasHeader && (
        <div className="flex items-center justify-between gap-4 min-h-[22px] pl-[15px] pr-1.5">
          <div className="flex items-center gap-2 min-w-0">
            {title && (
              <h3
                id={headingId}
                className="text-[12px] font-medium leading-[1.4] truncate"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                {title}
              </h3>
            )}
            {note && (
              <span
                className="dl-tabular text-[11.5px] leading-[1.4] shrink-0"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                {note}
              </span>
            )}
          </div>
          {actions && (
            <div className="flex items-center gap-1 shrink-0">{actions}</div>
          )}
        </div>
      )}

      <div
        className={`rounded-xl border overflow-hidden divide-y divide-[var(--dl-border-soft)] ${bodyClassName}`}
        style={{
          backgroundColor: 'var(--dl-card)',
          borderColor: 'var(--dl-border)',
        }}
      >
        {children}
      </div>

      {description && (
        <p
          className="px-[15px] text-[12px] leading-relaxed"
          style={{ color: 'var(--dl-text-muted)' }}
        >
          {description}
        </p>
      )}
    </section>
  );
};
