import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArchiveRestore,
  BookOpenCheck,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Diamond,
  Edit3,
  FileText,
  Pin,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { apiCrystals, isCrystalRouteUnavailable } from '../apiCrystals';
import type {
  CrystalCounts,
  CrystalCreateInput,
  CrystalScope,
  CrystalSourceKind,
  CrystalStatus,
  CrystalType,
  ResearchCrystal,
} from '../types/r7Crystals';
import { Badge, EmptyState, IconButton, StatusBanner, ToggleSwitch } from './ui';

const CRYSTAL_TYPES: ReadonlyArray<{ value: CrystalType; label: string }> = [
  { value: 'insight', label: '洞察' },
  { value: 'formula', label: '公式' },
  { value: 'protocol', label: '实验协议' },
  { value: 'dataset_fact', label: '数据事实' },
  { value: 'pitfall', label: '避坑' },
  { value: 'literature_note', label: '文献摘录' },
];

const STATUS_TABS: ReadonlyArray<{ value: CrystalStatus | 'all'; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'verified', label: '已核验结晶' },
  { value: 'candidate', label: '待审阅候选' },
  { value: 'superseded', label: '已过时' },
];

const SOURCE_KIND_OPTIONS: ReadonlyArray<{
  value: CrystalSourceKind;
  label: string;
  origin: 'literature' | 'internal';
}> = [
  { value: 'research_note', label: '科研笔记（内部结论）', origin: 'internal' },
  { value: 'statistical_result', label: '统计结果（内部结论）', origin: 'internal' },
  { value: 'repro_verification', label: '复现核验（内部结论）', origin: 'internal' },
  { value: 'figure_artifact', label: '图表产物（内部结论）', origin: 'internal' },
  { value: 'literature_quote', label: '文献原文摘录', origin: 'literature' },
];

const STATUS_META: Record<
  CrystalStatus,
  { label: string; badgeVariant: 'ok' | 'warn' | 'neutral' }
> = {
  verified: { label: '已核验结晶', badgeVariant: 'ok' },
  candidate: { label: '待审阅候选', badgeVariant: 'warn' },
  superseded: { label: '已过时', badgeVariant: 'neutral' },
};

const TYPE_LABEL_MAP = new Map<CrystalType, string>(
  CRYSTAL_TYPES.map((t) => [t.value, t.label]),
);

const SOURCE_KIND_LABEL_MAP = new Map<CrystalSourceKind, string>([
  ['literature_quote', '文献原文摘录'],
  ['statistical_result', '统计结果'],
  ['repro_verification', '复现核验'],
  ['figure_artifact', '图表产物'],
  ['research_note', '研究记录'],
]);

function isLiteratureOrigin(item: ResearchCrystal): boolean {
  return item.source_kind === 'literature_quote';
}

function formatUpdatedAt(ts?: number): string {
  if (!ts || !Number.isFinite(ts)) return '';
  const date = new Date(ts > 1e12 ? ts : ts * 1000);
  if (Number.isNaN(date.getTime())) return '';
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function parseTagsInput(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of raw.split(/[,，]/)) {
    const clean = part.trim().slice(0, 60);
    if (!clean) continue;
    const key = clean.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(clean);
    if (out.length >= 24) break;
  }
  return out;
}

function formatCrystalMention(item: ResearchCrystal): string {
  const safeTitle = (item.title || '未命名结晶').replace(/[\[\]\r\n]/g, ' ').trim();
  return `@[${safeTitle}](probelab://crystal/${item.id})`;
}

interface FormState {
  title: string;
  content: string;
  crystal_type: CrystalType;
  scope: CrystalScope;
  source_kind: CrystalSourceKind;
  source_label: string;
  source_uri: string;
  citation_key: string;
  evidence_quote: string;
  tags_text: string;
}

const EMPTY_FORM: FormState = {
  title: '',
  content: '',
  crystal_type: 'insight',
  scope: 'project',
  source_kind: 'research_note',
  source_label: '',
  source_uri: '',
  citation_key: '',
  evidence_quote: '',
  tags_text: '',
};

const inputCls =
  'h-[34px] w-full rounded-lg border px-2.5 text-[13px] outline-none dl-interactive bg-[var(--dl-subtle)] border-[var(--dl-border)] text-[var(--dl-text)] focus:border-[var(--dl-border-strong)]';

const textareaCls =
  'w-full rounded-lg border px-3 py-2 text-[13px] outline-none dl-interactive bg-[var(--dl-subtle)] border-[var(--dl-border)] text-[var(--dl-text)] focus:border-[var(--dl-border-strong)] leading-relaxed';

