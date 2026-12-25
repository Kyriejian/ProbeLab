import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Archive,
  ArrowRight,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  ClipboardCheck,
  Copy,
  Download,
  Eye,
  FileBarChart2,
  FlaskConical,
  FolderKanban,
  Lightbulb,
  Loader2,
  Pencil,
  Pin,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  ShieldAlert,
  Sparkles,
  Target,
  Trash2,
  X,
} from 'lucide-react';
import { api } from '../api';
import type {
  AppView,
  KnowledgeCard,
  KnowledgeCardType,
  KnowledgeContextPreview,
  PipelineStage,
  PipelineStageStatus,
  ProjectItem,
  ProjectPipelineState,
  PublicConfig,
  VenueItem,
} from '../types';

interface ProjectHubProps {
  projects: ProjectItem[];
  activeProjectId: string;
  venues: VenueItem[];
  config: PublicConfig | null;
  onSelectProject: (projectId: string) => void;
  onCreateProject: () => void;
  onNavigateView: (view: AppView) => void;
  onOpenConversation: (conversationId: string) => void;
  onOpenBrainstormSession: (sessionId: string) => void;
  onOpenPaperTarget: (target: {
    paperId?: string;
    tab?: 'setup' | 'figures' | 'write' | 'audit';
    figureId?: string;
  }) => void;
  onSendToBrainstorm: (topic: string) => void;
  onSendToPaper: (seed: string) => void;
  onStartLiteratureSearch: (query: string) => void;
  onShowToast: (msg: string) => void;
}

const STAGE_ICONS: Record<PipelineStage['id'], React.ReactNode> = {
  ideation: <Lightbulb className="h-4 w-4" />,
  literature: <BookOpen className="h-4 w-4" />,
  experiments: <FlaskConical className="h-4 w-4" />,
  figures: <FileBarChart2 className="h-4 w-4" />,
  manuscript: <BookOpen className="h-4 w-4" />,
  submission: <ClipboardCheck className="h-4 w-4" />,
};

const STAGE_STATUS_META: Record<
  PipelineStageStatus,
  { label: string; badgeClass: string; dotColor: string }
> = {
  completed: {
    label: '已完成',
    badgeClass: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/25',
    dotColor: '#10b981',
  },
  in_progress: {
    label: '进行中',
    badgeClass: 'bg-sky-500/12 text-sky-700 dark:text-sky-300 border-sky-500/25',
    dotColor: '#0284c7',
  },
  blocked: {
    label: '受阻',
    badgeClass: 'bg-rose-500/12 text-rose-700 dark:text-rose-300 border-rose-500/25',
    dotColor: '#e11d48',
  },
  not_started: {
    label: '待启动',
    badgeClass: 'bg-zinc-500/10 text-zinc-600 dark:text-zinc-400 border-zinc-500/20',
    dotColor: '#71717a',
  },
};

const CARD_TYPE_META: Record<
  KnowledgeCardType,
  { label: string; short: string; badgeClass: string; accentColor: string }
> = {
  verified_finding: {
    label: '已验证结论',
    short: '结论',
    badgeClass: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/25',
    accentColor: '#10b981',
  },
  literature_evidence: {
    label: '文献证据卡',
    short: '文献',
    badgeClass: 'bg-sky-500/12 text-sky-700 dark:text-sky-300 border-sky-500/25',
    accentColor: '#0284c7',
  },
  failure_lesson: {
    label: '失败实验教训',
    short: '避坑',
    badgeClass: 'bg-rose-500/12 text-rose-700 dark:text-rose-300 border-rose-500/25',
    accentColor: '#e11d48',
  },
  method_decision: {
    label: '方法与方向共识',
    short: '共识',
    badgeClass: 'bg-violet-500/12 text-violet-700 dark:text-violet-300 border-violet-500/25',
    accentColor: '#7c3aed',
  },
};

type KnowledgeFilter = 'all_active' | KnowledgeCardType | 'archived';

interface CardEditDraft {
  id: string;
  card_type: KnowledgeCardType;
  title: string;
  summary: string;
  evidence: string;
  avoid_rule: string;
  doi_or_ref: string;
  confidence: number;
}

const formatTs = (ts?: number) => {
  if (!ts) return '尚未同步';
  try {
    const d = new Date(ts * 1000);
    return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
  } catch {
    return '刚刚';
  }
};

