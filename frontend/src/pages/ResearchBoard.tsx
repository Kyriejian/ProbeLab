import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowRight,
  CheckCircle2,
  Clock,
  ExternalLink,
  EyeOff,
  FolderSync,
  KanbanSquare,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  Sparkles,
  Terminal,
  Trash2,
  X,
} from 'lucide-react';
import { api } from '../api';
import type {
  BoardCardItem,
  BoardColumnStatus,
  CliAgentPublic,
  PublicConfig,
  ResearchBoardItem,
} from '../types';

interface Props {
  projectId: string;
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  onOpenConversation: (cid: string) => void;
  onShowToast: (msg: string) => void;
}

const COLUMNS: {
  id: BoardColumnStatus;
  title: string;
  subtitle: string;
  dot: string;
}[] = [
  { id: 'todo', title: '待办 To do', subtitle: '待派发的科研子任务', dot: '#94a3b8' },
  { id: 'doing', title: '进行中 In progress', subtitle: 'Agent 线程实时执行中', dot: '#3b82f6' },
  { id: 'review', title: '审阅 Review', subtitle: '等待核验成果或打回返工', dot: '#f59e0b' },
  { id: 'done', title: '完成 Done', subtitle: '已验收归档', dot: '#10b981' },
];

export const ResearchBoard: React.FC<Props> = ({
  projectId,
  config,
  cliAgents,
  onOpenConversation,
  onShowToast,
}) => {
  const [boards, setBoards] = useState<ResearchBoardItem[]>([]);
  const [activeBoardId, setActiveBoardId] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [gathering, setGathering] = useState(false);

  // Add card form
  const [addingOpen, setAddingOpen] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newBrief, setNewBrief] = useState('');
  const [newEngineKey, setNewEngineKey] = useState('native:primary');
  const [newIsolated, setNewIsolated] = useState(false);
  const [submittingCard, setSubmittingCard] = useState(false);

  // Card rework feedback popover
  const [reworkCardId, setReworkCardId] = useState<string | null>(null);
  const [reworkText, setReworkText] = useState('');
  const [busyCardId, setBusyCardId] = useState<string | null>(null);

  const effectivePid = projectId === 'all' ? 'default' : projectId;

  const loadBoards = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const res = await api.listBoards(effectivePid);
        setBoards(res.boards);
        setActiveBoardId((cur) =>
          cur && res.boards.some((b) => b.id === cur) ? cur : res.boards[0]?.id || '',
        );
      } catch (e: any) {
        if (!silent) onShowToast(e.message || '加载科研看板失败');
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [effectivePid, onShowToast],
  );

  useEffect(() => {
    void loadBoards(false);
  }, [loadBoards]);

  const activeBoard = useMemo(
    () => boards.find((b) => b.id === activeBoardId) || boards[0] || null,
    [boards, activeBoardId],
  );

  const hasRunning = useMemo(
    () => Boolean(activeBoard?.cards?.some((c) => c.running || c.column_status === 'doing')),
    [activeBoard],
  );

  // Live sync while any card is executing
  useEffect(() => {
    if (!hasRunning || !activeBoard) return;
    const timer = window.setInterval(() => {
      api
        .getBoard(activeBoard.id)
        .then((res) => {
          setBoards((prev) => prev.map((b) => (b.id === res.board.id ? res.board : b)));
        })
        .catch(() => {});
    }, 3500);
    return () => window.clearInterval(timer);
  }, [hasRunning, activeBoard?.id]);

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

  const replaceBoard = (updated: ResearchBoardItem) => {
    setBoards((prev) => prev.map((b) => (b.id === updated.id ? updated : b)));
  };

  const handleCreateBoard = async () => {
    const title = window.prompt('输入新科研看板名称：', '实验验证与盲审看板');
    if (!title?.trim()) return;
    try {
      const res = await api.createBoard({ project_id: effectivePid, title: title.trim() });
      setBoards((prev) => [res.board, ...prev]);
      setActiveBoardId(res.board.id);
      onShowToast(`已创建看板「${res.board.title}」`);
    } catch (e: any) {
      onShowToast(e.message || '创建看板失败');
    }
  };

  const handleAddCard = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeBoard || !newTitle.trim() || submittingCard) return;
    const [rk, eid] = newEngineKey.split(':');
    setSubmittingCard(true);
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
      onShowToast(`已添加科研卡片「${res.card.title}」`);
    } catch (err: any) {
      onShowToast(err.message || '创建卡片失败');
    } finally {
      setSubmittingCard(false);
    }
  };

  const handleRunCard = async (card: BoardCardItem) => {
    setBusyCardId(card.id);
    try {
      const res = await api.runBoardCard(card.id);
      replaceBoard(res.board);
      onShowToast(`已启动「${card.title}」，线程正在后台执行`);
    } catch (e: any) {
      onShowToast(e.message || '启动卡片任务失败');
    } finally {
      setBusyCardId(null);
    }
  };

  const handleMoveCard = async (card: BoardCardItem, column_status: BoardColumnStatus) => {
    setBusyCardId(card.id);
    try {
      const res = await api.updateBoardCard(card.id, { column_status });
      replaceBoard(res.board);
    } catch (e: any) {
      onShowToast(e.message || '移动卡片失败');
    } finally {
      setBusyCardId(null);
    }
  };

  const handleDeleteCard = async (card: BoardCardItem) => {
    setBusyCardId(card.id);
    try {
      const res = await api.deleteBoardCard(card.id);
      replaceBoard(res.board);
    } catch (e: any) {
      onShowToast(e.message || '删除失败');
    } finally {
      setBusyCardId(null);
    }
  };

  const handleSendRework = async (card: BoardCardItem) => {
    if (!reworkText.trim()) return;
    setBusyCardId(card.id);
    try {
      const res = await api.sendBoardCardFeedback(card.id, reworkText.trim());
      replaceBoard(res.board);
      setReworkCardId(null);
      setReworkText('');
      onShowToast(`已将返工意见发回「${card.title}」线程`);
    } catch (e: any) {
      onShowToast(e.message || '发送返工意见失败');
    } finally {
      setBusyCardId(null);
    }
  };

  const handleGather = async () => {
    if (!activeBoard || gathering) return;
    setGathering(true);
    try {
      const res = await api.gatherBoardThreads(activeBoard.id);
      replaceBoard(res.board);
      onShowToast(res.added_count > 0 ? `已从当前项目收拢 ${res.added_count} 条会话到看板` : '当前项目所有活跃会话均已在看板中');
    } catch (e: any) {
      onShowToast(e.message || '收拢会话失败');
    } finally {
      setGathering(false);
    }
  };

  return (
    <div className="h-full flex flex-col overflow-hidden" style={{ backgroundColor: 'var(--dl-bg)' }}>
      {/* Top Board Bar */}
      <div
        className="px-6 py-4 border-b flex flex-wrap items-center justify-between gap-3 shrink-0"
        style={{ borderColor: 'var(--dl-border)' }}
      >
        <div className="flex items-center gap-3 min-w-0">
          <div
            className="h-9 w-9 rounded-2xl flex items-center justify-center shrink-0"
            style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
          >
            <KanbanSquare className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <select
                value={activeBoard?.id || ''}
                onChange={(e) => setActiveBoardId(e.target.value)}
                className="text-[16px] font-semibold bg-transparent outline-none cursor-pointer"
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
                onClick={() => void handleCreateBoard()}
                className="text-[12px] px-2 py-0.5 rounded-lg border hover:bg-[var(--dl-hover)] transition"
                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
              >
                + 新建看板
              </button>
            </div>
            <p className="text-[12.5px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
              {activeBoard?.description || '每张卡片对应独立 Agent / CLI 线程：执行自动进「进行中」，结束后自动落入「审阅」。'}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => void handleGather()}
            disabled={!activeBoard || gathering}
            className="dl-interactive inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-[13px] hover:bg-[var(--dl-hover)] disabled:opacity-50"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
            title="把当前项目已有的活跃科研会话一键收拢到看板"
          >
            {gathering ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FolderSync className="h-3.5 w-3.5" />}
            <span>收拢活跃线程</span>
          </button>
          <button
            type="button"
            onClick={() => void loadBoards(false)}
            className="dl-interactive h-8 w-8 rounded-xl border flex items-center justify-center hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
            title="刷新看板状态"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
          <button
            type="button"
            onClick={() => setAddingOpen((v) => !v)}
            className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-[13px] font-medium"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>新增科研卡片</span>
          </button>
        </div>
      </div>

      {/* Collapsible New Card Composer */}
      {addingOpen && activeBoard && (
        <form
          onSubmit={handleAddCard}
          className="px-6 py-4 border-b dl-fade-up"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <div className="max-w-4xl grid grid-cols-1 md:grid-cols-12 gap-3 items-start">
            <div className="md:col-span-5 space-y-2">
              <input
                autoFocus
                required
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder="任务标题（如：盲审 Table 2 统计显著性与消融逻辑）"
                className="w-full rounded-xl border px-3 py-2 text-[13.5px] outline-none"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
              />
              <textarea
                rows={2}
                value={newBrief}
                onChange={(e) => setNewBrief(e.target.value)}
                placeholder="执行简报（给该 Agent / CLI 的明确输入、验证指标或交付文件要求）"
                className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none resize-none"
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
                className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              >
                {engineOptions.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label}
                  </option>
                ))}
              </select>
              <label className="flex items-center gap-2 text-[12.5px] cursor-pointer pt-1" style={{ color: 'var(--dl-text-secondary)' }}>
                <input
                  type="checkbox"
                  checked={newIsolated}
                  onChange={(e) => setNewIsolated(e.target.checked)}
                  className="accent-violet-600"
                />
                <EyeOff className="h-3.5 w-3.5 text-violet-500" />
                <span>独立盲审隔离 (--isolated)：屏蔽项目历史记忆</span>
              </label>
            </div>

            <div className="md:col-span-3 flex md:flex-col justify-end gap-2 pt-5">
              <button
                type="submit"
                disabled={submittingCard || !newTitle.trim()}
                className="dl-interactive dl-btn-primary rounded-xl px-4 py-2 text-[13px] font-medium disabled:opacity-50"
              >
                {submittingCard ? '创建中…' : '加入待办列'}
              </button>
              <button
                type="button"
                onClick={() => setAddingOpen(false)}
                className="rounded-xl border px-4 py-1.5 text-[13px] hover:bg-[var(--dl-hover)]"
                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
              >
                取消
              </button>
            </div>
          </div>
        </form>
      )}

      {/* 4-Column Kanban Grid */}
      <div className="flex-1 min-h-0 overflow-x-auto p-5">
        {loading && !activeBoard ? (
          <div className="h-full flex items-center justify-center gap-2 text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 正在同步科研看板…
          </div>
        ) : !activeBoard ? (
          <div className="h-full flex items-center justify-center text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
            暂无科研看板
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4 h-full min-h-[420px]">
            {COLUMNS.map((col) => {
              const cards = (activeBoard.cards || []).filter((c) => c.column_status === col.id);
              return (
                <section
                  key={col.id}
                  className="rounded-2xl border flex flex-col min-h-0 overflow-hidden"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
                >
                  <div
                    className="px-3.5 py-3 border-b flex items-center justify-between shrink-0"
                    style={{ borderColor: 'var(--dl-border)' }}
                  >
                    <div>
                      <div className="flex items-center gap-2 text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                        <span className="h-2 w-2 rounded-full" style={{ backgroundColor: col.dot }} />
                        <span>{col.title}</span>
                      </div>
                      <div className="text-[11.5px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                        {col.subtitle}
                      </div>
                    </div>
                    <span
                      className="px-2 py-0.5 rounded-full text-[12px] font-mono"
                      style={{ backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-secondary)' }}
                    >
                      {cards.length}
                    </span>
                  </div>

                  <div className="flex-1 overflow-y-auto p-2.5 space-y-2.5">
                    {cards.length === 0 ? (
                      <div
                        className="rounded-xl border border-dashed py-8 px-3 text-center text-[12px]"
                        style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                      >
                        {col.id === 'todo' ? '点击右上角「新增科研卡片」添加任务' : '暂无卡片'}
                      </div>
                    ) : (
                      cards.map((card) => {
                        const isBusy = busyCardId === card.id;
                        return (
                          <div
                            key={card.id}
                            className="dl-card rounded-2xl p-3.5 space-y-2.5 transition hover:border-[var(--dl-border-strong)]"
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div className="text-[13.5px] font-medium leading-snug" style={{ color: 'var(--dl-text)' }}>
                                {card.title}
                              </div>
                              <button
                                type="button"
                                onClick={() => void handleDeleteCard(card)}
                                disabled={isBusy}
                                className="p-1 rounded-md opacity-45 hover:opacity-100 hover:text-rose-500 transition shrink-0"
                                title="移除卡片"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>

                            {/* Badges */}
                            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                              <span
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full"
                                style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                              >
                                {card.runtime_kind === 'cli' ? (
                                  <Terminal className="h-3 w-3 text-indigo-500" />
                                ) : (
                                  <Sparkles className="h-3 w-3" style={{ color: 'var(--dl-accent)' }} />
                                )}
                                <span className="truncate max-w-[140px]">{card.agent_label || card.engine_id}</span>
                              </span>

                              {card.isolated && (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-violet-500/14 text-violet-700 dark:text-violet-300">
                                  <EyeOff className="h-3 w-3" /> 盲审隔离
                                </span>
                              )}

                              {card.running && (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-sky-500/15 text-sky-700 dark:text-sky-300 font-mono">
                                  <Loader2 className="h-3 w-3 animate-spin" /> {card.elapsed_s || 0}s
                                </span>
                              )}

                              {card.needs_input && (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-500/18 text-amber-700 dark:text-amber-300 font-medium">
                                  待审批
                                </span>
                              )}
                            </div>

                            {/* Summary or Brief */}
                            {(card.last_summary || card.brief) && (
                              <p
                                className="text-[12.5px] leading-relaxed line-clamp-3"
                                style={{ color: 'var(--dl-text-secondary)' }}
                              >
                                {card.last_summary || card.brief}
                              </p>
                            )}

                            {/* Inline Rework Feedback Box */}
                            {reworkCardId === card.id && (
                              <div className="pt-1 space-y-1.5 dl-fade-up">
                                <textarea
                                  rows={2}
                                  autoFocus
                                  value={reworkText}
                                  onChange={(e) => setReworkText(e.target.value)}
                                  placeholder="输入审阅返工意见，将直接发给该卡片绑定线程…"
                                  className="w-full rounded-xl border px-2.5 py-1.5 text-[12.5px] outline-none resize-none"
                                  style={{
                                    backgroundColor: 'var(--dl-subtle)',
                                    borderColor: 'var(--dl-border-strong)',
                                    color: 'var(--dl-text)',
                                  }}
                                />
                                <div className="flex items-center justify-end gap-1.5">
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setReworkCardId(null);
                                      setReworkText('');
                                    }}
                                    className="px-2.5 py-1 rounded-lg text-[12px]"
                                    style={{ color: 'var(--dl-text-muted)' }}
                                  >
                                    取消
                                  </button>
                                  <button
                                    type="button"
                                    disabled={isBusy || !reworkText.trim()}
                                    onClick={() => void handleSendRework(card)}
                                    className="dl-btn-primary inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[12px] font-medium disabled:opacity-50"
                                  >
                                    <Send className="h-3 w-3" /> 发送返工
                                  </button>
                                </div>
                              </div>
                            )}

                            {/* Action Row */}
                            <div
                              className="pt-2 border-t flex flex-wrap items-center gap-1.5"
                              style={{ borderColor: 'var(--dl-border)' }}
                            >
                              {col.id === 'todo' && (
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => void handleRunCard(card)}
                                  className="dl-interactive dl-btn-primary inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[12px] font-medium"
                                >
                                  {isBusy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}
                                  <span>启动执行</span>
                                </button>
                              )}

                              {card.conversation_id && (
                                <button
                                  type="button"
                                  onClick={() => onOpenConversation(card.conversation_id)}
                                  className="dl-interactive inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-[12px] hover:bg-[var(--dl-hover)]"
                                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                                >
                                  <ExternalLink className="h-3 w-3" /> 打开线程
                                </button>
                              )}

                              {col.id === 'doing' && (
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => void handleMoveCard(card, 'review')}
                                  className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[12px] hover:bg-[var(--dl-hover)]"
                                  style={{ color: 'var(--dl-text-secondary)' }}
                                >
                                  <ArrowRight className="h-3 w-3" /> 转审阅
                                </button>
                              )}

                              {col.id === 'review' && (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setReworkCardId(reworkCardId === card.id ? null : card.id);
                                      setReworkText('');
                                    }}
                                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-[12px] hover:bg-[var(--dl-hover)]"
                                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                                  >
                                    <RotateCcw className="h-3 w-3" /> 返工
                                  </button>
                                  <button
                                    type="button"
                                    disabled={isBusy}
                                    onClick={() => void handleMoveCard(card, 'done')}
                                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[12px] font-medium"
                                  >
                                    <CheckCircle2 className="h-3 w-3" /> 接受完成
                                  </button>
                                </>
                              )}

                              {col.id === 'done' && (
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => void handleMoveCard(card, 'todo')}
                                  className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[12px] hover:bg-[var(--dl-hover)]"
                                  style={{ color: 'var(--dl-text-muted)' }}
                                >
                                  <Clock className="h-3 w-3" /> 放回待办
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
