import React from 'react';

export interface EmptyStateProps {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
  compact?: boolean;
  variant?: 'compact' | 'stage';
  bordered?: boolean;
  className?: string;
}

export const EmptyState: React.FC<EmptyStateProps> = ({
  icon,
  title,
  description,
  action,
  compact = false,
  variant,
  bordered,
  className = '',
}) => {
  const isStage = variant === 'stage';
  const isCompact = variant === 'compact' || (!isStage && compact);
  const showBorder = bordered ?? false;

  return (
    <div
      className={`flex flex-col items-center justify-center text-center ${
        isStage
          ? 'px-6 py-14 gap-3'
          : isCompact
            ? 'px-4 py-6 gap-2'
            : 'px-6 py-10 gap-3'
      } ${showBorder ? 'rounded-xl border' : ''} ${className}`}
      style={{
        borderColor: showBorder ? 'var(--dl-border)' : undefined,
        backgroundColor: showBorder ? 'var(--dl-card)' : 'transparent',
      }}
    >
      {icon && (
        <div
          className="flex shrink-0 items-center justify-center"
          style={{ color: 'var(--dl-text-muted)' }}
        >
          {icon}
        </div>
      )}
      <div className="space-y-1 max-w-md">
        <div
          className={
            isCompact ? 'text-[13px] font-medium' : 'text-[14px] font-semibold'
          }
          style={{ color: 'var(--dl-text)' }}
        >
          {title}
        </div>
        {description && (
          <p
            className={`${
              isCompact ? 'text-[12px]' : 'text-[13px]'
            } leading-relaxed`}
            style={{ color: 'var(--dl-text-muted)' }}
          >
            {description}
          </p>
        )}
      </div>
      {action && <div className="pt-1.5 flex items-center gap-2">{action}</div>}
    </div>
  );
};