export const ProjectHub: React.FC<ProjectHubProps> = ({
  projects,
  activeProjectId,
  venues,
  config,
  onSelectProject,
  onCreateProject,
  onNavigateView,
  onOpenConversation,
  onOpenBrainstormSession,
  onOpenPaperTarget,
  onSendToBrainstorm,
  onSendToPaper,
  onStartLiteratureSearch,
  onShowToast,
}) => {
  const [pipeline, setPipeline] = useState<ProjectPipelineState | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedStageId, setSelectedStageId] = useState<PipelineStage['id']>('ideation');

  // Editable project metadata
  const [goalDraft, setGoalDraft] = useState('');
  const [venueDraft, setVenueDraft] = useState('');
  const [savingMeta, setSavingMeta] = useState(false);

  // Stage manual override note draft
  const [stageNoteDraft, setStageNoteDraft] = useState('');
  const [savingStage, setSavingStage] = useState(false);

  // Live Knowledge Context Preview Drawer
  const [ctxPreviewOpen, setCtxPreviewOpen] = useState(false);
  const [ctxTarget, setCtxTarget] = useState<'chat' | 'brainstorm' | 'paper'>('chat');
  const [ctxPreview, setCtxPreview] = useState<KnowledgeContextPreview | null>(null);
  const [ctxLoading, setCtxLoading] = useState(false);
  const [copiedCtx, setCopiedCtx] = useState(false);

  // Knowledge metabolism workbench state
  const [knowledgeFilter, setKnowledgeFilter] = useState<KnowledgeFilter>('all_active');
  const [pinnedOnly, setPinnedOnly] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [cards, setCards] = useState<KnowledgeCard[]>([]);
  const [cardsLoading, setCardsLoading] = useState(false);
  const [metabolizing, setMetabolizing] = useState(false);
  const [distilling, setDistilling] = useState(false);
  const [distillModelId, setDistillModelId] = useState('');

  // Card evidence expand & inline edit state
  const [expandedEvidenceIds, setExpandedEvidenceIds] = useState<Record<string, boolean>>({});
  const [editingCard, setEditingCard] = useState<CardEditDraft | null>(null);
  const [savingEdit, setSavingEdit] = useState(false);

  // Manual new knowledge card form
  const [newCardOpen, setNewCardOpen] = useState(false);
  const [newCardType, setNewCardType] = useState<KnowledgeCardType>('verified_finding');
  const [newCardTitle, setNewCardTitle] = useState('');
  const [newCardSummary, setNewCardSummary] = useState('');
  const [newCardEvidence, setNewCardEvidence] = useState('');
  const [newCardAvoidRule, setNewCardAvoidRule] = useState('');
  const [newCardDoi, setNewCardDoi] = useState('');
  const [newCardConfidence, setNewCardConfidence] = useState(0.9);
  const [newCardPinned, setNewCardPinned] = useState(false);
  const [creatingCard, setCreatingCard] = useState(false);

  const knowledgeSectionRef = useRef<HTMLElement>(null);
  const effectivePid = activeProjectId && activeProjectId !== 'all' ? activeProjectId : 'default';

  const loadPipeline = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const res = await api.getProjectPipeline(effectivePid);
        setPipeline(res.pipeline);
        setGoalDraft(res.pipeline.goal || '');
        setVenueDraft(res.pipeline.target_venue_id || '');
      } catch (err: any) {
        onShowToast(err.message || '加载项目管道失败');
      } finally {
        setLoading(false);
      }
    },
    [effectivePid, onShowToast],
  );

  const loadKnowledgeCards = useCallback(async () => {
    setCardsLoading(true);
    try {
      if (knowledgeFilter === 'archived') {
        const [sup, dep] = await Promise.all([
          api.listProjectKnowledge(effectivePid, { status: 'superseded', query: searchQuery }),
          api.listProjectKnowledge(effectivePid, { status: 'deprecated', query: searchQuery }),
        ]);
        const merged = [...sup.cards, ...dep.cards].sort((a, b) => b.updated_at - a.updated_at);
        setCards(merged);
      } else {
        const res = await api.listProjectKnowledge(effectivePid, {
          card_type: knowledgeFilter === 'all_active' ? 'all' : knowledgeFilter,
          status: 'active',
          query: searchQuery,
        });
        setCards(res.cards);
      }
    } catch (err: any) {
      onShowToast(err.message || '加载知识卡片失败');
    } finally {
      setCardsLoading(false);
    }
  }, [effectivePid, knowledgeFilter, searchQuery, onShowToast]);

  const loadContextPreview = useCallback(async () => {
    setCtxLoading(true);
    try {
      const res = await api.previewKnowledgeContext(effectivePid, ctxTarget, 2400);
      setCtxPreview(res);
    } catch (err: any) {
      onShowToast(err.message || '加载注入上下文失败');
    } finally {
      setCtxLoading(false);
    }
  }, [effectivePid, ctxTarget, onShowToast]);

  useEffect(() => {
    void loadPipeline();
  }, [loadPipeline]);

  useEffect(() => {
    void loadKnowledgeCards();
  }, [loadKnowledgeCards]);

  useEffect(() => {
    if (ctxPreviewOpen) void loadContextPreview();
  }, [ctxPreviewOpen, loadContextPreview, pipeline?.last_metabolized_at, pipeline?.auto_inject_knowledge, cards.length]);

  const selectedStage = useMemo(
    () => pipeline?.stages.find((s) => s.id === selectedStageId) || pipeline?.stages[0] || null,
    [pipeline, selectedStageId],
  );

  useEffect(() => {
    setStageNoteDraft(selectedStage?.note || '');
  }, [selectedStage?.id, selectedStage?.note]);

  const displayedCards = useMemo(
    () => (pinnedOnly ? cards.filter((c) => c.pinned) : cards),
    [cards, pinnedOnly],
  );

  const metaDirty = Boolean(
    pipeline && (goalDraft !== (pipeline.goal || '') || venueDraft !== (pipeline.target_venue_id || '')),
  );

  const handleSaveMeta = async () => {
    if (!pipeline) return;
    setSavingMeta(true);
    try {
      const res = await api.updateProjectPipeline(effectivePid, {
        goal: goalDraft.trim(),
        target_venue_id: venueDraft,
      });
      setPipeline(res.pipeline);
      onShowToast('项目目标与目标会场已保存');
    } catch (err: any) {
      onShowToast(err.message || '保存失败');
    } finally {
      setSavingMeta(false);
    }
  };

  const handleToggleAutoInject = async () => {
    if (!pipeline) return;
    const next = !pipeline.auto_inject_knowledge;
    try {
      const res = await api.updateProjectPipeline(effectivePid, { auto_inject_knowledge: next });
      setPipeline(res.pipeline);
      onShowToast(next ? '已开启跨会话知识自动注入（头脑风暴 / 对话 / CLI / 论文工坊）' : '已暂停跨会话知识自动注入');
    } catch (err: any) {
      onShowToast(err.message || '切换失败');
    }
  };

  const handleUpdateStageOverride = async (manualStatus: string, note: string) => {
    if (!pipeline || !selectedStage) return;
    setSavingStage(true);
    try {
      const res = await api.updateProjectPipeline(effectivePid, {
        stage_overrides: { [selectedStage.id]: { status: manualStatus, note } },
      });
      setPipeline(res.pipeline);
      onShowToast(`已更新「${selectedStage.title}」阶段状态`);
    } catch (err: any) {
      onShowToast(err.message || '更新阶段状态失败');
    } finally {
      setSavingStage(false);
    }
  };

  const handleToggleChecklistItem = async (checkId: string) => {
    if (!pipeline) return;
    const target = pipeline.checklist.find((item) => item.id === checkId);
    if (!target) return;
    try {
      // Send ONLY the toggled item so server-side merge preserves live auto_verified on all other items!
      const res = await api.updateProjectPipeline(effectivePid, {
        checklist: [{ id: checkId, checked: !target.checked, note: target.note }],
      });
      setPipeline(res.pipeline);
    } catch (err: any) {
      onShowToast(err.message || '更新投稿清单失败');
    }
  };

  const handleResetChecklistItem = async (checkId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      const res = await api.updateProjectPipeline(effectivePid, {
        checklist: [{ id: checkId, reset: true }],
      });
      setPipeline(res.pipeline);
      onShowToast('已恢复该项为自动核验状态');
    } catch (err: any) {
      onShowToast(err.message || '恢复自动核验失败');
    }
  };

  const handleMetabolize = async () => {
    setMetabolizing(true);
    try {
      const res = await api.metabolizeProject(effectivePid);
      setPipeline(res.pipeline);
      await loadKnowledgeCards();
      onShowToast(
        `知识代谢同步完成：新增 ${res.stats.created} 张、刷新 ${res.stats.updated} 张卡片（已写入 knowledge_metabolism.md）`,
      );
    } catch (err: any) {
      onShowToast(err.message || '知识代谢同步失败');
    } finally {
      setMetabolizing(false);
    }
  };

  const handleDistill = async () => {
    setDistilling(true);
    try {
      const res = await api.distillProjectKnowledge(effectivePid, distillModelId);
      setPipeline(res.pipeline);
      await loadKnowledgeCards();
      if (res.stats.distilled_mode === 'llm_hybrid') {
        onShowToast(
          `AI 深度提炼完成${res.stats.model ? `（${res.stats.model}）` : ''}：新增 ${res.stats.new_syntheses || 0} 条高阶综合结论，归档 ${(res.stats.superseded_ids || []).length} 条冗余卡片`,
        );
      } else {
        onShowToast(res.stats.note || `已完成确定性代谢同步（新增 ${res.stats.created} 张）`);
      }
    } catch (err: any) {
      onShowToast(err.message || 'AI 深度提炼失败');
    } finally {
      setDistilling(false);
    }
  };

  const handleCreateCard = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newCardTitle.trim()) return;
    setCreatingCard(true);
    try {
      const res = await api.createProjectKnowledge(effectivePid, {
        card_type: newCardType,
        title: newCardTitle.trim(),
        summary: newCardSummary.trim(),
        evidence: newCardEvidence.trim(),
        avoid_rule: newCardAvoidRule.trim(),
        doi_or_ref: newCardDoi.trim(),
        confidence: newCardConfidence,
        pinned: newCardPinned,
      });
      setPipeline(res.pipeline);
      setNewCardTitle('');
      setNewCardSummary('');
      setNewCardEvidence('');
      setNewCardAvoidRule('');
      setNewCardDoi('');
      setNewCardPinned(false);
      setNewCardOpen(false);
      await loadKnowledgeCards();
      onShowToast('已沉淀新知识卡片并同步至跨会话记忆');
    } catch (err: any) {
      onShowToast(err.message || '创建知识卡片失败');
    } finally {
      setCreatingCard(false);
    }
  };

  const handleStartEditCard = (card: KnowledgeCard) => {
    setEditingCard({
      id: card.id,
      card_type: card.card_type,
      title: card.title,
      summary: card.summary,
      evidence: card.evidence,
      avoid_rule: card.avoid_rule,
      doi_or_ref: card.doi_or_ref,
      confidence: card.confidence,
    });
  };

  const handleSaveEditCard = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingCard || !editingCard.title.trim()) return;
    setSavingEdit(true);
    try {
      const res = await api.updateProjectKnowledge(effectivePid, editingCard.id, {
        card_type: editingCard.card_type,
        title: editingCard.title.trim(),
        summary: editingCard.summary.trim(),
        evidence: editingCard.evidence.trim(),
        avoid_rule: editingCard.avoid_rule.trim(),
        doi_or_ref: editingCard.doi_or_ref.trim(),
        confidence: editingCard.confidence,
      });
      setPipeline(res.pipeline);
      setEditingCard(null);
      await loadKnowledgeCards();
      onShowToast('知识卡片已更新并重新同步至记忆台账');
    } catch (err: any) {
      onShowToast(err.message || '保存卡片修改失败');
    } finally {
      setSavingEdit(false);
    }
  };

  const handlePinCard = async (card: KnowledgeCard) => {
    try {
      const res = await api.updateProjectKnowledge(effectivePid, card.id, { pinned: !card.pinned });
      setPipeline(res.pipeline);
      await loadKnowledgeCards();
    } catch (err: any) {
      onShowToast(err.message || '操作失败');
    }
  };

  const handleToggleArchiveCard = async (card: KnowledgeCard) => {
    const nextStatus = card.status === 'active' ? 'superseded' : 'active';
    try {
      const res = await api.updateProjectKnowledge(effectivePid, card.id, { status: nextStatus });
      setPipeline(res.pipeline);
      await loadKnowledgeCards();
      onShowToast(nextStatus === 'superseded' ? '已归档为「已替代」，不再注入后续提示词' : '已恢复为活跃记忆');
    } catch (err: any) {
      onShowToast(err.message || '更新状态失败');
    }
  };

  const handleDeleteCard = async (card: KnowledgeCard) => {
    if (!window.confirm(`确定永久删除知识卡「${card.title}」？`)) return;
    try {
      const res = await api.deleteProjectKnowledge(effectivePid, card.id);
      setPipeline(res.pipeline);
      if (editingCard?.id === card.id) setEditingCard(null);
      await loadKnowledgeCards();
      onShowToast('知识卡片已删除');
    } catch (err: any) {
      onShowToast(err.message || '删除失败');
    }
  };

  const handleJumpStage = (stage: PipelineStage) => {
    if (stage.id === 'ideation') {
      if (stage.artifacts[0]?.kind === 'brainstorm') {
        onOpenBrainstormSession(stage.artifacts[0].id);
      } else if (pipeline?.goal) {
        onSendToBrainstorm(pipeline.goal);
      } else {
        onNavigateView('brainstorm');
      }
    } else if (stage.id === 'literature') {
      onStartLiteratureSearch(pipeline?.goal || pipeline?.project.name || '');
    } else if (stage.id === 'experiments') {
      onNavigateView('auto_discovery');
    } else if (stage.id === 'figures') {
      const firstFig = stage.artifacts[0];
      onOpenPaperTarget({ paperId: firstFig?.paper_id, tab: 'figures', figureId: firstFig?.id });
    } else if (stage.id === 'manuscript') {
      const firstPaper = stage.artifacts[0];
      onOpenPaperTarget({ paperId: firstPaper?.id, tab: 'write' });
    } else {
      onOpenPaperTarget({ tab: 'audit' });
    }
  };

  const checklistDone = useMemo(
    () => (pipeline ? pipeline.checklist.filter((c) => c.checked).length : 0),
    [pipeline],
  );

  const summary = pipeline?.knowledge_summary;
  const modelPool = config?.model_pool || [];

  if (loading && !pipeline) {
    return (
      <div className="h-full w-full flex items-center justify-center gap-2 text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
        <Loader2 className="h-4 w-4 animate-spin" />
        <span>正在加载项目科研管道与持续知识代谢库…</span>
      </div>
    );
  }

  return (
    <div className="h-full w-full overflow-y-auto px-5 sm:px-8 py-6">
      <div className="max-w-[1280px] mx-auto space-y-6 pb-12">
        {/* Top Command Strip */}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3 min-w-0">
            <div
              className="h-10 w-10 rounded-2xl flex items-center justify-center shrink-0"
              style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
            >
              <FolderKanban className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="选择科研项目"
                  value={effectivePid}
                  onChange={(e) => onSelectProject(e.target.value)}
                  className="text-[19px] font-semibold bg-transparent outline-none cursor-pointer pr-1"
                  style={{ color: 'var(--dl-text)' }}
                >
                  {(projects.length ? projects : pipeline ? [pipeline.project] : []).map((p) => (
                    <option key={p.id} value={p.id} style={{ background: 'var(--dl-card)', color: 'var(--dl-text)' }}>
                      {p.id === 'default' &&
                      (p.name === 'Default Research Lab' || p.name === 'Default Research Project' || p.name === 'DeepLab')
                        ? 'ProbeLab 默认科研项目'
                        : p.name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={onCreateProject}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[12.5px] border transition hover:bg-[var(--dl-hover)]"
                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                >
                  <Plus className="h-3.5 w-3.5" /> 新建项目
                </button>
                {pipeline && (
                  <span
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[12.5px] font-medium"
                    style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
                  >
                    全流程进度 {pipeline.overall_progress}%
                  </span>
                )}
              </div>
              <p className="text-[13.5px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                项目级全生命周期看板 · 跨会话持续知识代谢（最近同步：{formatTs(pipeline?.last_metabolized_at)}）
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleToggleAutoInject()}
              className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-xl text-[13px] font-medium border transition ${
                pipeline?.auto_inject_knowledge
                  ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/30'
                  : 'hover:bg-[var(--dl-hover)]'
              }`}
              style={
                !pipeline?.auto_inject_knowledge
                  ? { borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }
                  : undefined
              }
              title="开启后，活跃知识卡与避坑约束将自动注入头脑风暴、对话、CLI 智能体与论文工坊 2.0"
            >
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: pipeline?.auto_inject_knowledge ? '#10b981' : '#9ca3af' }}
              />
              <span>自动注入记忆：{pipeline?.auto_inject_knowledge ? '开启' : '暂停'}</span>
            </button>

            <button
              type="button"
              onClick={() => setCtxPreviewOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[13px] border transition hover:bg-[var(--dl-hover)]"
              style={{
                borderColor: ctxPreviewOpen ? 'var(--dl-accent)' : 'var(--dl-border)',
                color: ctxPreviewOpen ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                backgroundColor: ctxPreviewOpen ? 'var(--dl-accent-soft)' : undefined,
              }}
              title="查看实际注入到对话/CLI、头脑风暴与论文工坊的提示词上下文"
            >
              <Eye className="h-3.5 w-3.5" />
              <span>注入预览</span>
            </button>

            <button
              type="button"
              onClick={() => void handleMetabolize()}
              disabled={metabolizing}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-[13px] font-medium border transition hover:bg-[var(--dl-hover)] disabled:opacity-60"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
            >
              {metabolizing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
              <span>代谢同步全部资产</span>
            </button>

            <button
              type="button"
              onClick={() => void handleDistill()}
              disabled={distilling}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-[13px] font-medium transition disabled:opacity-60"
              style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
              title="结合隐私护盾调用大模型对跨会话卡片做高阶综合与冗余归档"
            >
              {distilling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              <span>AI 深度提炼</span>
            </button>

            <a
              href={api.projectKnowledgeLedgerUrl(effectivePid)}
              download
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[13px] border transition hover:bg-[var(--dl-hover)]"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
              title="下载项目持续知识代谢台账 Markdown"
            >
              <Download className="h-3.5 w-3.5" />
              <span>导出台账</span>
            </a>
          </div>
        </div>

        {/* Live Context Injection Preview Drawer */}
        {ctxPreviewOpen && (
          <div className="dl-card rounded-2xl p-4 sm:p-5 space-y-3 dl-fade-up">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[14px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  跨会话记忆注入预览
                </span>
                <div className="inline-flex items-center rounded-xl p-0.5 border" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}>
                  {(
                    [
                      { id: 'chat', label: '对话 / CLI' },
                      { id: 'brainstorm', label: '头脑风暴' },
                      { id: 'paper', label: '论文工坊 2.0' },
                    ] as const
                  ).map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setCtxTarget(t.id)}
                      className="px-2.5 py-1 rounded-lg text-[12.5px] transition"
                      style={{
                        backgroundColor: ctxTarget === t.id ? 'var(--dl-card)' : 'transparent',
                        color: ctxTarget === t.id ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                        fontWeight: ctxTarget === t.id ? 500 : 400,
                      }}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
                {ctxPreview && (
                  <span className="text-[12px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                    {ctxPreview.char_count} / {ctxPreview.max_chars} 字符
                  </span>
                )}
              </div>

              <div className="flex items-center gap-2">
                {ctxPreview?.context && (
                  <button
                    type="button"
                    onClick={() => {
                      navigator.clipboard?.writeText(ctxPreview.context).then(() => {
                        setCopiedCtx(true);
                        window.setTimeout(() => setCopiedCtx(false), 1800);
                      });
                    }}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[12.5px] border hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                  >
                    {copiedCtx ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
                    <span>{copiedCtx ? '已复制' : '复制上下文'}</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setCtxPreviewOpen(false)}
                  className="p-1 rounded-lg hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            {ctxLoading ? (
              <div className="py-4 flex items-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> 正在生成实时注入预览…
              </div>
            ) : !ctxPreview?.auto_inject_knowledge ? (
              <div className="rounded-xl px-3.5 py-2.5 text-[13px] bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/25">
                当前项目已暂停「自动注入记忆」，因此上述模块不会自动收到知识卡上下文；重新开启即可恢复零点击注入。
              </div>
            ) : !ctxPreview?.context ? (
              <div className="rounded-xl px-3.5 py-2.5 text-[13px]" style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}>
                当前项目尚无活跃知识卡，暂不注入额外上下文。
              </div>
            ) : (
              <pre
                className="rounded-xl p-3.5 text-[12.5px] leading-relaxed overflow-x-auto max-h-60 whitespace-pre-wrap font-mono border"
                style={{
                  backgroundColor: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text-secondary)',
                }}
              >
                {ctxPreview.context}
              </pre>
            )}
          </div>
        )}

        {/* Project Goal, Target Venue & Quick Epistemic Telemetry */}
        <div className="dl-card rounded-2xl p-4 sm:p-5 space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-end">
            <div className="lg:col-span-6 space-y-1.5">
              <label className="text-[12.5px] font-medium flex items-center gap-1.5" style={{ color: 'var(--dl-text-secondary)' }}>
                <Target className="h-3.5 w-3.5" /> 核心科研目标 / 主假设
              </label>
              <input
                type="text"
                value={goalDraft}
                onChange={(e) => setGoalDraft(e.target.value)}
                placeholder="例如：构建单细胞多模态扰动预测模型，验证其在跨批次样本上的泛化收益并投稿 NeurIPS"
                className="w-full rounded-xl px-3.5 py-2 text-[14px] border outline-none transition focus:border-[var(--dl-accent)]"
                style={{
                  backgroundColor: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              />
            </div>

            <div className="lg:col-span-4 space-y-1.5">
              <label className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                目标发表顶会 / 期刊
              </label>
              <select
                value={venueDraft}
                onChange={(e) => setVenueDraft(e.target.value)}
                className="w-full rounded-xl px-3 py-2 text-[14px] border outline-none"
                style={{
                  backgroundColor: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              >
                <option value="">自动跟随论文工坊设定</option>
                {venues.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.short_name} — {v.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="lg:col-span-2 flex items-center gap-2">
              <button
                type="button"
                disabled={!metaDirty || savingMeta}
                onClick={() => void handleSaveMeta()}
                className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl px-3.5 py-2 text-[13.5px] font-medium transition disabled:opacity-45"
                style={{
                  backgroundColor: metaDirty ? 'var(--dl-accent)' : 'var(--dl-subtle)',
                  color: metaDirty ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                }}
              >
                {savingMeta ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                <span>保存设定</span>
              </button>
            </div>
          </div>

          {/* Progress Bar + 4 Crisp Epistemic KPI Chips */}
          {pipeline && (
            <div className="pt-1 flex flex-wrap items-center justify-between gap-4 border-t" style={{ borderColor: 'var(--dl-border)' }}>
              <div className="flex-1 min-w-[220px] pt-3">
                <div className="flex items-center justify-between text-[12.5px] mb-1.5">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>6 阶段全流程完成度</span>
                  <span className="font-mono font-medium" style={{ color: 'var(--dl-text)' }}>
                    {pipeline.stages.filter((s) => s.status === 'completed').length} / {pipeline.stages.length} 阶段已完成
                  </span>
                </div>
                <div className="h-2 w-full rounded-full overflow-hidden" style={{ backgroundColor: 'var(--dl-subtle)' }}>
                  <div
                    className="h-full rounded-full transition-all duration-300"
                    style={{ width: `${pipeline.overall_progress}%`, backgroundColor: 'var(--dl-accent)' }}
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-3 text-[13px]">
                <span className="px-3 py-1 rounded-xl border" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}>
                  活跃结论 <strong style={{ color: 'var(--dl-text)' }}>{summary?.verified_finding ?? 0}</strong>
                </span>
                <span className="px-3 py-1 rounded-xl border" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}>
                  文献证据 <strong style={{ color: 'var(--dl-text)' }}>{summary?.literature_evidence ?? 0}</strong>
                </span>
                <span className="px-3 py-1 rounded-xl border border-rose-500/25 bg-rose-500/5 text-rose-700 dark:text-rose-300">
                  避坑教训 <strong>{summary?.failure_lesson ?? 0}</strong>
                </span>
                <span className="px-3 py-1 rounded-xl border" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}>
                  投稿清单 <strong style={{ color: 'var(--dl-text)' }}>{checklistDone}/{pipeline.checklist.length}</strong>
                </span>
              </div>
            </div>
          )}
        </div>

        {/* Section 1: 6-Stage Project Lifecycle Pipeline Kanban */}
        {pipeline && (
          <section className="space-y-3.5">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-[16px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  项目全流程管道（Scientify × Novix Lifecycle）
                </h2>
                <p className="text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                  点击任意阶段查看关联产物、人工覆写进度备注，点击具体产物卡片可直达对应会话、图件或手稿
                </p>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-3">
              {pipeline.stages.map((stage) => {
                const active = selectedStage?.id === stage.id;
                const stMeta = STAGE_STATUS_META[stage.status];
                return (
                  <button
                    key={stage.id}
                    type="button"
                    onClick={() => setSelectedStageId(stage.id)}
                    className="dl-card rounded-2xl p-3.5 text-left transition-all flex flex-col justify-between gap-3 cursor-pointer"
                    style={{
                      borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                      boxShadow: active ? '0 0 0 1px var(--dl-accent)' : undefined,
                      backgroundColor: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                    }}
                  >
                    <div className="space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className="inline-flex items-center gap-1.5 text-[12px] font-mono font-semibold"
                          style={{ color: active ? 'var(--dl-accent)' : 'var(--dl-text-muted)' }}
                        >
                          {STAGE_ICONS[stage.id]}
                          <span>0{stage.order}</span>
                        </span>
                        <span className={`px-2 py-0.5 rounded-full text-[11.5px] font-medium border ${stMeta.badgeClass}`}>
                          {stMeta.label}
                        </span>
                      </div>

                      <div className="text-[14.5px] font-semibold leading-snug" style={{ color: 'var(--dl-text)' }}>
                        {stage.title}
                      </div>
                    </div>

                    <div className="text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                      {stage.metric_label}
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Selected Stage Detail Drawer + Stage 6 Submission Checklist */}
            {selectedStage && (
              <div className="dl-card rounded-2xl p-5 space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="space-y-1 max-w-2xl">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <span
                        className="text-[13px] font-mono px-2 py-0.5 rounded-lg"
                        style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                      >
                        STAGE 0{selectedStage.order}
                      </span>
                      <h3 className="text-[16px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                        {selectedStage.title}
                      </h3>
                      <span className={`px-2.5 py-0.5 rounded-full text-[12px] border ${STAGE_STATUS_META[selectedStage.status].badgeClass}`}>
                        {STAGE_STATUS_META[selectedStage.status].label}
                        {selectedStage.manual_status ? '（手动指定）' : '（自动聚合）'}
                      </span>
                    </div>
                    <p className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      {selectedStage.summary}
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => handleJumpStage(selectedStage)}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-[13.5px] font-medium transition shrink-0"
                    style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                  >
                    <span>
                      {selectedStage.id === 'ideation'
                        ? '进入头脑风暴'
                        : selectedStage.id === 'literature'
                          ? '发起文献检索'
                          : selectedStage.id === 'experiments'
                            ? '打开自主探索'
                            : selectedStage.id === 'figures'
                              ? '打开科研图件库'
                              : '进入论文工坊 2.0'}
                    </span>
                    <ArrowRight className="h-4 w-4" />
                  </button>
                </div>

                {/* Stage 6: Full Interactive Submission Readiness Checklist */}
                {selectedStage.id === 'submission' ? (
                  <div className="space-y-3 pt-1">
                    <div className="flex items-center justify-between text-[13px]">
                      <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                        顶会 / 顶刊投稿合规清单（单条精准覆写，其余项保持实时自动核验）
                      </span>
                      <span className="font-mono" style={{ color: 'var(--dl-accent)' }}>
                        {checklistDone} / {pipeline.checklist.length} 已完成
                      </span>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                      {pipeline.checklist.map((item) => (
                        <div
                          key={item.id}
                          role="button"
                          tabIndex={0}
                          onClick={() => void handleToggleChecklistItem(item.id)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault();
                              void handleToggleChecklistItem(item.id);
                            }
                          }}
                          className="flex items-start gap-3 p-3.5 rounded-xl border text-left transition cursor-pointer hover:bg-[var(--dl-hover)]"
                          style={{
                            borderColor: item.checked ? 'rgba(16, 185, 129, 0.35)' : 'var(--dl-border)',
                            backgroundColor: item.checked ? 'rgba(16, 185, 129, 0.05)' : 'var(--dl-subtle)',
                          }}
                        >
                          {item.checked ? (
                            <CheckCircle2 className="h-5 w-5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
                          ) : (
                            <Circle className="h-5 w-5 shrink-0 mt-0.5" style={{ color: 'var(--dl-text-muted)' }} />
                          )}
                          <div className="min-w-0 flex-1 space-y-1">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-2">
                                <span
                                  className={`text-[13.5px] font-medium ${item.checked ? 'line-through opacity-80' : ''}`}
                                  style={{ color: 'var(--dl-text)' }}
                                >
                                  {item.title}
                                </span>
                                {item.auto_verified && (
                                  <span className="px-2 py-0.5 rounded-full text-[11px] bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                                    自动核验通过
                                  </span>
                                )}
                                {item.manual_override && (
                                  <button
                                    type="button"
                                    onClick={(e) => void handleResetChecklistItem(item.id, e)}
                                    className="px-2 py-0.5 rounded-full text-[11px] border hover:bg-[var(--dl-hover)]"
                                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                                    title="清除人工勾选并恢复自动核验"
                                  >
                                    恢复自动
                                  </button>
                                )}
                              </div>
                            </div>
                            <p className="text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                              {item.detail}
                            </p>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : (
                  /* Stages 1-5: Deep-Linked Module Artifacts */
                  <div className="space-y-2">
                    <div className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                      当前阶段关联产物（{selectedStage.artifacts.length}）
                    </div>
                    {selectedStage.artifacts.length === 0 ? (
                      <div
                        className="rounded-xl px-4 py-3 text-[13px] border border-dashed"
                        style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                      >
                        暂无该阶段产物，点击右上角按钮启动对应科研工作台。
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5">
                        {selectedStage.artifacts.map((art) => (
                          <button
                            key={art.id}
                            type="button"
                            onClick={() => {
                              if (art.kind === 'conversation') {
                                onOpenConversation(art.id);
                              } else if (art.kind === 'brainstorm') {
                                onOpenBrainstormSession(art.id);
                              } else if (art.kind === 'figure') {
                                onOpenPaperTarget({ paperId: art.paper_id, tab: 'figures', figureId: art.id });
                              } else if (art.kind === 'paper') {
                                onOpenPaperTarget({ paperId: art.id, tab: 'write' });
                              } else if (art.kind === 'knowledge') {
                                setKnowledgeFilter('literature_evidence');
                                setSearchQuery(art.title.slice(0, 24));
                                knowledgeSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                              }
                            }}
                            className="rounded-xl p-3 border text-left transition hover:border-[var(--dl-accent)] space-y-1 group"
                            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                                {art.title}
                              </span>
                              <ArrowRight
                                className="h-3.5 w-3.5 opacity-0 group-hover:opacity-100 transition shrink-0"
                                style={{ color: 'var(--dl-accent)' }}
                              />
                            </div>
                            <div className="text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                              {art.meta || art.kind}
                            </div>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Manual Status Override & Milestone Note */}
                <div
                  className="pt-3 border-t flex flex-wrap items-center justify-between gap-3"
                  style={{ borderColor: 'var(--dl-border)' }}
                >
                  <div className="flex flex-wrap items-center gap-1.5 text-[12.5px]">
                    <span className="mr-1" style={{ color: 'var(--dl-text-muted)' }}>
                      阶段状态：
                    </span>
                    {[
                      { val: '', lbl: '自动推断' },
                      { val: 'in_progress', lbl: '进行中' },
                      { val: 'completed', lbl: '已完成' },
                      { val: 'blocked', lbl: '受阻' },
                    ].map((opt) => {
                      const active = (selectedStage.manual_status || '') === opt.val;
                      return (
                        <button
                          key={opt.val || 'auto'}
                          type="button"
                          disabled={savingStage}
                          onClick={() => void handleUpdateStageOverride(opt.val, stageNoteDraft)}
                          className="px-2.5 py-1 rounded-lg border transition"
                          style={{
                            borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                            backgroundColor: active ? 'var(--dl-accent-soft)' : 'transparent',
                            color: active ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                            fontWeight: active ? 500 : 400,
                          }}
                        >
                          {opt.lbl}
                        </button>
                      );
                    })}
                  </div>

                  <div className="flex items-center gap-2 flex-1 min-w-[240px] max-w-md">
                    <input
                      type="text"
                      value={stageNoteDraft}
                      onChange={(e) => setStageNoteDraft(e.target.value)}
                      placeholder="记录该阶段里程碑备注或阻塞原因…"
                      className="flex-1 rounded-xl px-3 py-1.5 text-[13px] border outline-none"
                      style={{
                        backgroundColor: 'var(--dl-subtle)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                    <button
                      type="button"
                      disabled={savingStage || stageNoteDraft === (selectedStage.note || '')}
                      onClick={() => void handleUpdateStageOverride(selectedStage.manual_status || '', stageNoteDraft)}
                      className="px-3 py-1.5 rounded-xl text-[12.5px] font-medium border transition disabled:opacity-40 hover:bg-[var(--dl-hover)]"
                      style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                    >
                      保存备注
                    </button>
                  </div>
                </div>
              </div>
            )}
          </section>
        )}

        {/* Section 2: Continuous Knowledge Metabolism Workbench */}
        <section ref={knowledgeSectionRef} className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h2 className="text-[16px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                持续知识代谢库（Continuous Knowledge Metabolism）
              </h2>
              <p className="text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                跨会话自动沉淀已验证定量结论、文献证据卡与失败避坑约束，实时同步至工作区{' '}
                <code className="font-mono text-[12px]">knowledge_metabolism.md</code>
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {modelPool.length > 0 && (
                <select
                  aria-label="提炼模型选择"
                  value={distillModelId}
                  onChange={(e) => setDistillModelId(e.target.value)}
                  className="rounded-xl px-2.5 py-1.5 text-[12.5px] border outline-none"
                  style={{
                    backgroundColor: 'var(--dl-subtle)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text-secondary)',
                  }}
                >
                  <option value="">提炼模型：默认主模型</option>
                  {modelPool.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name} ({m.model})
                    </option>
                  ))}
                </select>
              )}
              <button
                type="button"
                onClick={() => setNewCardOpen((v) => !v)}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-[13px] font-medium border transition hover:bg-[var(--dl-hover)]"
                style={{
                  borderColor: newCardOpen ? 'var(--dl-accent)' : 'var(--dl-border)',
                  color: newCardOpen ? 'var(--dl-accent)' : 'var(--dl-text)',
                }}
              >
                {newCardOpen ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
                <span>手动沉淀知识卡</span>
              </button>
            </div>
          </div>

          {/* Inline Manual Knowledge Card Composer */}
          {newCardOpen && (
            <form onSubmit={handleCreateCard} className="dl-card rounded-2xl p-5 space-y-3.5 dl-fade-up">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-[14.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  手动沉淀项目知识卡
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {(['verified_finding', 'literature_evidence', 'failure_lesson', 'method_decision'] as KnowledgeCardType[]).map(
                    (ct) => {
                      const active = newCardType === ct;
                      return (
                        <button
                          key={ct}
                          type="button"
                          onClick={() => setNewCardType(ct)}
                          className={`px-3 py-1 rounded-full text-[12.5px] border transition ${
                            active ? CARD_TYPE_META[ct].badgeClass : ''
                          }`}
                          style={
                            !active
                              ? { borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }
                              : undefined
                          }
                        >
                          {CARD_TYPE_META[ct].label}
                        </button>
                      );
                    },
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <input
                  required
                  type="text"
                  value={newCardTitle}
                  onChange={(e) => setNewCardTitle(e.target.value)}
                  placeholder="知识卡标题（例如：批量归一化在 batch_size=2 时导致验证损失震荡）"
                  className="rounded-xl px-3.5 py-2 text-[14px] border outline-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
                <input
                  type="text"
                  value={newCardDoi}
                  onChange={(e) => setNewCardDoi(e.target.value)}
                  placeholder="关联 DOI / 图件标签 / 实验脚本（可选，如 10.48550/arXiv.xxx）"
                  className="rounded-xl px-3.5 py-2 text-[14px] border outline-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
              </div>

              <textarea
                rows={2}
                value={newCardSummary}
                onChange={(e) => setNewCardSummary(e.target.value)}
                placeholder="核心定量结论、文献发现或失败现象摘要…"
                className="w-full rounded-xl px-3.5 py-2 text-[14px] border outline-none resize-none"
                style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              />

              <input
                type="text"
                value={newCardEvidence}
                onChange={(e) => setNewCardEvidence(e.target.value)}
                placeholder="原始证据溯源 / 实验命令或数据表说明（可选）"
                className="w-full rounded-xl px-3.5 py-2 text-[13.5px] border outline-none"
                style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              />

              {newCardType === 'failure_lesson' && (
                <div className="space-y-1">
                  <label className="text-[12.5px] font-medium text-rose-600 dark:text-rose-400 flex items-center gap-1.5">
                    <ShieldAlert className="h-3.5 w-3.5" /> 负向避坑约束（后续头脑风暴与实验会自动避开此坑）
                  </label>
                  <input
                    type="text"
                    value={newCardAvoidRule}
                    onChange={(e) => setNewCardAvoidRule(e.target.value)}
                    placeholder="例如：当有效 batch_size < 8 时改用 GroupNorm / LayerNorm，禁止使用 BatchNorm2d"
                    className="w-full rounded-xl px-3.5 py-2 text-[14px] border border-rose-500/35 outline-none"
                    style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text)' }}
                  />
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <div className="flex flex-wrap items-center gap-4 text-[13px]" style={{ color: 'var(--dl-text-secondary)' }}>
                  <label className="inline-flex items-center gap-2">
                    <span>置信度 {Math.round(newCardConfidence * 100)}%</span>
                    <input
                      type="range"
                      min={0.5}
                      max={1}
                      step={0.05}
                      value={newCardConfidence}
                      onChange={(e) => setNewCardConfidence(Number(e.target.value))}
                      style={{ accentColor: 'var(--dl-accent)' }}
                    />
                  </label>
                  <label className="inline-flex items-center gap-1.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={newCardPinned}
                      onChange={(e) => setNewCardPinned(e.target.checked)}
                      style={{ accentColor: 'var(--dl-accent)' }}
                    />
                    <span>置顶（优先注入每次对话与论文起草）</span>
                  </label>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setNewCardOpen(false)}
                    className="px-3.5 py-1.5 rounded-xl text-[13px] border hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                  >
                    取消
                  </button>
                  <button
                    type="submit"
                    disabled={creatingCard || !newCardTitle.trim()}
                    className="px-4 py-1.5 rounded-xl text-[13px] font-medium disabled:opacity-50"
                    style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                  >
                    {creatingCard ? '保存中…' : '保存知识卡'}
                  </button>
                </div>
              </div>
            </form>
          )}

          {/* Filter Chips & Search Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { id: 'all_active', label: '全部活跃', count: summary?.active_total ?? 0 },
                  { id: 'verified_finding', label: '已验证结论', count: summary?.verified_finding ?? 0 },
                  { id: 'literature_evidence', label: '文献证据卡', count: summary?.literature_evidence ?? 0 },
                  { id: 'failure_lesson', label: '失败避坑教训', count: summary?.failure_lesson ?? 0 },
                  { id: 'method_decision', label: '方法共识', count: summary?.method_decision ?? 0 },
                  { id: 'archived', label: '已替代 / 归档', count: summary?.archived_total ?? 0 },
                ] as { id: KnowledgeFilter; label: string; count: number }[]
              ).map((tab) => {
                const active = knowledgeFilter === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setKnowledgeFilter(tab.id)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[13px] border transition"
                    style={{
                      borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                      backgroundColor: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                      color: active ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                      fontWeight: active ? 500 : 400,
                    }}
                  >
                    <span>{tab.label}</span>
                    <span className="text-[11.5px] opacity-80 font-mono">{tab.count}</span>
                  </button>
                );
              })}

              <button
                type="button"
                onClick={() => setPinnedOnly((v) => !v)}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full text-[13px] border transition"
                style={{
                  borderColor: pinnedOnly ? 'var(--dl-accent)' : 'var(--dl-border)',
                  backgroundColor: pinnedOnly ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                  color: pinnedOnly ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                }}
              >
                <Pin className="h-3 w-3" />
                <span>仅看置顶</span>
                <span className="text-[11.5px] opacity-80 font-mono">{summary?.pinned ?? 0}</span>
              </button>
            </div>

            <div className="relative min-w-[220px] flex-1 max-w-xs">
              <Search
                className="h-3.5 w-3.5 absolute left-3 top-1/2 -translate-y-1/2"
                style={{ color: 'var(--dl-text-muted)' }}
              />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="检索结论、DOI 或避坑规则…"
                className="w-full rounded-xl pl-8 pr-8 py-1.5 text-[13px] border outline-none"
                style={{
                  backgroundColor: 'var(--dl-card)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery('')}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 p-0.5 rounded hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          {/* Epistemic Knowledge Cards List */}
          {cardsLoading ? (
            <div className="py-10 flex items-center justify-center gap-2 text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              <Loader2 className="h-4 w-4 animate-spin" /> 正在加载知识卡片…
            </div>
          ) : displayedCards.length === 0 ? (
            <div
              className="dl-card rounded-2xl p-10 text-center space-y-3 border-dashed"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div className="text-[15px] font-medium" style={{ color: 'var(--dl-text)' }}>
                {pinnedOnly
                  ? '当前筛选下没有已置顶的知识卡片'
                  : knowledgeFilter === 'archived'
                    ? '暂无已归档或被替代的知识卡片'
                    : '当前筛选下暂无知识卡片'}
              </div>
              <p className="text-[13.5px] max-w-lg mx-auto" style={{ color: 'var(--dl-text-muted)' }}>
                运行一次头脑风暴、/search 文献检索、实验会话或论文图件审稿后，ProbeLab 会自动代谢沉淀结论与避坑教训；你也可以点击「代谢同步全部资产」立即汇聚已有成果。
              </p>
              {knowledgeFilter !== 'archived' && !pinnedOnly && (
                <div className="pt-1 flex items-center justify-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleMetabolize()}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-[13.5px] font-medium"
                    style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> 立即代谢同步
                  </button>
                  <button
                    type="button"
                    onClick={() => setNewCardOpen(true)}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-[13.5px] border hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  >
                    <Plus className="h-3.5 w-3.5" /> 手动沉淀第一张卡片
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
              {displayedCards.map((card) => {
                const tMeta = CARD_TYPE_META[card.card_type] || CARD_TYPE_META.verified_finding;
                const isArchived = card.status !== 'active';
                const isEditing = editingCard?.id === card.id;
                const showEvidence = Boolean(expandedEvidenceIds[card.id]);

                if (isEditing && editingCard) {
                  return (
                    <form
                      key={card.id}
                      onSubmit={handleSaveEditCard}
                      className="dl-card rounded-2xl p-4 sm:p-5 space-y-3"
                      style={{ borderColor: 'var(--dl-accent)' }}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                          编辑知识卡
                        </span>
                        <select
                          value={editingCard.card_type}
                          onChange={(e) => setEditingCard({ ...editingCard, card_type: e.target.value as KnowledgeCardType })}
                          className="rounded-lg px-2.5 py-1 text-[12.5px] border outline-none"
                          style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        >
                          <option value="verified_finding">已验证结论</option>
                          <option value="literature_evidence">文献证据卡</option>
                          <option value="failure_lesson">失败实验教训</option>
                          <option value="method_decision">方法与方向共识</option>
                        </select>
                      </div>

                      <input
                        required
                        type="text"
                        value={editingCard.title}
                        onChange={(e) => setEditingCard({ ...editingCard, title: e.target.value })}
                        placeholder="标题"
                        className="w-full rounded-xl px-3 py-1.5 text-[14px] border outline-none"
                        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                      />

                      <textarea
                        rows={2}
                        value={editingCard.summary}
                        onChange={(e) => setEditingCard({ ...editingCard, summary: e.target.value })}
                        placeholder="摘要"
                        className="w-full rounded-xl px-3 py-1.5 text-[13.5px] border outline-none resize-none"
                        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                      />

                      <input
                        type="text"
                        value={editingCard.avoid_rule}
                        onChange={(e) => setEditingCard({ ...editingCard, avoid_rule: e.target.value })}
                        placeholder="负向避坑约束（可选）"
                        className="w-full rounded-xl px-3 py-1.5 text-[13px] border outline-none"
                        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                      />

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        <input
                          type="text"
                          value={editingCard.doi_or_ref}
                          onChange={(e) => setEditingCard({ ...editingCard, doi_or_ref: e.target.value })}
                          placeholder="DOI / 引用标签"
                          className="rounded-xl px-3 py-1.5 text-[13px] border outline-none"
                          style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        />
                        <label className="flex items-center gap-2 text-[12.5px] px-1" style={{ color: 'var(--dl-text-secondary)' }}>
                          <span>置信度 {Math.round(editingCard.confidence * 100)}%</span>
                          <input
                            type="range"
                            min={0.5}
                            max={1}
                            step={0.05}
                            value={editingCard.confidence}
                            onChange={(e) => setEditingCard({ ...editingCard, confidence: Number(e.target.value) })}
                            className="flex-1"
                            style={{ accentColor: 'var(--dl-accent)' }}
                          />
                        </label>
                      </div>

                      <textarea
                        rows={2}
                        value={editingCard.evidence}
                        onChange={(e) => setEditingCard({ ...editingCard, evidence: e.target.value })}
                        placeholder="原始证据溯源"
                        className="w-full rounded-xl px-3 py-1.5 text-[12.5px] border outline-none resize-none font-mono"
                        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                      />

                      <div className="flex items-center justify-end gap-2 pt-1">
                        <button
                          type="button"
                          onClick={() => setEditingCard(null)}
                          className="px-3 py-1.5 rounded-xl text-[12.5px] border hover:bg-[var(--dl-hover)]"
                          style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                        >
                          取消
                        </button>
                        <button
                          type="submit"
                          disabled={savingEdit || !editingCard.title.trim()}
                          className="px-3.5 py-1.5 rounded-xl text-[12.5px] font-medium disabled:opacity-50"
                          style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                        >
                          {savingEdit ? '保存中…' : '保存修改'}
                        </button>
                      </div>
                    </form>
                  );
                }

                return (
                  <article
                    key={card.id}
                    className="dl-card rounded-2xl p-4 sm:p-5 flex flex-col justify-between gap-3.5 transition"
                    style={{
                      opacity: isArchived ? 0.72 : 1,
                      borderColor: card.pinned ? 'var(--dl-accent-border)' : 'var(--dl-border)',
                    }}
                  >
                    <div className="space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className={`px-2.5 py-0.5 rounded-full text-[11.5px] font-medium border ${tMeta.badgeClass}`}>
                            {tMeta.label}
                          </span>
                          {card.pinned && (
                            <span
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11.5px] font-medium"
                              style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
                            >
                              <Pin className="h-3 w-3" /> 置顶注入
                            </span>
                          )}
                          {isArchived && (
                            <span className="px-2 py-0.5 rounded-full text-[11.5px] bg-zinc-500/15 text-zinc-600 dark:text-zinc-400">
                              {card.status === 'superseded' ? '已被更新版本替代' : '已弃用'}
                            </span>
                          )}
                        </div>
                        <span className="text-[12px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                          置信度 {Math.round((card.confidence || 0.8) * 100)}%
                        </span>
                      </div>

                      <h3 className="text-[15px] font-semibold leading-snug" style={{ color: 'var(--dl-text)' }}>
                        {card.title}
                      </h3>

                      {card.summary && (
                        <p className="text-[13.5px] leading-relaxed whitespace-pre-wrap" style={{ color: 'var(--dl-text-secondary)' }}>
                          {card.summary}
                        </p>
                      )}

                      {card.avoid_rule && (
                        <div className="rounded-xl px-3.5 py-2.5 bg-rose-500/8 border border-rose-500/25 flex items-start gap-2">
                          <AlertTriangle className="h-4 w-4 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
                          <div className="text-[13px] leading-relaxed text-rose-800 dark:text-rose-200">
                            <span className="font-semibold">避坑约束：</span>
                            {card.avoid_rule}
                          </div>
                        </div>
                      )}

                      {(card.doi_or_ref || (card.metrics && card.metrics.length > 0)) && (
                        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                          {card.doi_or_ref && (
                            <span
                              className="px-2 py-0.5 rounded-lg text-[11.5px] font-mono border"
                              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                            >
                              Ref: {card.doi_or_ref}
                            </span>
                          )}
                          {(card.metrics || []).slice(0, 6).map((num, idx) => (
                            <span
                              key={`${card.id}-m-${idx}`}
                              className="px-2 py-0.5 rounded-lg text-[11.5px] font-mono"
                              style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                            >
                              {num}
                            </span>
                          ))}
                        </div>
                      )}

                      {card.evidence && (
                        <div>
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedEvidenceIds((prev) => ({ ...prev, [card.id]: !prev[card.id] }))
                            }
                            className="inline-flex items-center gap-1 text-[12px] hover:underline"
                            style={{ color: 'var(--dl-text-muted)' }}
                          >
                            {showEvidence ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                            <span>{showEvidence ? '收起证据溯源' : '查看证据溯源'}</span>
                          </button>
                          {showEvidence && (
                            <pre
                              className="mt-1.5 rounded-xl p-2.5 text-[12px] leading-relaxed whitespace-pre-wrap font-mono border max-h-40 overflow-y-auto"
                              style={{
                                backgroundColor: 'var(--dl-subtle)',
                                borderColor: 'var(--dl-border)',
                                color: 'var(--dl-text-secondary)',
                              }}
                            >
                              {card.evidence}
                            </pre>
                          )}
                        </div>
                      )}
                    </div>

                    <div
                      className="pt-2.5 border-t flex flex-wrap items-center justify-between gap-2 text-[12px]"
                      style={{ borderColor: 'var(--dl-border)' }}
                    >
                      <span className="truncate max-w-[180px]" style={{ color: 'var(--dl-text-muted)' }}>
                        {card.source_label || card.source_type} · {formatTs(card.updated_at)}
                      </span>

                      <div className="flex flex-wrap items-center gap-1">
                        {!isArchived && (
                          <>
                            <button
                              type="button"
                              onClick={() => handleStartEditCard(card)}
                              className="px-2 py-1 rounded-lg hover:bg-[var(--dl-hover)] transition inline-flex items-center gap-1"
                              style={{ color: 'var(--dl-text-secondary)' }}
                              title="编辑知识卡"
                            >
                              <Pencil className="h-3.5 w-3.5" />
                              <span>编辑</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => void handlePinCard(card)}
                              className="px-2 py-1 rounded-lg hover:bg-[var(--dl-hover)] transition inline-flex items-center gap-1"
                              style={{ color: card.pinned ? 'var(--dl-accent)' : 'var(--dl-text-secondary)' }}
                              title={card.pinned ? '取消置顶' : '置顶优先注入'}
                            >
                              <Pin className="h-3.5 w-3.5" />
                              <span>{card.pinned ? '已置顶' : '置顶'}</span>
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                onSendToBrainstorm(
                                  `基于项目知识卡「${card.title}」延伸探索：${card.summary}${
                                    card.avoid_rule ? `\n必须规避：${card.avoid_rule}` : ''
                                  }`,
                                )
                              }
                              className="px-2 py-1 rounded-lg hover:bg-[var(--dl-hover)] transition inline-flex items-center gap-1"
                              style={{ color: 'var(--dl-text-secondary)' }}
                            >
                              <Lightbulb className="h-3.5 w-3.5" />
                              <span>头脑风暴</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => onSendToPaper(`${card.title}：${card.summary}`)}
                              className="px-2 py-1 rounded-lg hover:bg-[var(--dl-hover)] transition inline-flex items-center gap-1"
                              style={{ color: 'var(--dl-text-secondary)' }}
                            >
                              <BookOpen className="h-3.5 w-3.5" />
                              <span>论文引用</span>
                            </button>
                          </>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleToggleArchiveCard(card)}
                          className="px-2 py-1 rounded-lg hover:bg-[var(--dl-hover)] transition inline-flex items-center gap-1"
                          style={{ color: 'var(--dl-text-secondary)' }}
                          title={isArchived ? '恢复为活跃记忆' : '标记为已替代/归档'}
                        >
                          {isArchived ? <RotateCcw className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
                          <span>{isArchived ? '恢复' : '归档'}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDeleteCard(card)}
                          className="p-1 rounded-lg hover:text-rose-500 transition"
                          style={{ color: 'var(--dl-text-muted)' }}
                          title="删除知识卡"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
