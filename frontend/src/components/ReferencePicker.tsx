import React, { useEffect, useRef, useState } from 'react';
import {
  Blocks,
  BookOpen,
  FileBarChart2,
  FileCheck2,
  FileText,
  Lightbulb,
  Loader2,
  MessageSquare,
  BookMarked,
  Target,
  Terminal,
} from 'lucide-react';
import { api } from '../api';
import type { ReferenceItem, ReferenceKind } from '../types';

interface Props {
  projectId: string;
  conversationId?: string | null;
  query: string;
  compact: boolean;
  onSelect: (item: ReferenceItem) => void;
  onClose: () => void;
}

const KIND_ICON: Record<ReferenceKind, React.ReactNode> = {
  knowledge: <BookMarked className="h-3.5 w-3.5 text-emerald-500 shrink-0" />,
  file: <FileText className="h-3.5 w-3.5 text-sky-500 shrink-0" />,
  paper: <BookOpen className="h-3.5 w-3.5 text-violet-500 shrink-0" />,
  figure: <FileBarChart2 className="h-3.5 w-3.5 text-amber-500 shrink-0" />,
  brainstorm: <Lightbulb className="h-3.5 w-3.5 text-amber-500 shrink-0" />,
  thread: <MessageSquare className="h-3.5 w-3.5 text-zinc-500 shrink-0" />,
  cli: <Terminal className="h-3.5 w-3.5 text-indigo-500 shrink-0" />,
  skill: <Blocks className="h-3.5 w-3.5 text-cyan-500 shrink-0" />,
  mission: <Target className="h-3.5 w-3.5 text-rose-500 shrink-0" />,
  plan: <FileCheck2 className="h-3.5 w-3.5 text-emerald-500 shrink-0" />,
};

export const ReferencePicker: React.FC<Props> = ({
  projectId,
  conversationId,
  query,
  compact,
  onSelect,
  onClose,
}) => {
  const [items, setItems] = useState<ReferenceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeIdx, setActiveIdx] = useState(0);
  const [kindFilter, setKindFilter] = useState<string>('all');
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) {
        onClose();
      }
    };
    window.addEventListener('mousedown', onDown);
    return () => window.removeEventListener('mousedown', onDown);
  }, [onClose]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .searchReferences({
        projectId: projectId === 'all' ? 'default' : projectId,
        conversationId: conversationId || '',
        query,
        kind: kindFilter,
        limit: 24,
      })
      .then((res) => {
        if (!cancelled) {
          setItems(res.items);
          setActiveIdx(0);
        }
      })
      .catch(() => {
        if (!cancelled) setItems([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, conversationId, query, kindFilter]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActiveIdx((i) => (items.length ? (i + 1) % items.length : 0));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActiveIdx((i) => (items.length ? (i - 1 + items.length) % items.length : 0));
      } else if (e.key === 'Enter' && items[activeIdx]) {
        e.preventDefault();
        onSelect(items[activeIdx]);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [items, activeIdx, onSelect, onClose]);

  const tabs = [
    { id: 'all', label: '全部' },
    { id: 'knowledge', label: '知识卡' },
    { id: 'file', label: '文件' },
    { id: 'paper', label: '论文' },
    { id: 'figure', label: '图件' },
    { id: 'brainstorm', label: '头脑风暴' },
    { id: 'mission', label: '冲刺' },
    { id: 'plan', label: '方案' },
    { id: 'cli', label: 'CLI' },
    { id: 'skill', label: '技能' },
  ];

  return (
    <div
      ref={boxRef}
      className={`dl-popover dl-pop-in absolute left-0 right-0 z-50 rounded-2xl p-2 space-y-2 ${
        compact ? 'bottom-full mb-2' : 'top-full mt-2'
      }`}
    >
      <div className="flex items-center justify-between gap-2 px-1.5">
        <div className="flex flex-nowrap items-center gap-1 overflow-x-auto no-scrollbar">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => setKindFilter(t.id)}
              className="px-2 py-0.5 rounded-full text-[11.5px] whitespace-nowrap shrink-0 transition"
              style={{
                backgroundColor: kindFilter === t.id ? 'var(--dl-accent-soft)' : 'transparent',
                color: kindFilter === t.id ? 'var(--dl-accent)' : 'var(--dl-text-muted)',
                fontWeight: kindFilter === t.id ? 500 : 400,
              }}
            >
              {t.label}
            </button>
          ))}
        </div>
        <span className="text-[11px] font-mono shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
          ↑↓ 选择 · Enter 引用
        </span>
      </div>

      <div className="max-h-60 overflow-y-auto space-y-0.5">
        {loading ? (
          <div className="py-5 flex items-center justify-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> 检索科研对象…
          </div>
        ) : items.length === 0 ? (
          <div className="py-5 text-center text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            未匹配到科研对象（可先在项目总控沉淀知识卡或上传文件）
          </div>
        ) : (
          items.map((item, idx) => (
            <button
              key={item.uri}
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onMouseEnter={() => setActiveIdx(idx)}
              onClick={() => onSelect(item)}
              className="w-full flex items-center justify-between gap-3 px-2.5 py-1.5 rounded-xl text-left transition"
              style={{
                backgroundColor: idx === activeIdx ? 'var(--dl-hover)' : 'transparent',
              }}
            >
              <span className="flex items-center gap-2 min-w-0">
                {KIND_ICON[item.kind]}
                <span className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                  {item.label}
                </span>
              </span>
              <span className="flex items-center gap-2 shrink-0 max-w-[46%]">
                <span className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                  {item.subtitle}
                </span>
                <span
                  className="px-1.5 py-0.5 rounded text-[10.5px] font-medium shrink-0"
                  style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                >
                  {item.badge}
                </span>
              </span>
            </button>
          ))
        )}
      </div>
    </div>
  );
};
