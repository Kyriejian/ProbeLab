import React from 'react';
import { EyeOff } from 'lucide-react';
import { Badge } from './ui';

export interface TopbarBreadcrumbProps {
  projectName: string;
  currentLabel: string;
  isChatView: boolean;
  isolated?: boolean;
  isRunning?: boolean;
  onProjectClick?: () => void;
}

export const TopbarBreadcrumb: React.FC<TopbarBreadcrumbProps> = ({
  projectName,
  currentLabel,
  isChatView,
  isolated = false,
  isRunning = false,
  onProjectClick,
}) => {
  const showProjectPrefix =
    Boolean(projectName) && projectName !== currentLabel;

  return (
    <nav
      aria-label="当前位置"
      data-testid="topbar-breadcrumb"
      className="flex items-center gap-1.5 pl-1 min-w-0 flex-1 overflow-hidden"
    >
      {showProjectPrefix && (
        <>
          <button
            type="button"
            onClick={onProjectClick}
            className="hidden sm:inline-flex items-center max-w-[148px] truncate rounded-md px-1.5 h-[24px] text-[13px] font-normal transition hover:bg-[var(--dl-hover)] shrink-0 cursor-pointer"
            style={{ color: 'var(--dl-text-muted)' }}
            title={`查看项目：${projectName}`}
          >
            <span className="truncate">{projectName}</span>
          </button>
          <span
            aria-hidden="true"
            className="hidden sm:inline text-[13px] select-none shrink-0"
            style={{ color: 'var(--dl-border-strong)' }}
          >
            /
          </span>
        </>
      )}

      <span
        className="text-[13px] sm:text-[13.5px] font-medium truncate min-w-0 tracking-[-0.01em]"
        style={{ color: 'var(--dl-text)' }}
        title={currentLabel}
      >
        {currentLabel}
      </span>

      {isChatView && isolated && (
        <Badge
          variant="neutral"
          size="sm"
          className="hidden sm:inline-flex shrink-0"
          icon={<EyeOff className="h-3 w-3" />}
          title="独立盲审隔离模式：本线程已屏蔽项目历史记忆与父线程先验结论"
        >
          盲审隔离
        </Badge>
      )}

      {isRunning && (
        <span
          className="h-1.5 w-1.5 rounded-full animate-pulse shrink-0"
          style={{ backgroundColor: 'var(--dl-accent)' }}
          title="任务运行中"
        />
      )}
    </nav>
  );
};
