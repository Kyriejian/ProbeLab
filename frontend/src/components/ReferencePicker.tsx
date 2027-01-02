import React, { useEffect, useRef, useState } from 'react';
import {
  Blocks,
  BookOpen,
  FileBarChart2,
  FileCheck2,
  FileText,
  FlaskConical,
  Gem,
  Library,
  Lightbulb,
  Loader2,
  MessageSquare,
  BookMarked,
  Target,
  Terminal,
} from 'lucide-react';
import { api } from '../api';
import { fetchVerifiedCrystals } from '../apiMatrixR7';
import type { ReferenceItem, ReferenceKind } from '../types';
import type { CrystalItem, CrystalOriginType } from '../types/r7Matrix';

type PickerKind = ReferenceKind | 'crystal';

interface PickerEntry extends Omit<ReferenceItem, 'kind'> {
  kind: PickerKind;
  crystalOrigin?: CrystalOriginType;
  citationKey?: string;
}

interface Props {
  projectId: string;
  conversationId?: string | null;
  query: string;
  compact: boolean;
  onSelect: (item: ReferenceItem) => void;
  onClose: () => void;
}

const KIND_ICON: Record<PickerKind, React.ReactNode> = {
  crystal: <Gem className="h-3.5 w-3.5 shrink-0" />,
  library_paper: <Library className="h-3.5 w-3.5 shrink-0" />,
  hypothesis: <FlaskConical className="h-3.5 w-3.5 shrink-0" />,
  knowledge: <BookMarked className="h-3.5 w-3.5 shrink-0" />,
  file: <FileText className="h-3.5 w-3.5 shrink-0" />,
  paper: <BookOpen className="h-3.5 w-3.5 shrink-0" />,
  figure: <FileBarChart2 className="h-3.5 w-3.5 shrink-0" />,
  brainstorm: <Lightbulb className="h-3.5 w-3.5 shrink-0" />,
  thread: <MessageSquare className="h-3.5 w-3.5 shrink-0" />,
  cli: <Terminal className="h-3.5 w-3.5 shrink-0" />,
  skill: <Blocks className="h-3.5 w-3.5 shrink-0" />,
  mission: <Target className="h-3.5 w-3.5 shrink-0" />,
  plan: <FileCheck2 className="h-3.5 w-3.5 shrink-0" />,
};

function crystalToEntry(c: CrystalItem): PickerEntry {
  const isLit = c.origin_type === 'literature';
  const parts: string[] = [];
  if (isLit) {
    if (c.citation_key) parts.push(`\\cite{${c.citation_key}}`);
    else if (c.doi) parts.push(c.doi);
    if (c.page_number) parts.push(`p.${c.page_number}`);
    if (!parts.length) parts.push('含文献溯源');
  } else {
    parts.push('内部结论 · 不生成 \\cite{}');
  }
  return {
    uri: `probelab://crystal/${c.id}`,
    kind: 'crystal',
    label: c.title,
    subtitle: parts.join(' · '),
    badge: isLit ? '文献结晶' : '内部结晶',
    pinned: Boolean(c.pinned),
    crystalOrigin: c.origin_type,
    citationKey: c.citation_key,
  };
}

