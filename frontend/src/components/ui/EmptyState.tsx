import React from 'react';

interface EmptyStateProps {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
  compact?: boolean;
  className?: string;
}

export const EmptyState: React.FC<EmptyStateProps> = ({
  icon,
  title,
  description,
  action,
  compact = false,
  className = '',
}) => {
  return (
    <div
      className={`flex flex-col items-center justify-center text-center rounded-xl border border-dashed ${
        compact ? 'px-4 py-6 gap-2' : 'px-6 py-10 gap-3'
      } ${className}`}
      style={{
        borderColor: 'var(--dl-border-strong)',
        backgroundColor: 'var(--dl-card)',
      }}
    >
      {icon && (
        <div
          className="flex h-10 w-10 items-center justify-center rounded-lg border"
          style={{
            borderColor: 'var(--dl-border)',
            backgroundColor: 'var(--dl-subtle)',
            color: 'var(--dl-text-secondary)',
          }}
        >
          {icon}
        </div>
      )}
      <div className="space-y-1 max-w-md">
        <div
          className="text-[14px] font-semibold"
          style={{ color: 'var(--dl-text)' }}
        >
          {title}
        </div>
        {description && (
          <p
            className="text-[13px] leading-relaxed"
            style={{ color: 'var(--dl-text-muted)' }}
          >
            {description}
          </p>
        )}
      </div>
      {action && <div className="pt-1">{action}</div>}
    </div>
  );
};
