import React from 'react';
import { AlertTriangle, Loader2, RefreshCw } from 'lucide-react';

interface BoundaryProps {
  label?: string;
  compact?: boolean;
  children: React.ReactNode;
}

interface BoundaryState {
  error: Error | null;
  retryKey: number;
}

class LazyErrorBoundary extends React.Component<BoundaryProps, BoundaryState> {
  state: BoundaryState = { error: null, retryKey: 0 };

  static getDerivedStateFromError(error: Error): Partial<BoundaryState> {
    return { error };
  }

  handleRetry = () => {
    this.setState((prev) => ({ error: null, retryKey: prev.retryKey + 1 }));
  };

  render() {
    if (this.state.error) {
      return (
        <div
          role="alert"
          className={`flex flex-col items-center justify-center gap-2.5 text-center ${
            this.props.compact ? 'p-4' : 'h-full min-h-[220px] p-8'
          }`}
        >
          <div
            className="inline-flex items-center gap-1.5 text-[13.5px] font-medium"
            style={{ color: 'var(--dl-status-err)' }}
          >
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{this.props.label ? `${this.props.label}加载失败` : '模块按需加载失败'}</span>
          </div>
          <p className="text-[12px] max-w-md break-words" style={{ color: 'var(--dl-text-muted)' }}>
            {this.state.error.message || '请重试加载，当前草稿与会话状态不会丢失。'}
          </p>
          <button
            type="button"
            onClick={this.handleRetry}
            className="dl-interactive inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>重新加载</span>
          </button>
        </div>
      );
    }
    return <React.Fragment key={this.state.retryKey}>{this.props.children}</React.Fragment>;
  }
}

export const LazyBoundary: React.FC<BoundaryProps> = ({ label, compact = false, children }) => (
  <LazyErrorBoundary label={label} compact={compact}>
    <React.Suspense
      fallback={
        <div
          className={`flex items-center justify-center gap-2 text-[13px] ${
            compact ? 'p-4' : 'h-full min-h-[180px] p-8'
          }`}
          style={{ color: 'var(--dl-text-muted)' }}
        >
          <Loader2 className="h-4 w-4 animate-spin shrink-0" />
          <span>{label ? `正在加载${label}…` : '正在按需加载…'}</span>
        </div>
      }
    >
      {children}
    </React.Suspense>
  </LazyErrorBoundary>
);