export interface OpenCrystalsEventDetail {
  projectId?: string;
  q?: string;
  seedContent?: string;
  crystalId?: string;
  createMode?: boolean;
}

export interface CrystalDrawerProps {
  open?: boolean;
  projectId?: string;
  seedContent?: string;
  initialQuery?: string;
  initialCrystalId?: string | null;
  onClose?: () => void;
  onInsert?: (text: string, crystal?: ResearchCrystal) => void | boolean | Promise<void | boolean>;
}

export const CrystalDrawer: React.FC<CrystalDrawerProps> = ({
  open: controlledOpen,
  projectId = 'default',
  seedContent = '',
  initialQuery = '',
  initialCrystalId = null,
  onClose,
  onInsert,
}) => {
  const [eventOpen, setEventOpen] = useState(false);
  const [eventProjectId, setEventProjectId] = useState(projectId);
  const [eventQuery, setEventQuery] = useState('');
  const [highlightId, setHighlightId] = useState<string | null>(null);

  const open = controlledOpen ?? eventOpen;
  const activeProjectId = controlledOpen === undefined ? eventProjectId : projectId;

  const [items, setItems] = useState<ResearchCrystal[]>([]);
  const [counts, setCounts] = useState<CrystalCounts | null>(null);
  const [loading, setLoading] = useState(false);
  const [offlineNote, setOfflineNote] = useState('');
  const [errorNote, setErrorNote] = useState('');
  const [actionToast, setActionToast] = useState('');

  const [statusFilter, setStatusFilter] = useState<CrystalStatus | 'all'>('all');
  const [typeFilter, setTypeFilter] = useState<CrystalType | 'all'>('all');
  const [query, setQuery] = useState('');

  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);

  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const fetchAbortRef = useRef<AbortController | null>(null);
  const fetchSeqRef = useRef(0);
  const cardRefs = useRef<Map<string, HTMLElement>>(new Map());

  const showToast = useCallback((msg: string) => {
    setActionToast(msg);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setActionToast(''), 2000);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
      fetchAbortRef.current?.abort();
    };
  }, []);

  const handleClose = useCallback(() => {
    setEventOpen(false);
    setConfirmDeleteId(null);
    onClose?.();
  }, [onClose]);

  useEffect(() => {
    const onOpenEvent = (event: Event) => {
      const detail = (event as CustomEvent<OpenCrystalsEventDetail>).detail || {};
      if (detail.projectId) setEventProjectId(detail.projectId);
      else setEventProjectId(projectId);
      if (typeof detail.q === 'string') setEventQuery(detail.q);
      else setEventQuery('');
      if (detail.crystalId) {
        setHighlightId(detail.crystalId);
        setStatusFilter('all');
        setTypeFilter('all');
      } else {
        setHighlightId(null);
      }
      if (detail.seedContent) {
        setEditingId(null);
        setForm({ ...EMPTY_FORM, content: detail.seedContent });
        setFormOpen(true);
      } else if (detail.createMode) {
        setEditingId(null);
        setForm(EMPTY_FORM);
        setFormOpen(true);
      }
      setEventOpen(true);
    };
    window.addEventListener('probelab:open-crystals', onOpenEvent);
    return () => window.removeEventListener('probelab:open-crystals', onOpenEvent);
  }, [projectId]);

  useEffect(() => {
    if (!open) return;
    if (eventQuery) setQuery(eventQuery);
    else if (initialQuery) setQuery(initialQuery);
  }, [open, eventQuery, initialQuery]);

  useEffect(() => {
    if (!open || !initialCrystalId) return;
    setHighlightId(initialCrystalId);
    setStatusFilter('all');
    setTypeFilter('all');
  }, [open, initialCrystalId]);

  useEffect(() => {
    if (!open || !seedContent) return;
    setEditingId(null);
    setForm((cur) => ({ ...cur, content: seedContent }));
    setFormOpen(true);
  }, [open, seedContent]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        if (confirmDeleteId) {
          setConfirmDeleteId(null);
          return;
        }
        handleClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, confirmDeleteId, handleClose]);

  const fetchCrystals = useCallback(async () => {
    if (!activeProjectId) return;
    fetchAbortRef.current?.abort();
    const controller = new AbortController();
    fetchAbortRef.current = controller;
    const seq = ++fetchSeqRef.current;
    setLoading(true);
    setErrorNote('');
    try {
      const res = await apiCrystals.list(
        {
          project_id: activeProjectId,
          status: statusFilter,
          crystal_type: typeFilter,
          q: query,
          include_global: true,
          limit: 200,
        },
        controller.signal,
      );
      if (controller.signal.aborted || fetchSeqRef.current !== seq) return;
      setItems(Array.isArray(res.crystals) ? res.crystals : []);
      setCounts(res.counts || null);
      setOfflineNote('');
    } catch (err) {
      if (controller.signal.aborted || fetchSeqRef.current !== seq) return;
      setItems([]);
      setCounts(null);
      if (isCrystalRouteUnavailable(err)) {
        setOfflineNote('结晶后端服务尚未启用或当前为离线模式，待服务就绪后刷新即可使用。');
      } else {
        setErrorNote(err instanceof Error ? err.message : '加载结晶列表失败。');
      }
    } finally {
      if (!controller.signal.aborted && fetchSeqRef.current === seq) setLoading(false);
    }
  }, [activeProjectId, statusFilter, typeFilter, query]);

  useEffect(() => {
    if (!open) {
      fetchAbortRef.current?.abort();
      return;
    }
    const timer = window.setTimeout(
      () => {
        void fetchCrystals();
      },
      query.trim() ? 180 : 0,
    );
    return () => {
      window.clearTimeout(timer);
      fetchAbortRef.current?.abort();
    };
  }, [open, query, fetchCrystals]);

  useEffect(() => {
    if (!open || !highlightId || !items.length) return;
    const target = cardRefs.current.get(highlightId);
    if (!target) return;
    target.scrollIntoView({ block: 'center', behavior: 'smooth' });
    const t = window.setTimeout(() => setHighlightId(null), 2200);
    return () => window.clearTimeout(t);
  }, [open, highlightId, items]);

  const computedCounts = useMemo<CrystalCounts>(() => {
    if (counts) return counts;
    return {
      total: items.length,
      verified: items.filter((c) => c.status === 'verified').length,
      candidate: items.filter((c) => c.status === 'candidate').length,
      superseded: items.filter((c) => c.status === 'superseded').length,
      pinned: items.filter((c) => c.pinned).length,
      auto_recall_active: items.filter((c) => c.status === 'verified' && c.auto_recall).length,
    };
  }, [counts, items]);

  const editingCrystal = useMemo(
    () => (editingId ? items.find((row) => row.id === editingId) || null : null),
    [editingId, items],
  );

  const openCreateForm = () => {
    if (formOpen && !editingId) {
      setFormOpen(false);
      return;
    }
    setEditingId(null);
    setForm({ ...EMPTY_FORM, content: seedContent || '' });
    setFormOpen(true);
  };

  const openEditForm = (item: ResearchCrystal) => {
    setEditingId(item.id);
    setForm({
      title: item.title,
      content: item.content,
      crystal_type: item.crystal_type,
      scope: item.scope,
      source_kind: item.source_kind,
      source_label: item.source_label || '',
      source_uri: item.source_uri || '',
      citation_key: item.citation_key || '',
      evidence_quote: item.evidence_quote || '',
      tags_text: (item.tags || []).join(', '),
    });
    setFormOpen(true);
  };

  const handleSaveForm = async () => {
    const cleanTitle = form.title.trim();
    if (!cleanTitle) {
      setErrorNote('请填写科研结晶标题。');
      return;
    }
    setSaving(true);
    setErrorNote('');
    const common = {
      title: cleanTitle,
      content: form.content.trim(),
      crystal_type: form.crystal_type,
      scope: form.scope,
      source_kind: form.source_kind,
      source_label: form.source_label.trim(),
      source_uri: form.source_uri.trim(),
      citation_key: form.citation_key.trim(),
      evidence_quote: form.evidence_quote.trim(),
      tags: parseTagsInput(form.tags_text),
    };
    try {
      if (editingId) {
        const res = await apiCrystals.update(editingId, common);
        setItems((cur) => cur.map((row) => (row.id === editingId ? res.crystal : row)));
        showToast('已更新科研结晶');
      } else {
        const payload: CrystalCreateInput = {
          ...common,
          project_id: activeProjectId,
          status: 'candidate',
          auto_recall: false,
          pinned: false,
        };
        await apiCrystals.create(payload);
        showToast('已保存为待审阅候选');
      }
      setForm(EMPTY_FORM);
      setEditingId(null);
      setFormOpen(false);
      void fetchCrystals();
    } catch (err) {
      setErrorNote(
        isCrystalRouteUnavailable(err)
          ? '结晶后端服务暂不可用，保存未生效。'
          : err instanceof Error
            ? err.message
            : '保存未成功，请稍后重试。',
      );
    } finally {
      setSaving(false);
    }
  };

  const handlePatch = async (item: ResearchCrystal, patch: Partial<ResearchCrystal>, toastMsg?: string) => {
    setErrorNote('');
    try {
      const res = await apiCrystals.update(item.id, patch);
      const updated = res.crystal;
      setItems((cur) => cur.map((row) => (row.id === item.id ? updated : row)));
      setCounts((prev) => {
        if (!prev) return null;
        const next: CrystalCounts = { ...prev };
        if (item.status !== updated.status) {
          next[item.status] = Math.max(0, next[item.status] - 1);
          next[updated.status] = next[updated.status] + 1;
        }
        if (Boolean(item.pinned) !== Boolean(updated.pinned)) {
          next.pinned = Math.max(0, next.pinned + (updated.pinned ? 1 : -1));
        }
        const wasRecall = item.status === 'verified' && Boolean(item.auto_recall);
        const nowRecall = updated.status === 'verified' && Boolean(updated.auto_recall);
        if (wasRecall !== nowRecall) {
          next.auto_recall_active = Math.max(0, next.auto_recall_active + (nowRecall ? 1 : -1));
        }
        return next;
      });
      if (toastMsg) showToast(toastMsg);
      if (patch.status) void fetchCrystals();
    } catch (err) {
      setErrorNote(
        isCrystalRouteUnavailable(err)
          ? '结晶后端服务暂不可用，状态未变更。'
          : err instanceof Error
            ? err.message
            : '更新未成功，请稍后重试。',
      );
    }
  };

  const handleDelete = async (id: string) => {
    setErrorNote('');
    try {
      const removed = items.find((row) => row.id === id);
      await apiCrystals.remove(id);
      setItems((cur) => cur.filter((row) => row.id !== id));
      setCounts((prev) => {
        if (!prev || !removed) return null;
        const next: CrystalCounts = {
          ...prev,
          total: Math.max(0, prev.total - 1),
          [removed.status]: Math.max(0, prev[removed.status] - 1),
          pinned: removed.pinned ? Math.max(0, prev.pinned - 1) : prev.pinned,
          auto_recall_active:
            removed.status === 'verified' && removed.auto_recall
              ? Math.max(0, prev.auto_recall_active - 1)
              : prev.auto_recall_active,
        };
        return next;
      });
      setConfirmDeleteId(null);
      showToast('已删除科研结晶');
    } catch (err) {
      setErrorNote(
        isCrystalRouteUnavailable(err)
          ? '结晶后端服务暂不可用，删除未生效。'
          : err instanceof Error
            ? err.message
            : '删除未成功，请稍后重试。',
      );
    }
  };

  const handleInsert = async (item: ResearchCrystal) => {
    const mention = formatCrystalMention(item);
    if (onInsert) {
      const inserted = await onInsert(mention, item);
      if (inserted === false) return;
    } else {
      window.dispatchEvent(
        new CustomEvent('probelab:insert-crystal', { detail: { text: mention, crystal: item } }),
      );
    }
    showToast('已插入对话引用');
  };

  const handleCopy = async (item: ResearchCrystal) => {
    const mention = formatCrystalMention(item);
    try {
      await navigator.clipboard?.writeText(mention);
      setCopiedId(item.id);
      showToast('已复制结晶引用');
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        setCopiedId((cur) => (cur === item.id ? null : cur));
      }, 1600);
    } catch {
      showToast('剪贴板不可用，请点击插入对话');
    }
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[60] flex justify-end bg-black/35 dl-overlay-in"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) handleClose();
      }}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="结晶区审阅与召回"
        data-testid="crystal-drawer"
        className="dl-popover flex h-full w-full max-w-[780px] flex-col border-l dl-sheet-in"
        style={{
          borderColor: 'var(--dl-border)',
          backgroundColor: 'var(--dl-bg)',
          color: 'var(--dl-text)',
        }}
      >
        {/* Header */}
        <div
          role="region"
          aria-label="结晶区抽屉顶栏"
          className="flex items-center justify-between gap-3 border-b px-5 py-3.5 shrink-0"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <span
              className="h-8 w-8 rounded-lg border flex items-center justify-center shrink-0"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
            >
              <Diamond className="h-4 w-4" style={{ color: 'var(--dl-text)' }} />
            </span>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h2 className="text-[15.5px] font-semibold tracking-[-0.01em] truncate">
                  结晶区
                </h2>
                <span
                  className="text-[11.5px] dl-tabular rounded-full border px-2 py-0.5 shrink-0"
                  style={{
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text-secondary)',
                    backgroundColor: 'var(--dl-sidebar)',
                  }}
                >
                  已核验 {computedCounts.verified} · 待审 {computedCounts.candidate}
                </span>
              </div>
              <p className="text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                仅「已核验结晶」且开启开关的条目会参与 Agent 自动召回
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1 shrink-0">
            <IconButton
              size="md"
              label="刷新结晶列表"
              icon={<RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />}
              onClick={() => void fetchCrystals()}
            />
            <IconButton
              size="md"
              label="关闭结晶区"
              icon={<X className="h-4 w-4" />}
              onClick={handleClose}
            />
          </div>
        </div>

        {/* Filters */}
        <div
          className="space-y-2.5 border-b px-5 py-3 shrink-0"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div
              role="tablist"
              aria-label="结晶审阅状态筛选"
              className="inline-flex flex-wrap items-center gap-1 rounded-lg border p-0.5"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-bg)' }}
            >
              {STATUS_TABS.map((tab) => {
                const active = statusFilter === tab.value;
                return (
                  <button
                    key={tab.value}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setStatusFilter(tab.value)}
                    className="dl-interactive rounded-md px-2.5 py-1 text-[12px] whitespace-nowrap"
                    style={{
                      backgroundColor: active ? 'var(--dl-sel)' : 'transparent',
                      color: active ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                      fontWeight: active ? 500 : 400,
                    }}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            {actionToast && (
              <span
                role="status"
                className="text-[12px] px-2.5 py-1 rounded-md border dl-fade-up"
                style={{
                  borderColor: 'var(--dl-status-ok-border)',
                  backgroundColor: 'var(--dl-status-ok-bg)',
                  color: 'var(--dl-status-ok)',
                }}
              >
                {actionToast}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5" aria-label="科研结晶类型筛选">
            {CRYSTAL_TYPES.map((ct) => {
              const active = typeFilter === ct.value;
              return (
                <button
                  key={ct.value}
                  type="button"
                  onClick={() => setTypeFilter((cur) => (cur === ct.value ? 'all' : ct.value))}
                  className="dl-interactive rounded-full border px-2.5 py-0.5 text-[11.5px] whitespace-nowrap"
                  style={{
                    borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                    backgroundColor: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    fontWeight: active ? 500 : 400,
                  }}
                >
                  {ct.label}
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-2">
            <label
              className="flex min-w-0 flex-1 items-center gap-2 rounded-lg border px-2.5 h-[34px] focus-within:border-[var(--dl-border-strong)]"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="搜索结晶"
                placeholder="检索标题、结论、证据原文或引用键…"
                className="dl-input-bare h-full min-w-0 flex-1 bg-transparent text-[13px] outline-none"
                style={{ color: 'var(--dl-text)' }}
              />
              {query && (
                <button
                  type="button"
                  aria-label="清空结晶搜索"
                  onClick={() => setQuery('')}
                  className="opacity-70 hover:opacity-100"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </label>

            <button
              type="button"
              onClick={openCreateForm}
              className={`dl-btn h-[34px] shrink-0 ${formOpen && !editingId ? 'dl-btn-secondary' : 'dl-btn-primary'}`}
            >
              {formOpen && !editingId ? (
                <ChevronUp className="h-3.5 w-3.5" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              <span>新建科研结晶</span>
            </button>
          </div>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 min-h-0 overflow-y-auto px-5 py-4 space-y-3">
          {formOpen && (
            <section
              aria-label={editingId ? '编辑科研结晶' : '新建科研结晶'}
              className="rounded-xl border p-4 space-y-3 dl-fade-up"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <div className="flex items-center justify-between">
                <h3 className="text-[13.5px] font-semibold">
                  {editingId ? '编辑科研结晶' : '新建科研结晶（默认入待审阅候选）'}
                </h3>
                <button
                  type="button"
                  aria-label="收起表单"
                  onClick={() => {
                    setFormOpen(false);
                    setEditingId(null);
                  }}
                  className="p-1 rounded-md hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  <ChevronDown className="h-4 w-4" />
                </button>
              </div>

              {editingCrystal?.status === 'verified' && (
                <StatusBanner appearance="inline" variant="warning">
                  修改标题、正文、来源或证据摘录后，系统将自动撤销当前核验状态并退回候选态，需重新人工核验。
                </StatusBanner>
              )}

              <input
                aria-label="结晶标题"
                value={form.title}
                onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
                placeholder="一句话概括科研结论、公式或实验约束"
                className={inputCls}
              />

              <textarea
                aria-label="结晶内容"
                rows={3}
                value={form.content}
                onChange={(e) => setForm((f) => ({ ...f, content: e.target.value }))}
                placeholder="详细结论、适用边界、参数条件与可复现说明"
                className={textareaCls}
              />

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <select
                  aria-label="结晶类型"
                  value={form.crystal_type}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, crystal_type: e.target.value as CrystalType }))
                  }
                  className={inputCls}
                >
                  {CRYSTAL_TYPES.map((ct) => (
                    <option key={ct.value} value={ct.value}>
                      {ct.label}
                    </option>
                  ))}
                </select>

                <select
                  aria-label="学术来源类型"
                  value={form.source_kind}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, source_kind: e.target.value as CrystalSourceKind }))
                  }
                  className={inputCls}
                >
                  {SOURCE_KIND_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>

                <select
                  aria-label="作用域"
                  value={form.scope}
                  onChange={(e) => setForm((f) => ({ ...f, scope: e.target.value as CrystalScope }))}
                  className={inputCls}
                >
                  <option value="project">当前项目</option>
                  <option value="global">全局通用</option>
                </select>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <input
                  aria-label="溯源标签"
                  value={form.source_label}
                  onChange={(e) => setForm((f) => ({ ...f, source_label: e.target.value }))}
                  placeholder="溯源标签（如实验批次、DOI 或表名）"
                  className={inputCls}
                />
                <input
                  aria-label="引用键"
                  value={form.citation_key}
                  onChange={(e) => setForm((f) => ({ ...f, citation_key: e.target.value }))}
                  placeholder="BibTeX 引用键（可选，须源自文献库）"
                  className={`${inputCls} font-mono`}
                />
              </div>

              <textarea
                aria-label="原文证据摘录"
                rows={2}
                value={form.evidence_quote}
                onChange={(e) => setForm((f) => ({ ...f, evidence_quote: e.target.value }))}
                placeholder="原文证据摘录（文献摘录请保留精确引文）"
                className={textareaCls}
              />

              <input
                aria-label="标签"
                value={form.tags_text}
                onChange={(e) => setForm((f) => ({ ...f, tags_text: e.target.value }))}
                placeholder="标签（逗号分隔，如 catalysis, XPS, baseline）"
                className={inputCls}
              />

              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    setFormOpen(false);
                    setEditingId(null);
                  }}
                  className="dl-btn dl-btn-outline dl-btn-sm"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSaveForm()}
                  className="dl-btn dl-btn-primary dl-btn-sm"
                >
                  {saving ? '保存中…' : editingId ? '保存修改' : '保存为待审阅候选'}
                </button>
              </div>
            </section>
          )}

          {offlineNote && (
            <StatusBanner appearance="inline" variant="info">
              {offlineNote}
            </StatusBanner>
          )}

          {errorNote && (
            <StatusBanner
              appearance="inline"
              variant="error"
              onDismiss={() => setErrorNote('')}
            >
              {errorNote}
            </StatusBanner>
          )}

          {!loading && !offlineNote && items.length === 0 && (
            <EmptyState
              compact
              title="当前筛选条件下暂无科研结晶"
              description="可将已核验的实验结论、公式边界、避坑经验或文献原文摘录沉淀至结晶区。"
            />
          )}

          {items.map((item) => {
            const litOrigin = isLiteratureOrigin(item);
            const statusInfo = STATUS_META[item.status] || STATUS_META.candidate;
            const autoRecallEnabled = item.status === 'verified' && item.auto_recall;
            const highlighted = highlightId === item.id;
            const updatedStr = formatUpdatedAt(item.updated_at);
            const integrityMeta = item as ResearchCrystal & {
              content_sha256?: string;
              verification_invalidated_reason?: string;
            };
            const shaShort =
              typeof integrityMeta.content_sha256 === 'string' && integrityMeta.content_sha256.trim()
                ? integrityMeta.content_sha256.trim().slice(0, 8)
                : '';
            const invalidatedReason =
              typeof integrityMeta.verification_invalidated_reason === 'string'
                ? integrityMeta.verification_invalidated_reason.trim()
                : '';

            return (
              <article
                key={item.id}
                ref={(el) => {
                  if (el) cardRefs.current.set(item.id, el);
                  else cardRefs.current.delete(item.id);
                }}
                className="rounded-xl border p-4 space-y-2.5 transition-colors duration-200"
                style={{
                  borderColor: highlighted ? 'var(--dl-accent)' : 'var(--dl-border)',
                  backgroundColor: highlighted ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                }}
              >
                {/* Top metadata badges */}
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {/* Strict academic origin distinction */}
                      <span
                        className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11.5px] font-medium"
                        style={
                          litOrigin
                            ? {
                                borderColor: 'var(--dl-status-info-border)',
                                backgroundColor: 'var(--dl-status-info-bg)',
                                color: 'var(--dl-status-info)',
                              }
                            : {
                                borderColor: 'var(--dl-border)',
                                backgroundColor: 'var(--dl-sidebar)',
                                color: 'var(--dl-text-secondary)',
                              }
                        }
                      >
                        {litOrigin ? (
                          <BookOpenCheck className="h-3 w-3 shrink-0" />
                        ) : (
                          <FileText className="h-3 w-3 shrink-0" />
                        )}
                        <span>{litOrigin ? '文献原文摘录' : '内部科研结论'}</span>
                      </span>

                      <Badge variant={statusInfo.badgeVariant} size="sm">
                        {statusInfo.label}
                      </Badge>

                      <span
                        className="text-[11.5px] px-1.5 py-0.5 rounded-md"
                        style={{
                          backgroundColor: 'var(--dl-wash-bg)',
                          color: 'var(--dl-text-secondary)',
                        }}
                      >
                        {TYPE_LABEL_MAP.get(item.crystal_type) || item.crystal_type}
                      </span>

                      {item.scope === 'global' && (
                        <span
                          className="text-[11.5px] rounded-md border px-1.5 py-0.5"
                          style={{
                            borderColor: 'var(--dl-border-soft)',
                            color: 'var(--dl-text-muted)',
                          }}
                        >
                          全局
                        </span>
                      )}

                      {item.citation_key && (
                        <span
                          className="font-mono text-[11.5px] rounded-md px-1.5 py-0.5"
                          style={{
                            backgroundColor: 'var(--dl-code-inline-bg)',
                            color: 'var(--dl-text-secondary)',
                          }}
                        >
                          @{item.citation_key}
                        </span>
                      )}
                    </div>

                    <h3
                      className="text-[14px] font-semibold leading-snug"
                      style={{ color: 'var(--dl-text)' }}
                    >
                      {item.title}
                    </h3>
                  </div>

                  <button
                    type="button"
                    disabled={item.status === 'superseded'}
                    aria-label={item.pinned ? '取消置顶' : '置顶结晶'}
                    onClick={() => void handlePatch(item, { pinned: !item.pinned })}
                    className="dl-interactive inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11.5px] shrink-0 disabled:opacity-40"
                    style={{
                      borderColor: item.pinned ? 'var(--dl-border-strong)' : 'var(--dl-border)',
                      backgroundColor: item.pinned ? 'var(--dl-sel)' : 'transparent',
                      color: item.pinned ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                    }}
                  >
                    <Pin className="h-3 w-3" />
                    <span>{item.pinned ? '已置顶' : '置顶'}</span>
                  </button>
                </div>

                {/* Body */}
                {item.content && (
                  <p
                    className="whitespace-pre-wrap text-[13px] leading-relaxed"
                    style={{ color: 'var(--dl-text)' }}
                  >
                    {item.content}
                  </p>
                )}

                {item.evidence_quote && (
                  <blockquote
                    className="border-l-2 pl-3 py-0.5 text-[12px] leading-relaxed rounded-r-md"
                    style={{
                      borderColor: litOrigin ? 'var(--dl-status-info)' : 'var(--dl-border-strong)',
                      backgroundColor: 'var(--dl-wash-bg)',
                      color: 'var(--dl-text-secondary)',
                    }}
                  >
                    “{item.evidence_quote}”
                  </blockquote>
                )}

                {invalidatedReason && (
                  <div
                    className="rounded-md border px-2.5 py-1.5 text-[11.5px] leading-snug"
                    style={{
                      borderColor: 'var(--dl-status-warn-border)',
                      backgroundColor: 'var(--dl-status-warn-bg)',
                      color: 'var(--dl-status-warn)',
                    }}
                  >
                    核验已自动失效：{invalidatedReason}
                  </div>
                )}

                {/* Provenance & tags */}
                <div
                  className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px]"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  <span>
                    来源类别：{SOURCE_KIND_LABEL_MAP.get(item.source_kind) || item.source_kind}
                  </span>
                  {item.source_label && <span className="truncate">溯源：{item.source_label}</span>}
                  {shaShort && (
                    <span
                      className="font-mono rounded px-1.5 py-0.5"
                      title={integrityMeta.content_sha256}
                      style={{
                        backgroundColor: 'var(--dl-code-inline-bg)',
                        color: 'var(--dl-text-secondary)',
                      }}
                    >
                      SHA {shaShort}
                    </span>
                  )}
                  {item.usage_count > 0 && (
                    <span className="dl-tabular">已召回 {item.usage_count} 次</span>
                  )}
                  {updatedStr && <span className="dl-tabular">{updatedStr}</span>}
                  {item.supersedes_id && (
                    <span className="font-mono">替代 {item.supersedes_id}</span>
                  )}
                </div>

                {item.tags && item.tags.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {item.tags.map((tag) => (
                      <span
                        key={tag}
                        className="rounded-md px-1.5 py-0.5 text-[11.5px]"
                        style={{
                          backgroundColor: 'var(--dl-wash-bg)',
                          color: 'var(--dl-text-secondary)',
                        }}
                      >
                        #{tag}
                      </span>
                    ))}
                  </div>
                )}

                {/* Footer controls */}
                <div
                  className="flex flex-wrap items-center justify-between gap-2.5 border-t pt-2.5"
                  style={{ borderColor: 'var(--dl-border-soft)' }}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <ToggleSwitch
                      size="sm"
                      checked={autoRecallEnabled}
                      disabled={item.status !== 'verified'}
                      ariaLabel={`自动注入 Agent 记忆：${item.title}`}
                      onChange={(checked) =>
                        void handlePatch(
                          item,
                          { auto_recall: checked },
                          checked ? '已启用自动召回' : '已暂停自动召回',
                        )
                      }
                      label={
                        <span
                          className="text-[12px]"
                          style={{
                            color:
                              item.status === 'verified'
                                ? 'var(--dl-text-secondary)'
                                : 'var(--dl-text-muted)',
                          }}
                        >
                          自动注入 Agent 记忆
                          {item.status !== 'verified' ? '（核验后可用）' : ''}
                        </span>
                      }
                    />
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    {item.status === 'candidate' && (
                      <button
                        type="button"
                        onClick={() =>
                          void handlePatch(item, { status: 'verified' }, '已核验通过')
                        }
                        className="dl-btn dl-btn-sm dl-btn-primary"
                      >
                        <Check className="h-3.5 w-3.5" />
                        <span>核验通过</span>
                      </button>
                    )}

                    {item.status !== 'superseded' ? (
                      <button
                        type="button"
                        onClick={() =>
                          void handlePatch(
                            item,
                            { status: 'superseded', auto_recall: false, pinned: false },
                            '已标记为被替代',
                          )
                        }
                        className="dl-btn dl-btn-sm dl-btn-outline"
                      >
                        标记被替代
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() =>
                          void handlePatch(
                            item,
                            { status: 'candidate', auto_recall: false },
                            '已退回待审阅候选',
                          )
                        }
                        className="dl-btn dl-btn-sm dl-btn-outline"
                      >
                        <ArchiveRestore className="h-3.5 w-3.5" />
                        <span>退回待审</span>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => void handleInsert(item)}
                      className="dl-btn dl-btn-sm dl-btn-outline"
                    >
                      插入对话
                    </button>

                    <IconButton
                      size="sm"
                      label={copiedId === item.id ? '已复制引用' : '复制 @结晶 引用'}
                      icon={
                        copiedId === item.id ? (
                          <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-status-ok)' }} />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )
                      }
                      onClick={() => void handleCopy(item)}
                    />

                    <IconButton
                      size="sm"
                      label="编辑结晶"
                      icon={<Edit3 className="h-3.5 w-3.5" />}
                      onClick={() => openEditForm(item)}
                    />

                    {confirmDeleteId === item.id ? (
                      <div className="inline-flex items-center gap-1 pl-1">
                        <span className="text-[11.5px]" style={{ color: 'var(--dl-status-err)' }}>
                          删除？
                        </span>
                        <button
                          type="button"
                          onClick={() => void handleDelete(item.id)}
                          className="dl-btn dl-btn-sm dl-btn-danger-ghost"
                        >
                          确认
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="dl-btn dl-btn-sm dl-btn-ghost"
                        >
                          取消
                        </button>
                      </div>
                    ) : (
                      <IconButton
                        size="sm"
                        label="删除结晶"
                        icon={<Trash2 className="h-3.5 w-3.5" />}
                        onClick={() => setConfirmDeleteId(item.id)}
                      />
                    )}
                  </div>
                </div>
              </article>
            );
          })}
        </div>

        {/* Footer */}
        <footer
          className="px-5 py-2.5 border-t flex items-center justify-between text-[11.5px] shrink-0"
          style={{
            borderColor: 'var(--dl-border)',
            backgroundColor: 'var(--dl-sidebar)',
            color: 'var(--dl-text-muted)',
          }}
        >
          <span className="dl-tabular">
            共 {computedCounts.total} 条 · 自动召回生效 {computedCounts.auto_recall_active} 条
          </span>
          <span>支持 @[标题](probelab://crystal/id) 引用与 Esc 关闭</span>
        </footer>
      </aside>
    </div>
  );
};
