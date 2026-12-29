import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  FileCheck2,
  FolderSync,
  KanbanSquare,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  ShieldCheck,
  X,
} from 'lucide-react';
import { api } from '../api';
import type {
  BoardCardItem,
  BoardColumnStatus,
  CliAgentPublic,
  PublicConfig,
  ReadyPreviewResponse,
  ResearchBoardItem,
} from '../types';
import { BoardCardView } from '../components/board/BoardCardView';
import { RunReadyModal } from '../components/board/RunReadyModal';

interface Props {
  projectId: string;
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  initialBoardId?: string;
  onConsumeInitialBoardId?: () => void;
  onOpenConversation: (cid: string) => void;
  onOpenPlan?: (planId: string) => void;
  onShowToast: (msg: string) => void;
}

const COLUMNS: {
  id: BoardColumnStatus;
  title: string;
  shortTitle: string;
  subtitle: string;
  dot: string;
}[] = [
  { id: 'todo', title: '待办', shortTitle: '待办', subtitle: '待派发或等待依赖的任务', dot: '#94a3b8' },
  { id: 'doing', title: '进行中', shortTitle: '进行中', subtitle: '绑定运行线程实时执行', dot: '#3b82f6' },
  { id: 'review', title: '审阅', shortTitle: '审阅', subtitle: '等待研究者核验或返工', dot: '#f59e0b' },
  { id: 'done', title: '完成', shortTitle: '完成', subtitle: '已通过门控或手工归档', dot: '#10b981' },
];

type NarrowFilter = 'all' | BoardColumnStatus;

