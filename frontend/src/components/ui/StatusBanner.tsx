import React from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, Info, RotateCw, X } from 'lucide-react';

export type StatusBannerVariant = 'info' | 'success' | 'warning' | 'error';

interface StatusBannerProps {
  variant?: StatusBannerVariant;
  title?: string;
  children: React.ReactNode;
  onRetry?: () => void;
  retryLabel?: string;
  onDismiss?: () => void;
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
  title,
  children,
  onRetry,
  retryLabel = '重试',
  onDismiss,
  className = '',
}) => {
  const { cls, role, Icon } = VARIANT_META[variant];
  return (
    <div
      role={role}
      className={`rounded-lg border px-3.5 py-2.5 flex items-start gap-2.5 text-[13px] leading-relaxed ${cls} ${className}`}
    >
      <Icon className="h-4 w-4 shrink-0 mt-0.5" />
      <div className="min-w-0 flex-1 space-y-0.5">
        {title && <div className="font-semibold">{title}</div>}
        <div className="break-words">{children}</div>
      </div>
      {(onRetry || onDismiss) && (
        <div className="flex items-center gap-1.5 shrink-0">
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1 rounded-md border border-current/25 px-2 py-0.5 text-[12px] font-medium hover:bg-black/5 dark:hover:bg-white/10"
            >
              <RotateCw className="h-3 w-3" />
              {retryLabel}
            </button>
          )}
          {onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              aria-label="关闭提示"
              className="rounded-md p-0.5 hover:bg-black/5 dark:hover:bg-white/10"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      )}
    </div>
  );
};
