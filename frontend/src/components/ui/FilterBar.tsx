import React from 'react';
import { Search, X } from 'lucide-react';

export interface FilterBarProps {
  search?: string;
  onSearchChange?: (value: string) => void;
  searchPlaceholder?: string;
  searchAriaLabel?: string;
  searchWidthClass?: string;
  searchShortcut?: string;
  segments?: React.ReactNode;
  count?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}

export const FilterBar: React.FC<FilterBarProps> = ({
  search,
  onSearchChange,
  searchPlaceholder = '搜索…',
  searchAriaLabel = '搜索',
  searchWidthClass = 'w-56',
  searchShortcut,
  segments,
  count,
  actions,
  className = '',
}) => {
  const showSearch = typeof onSearchChange === 'function';
  const query = search ?? '';

  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-2 min-h-[32px] ${className}`}
    >
      <div className="flex flex-wrap items-center gap-2 min-w-0 flex-1">
        {showSearch && (
          <div className={`relative shrink-0 max-w-full ${searchWidthClass}`}>
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5"
              style={{ color: 'var(--dl-text-muted)' }}
            />
            <input
              type="text"
              value={query}
              onChange={(e) => onSearchChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape' && query) {
                  e.preventDefault();
                  e.stopPropagation();
                  onSearchChange('');
                }
              }}
              placeholder={searchPlaceholder}
              aria-label={searchAriaLabel}
              className="dl-interactive w-full h-[30px] rounded-lg border pl-8 pr-7 text-[12.5px] outline-none"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            />
            {query ? (
              <button
                type="button"
                onClick={() => onSearchChange('')}
                aria-label="清空搜索"
                className="dl-interactive absolute right-1.5 top-1/2 -translate-y-1/2 flex h-5 w-5 items-center justify-center rounded-[5px] hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                <X className="h-3 w-3" />
              </button>
            ) : (
              searchShortcut && (
                <kbd className="dl-kbd pointer-events-none absolute right-1.5 top-1/2 -translate-y-1/2">
                  {searchShortcut}
                </kbd>
              )
            )}
          </div>
        )}
        {segments && (
          <div className="flex items-center gap-1.5 min-w-0 overflow-x-auto no-scrollbar">
            {segments}
          </div>
        )}
        {count && (
          <span
            className="dl-tabular text-[12px] whitespace-nowrap shrink-0"
            style={{ color: 'var(--dl-text-muted)' }}
          >
            {count}
          </span>
        )}
      </div>
      {actions && (
        <div className="flex items-center gap-1.5 shrink-0">{actions}</div>
      )}
    </div>
  );
};
