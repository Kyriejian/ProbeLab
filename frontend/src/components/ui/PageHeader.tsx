import React from 'react';

interface PageHeaderProps {
  icon?: React.ReactNode;
  title: string;
  subtitle?: string;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}

export const PageHeader: React.FC<PageHeaderProps> = ({
  icon,
  title,
  subtitle,
  badge,
  actions,
  className = '',
}) => {
  return (
    <header
      className={`shrink-0 border-b px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 ${className}`}
      style={{
        borderColor: 'var(--dl-border)',
        backgroundColor: 'var(--dl-bg)',
      }}
    >
      <div className="min-w-0 flex items-center gap-3">
        {icon && (
          <div
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border"
            style={{
              borderColor: 'var(--dl-border)',
              backgroundColor: 'var(--dl-subtle)',
              color: 'var(--dl-text)',
            }}
          >
            {icon}
          </div>
        )}
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h1 className="dl-page-title truncate">{title}</h1>
            {badge}
          </div>
          {subtitle && (
            <p
              className="text-[12.5px] truncate mt-0.5"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              {subtitle}
            </p>
          )}
        </div>
      </div>
      {actions && (
        <div className="flex items-center gap-2 flex-wrap shrink-0">{actions}</div>
      )}
    </header>
  );
};
