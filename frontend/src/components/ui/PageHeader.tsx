import React from 'react';

export interface PageHeaderProps {
  icon?: React.ReactNode;
  leading?: React.ReactNode;
  breadcrumb?: React.ReactNode;
  title: string;
  subtitle?: string;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
  tabs?: React.ReactNode;
  size?: 'default' | 'compact';
  bordered?: boolean;
  className?: string;
}

export const PageHeader: React.FC<PageHeaderProps> = ({
  icon,
  leading,
  breadcrumb,
  title,
  subtitle,
  badge,
  actions,
  tabs,
  size = 'default',
  bordered = true,
  className = '',
}) => {
  const isCompact = size === 'compact';
  const showSingleLineSubtitle = isCompact && Boolean(subtitle) && !breadcrumb;
  const rowHeightClass = isCompact
    ? subtitle || breadcrumb
      ? 'min-h-[48px] py-1.5'
      : 'h-11'
    : 'py-3.5';

  return (
    <header
      className={`shrink-0 ${bordered ? 'border-b' : ''} ${className}`}
      style={{
        borderColor: bordered ? 'var(--dl-border)' : undefined,
        backgroundColor: 'var(--dl-bg)',
      }}
    >
      <div
        className={`flex items-center justify-between gap-3 ${
          isCompact ? 'px-4' : 'px-5 flex-wrap'
        } ${rowHeightClass}`}
      >
        <div className="min-w-0 flex items-center gap-2.5 flex-1">
          {leading && <div className="flex items-center shrink-0">{leading}</div>}
          {icon && (
            <div
              className={`flex shrink-0 items-center justify-center rounded-lg border ${
                isCompact ? 'h-7 w-7' : 'h-8 w-8'
              }`}
              style={{
                borderColor: 'var(--dl-border)',
                backgroundColor: 'var(--dl-subtle)',
                color: 'var(--dl-text)',
              }}
            >
              {icon}
            </div>
          )}
          <div className="min-w-0 flex-1">
            {breadcrumb && (
              <div
                className="flex items-center gap-1.5 text-[11.5px] leading-tight truncate mb-0.5"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                {breadcrumb}
              </div>
            )}
            <div className="flex items-center gap-2 min-w-0">
              <h1
                className={`truncate ${
                  isCompact
                    ? 'text-[14.5px] font-semibold tracking-[-0.01em] leading-snug'
                    : 'dl-page-title'
                }`}
                style={{ color: 'var(--dl-text)' }}
              >
                {title}
              </h1>
              {badge && <div className="flex items-center shrink-0">{badge}</div>}
              {showSingleLineSubtitle && (
                <span
                  className="hidden sm:inline text-[12px] truncate pl-1"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  {subtitle}
                </span>
              )}
            </div>
            {subtitle && !showSingleLineSubtitle && (
              <p
                className="text-[12px] truncate mt-0.5 leading-snug"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                {subtitle}
              </p>
            )}
          </div>
        </div>
        {actions && (
          <div
            className={`flex items-center gap-1.5 shrink-0 ${
              isCompact ? 'flex-nowrap' : 'flex-wrap'
            }`}
          >
            {actions}
          </div>
        )}
      </div>
      {tabs && (
        <div
          className={`flex items-center gap-1 overflow-x-auto no-scrollbar ${
            isCompact ? 'px-4 pb-2' : 'px-5 pb-2.5'
          }`}
        >
          {tabs}
        </div>
      )}
    </header>
  );
};
