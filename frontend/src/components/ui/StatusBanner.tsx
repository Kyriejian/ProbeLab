import React from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, Info, RotateCw, X } from 'lucide-react';

export type StatusBannerVariant = 'info' | 'success' | 'warning' | 'error';

export interface StatusBannerProps {
  variant?: StatusBannerVariant;
  appearance?: 'card' | 'inline';
  title?: string;
  children: React.ReactNode;
  action?: React.ReactNode;
  onRetry?: () => void;
  retryLabel?: string;
  onDismiss?: () => void;
  dismissLabel?: string;
  className?: string;
}

const VARIANT_META: Record<
  StatusBannerVariant,
  { cls: string; role: 'alert' | 'status'; Icon: React.FC<{ className?: string }> }
> = {
  info: { cls: 'dl-status-info', role: 'status', Icon: Info },
  success: { cls: 'dl-status-ok', role: 'status', Icon: CheckCircle2 },
  warning: { cls: 'dl-status-warn', role: 'status', Icon: AlertTriangle },
  error: { cls: 'dl-status-err', role: 'alert', Icon: AlertCircle },
};

export const StatusBanner: React.FC<StatusBannerProps> = ({
  variant = 'info',
  appearance = 'card',
  title,
  children,
  action,
  onRetry,
  retryLabel = '重试',
  onDismiss,
  dismissLabel = '关闭提示',
  className = '',
}) => {
  const { cls, role, Icon } = VARIANT_META[variant];
  const isInline = appearance === 'inline';

  return (
    <div
      role={role}
      className={`flex ${
        isInline
          ? 'items-center gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] leading-snug'
          : 'items-start gap-2.5 rounded-lg border px-3.5 py-2.5 text-[13px] leading-relaxed'
      } ${cls} ${className}`}
    >
      <Icon
        className={`shrink-0 ${isInline ? 'h-3.5 w-3.5' : 'h-4 w-4 mt-0.5'}`}
      />
      <div className="min-w-0 flex-1 space-y-0.5">
        {title && (
          <div className={isInline ? 'font-medium inline mr-1.5' : 'font-semibold'}>
            {title}
          </div>
        )}
        <div className={`${isInline && title ? 'inline' : ''} break-words`}>
          {children}
        </div>
      </div>
      {(action || onRetry || onDismiss) && (
        <div className="flex items-center gap-1 shrink-0">
          {action}
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="dl-interactive inline-flex items-center gap-1 rounded-md border border-current/25 px-2 py-0.5 text-[12px] font-medium hover:bg-black/5 dark:hover:bg-white/10"
            >
              <RotateCw className="h-3 w-3" />
              {retryLabel}
            </button>
          )}
          {onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              aria-label={dismissLabel}
              className="dl-interactive rounded-md p-0.5 opacity-80 hover:opacity-100 hover:bg-black/5 dark:hover:bg-white/10"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      )}
    </div>
  );
};