export const ResearchBoard: React.FC<Props> = ({
  projectId,
  config,
  cliAgents,
  initialBoardId,
  onConsumeInitialBoardId,
  onOpenConversation,
  onOpenPlan,
  onShowToast,
}) => {
  const effectivePid = projectId === 'all' ? 'default' : projectId;
  const effectivePidRef = useRef(effectivePid);
  effectivePidRef.current = effectivePid;

  const listSeqRef = useRef(0);
  const previewSeqRef = useRef(0);
  const cardLockRef = useRef<Set<string>>(new Set());
  const addCardLockRef = useRef(false);
  const createBoardLockRef = useRef(false);
  const confirmRunReadyLockRef = useRef(false);

  const [boards, setBoards] = useState<ResearchBoardItem[]>([]);
  const [activeBoardId, setActiveBoardId] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [gathering, setGathering] = useState(false);

  // Narrow-screen accessible status filter (mount only active layout to avoid duplicate DOM nodes)
  const [isNarrow, setIsNarrow] = useState(() => (typeof window !== 'undefined' ? window.innerWidth < 768 : false));
  const [narrowFilter, setNarrowFilter] = useState<NarrowFilter>('all');

  useEffect(() => {
    const onResize = () => setIsNarrow(window.innerWidth < 768);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  // Inline create board composer
  const [creatingBoard, setCreatingBoard] = useState(false);
  const [newBoardTitle, setNewBoardTitle] = useState('');
  const [submittingBoard, setSubmittingBoard] = useState(false);

  // Inline add manual card composer
  const [addingOpen, setAddingOpen] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newBrief, setNewBrief] = useState('');
  const [newEngineKey, setNewEngineKey] = useState('native:primary');
  const [newIsolated, setNewIsolated] = useState(false);
  const [submittingCard, setSubmittingCard] = useState(false);

  // Per-card rework feedback drafts (survives polling without leaking across cards)
  const [reworkCardId, setReworkCardId] = useState<string | null>(null);
  const [reworkDrafts, setReworkDrafts] = useState<Record<string, string>>({});
  const [busyCardIds, setBusyCardIds] = useState<Record<string, boolean>>({});

  // Run-ready confirmation modal state
  const [runReadyOpen, setRunReadyOpen] = useState(false);
  const [runReadyLoading, setRunReadyLoading] = useState(false);
  const [runReadyError, setRunReadyError] = useState('');
  const [runReadyPreview, setRunReadyPreview] = useState<ReadyPreviewResponse | null>(null);
  const [runReadySubmitting, setRunReadySubmitting] = useState(false);

  const setCardBusy = (cardId: string, busy: boolean) => {
    setBusyCardIds((prev) => {
      if (busy) return { ...prev, [cardId]: true };
      const next = { ...prev };
      delete next[cardId];
      return next;
    });
  };

  // Clear project-scoped state immediately on project switch so old boards never leak
  useEffect(() => {
    listSeqRef.current += 1;
    previewSeqRef.current += 1;
    setBoards([]);
    setActiveBoardId('');
    setLoadError('');
    setLoading(true);
    setAddingOpen(false);
    setCreatingBoard(false);
    setReworkCardId(null);
    setReworkDrafts({});
    setRunReadyOpen(false);
    setRunReadyPreview(null);
    setRunReadyError('');
    setNarrowFilter('all');
  }, [effectivePid]);

  const loadBoards = useCallback(
    async (silent = false, preferredBoardId?: string) => {
      const seq = ++listSeqRef.current;
      const reqPid = effectivePid;
      if (!silent) {
        setLoading(true);
        setLoadError('');
      }
      try {
        const res = await api.listBoards(reqPid);
        if (seq !== listSeqRef.current || effectivePidRef.current !== reqPid) return;
        setBoards(res.boards);
        setActiveBoardId((cur) => {
          if (preferredBoardId && res.boards.some((b) => b.id === preferredBoardId)) return preferredBoardId;
          if (cur && res.boards.some((b) => b.id === cur)) return cur;
          return res.boards[0]?.id || '';
        });
        if (preferredBoardId && res.boards.some((b) => b.id === preferredBoardId)) {
          onConsumeInitialBoardId?.();
        }
      } catch (e: any) {
        if (seq !== listSeqRef.current || effectivePidRef.current !== reqPid) return;
        const msg = e.message || '加载科研看板失败';
        if (!silent) {
          setLoadError(msg);
          onShowToast(msg);
        }
      } finally {
        if (seq === listSeqRef.current && effectivePidRef.current === reqPid && !silent) {
          setLoading(false);
        }
      }
    },
    [effectivePid, onConsumeInitialBoardId, onShowToast],
  );

  useEffect(() => {
    void loadBoards(false, initialBoardId || undefined);
  }, [loadBoards, initialBoardId]);

  const activeBoard = useMemo(
    () => boards.find((b) => b.id === activeBoardId) || boards[0] || null,
    [boards, activeBoardId],
  );
  const currentBoardId = activeBoard?.id || '';

  const hasRunning = useMemo(
    () => Boolean(activeBoard?.cards?.some((c) => c.running || c.column_status === 'doing')),
    [activeBoard],
  );

  // Non-overlapping recursive setTimeout polling; automatically stops when idle or board/project switches
  useEffect(() => {
    if (!hasRunning || !currentBoardId) return;
    let cancelled = false;
    let inFlight = false;
    let timer: number | null = null;
    const reqPid = effectivePid;
    const reqBoardId = currentBoardId;

    const scheduleNext = () => {
      if (cancelled) return;
      timer = window.setTimeout(() => {
        void pollOnce();
      }, 2500);
    };

    const pollOnce = async () => {
      if (cancelled || inFlight) return;
      inFlight = true;
      let stillRunning = true;
      try {
        const res = await api.getBoard(reqBoardId);
        if (cancelled || effectivePidRef.current !== reqPid || res.board.id !== reqBoardId) return;
        stillRunning = Boolean(res.board.cards?.some((c) => c.running || c.column_status === 'doing'));
        setBoards((prev) => prev.map((b) => (b.id === reqBoardId ? res.board : b)));
      } catch {
        // Ignore transient polling failures; keep retrying only while still mounted & active
      } finally {
        inFlight = false;
        if (!cancelled && stillRunning) {
          scheduleNext();
        }
      }
    };

    scheduleNext();
    return () => {
      cancelled = true;
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
    };
  }, [hasRunning, currentBoardId, effectivePid]);

  // Escape closes inline composers when modal is not open
  useEffect(() => {
    if (!addingOpen && !creatingBoard) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !runReadyOpen) {
        setAddingOpen(false);
        setCreatingBoard(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [addingOpen, creatingBoard, runReadyOpen]);

  const engineOptions = useMemo(() => {
    const opts: { key: string; label: string }[] = [
      { key: 'native:primary', label: `ProbeLab 主模型 (${config?.chat.model || '默认'})` },
    ];
    for (const p of (config?.model_pool || []).filter((m) => m.enabled)) {
      opts.push({ key: `native:${p.id}`, label: `模型池 · ${p.name}` });
    }
    for (const a of cliAgents.filter((x) => x.enabled)) {
      opts.push({
        key: `cli:${a.id}`,
        label: `CLI · ${a.name}${a.detected ? ' (本机就绪)' : ' (未检测)'}`,
      });
    }
    return opts;
  }, [config, cliAgents]);

  const replaceBoard = useCallback((updated: ResearchBoardItem) => {
    if (updated.project_id && updated.project_id !== effectivePidRef.current) return;
    setBoards((prev) => prev.map((b) => (b.id === updated.id ? updated : b)));
  }, []);

  const handleCreateBoard = async (e: React.FormEvent) => {
    e.preventDefault();
    const title = newBoardTitle.trim();
    if (!title || createBoardLockRef.current) return;
    createBoardLockRef.current = true;
    setSubmittingBoard(true);
    const reqPid = effectivePid;
    try {
      const res = await api.createBoard({ project_id: reqPid, title });
      if (effectivePidRef.current !== reqPid) return;
      setBoards((prev) => [res.board, ...prev]);
      setActiveBoardId(res.board.id);
      setNewBoardTitle('');
      setCreatingBoard(false);
      onShowToast(`已创建科研看板「${res.board.title}」`);
    } catch (err: any) {
      onShowToast(err.message || '创建看板失败');
    } finally {
      createBoardLockRef.current = false;
      setSubmittingBoard(false);
    }
  };

  const handleAddCard = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeBoard || !newTitle.trim() || addCardLockRef.current) return;
    addCardLockRef.current = true;
    setSubmittingCard(true);
    const [rk, eid] = newEngineKey.split(':');
    try {
      const res = await api.createBoardCard(activeBoard.id, {
        title: newTitle.trim(),
        brief: newBrief.trim(),
        runtime_kind: rk === 'cli' ? 'cli' : 'native',
        engine_id: eid || 'primary',
        isolated: newIsolated,
      });
      replaceBoard(res.board);
      setNewTitle('');
      setNewBrief('');
      setNewIsolated(false);
      setAddingOpen(false);
      onShowToast(`已添加手工科研卡片「${res.card.title}」`);
    } catch (err: any) {
      onShowToast(err.message || '创建卡片失败');
    } finally {
      addCardLockRef.current = false;
      setSubmittingCard(false);
    }
  };

  const runCardAction = async (cardId: string, fn: () => Promise<void>) => {
    if (cardLockRef.current.has(cardId)) return;
    cardLockRef.current.add(cardId);
    setCardBusy(cardId, true);
    try {
      await fn();
    } finally {
      cardLockRef.current.delete(cardId);
      setCardBusy(cardId, false);
    }
  };

  const handleRunCard = (card: BoardCardItem) => {
    void runCardAction(card.id, async () => {
      try {
        const res = await api.runBoardCard(card.id);
        replaceBoard(res.board);
        const updated = res.board.cards.find((c) => c.id === card.id);
        if (updated?.last_run_error) {
          onShowToast(updated.last_run_error);
        } else if (updated?.column_status === 'review') {
          onShowToast(`「${card.title}」已完成执行，进入审阅列等待研究者确认`);
        } else {
          onShowToast(`已启动「${card.title}」执行线程`);
        }
      } catch (e: any) {
        onShowToast(e.message || '启动卡片任务失败');
        if (activeBoard) {
          api.getBoard(activeBoard.id).then((r) => replaceBoard(r.board)).catch(() => {});
        }
      }
    });
  };

  const handleReviewCard = (card: BoardCardItem, passed: boolean, notes = '') => {
    void runCardAction(card.id, async () => {
      try {
        const res = await api.reviewBoardCard(card.id, { passed, notes });
        replaceBoard(res.board);
        if (!passed) {
          setReworkCardId((cur) => (cur === card.id ? null : cur));
          setReworkDrafts((prev) => {
            const next = { ...prev };
            delete next[card.id];
            return next;
          });
        }
        onShowToast(passed ? `「${card.title}」已审阅通过，下游依赖自动解锁` : `已打回「${card.title}」返工`);
      } catch (e: any) {
        onShowToast(e.message || '提交审阅结果失败');
        if (activeBoard) {
          api.getBoard(activeBoard.id).then((r) => replaceBoard(r.board)).catch(() => {});
        }
      }
    });
  };

  const handleMoveManualCard = (card: BoardCardItem, column_status: BoardColumnStatus) => {
    void runCardAction(card.id, async () => {
      try {
        const res = await api.updateBoardCard(card.id, { column_status });
        replaceBoard(res.board);
        onShowToast(column_status === 'done' ? `已将手工卡片「${card.title}」标记完成` : `已放回待办`);
      } catch (e: any) {
        onShowToast(e.message || '移动卡片失败');
      }
    });
  };

  const handleDeleteCard = (card: BoardCardItem) => {
    void runCardAction(card.id, async () => {
      try {
        const res = await api.deleteBoardCard(card.id);
        replaceBoard(res.board);
        if (reworkCardId === card.id) setReworkCardId(null);
      } catch (e: any) {
        onShowToast(e.message || '删除卡片失败');
      }
    });
  };

  const handleSendManualFeedback = (card: BoardCardItem) => {
    const draft = (reworkDrafts[card.id] || '').trim();
    if (!draft) return;
    void runCardAction(card.id, async () => {
      try {
        const res = await api.sendBoardCardFeedback(card.id, draft);
        replaceBoard(res.board);
        setReworkCardId((cur) => (cur === card.id ? null : cur));
        setReworkDrafts((prev) => {
          const next = { ...prev };
          delete next[card.id];
          return next;
        });
        onShowToast(`已将返工意见发回「${card.title}」绑定线程`);
      } catch (e: any) {
        onShowToast(e.message || '发送返工意见失败');
      }
    });
  };

  const handleGather = async () => {
    if (!activeBoard || gathering) return;
    setGathering(true);
    try {
      const res = await api.gatherBoardThreads(activeBoard.id);
      replaceBoard(res.board);
      onShowToast(
        res.added_count > 0
          ? `已从当前项目收拢 ${res.added_count} 条活跃会话到看板`
          : '当前项目所有活跃会话均已在看板中',
      );
    } catch (e: any) {
      onShowToast(e.message || '收拢会话失败');
    } finally {
      setGathering(false);
    }
  };

  const loadReadyPreview = useCallback(async (boardId: string) => {
    const seq = ++previewSeqRef.current;
    const reqPid = effectivePidRef.current;
    setRunReadyLoading(true);
    setRunReadyError('');
    try {
      const res = await api.previewReadyBoardCards(boardId);
      if (seq !== previewSeqRef.current || effectivePidRef.current !== reqPid) return;
      setRunReadyPreview(res);
    } catch (e: any) {
      if (seq !== previewSeqRef.current || effectivePidRef.current !== reqPid) return;
      setRunReadyError(e.message || '加载就绪任务预览失败');
    } finally {
      if (seq === previewSeqRef.current && effectivePidRef.current === reqPid) {
        setRunReadyLoading(false);
      }
    }
  }, []);

  const handleOpenRunReady = () => {
    if (!activeBoard) return;
    setRunReadyOpen(true);
    setRunReadyPreview(null);
    void loadReadyPreview(activeBoard.id);
  };

  const handleConfirmRunReady = async (cardIds: string[]) => {
    if (!activeBoard || cardIds.length === 0 || confirmRunReadyLockRef.current) return;
    confirmRunReadyLockRef.current = true;
    setRunReadySubmitting(true);
    try {
      const res = await api.runReadyBoardCards(activeBoard.id, {
        confirmed: true,
        card_ids: cardIds,
      });
      replaceBoard(res.board);
      setRunReadyOpen(false);
      setRunReadyPreview(null);
      const startedN = res.started.length;
      const failedN = res.failed.length;
      const deferredN = res.deferred.length;
      if (failedN > 0 && startedN > 0) {
        onShowToast(`本批派发完成：${startedN} 项执行正常，${failedN} 项执行失败（可单独重试）`);
      } else if (failedN > 0) {
        onShowToast(`本批 ${failedN} 项执行失败，请查看卡片失败原因并重试`);
      } else if (deferredN > 0) {
        onShowToast(`已派发 ${startedN} 项就绪任务，其余 ${deferredN} 项等待您下一次手动运行`);
      } else {
        onShowToast(`已确认派发 ${startedN} 项就绪任务`);
      }
    } catch (e: any) {
      setRunReadyError(e.message || '批量派发失败');
      onShowToast(e.message || '批量派发失败');
    } finally {
      confirmRunReadyLockRef.current = false;
      setRunReadySubmitting(false);
    }
  };

  const concurrency = activeBoard?.concurrency;
  const activeCount = concurrency?.active_count ?? 0;
  const maxParallel = concurrency?.max_parallel ?? activeBoard?.max_parallel ?? 2;
  const readyCount = useMemo(
    () => (activeBoard?.cards || []).filter((c) => c.column_status === 'todo' && c.can_run).length,
    [activeBoard],
  );

  const narrowTabs: { id: NarrowFilter; label: string; count: number }[] = useMemo(() => {
    const allCards = activeBoard?.cards || [];
    return [
      { id: 'all', label: '全部', count: allCards.length },
      ...COLUMNS.map((c) => ({
        id: c.id as NarrowFilter,
        label: c.shortTitle,
        count: allCards.filter((card) => card.column_status === c.id).length,
      })),
    ];
  }, [activeBoard]);

  const narrowVisibleCards = useMemo(() => {
    const allCards = activeBoard?.cards || [];
    if (narrowFilter === 'all') return allCards;
    return allCards.filter((c) => c.column_status === narrowFilter);
  }, [activeBoard, narrowFilter]);

  const renderCard = (card: BoardCardItem) => (
    <BoardCardView
      key={card.id}
      card={card}
      isBusy={Boolean(busyCardIds[card.id])}
      reworkOpen={reworkCardId === card.id}
      reworkText={reworkDrafts[card.id] || ''}
      onToggleRework={() => setReworkCardId((cur) => (cur === card.id ? null : card.id))}
      onReworkTextChange={(val) => setReworkDrafts((prev) => ({ ...prev, [card.id]: val }))}
      onRunCard={() => handleRunCard(card)}
      onReviewCard={(passed, notes) => handleReviewCard(card, passed, notes)}
      onSendManualFeedback={() => handleSendManualFeedback(card)}
      onMoveManualCard={(col) => handleMoveManualCard(card, col)}
      onDeleteCard={() => handleDeleteCard(card)}
      onOpenConversation={onOpenConversation}
      onOpenPlan={onOpenPlan}
    />
  );

  const sortColumnCards = (colId: BoardColumnStatus, list: BoardCardItem[]) => {
    if (colId !== 'todo') return list;
    const rank = (c: BoardCardItem) => {
      if (c.execution_state === 'retryable' || c.last_run_error) return 0;
      if (c.execution_state === 'ready' || c.can_run) return 1;
      if (c.execution_state === 'waiting_deps') return 2;
      return 3;
    };
    return [...list].sort((a, b) => rank(a) - rank(b) || (a.order_index ?? 0) - (b.order_index ?? 0));
  };

  return (
    <div
      data-testid="research-board"
      className="h-full flex flex-col overflow-hidden min-w-0"
      style={{ backgroundColor: 'var(--dl-bg)' }}
    >
      {/* Top Board Bar */}
      <div
        data-testid="board-header"
        className="px-4 sm:px-5 py-3 border-b flex flex-col lg:flex-row lg:items-center lg:justify-between gap-2.5 shrink-0"
        style={{ borderColor: 'var(--dl-border)' }}
      >
        <div className="flex items-start gap-2.5 min-w-0">
          <div
            className="h-9 w-9 rounded-2xl flex items-center justify-center shrink-0 mt-0.5"
            style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
          >
            <KanbanSquare className="h-4 w-4" />
          </div>
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 min-w-0">
              <select
                aria-label="选择科研看板"
                value={activeBoard?.id || ''}
                onChange={(e) => setActiveBoardId(e.target.value)}
                className="text-[15px] sm:text-[15.5px] font-semibold bg-transparent outline-none cursor-pointer max-w-full min-w-0 truncate"
                style={{ color: 'var(--dl-text)' }}
              >
                {boards.map((b) => (
                  <option key={b.id} value={b.id} style={{ background: 'var(--dl-card)', color: 'var(--dl-text)' }}>
                    {b.title}
                  </option>
                ))}
              </select>

              <button
                type="button"
                onClick={() => {
                  setCreatingBoard((v) => !v);
                  setAddingOpen(false);
                }}
                className="text-[12px] px-2 py-0.5 rounded-lg border hover:bg-[var(--dl-hover)] transition shrink-0"
                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
              >
                + 新建看板
              </button>

              {activeBoard && (
                <span
                  data-testid="board-concurrency-badge"
                  title="仅限当前本机单服务实例内同项目并发占位（覆盖看板与方案编排入口）"
                  className="inline-flex items-center gap-1 text-[11.5px] px-2 py-0.5 rounded-full border shrink-0"
                  style={{
                    borderColor: 'var(--dl-border)',
                    backgroundColor: 'var(--dl-subtle)',
                    color: 'var(--dl-text-secondary)',
                  }}
                >
                  <ShieldCheck className="h-3 w-3 text-emerald-300 shrink-0" />
                  <span>
                    项目并发 <strong className="font-mono">{activeCount}/{maxParallel}</strong>
                  </span>
                </span>
              )}

              {activeBoard?.source_plan_id && onOpenPlan && (
                <button
                  type="button"
                  onClick={() => onOpenPlan(activeBoard.source_plan_id!)}
                  className="inline-flex items-center gap-1 text-[11.5px] px-2 py-0.5 rounded-full border bg-violet-500/12 text-violet-300 border-violet-500/30 hover:bg-violet-500/20 transition shrink-0"
                >
                  <FileCheck2 className="h-3 w-3 shrink-0" />
                  <span>关联方案 v{activeBoard.source_plan_version || 1}</span>
                </button>
              )}
            </div>
            <p className="text-[12px] line-clamp-2 lg:truncate" style={{ color: 'var(--dl-text-muted)' }}>
              {activeBoard?.description || '方案任务块共享原子依赖与审阅门控；手工卡片保持独立，互不冒充。'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          <button
            type="button"
            data-testid="open-run-ready-btn"
            disabled={!activeBoard}
            onClick={handleOpenRunReady}
            className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-[12.5px] font-medium disabled:opacity-45"
          >
            <Play className="h-3.5 w-3.5 shrink-0" />
            <span>运行就绪任务{readyCount > 0 ? ` (${readyCount})` : ''}</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setAddingOpen((v) => !v);
              setCreatingBoard(false);
            }}
            disabled={!activeBoard}
            className="dl-interactive inline-flex items-center gap-1 rounded-xl border px-2.5 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)] disabled:opacity-45"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          >
            <Plus className="h-3.5 w-3.5 shrink-0" />
            <span>新增卡片</span>
          </button>

          <button
            type="button"
            onClick={() => void handleGather()}
            disabled={!activeBoard || gathering}
            className="dl-interactive inline-flex items-center gap-1 rounded-xl border px-2.5 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)] disabled:opacity-45"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
            title="把当前项目已有的活跃科研会话收拢为手工看板卡片"
          >
            {gathering ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FolderSync className="h-3.5 w-3.5" />}
            <span className="hidden sm:inline">收拢线程</span>
          </button>

          <button
            type="button"
            aria-label="刷新看板状态"
            onClick={() => void loadBoards(false)}
            className="dl-interactive h-8 w-8 rounded-xl border flex items-center justify-center hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
            title="刷新看板状态"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* Inline Create Board Form */}
      {creatingBoard && (
        <form
          onSubmit={handleCreateBoard}
          className="px-4 sm:px-5 py-3 border-b flex flex-wrap items-center gap-2 dl-fade-up shrink-0"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <input
            autoFocus
            required
            aria-label="新科研看板名称"
            value={newBoardTitle}
            onChange={(e) => setNewBoardTitle(e.target.value)}
            placeholder="输入新科研看板名称（如：实验验证与盲审看板）"
            className="flex-1 min-w-[200px] max-w-md rounded-xl border px-3 py-1.5 text-[13px] outline-none"
            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          />
          <button
            type="submit"
            disabled={submittingBoard || !newBoardTitle.trim()}
            className="dl-interactive dl-btn-primary rounded-xl px-3.5 py-1.5 text-[12.5px] font-medium disabled:opacity-45"
          >
            {submittingBoard ? '创建中…' : '创建看板'}
          </button>
          <button
            type="button"
            onClick={() => setCreatingBoard(false)}
            className="rounded-xl border px-3 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
          >
            取消
          </button>
        </form>
      )}

      {/* Collapsible New Manual Card Composer */}
      {addingOpen && activeBoard && (
        <form
          onSubmit={handleAddCard}
          className="px-4 sm:px-5 py-3.5 border-b dl-fade-up shrink-0"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <div className="max-w-4xl grid grid-cols-1 md:grid-cols-12 gap-3 items-start">
            <div className="md:col-span-5 space-y-2">
              <input
                autoFocus
                required
                aria-label="手工卡片标题"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder="手工任务标题（独立执行，不冒充方案通过）"
                className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
              />
              <textarea
                rows={2}
                aria-label="手工卡片执行简报"
                value={newBrief}
                onChange={(e) => setNewBrief(e.target.value)}
                placeholder="执行简报（给该 Agent / CLI 的明确输入、验证指标或交付要求）"
                className="w-full rounded-xl border px-3 py-2 text-[12.5px] outline-none resize-none"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              />
            </div>

            <div className="md:col-span-4 space-y-2">
              <label className="block text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                执行引擎（主模型 / 模型池 / 本机 CLI）
              </label>
              <select
                value={newEngineKey}
                onChange={(e) => setNewEngineKey(e.target.value)}
                className="w-full rounded-xl border px-3 py-2 text-[12.5px] outline-none"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              >
                {engineOptions.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label}
                  </option>
                ))}
              </select>
              <label className="flex items-center gap-2 text-[12px] cursor-pointer pt-1" style={{ color: 'var(--dl-text-secondary)' }}>
                <input
                  type="checkbox"
                  checked={newIsolated}
                  onChange={(e) => setNewIsolated(e.target.checked)}
                  style={{ accentColor: 'var(--dl-accent)' }}
                />
                <span>独立盲审隔离：屏蔽项目历史记忆</span>
              </label>
            </div>

            <div className="md:col-span-3 flex md:flex-col justify-end gap-2 md:pt-5">
              <button
                type="submit"
                disabled={submittingCard || !newTitle.trim()}
                className="dl-interactive dl-btn-primary rounded-xl px-4 py-2 text-[12.5px] font-medium disabled:opacity-45"
              >
                {submittingCard ? '创建中…' : '加入待办列'}
              </button>
              <button
                type="button"
                onClick={() => setAddingOpen(false)}
                className="rounded-xl border px-4 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)]"
                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
              >
                取消
              </button>
            </div>
          </div>
        </form>
      )}

      {/* Inline Load Error Banner */}
      {loadError && (
        <div className="mx-4 sm:mx-5 mt-3 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3.5 py-2.5 flex items-center justify-between gap-2 text-[12.5px] text-rose-300 shrink-0">
          <span className="inline-flex items-center gap-1.5">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{loadError}</span>
          </span>
          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => void loadBoards(false)}
              className="px-2.5 py-1 rounded-lg border border-rose-500/40 text-[12px] hover:bg-rose-500/15"
            >
              重试
            </button>
            <button type="button" aria-label="关闭错误提示" onClick={() => setLoadError('')}>
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Main Board Area */}
      <div
        data-testid="board-scroll"
        className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden px-4 sm:px-5 py-4"
      >
        {loading && !activeBoard ? (
          <div className="h-full flex items-center justify-center gap-2 text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 正在同步科研看板…
          </div>
        ) : !activeBoard ? (
          <div className="h-full flex flex-col items-center justify-center gap-2 text-center px-4">
            <div className="text-[14px] font-medium" style={{ color: 'var(--dl-text)' }}>
              当前项目暂无科研看板
            </div>
            <p className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              您可以从「方案编排」一键导出，或点击上方「+ 新建看板」开始手工管理。
            </p>
          </div>
        ) : isNarrow ? (
          /* Narrow-Screen Accessible Status Filter + Single-Column Layout (< 768px) */
          <div className="space-y-3 min-w-0">
            <div
              role="tablist"
              aria-label="看板状态筛选"
              className="flex items-center gap-1.5 overflow-x-auto pb-1"
            >
              {narrowTabs.map((tab, idx) => {
                const selected = narrowFilter === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    tabIndex={selected ? 0 : -1}
                    onClick={() => setNarrowFilter(tab.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'ArrowRight') {
                        e.preventDefault();
                        setNarrowFilter(narrowTabs[(idx + 1) % narrowTabs.length].id);
                      } else if (e.key === 'ArrowLeft') {
                        e.preventDefault();
                        setNarrowFilter(narrowTabs[(idx - 1 + narrowTabs.length) % narrowTabs.length].id);
                      }
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-[12.5px] font-medium shrink-0 transition"
                    style={{
                      borderColor: selected ? 'var(--dl-accent)' : 'var(--dl-border)',
                      backgroundColor: selected ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                      color: selected ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                    }}
                  >
                    <span>{tab.label}</span>
                    <span className="font-mono text-[11px] opacity-80">{tab.count}</span>
                  </button>
                );
              })}
            </div>

            <div className="space-y-2.5 min-w-0">
              {narrowVisibleCards.length === 0 ? (
                <div
                  className="rounded-2xl border border-dashed py-10 px-4 text-center text-[12.5px]"
                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                >
                  当前筛选下暂无科研卡片
                </div>
              ) : (
                narrowVisibleCards.map(renderCard)
              )}
            </div>
          </div>
        ) : (
          /* Wide-Screen 4-Column Kanban Grid (>= 768px) */
          <div className="grid grid-cols-2 xl:grid-cols-4 gap-3.5 h-full min-h-[420px]">
            {COLUMNS.map((col) => {
              const cards = sortColumnCards(
                col.id,
                (activeBoard.cards || []).filter((c) => c.column_status === col.id),
              );
              return (
                <section
                  key={col.id}
                  data-testid={`board-col-${col.id}`}
                  className="rounded-2xl border flex flex-col min-h-0 min-w-0 overflow-hidden"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
                >
                  <div
                    className="px-3.5 py-2.5 border-b flex items-center justify-between gap-2 shrink-0"
                    style={{ borderColor: 'var(--dl-border)' }}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                        <span className="h-2 w-2 rounded-full shrink-0" style={{ backgroundColor: col.dot }} />
                        <span className="truncate">{col.title}</span>
                      </div>
                      <div className="text-[11px] mt-0.5 truncate" style={{ color: 'var(--dl-text-muted)' }}>
                        {col.subtitle}
                      </div>
                    </div>
                    <span
                      className="px-2 py-0.5 rounded-full text-[11.5px] font-mono shrink-0"
                      style={{ backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-secondary)' }}
                    >
                      {cards.length}
                    </span>
                  </div>

                  <div className="flex-1 overflow-y-auto p-2 space-y-2.5 min-w-0">
                    {cards.length === 0 ? (
                      <div
                        className="rounded-xl border border-dashed py-8 px-3 text-center text-[12px]"
                        style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                      >
                        {col.id === 'todo' ? '点击上方「新增卡片」或从方案导出任务' : '暂无卡片'}
                      </div>
                    ) : (
                      cards.map(renderCard)
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </div>

      {/* Explicit User-Confirmed Batch Dispatch Modal */}
      <RunReadyModal
        open={runReadyOpen}
        loading={runReadyLoading}
        error={runReadyError}
        preview={runReadyPreview}
        submitting={runReadySubmitting}
        onClose={() => {
          if (!runReadySubmitting) setRunReadyOpen(false);
        }}
        onRefresh={() => {
          if (activeBoard) void loadReadyPreview(activeBoard.id);
        }}
        onConfirm={(ids) => void handleConfirmRunReady(ids)}
      />
    </div>
  );
};
