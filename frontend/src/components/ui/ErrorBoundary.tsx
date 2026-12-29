import React from 'react';
import { AlertTriangle, RotateCw } from 'lucide-react';

interface ErrorBoundaryProps {
  children: React.ReactNode;
  fallbackTitle?: string;
}

interface ErrorBoundaryState {
  hasError: boolean;
  errorMessage: string;
}

export class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  constructor(props: ErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, errorMessage: '' };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      errorMessage: error?.message || '页面渲染出现未知异常',
    };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    console.error('[ProbeLab ErrorBoundary]', error, info);
  }

  handleReset = () => {
    this.setState({ hasError: false, errorMessage: '' });
  };

  render() {
    if (!this.state.hasError) return this.props.children;
    return (
      <div
        className="flex flex-1 min-h-[240px] w-full items-center justify-center p-6"
        style={{ backgroundColor: 'var(--dl-bg)', color: 'var(--dl-text)' }}
      >
        <div
          className="w-full max-w-md rounded-xl border p-6 space-y-4 text-center"
          style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)' }}
        >
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg border dl-status-err">
            <AlertTriangle className="h-5 w-5" />
          </div>
          <div className="space-y-1.5">
            <h2 className="text-[16px] font-semibold">
              {this.props.fallbackTitle || '界面组件加载失败'}
            </h2>
            <p className="text-[13px] leading-relaxed break-words" style={{ color: 'var(--dl-text-secondary)' }}>
              {this.state.errorMessage}
            </p>
          </div>
          <div className="flex items-center justify-center gap-2">
            <button
              type="button"
              onClick={this.handleReset}
              className="dl-interactive inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-[13px] font-medium hover:bg-[var(--dl-hover)]"
              style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
            >
              <RotateCw className="h-3.5 w-3.5" />
              重试渲染
            </button>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="dl-interactive dl-btn-primary rounded-lg px-3.5 py-1.5 text-[13px] font-medium"
            >
              重新加载页面
            </button>
          </div>
        </div>
      </div>
    );
  }
}