export const ReferencePicker: React.FC<Props> = ({
  projectId,
  conversationId,
  query,
  compact,
  onSelect,
  onClose,
}) => {
  const [items, setItems] = useState<PickerEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeIdx, setActiveIdx] = useState(0);
  const [kindFilter, setKindFilter] = useState<PickerKind | 'all'>('all');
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
    const pid = projectId === 'all' ? 'default' : projectId;

    const load = async () => {
      if (kindFilter === 'crystal') {
        const res = await fetchVerifiedCrystals(pid, query, { allowNetworkWhenUnadvertised: true });
        if (!cancelled) {
          setItems(res.crystals.map(crystalToEntry));
          setActiveIdx(0);
        }
        return;
      }

      const [refRes, crysRes] = await Promise.all([
        api
          .searchReferences({
            projectId: pid,
            conversationId: conversationId || '',
            query,
            kind: kindFilter,
            limit: 24,
          })
          .catch(() => ({ items: [] as ReferenceItem[], count: 0 })),
        kindFilter === 'all'
          ? fetchVerifiedCrystals(pid, query)
          : Promise.resolve({ crystals: [] as CrystalItem[], available: false, source: 'unavailable' as const }),
      ]);

      if (!cancelled) {
        const seenUris = new Set<string>();
        const merged: PickerEntry[] = [];
        for (const entry of crysRes.crystals.slice(0, 6).map(crystalToEntry)) {
          if (seenUris.has(entry.uri)) continue;
          seenUris.add(entry.uri);
          merged.push(entry);
        }
        for (const item of refRes.items || []) {
          if (kindFilter === 'all' && item.uri.startsWith('probelab://crystal/') && seenUris.has(item.uri)) {
            continue;
          }
          if (seenUris.has(item.uri)) continue;
          seenUris.add(item.uri);
          merged.push({ ...item });
        }
        setItems(merged);
        setActiveIdx(0);
      }
    };

    void load().finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [projectId, conversationId, query, kindFilter]);

  const emitSelect = (entry: PickerEntry) => {
    onSelect({
      uri: entry.uri,
      kind: entry.kind as unknown as ReferenceKind,
      label: entry.label,
      subtitle: entry.subtitle,
      badge: entry.badge,
      pinned: entry.pinned,
    });
  };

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
        emitSelect(items[activeIdx]);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [items, activeIdx, onSelect, onClose]);

  const tabs: { id: PickerKind | 'all'; label: string }[] = [
    { id: 'all', label: '全部' },
    { id: 'crystal', label: '结晶' },
    { id: 'library_paper', label: '文献库' },
    { id: 'hypothesis', label: '假说' },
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
      className={`dl-popover dl-pop-in absolute left-0 right-0 z-50 rounded-xl p-2 space-y-2 ${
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
              className="px-2 py-0.5 rounded-md text-[11.5px] whitespace-nowrap shrink-0 transition"
              style={{
                backgroundColor: kindFilter === t.id ? 'var(--dl-sel)' : 'transparent',
                color: kindFilter === t.id ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                fontWeight: kindFilter === t.id ? 500 : 400,
              }}
            >
              {t.label}
            </button>
          ))}
        </div>
        <span className="hidden sm:inline text-[11.5px] font-mono shrink-0 dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
          ↑↓ · Enter
        </span>
      </div>

      <div className="max-h-60 overflow-y-auto space-y-0.5">
        {loading ? (
          <div className="py-5 flex items-center justify-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> 检索科研对象…
          </div>
        ) : items.length === 0 ? (
          <div className="py-5 text-center text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            {kindFilter === 'crystal'
              ? '当前项目暂无已核验结晶（可在文献对比矩阵或项目知识卡中一键沉淀）'
              : '未匹配到科研对象（可先在项目总控沉淀知识卡或上传文件）'}
          </div>
        ) : (
          items.map((item, idx) => {
            const active = idx === activeIdx;
            const isCrystal = item.kind === 'crystal';
            const isLitCrystal = isCrystal && item.crystalOrigin === 'literature';
            return (
              <button
                key={item.uri}
                type="button"
                data-testid={isCrystal ? `ref-picker-crystal-${item.uri.replace('probelab://crystal/', '')}` : undefined}
                onMouseDown={(e) => e.preventDefault()}
                onMouseEnter={() => setActiveIdx(idx)}
                onClick={() => emitSelect(item)}
                className="w-full flex items-center justify-between gap-3 px-2.5 py-1.5 rounded-lg text-left transition"
                style={{
                  backgroundColor: active ? 'var(--dl-hover)' : 'transparent',
                }}
              >
                <span className="flex items-center gap-2 min-w-0">
                  <span style={{ color: active ? 'var(--dl-accent)' : 'var(--dl-text-secondary)' }}>
                    {KIND_ICON[item.kind]}
                  </span>
                  <span className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                    {item.label}
                  </span>
                </span>
                <span className="flex items-center gap-2 shrink-0 max-w-[52%]">
                  <span className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                    {item.subtitle}
                  </span>
                  {isCrystal ? (
                    <span
                      className={`px-1.5 py-0.5 rounded-[5px] text-[11.5px] font-medium shrink-0 border ${
                        isLitCrystal ? 'dl-status-ok' : 'dl-pill-quiet border-[var(--dl-border-strong)]'
                      }`}
                      title={
                        isLitCrystal
                          ? '源自文献核验，含外部溯源信息'
                          : '项目内部结晶，不代表外部文献引用，不会生成 \\cite{}'
                      }
                    >
                      {item.badge}
                    </span>
                  ) : (
                    <span className="dl-pill-quiet px-1.5 py-0.5 rounded-[5px] text-[11.5px] font-medium shrink-0">
                      {item.badge}
                    </span>
                  )}
                </span>
              </button>
            );
          })
        )}
      </div>
    </div>
  );
};
