import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Archive,
  ArrowRight,
  Ban,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  ClipboardCheck,
  Clock,
  Copy,
  Download,
  ExternalLink,
  Eye,
  FileBarChart2,
  FlaskConical,
  FolderKanban,
  Gem,
  History,
  Lightbulb,
  Loader2,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  Pin,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  ShieldAlert,
  ShieldCheck,
  Target,
  Trash2,
  UserCheck,
  X,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import { promoteKnowledgeCardToCrystal } from '../apiMatrixR7';
import { ProjectArchiveControls } from '../components/ProjectArchiveControls';
import { StaleLineageBadge } from '../components/StaleLineageBadge';
import {
  EmptyState,
  FilterBar,
  SegmentedControl,
  SettingsGroup,
  SettingsRow,
  StatusBanner,
  ToggleSwitch,
  WorkspaceHeaderSlot,
  useDialog,
} from '../components/ui';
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
  labsEnabled?: boolean;
  onSelectProject: (projectId: string) => void;
  onRefreshProjects?: (selectProjectId?: string) => void | Promise<void>;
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
    badgeClass: 'dl-status-ok border',
    dotColor: 'var(--dl-status-ok)',
  },
  in_progress: {
    label: '进行中',
    badgeClass: 'dl-status-info border',
    dotColor: 'var(--dl-status-info)',
  },
  blocked: {
    label: '受阻',
    badgeClass: 'dl-status-err border',
    dotColor: 'var(--dl-status-err)',
  },
  not_started: {
    label: '待启动',
    badgeClass: 'dl-pill-quiet border border-[var(--dl-border)]',
    dotColor: 'var(--dl-text-muted)',
  },
};

const CARD_TYPE_META: Record<
  KnowledgeCardType,
  { label: string; short: string; badgeClass: string; accentColor: string }
> = {
  verified_finding: {
    label: '已确认结论',
    short: '结论',
    badgeClass: 'dl-status-ok border',
    accentColor: 'var(--dl-status-ok)',
  },
  literature_evidence: {
    label: '文献证据卡',
    short: '文献',
    badgeClass: 'dl-status-info border',
    accentColor: 'var(--dl-status-info)',
  },
  failure_lesson: {
    label: '失败实验教训',
    short: '避坑',
    badgeClass: 'dl-status-err border',
    accentColor: 'var(--dl-status-err)',
  },
  method_decision: {
    label: '方法与方向共识',
    short: '共识',
    badgeClass: 'dl-pill-quiet border border-[var(--dl-border-strong)]',
    accentColor: 'var(--dl-text-secondary)',
  },
};

type KnowledgeFilter = 'candidate' | 'all_active' | KnowledgeCardType | 'rejected' | 'archived';

interface CardEditDraft {
  id: string;
  original_type: KnowledgeCardType;
  revision?: number;
  card_type: KnowledgeCardType;
  title: string;
  summary: string;
  evidence: string;
  avoid_rule: string;
  doi_or_ref: string;
  confidence: number;
}

interface ReviewComposerState {
  cardId: string;
  decision: 'confirm' | 'reject';
  reason: string;
  evidenceNote: string;
  error: string;
}

function getVerificationBadgeStyle(card: KnowledgeCard): { label: string; className: string } {
  const label = card.verification_source_label || card.source_label || card.source_type || '项目来源';
  if (card.status === 'rejected' || card.review_state === 'rejected') {
    return {
      label,
      className: 'dl-status-err border',
    };
  }
  if (card.status === 'candidate' || card.review_state === 'pending') {
    return {
      label,
      className: 'dl-status-warn border',
    };
  }
  if (card.verification_source === 'mission_llm_blind') {
    return {
      label,
      className: 'dl-pill-quiet border border-[var(--dl-border-strong)]',
    };
  }
  if (
    card.verification_source === 'manual_review' ||
    card.verification_source === 'manual_create' ||
    card.verification_source === 'mission_manual_verdict'
  ) {
    return {
      label,
      className: 'dl-status-ok border',
    };
  }
  return {
    label,
    className: 'dl-pill-quiet border border-[var(--dl-border)]',
  };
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
  labsEnabled: labsEnabledProp,
  onSelectProject,
  onRefreshProjects,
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
  const { confirm } = useDialog();
  const [storedLabs, setStoredLabs] = useState<boolean>(() => {
    try {
      return typeof window !== 'undefined' && window.localStorage.getItem('probelab_experimental_labs') === 'true';
    } catch {
      return false;
    }
  });
  useEffect(() => {
    const syncLabs = (e?: Event) => {
      if (e && 'detail' in e && typeof (e as CustomEvent).detail === 'boolean') {
        setStoredLabs((e as CustomEvent<boolean>).detail);
        return;
      }
      try {
        setStoredLabs(window.localStorage.getItem('probelab_experimental_labs') === 'true');
      } catch {
        setStoredLabs(false);
      }
    };
    window.addEventListener('storage', syncLabs);
    window.addEventListener('probelab-labs-change', syncLabs);
    return () => {
      window.removeEventListener('storage', syncLabs);
      window.removeEventListener('probelab-labs-change', syncLabs);
    };
  }, []);
  const effectiveLabsEnabled = labsEnabledProp ?? storedLabs;

  const [pipeline, setPipeline] = useState<ProjectPipelineState | null>(null);
  const [loading, setLoading] = useState(true);
  const [pipelineError, setPipelineError] = useState('');
  const [selectedStageId, setSelectedStageId] = useState<PipelineStage['id']>('ideation');
  // Default landing tab: Knowledge & Evidence ledger (never an empty 01 Brainstorm pipeline dead-end)
  const [hubTab, setHubTab] = useState<'pipeline' | 'knowledge' | 'settings'>('knowledge');
  const [isNarrow, setIsNarrow] = useState(() => (typeof window !== 'undefined' ? window.innerWidth < 768 : false));
  const [cardMenuId, setCardMenuId] = useState<string | null>(null);

  useEffect(() => {
    if (!cardMenuId) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && target.closest(`[data-card-menu="${cardMenuId}"]`)) return;
      setCardMenuId(null);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setCardMenuId(null);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [cardMenuId]);

  useEffect(() => {
    if (!effectiveLabsEnabled && ctxTarget === 'brainstorm') {
      setCtxTarget('chat');
    }
  }, [effectiveLabsEnabled]);

  useEffect(() => {
    const onResize = () => setIsNarrow(window.innerWidth < 768);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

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
  const [cardsError, setCardsError] = useState('');
  const [metabolizing, setMetabolizing] = useState(false);
  const [distilling, setDistilling] = useState(false);
  const [distillModelId, setDistillModelId] = useState('');
  const [moreMenuOpen, setMoreMenuOpen] = useState(false);
  const moreMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!moreMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (moreMenuRef.current && !moreMenuRef.current.contains(e.target as Node)) {
        setMoreMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMoreMenuOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [moreMenuOpen]);

  // Card evidence expand, review history expand, review composer, busy lock & inline edit state
  const [expandedEvidenceIds, setExpandedEvidenceIds] = useState<Record<string, boolean>>({});
  const [expandedHistoryIds, setExpandedHistoryIds] = useState<Record<string, boolean>>({});
  const [reviewComposer, setReviewComposer] = useState<ReviewComposerState | null>(null);
  const [busyCardId, setBusyCardId] = useState<string | null>(null);
  const [editingCard, setEditingCard] = useState<CardEditDraft | null>(null);
  const [savingEdit, setSavingEdit] = useState(false);
  const [crystallizingCardId, setCrystallizingCardId] = useState<string | null>(null);
  const [crystallizedCardIds, setCrystallizedCardIds] = useState<Record<string, boolean>>({});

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
  const activePidRef = useRef(effectivePid);
  const pipelineReqRef = useRef(0);
  const cardsReqRef = useRef(0);
  const ctxReqRef = useRef(0);
  const metaDirtyRef = useRef(false);

  useEffect(() => {
    activePidRef.current = effectivePid;
    metaDirtyRef.current = false;
    setPipelineError('');
    setCardsError('');
    setEditingCard(null);
    setReviewComposer(null);
    setBusyCardId(null);
    setNewCardOpen(false);
    setExpandedEvidenceIds({});
    setExpandedHistoryIds({});
    setPinnedOnly(false);
    setCtxPreview(null);
  }, [effectivePid]);

  const loadPipeline = useCallback(
    async (silent = false) => {
      const pid = effectivePid;
      const reqId = ++pipelineReqRef.current;
      if (!silent) setLoading(true);
      setPipelineError('');
      try {
        const res = await api.getProjectPipeline(pid);
        if (reqId !== pipelineReqRef.current || activePidRef.current !== pid) return;
        setPipeline(res.pipeline);
        if (!silent || !metaDirtyRef.current) {
          setGoalDraft(res.pipeline.goal || '');
          setVenueDraft(res.pipeline.target_venue_id || '');
        }
      } catch (err: any) {
        if (reqId !== pipelineReqRef.current || activePidRef.current !== pid) return;
        const msg = err.message || '加载项目管道失败';
        setPipelineError(msg);
        onShowToast(msg);
      } finally {
        if (reqId === pipelineReqRef.current && activePidRef.current === pid) {
          setLoading(false);
        }
      }
    },
    [effectivePid, onShowToast],
  );

  const loadKnowledgeCards = useCallback(async () => {
    const pid = effectivePid;
    const reqId = ++cardsReqRef.current;
    setCardsLoading(true);
    setCardsError('');
    try {
      if (knowledgeFilter === 'archived') {
        const [sup, dep] = await Promise.all([
          api.listProjectKnowledge(pid, { status: 'superseded', query: searchQuery }),
          api.listProjectKnowledge(pid, { status: 'deprecated', query: searchQuery }),
        ]);
        if (reqId !== cardsReqRef.current || activePidRef.current !== pid) return;
        const merged = [...sup.cards, ...dep.cards].sort((a, b) => b.updated_at - a.updated_at);
        setCards(merged);
      } else if (knowledgeFilter === 'candidate') {
        const res = await api.listProjectKnowledge(pid, {
          status: 'candidate',
          query: searchQuery,
        });
        if (reqId !== cardsReqRef.current || activePidRef.current !== pid) return;
        setCards(res.cards);
      } else if (knowledgeFilter === 'rejected') {
        const res = await api.listProjectKnowledge(pid, {
          status: 'rejected',
          query: searchQuery,
        });
        if (reqId !== cardsReqRef.current || activePidRef.current !== pid) return;
        setCards(res.cards);
      } else {
        const res = await api.listProjectKnowledge(pid, {
          card_type: knowledgeFilter === 'all_active' ? 'all' : knowledgeFilter,
          status: 'active',
          query: searchQuery,
        });
        if (reqId !== cardsReqRef.current || activePidRef.current !== pid) return;
        setCards(res.cards);
      }
    } catch (err: any) {
      if (reqId !== cardsReqRef.current || activePidRef.current !== pid) return;
      const msg = err.message || '加载知识卡片失败';
      setCardsError(msg);
      onShowToast(msg);
    } finally {
      if (reqId === cardsReqRef.current && activePidRef.current === pid) {
        setCardsLoading(false);
      }
    }
  }, [effectivePid, knowledgeFilter, searchQuery, onShowToast]);

  const loadContextPreview = useCallback(async () => {
    const pid = effectivePid;
    const reqId = ++ctxReqRef.current;
    setCtxLoading(true);
    try {
      const res = await api.previewKnowledgeContext(pid, ctxTarget, 2400);
      if (reqId !== ctxReqRef.current || activePidRef.current !== pid) return;
      setCtxPreview(res);
    } catch (err: any) {
      if (reqId !== ctxReqRef.current || activePidRef.current !== pid) return;
      onShowToast(err.message || '加载注入上下文失败');
    } finally {
      if (reqId === ctxReqRef.current && activePidRef.current === pid) {
        setCtxLoading(false);
      }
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
  metaDirtyRef.current = metaDirty;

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
        `项目资产汇总完成：新增 ${res.stats.created} 张、刷新 ${res.stats.updated} 张记录`,
      );
    } catch (err: any) {
      onShowToast(err.message || '项目资产汇总失败');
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
          `多卡综合完成${res.stats.model ? `（${res.stats.model}）` : ''}：新增 ${res.stats.new_syntheses || 0} 条高阶综合结论，归档 ${(res.stats.superseded_ids || []).length} 条冗余卡片`,
        );
      } else {
        onShowToast(res.stats.note || `已完成确定性资产汇总（新增 ${res.stats.created} 张）`);
      }
    } catch (err: any) {
      onShowToast(err.message || '多卡综合失败');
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
    setReviewComposer(null);
    setEditingCard({
      id: card.id,
      original_type: card.card_type,
      revision: card.revision,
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
    if (!editingCard || !editingCard.title.trim() || savingEdit) return;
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
        expected_revision: editingCard.revision,
      });
      setPipeline(res.pipeline);
      setEditingCard(null);
      await loadKnowledgeCards();
      onShowToast('知识卡片已更新并重新同步至记忆台账');
    } catch (err: any) {
      onShowToast(err.message || '保存卡片修改失败');
      if (err.status === 409) {
        setEditingCard(null);
        void loadPipeline(true);
        void loadKnowledgeCards();
      }
    } finally {
      setSavingEdit(false);
    }
  };

  const handleOpenReviewComposer = (card: KnowledgeCard, decision: 'confirm' | 'reject') => {
    setEditingCard(null);
    setReviewComposer((cur) => {
      if (cur && cur.cardId === card.id && cur.decision === decision) return null;
      return {
        cardId: card.id,
        decision,
        reason: '',
        evidenceNote: '',
        error: '',
      };
    });
  };

  const handleSubmitReview = async (card: KnowledgeCard) => {
    if (!reviewComposer || reviewComposer.cardId !== card.id || busyCardId === card.id) return;
    const reason = reviewComposer.reason.trim();
    const evidenceNote = reviewComposer.evidenceNote.trim();
    if (!reason && !evidenceNote) {
      setReviewComposer((cur) => (cur ? { ...cur, error: '请填写复核理由或核验证据说明后再提交。' } : null));
      return;
    }
    const pid = effectivePid;
    setBusyCardId(card.id);
    try {
      const res = await api.reviewProjectKnowledge(pid, card.id, {
        decision: reviewComposer.decision,
        reason,
        evidence_note: evidenceNote,
        expected_revision: card.revision,
        expected_status: card.status,
      });
      if (activePidRef.current !== pid) return;
      setPipeline(res.pipeline);
      setReviewComposer(null);
      await loadKnowledgeCards();
      if (ctxPreviewOpen) void loadContextPreview();
      onShowToast(
        reviewComposer.decision === 'confirm'
          ? `已人工确认「${card.title}」，现已计入已确认结论与上下文注入`
          : `已驳回「${card.title}」，该记录已移出待审且不会进入上下文注入`,
      );
    } catch (err: any) {
      if (activePidRef.current !== pid) return;
      onShowToast(err.message || '提交复核裁定失败');
      if (err.status === 409) {
        setReviewComposer(null);
        void loadPipeline(true);
        void loadKnowledgeCards();
      } else {
        setReviewComposer((cur) => (cur ? { ...cur, error: err.message || '提交失败，请重试' } : null));
      }
    } finally {
      setBusyCardId((cur) => (cur === card.id ? null : cur));
    }
  };

  const handleJumpCardSource = (card: KnowledgeCard) => {
    const nav = card.source_nav;
    if (!nav || !nav.can_jump) {
      onShowToast(nav?.reason || '该记录无可直接跳转的原始来源');
      return;
    }
    if (nav.kind === 'conversation') {
      onOpenConversation(nav.target_id);
    } else if (nav.kind === 'brainstorm') {
      onOpenBrainstormSession(nav.target_id);
    } else if (nav.kind === 'paper') {
      onOpenPaperTarget({ paperId: nav.target_id, tab: nav.paper_tab || 'figures' });
    } else if (nav.kind === 'mission') {
      onNavigateView('missions');
    }
  };

  const handlePinCard = async (card: KnowledgeCard) => {
    if (busyCardId === card.id) return;
    setBusyCardId(card.id);
    try {
      const res = await api.updateProjectKnowledge(effectivePid, card.id, {
        pinned: !card.pinned,
        expected_revision: card.revision,
      });
      setPipeline(res.pipeline);
      await loadKnowledgeCards();
    } catch (err: any) {
      onShowToast(err.message || '操作失败');
      if (err.status === 409) {
        void loadPipeline(true);
        void loadKnowledgeCards();
      }
    } finally {
      setBusyCardId((cur) => (cur === card.id ? null : cur));
    }
  };

  const handleToggleArchiveCard = async (card: KnowledgeCard) => {
    if (busyCardId === card.id) return;
    const nextStatus = card.status === 'active' || card.status === 'candidate' ? 'superseded' : 'active';
    setBusyCardId(card.id);
    try {
      const res = await api.updateProjectKnowledge(effectivePid, card.id, {
        status: nextStatus,
        expected_revision: card.revision,
      });
      setPipeline(res.pipeline);
      await loadKnowledgeCards();
      onShowToast(nextStatus === 'superseded' ? '已归档为「已替代」，不再注入后续提示词' : '已恢复为活跃记忆');
    } catch (err: any) {
      onShowToast(err.message || '更新状态失败');
      if (err.status === 409) {
        void loadPipeline(true);
        void loadKnowledgeCards();
      }
    } finally {
      setBusyCardId((cur) => (cur === card.id ? null : cur));
    }
  };

  const handleDeleteCard = async (card: KnowledgeCard) => {
    if (busyCardId === card.id) return;
    const ok = await confirm({
      title: `删除知识卡「${card.title}」？`,
      description: '删除后不可恢复。',
      confirmLabel: '确认删除',
      danger: true,
    });
    if (!ok) return;
    setBusyCardId(card.id);
    try {
      const res = await api.deleteProjectKnowledge(effectivePid, card.id);
      setPipeline(res.pipeline);
      if (editingCard?.id === card.id) setEditingCard(null);
      if (reviewComposer?.cardId === card.id) setReviewComposer(null);
      await loadKnowledgeCards();
      onShowToast('知识卡片已删除');
    } catch (err: any) {
      onShowToast(err.message || '删除失败');
    } finally {
      setBusyCardId((cur) => (cur === card.id ? null : cur));
    }
  };

  const openLibraryGaps = useCallback(() => {
    try {
      window.sessionStorage.setItem('probelab_library_pending_subview', 'gaps');
    } catch {
      // ignore storage issues
    }
    onNavigateView('library');
  }, [onNavigateView]);

  const handleSendCardToChat = useCallback(
    (card: KnowledgeCard) => {
      const prompt = `基于项目知识卡「${card.title}」继续深入研究：${card.summary || ''}${
        card.avoid_rule ? `\n必须规避：${card.avoid_rule}` : ''
      }`;
      try {
        void navigator.clipboard?.writeText(prompt).catch(() => {});
      } catch {
        // ignore clipboard errors
      }
      onNavigateView('focused');
      onShowToast('已切换至研究对话，知识卡要点已复制到剪贴板，可直接粘贴提问');
    },
    [onNavigateView, onShowToast],
  );

  const handlePromoteCardToCrystal = useCallback(
    async (card: KnowledgeCard) => {
      if (crystallizingCardId) return;
      setCrystallizingCardId(card.id);
      try {
        const res = await promoteKnowledgeCardToCrystal(card.id, {
          project_id: effectivePid,
          title: card.title,
          content: [card.summary, card.avoid_rule ? `避坑约束：${card.avoid_rule}` : '']
            .filter(Boolean)
            .join('\n'),
          origin_type: card.card_type === 'literature_evidence' ? 'literature' : 'internal',
          source_kind: 'knowledge_card',
          source_quote: card.evidence || undefined,
          doi: card.doi_or_ref || undefined,
        });
        setCrystallizedCardIds((prev) => ({ ...prev, [card.id]: true }));
        onShowToast(res.message);
      } catch (err: any) {
        onShowToast(err?.message || '沉淀至结晶区失败');
      } finally {
        setCrystallizingCardId(null);
      }
    },
    [crystallizingCardId, effectivePid, onShowToast],
  );

  const handleJumpStage = (stage: PipelineStage) => {
    if (stage.id === 'ideation') {
      if (!effectiveLabsEnabled) {
        openLibraryGaps();
        return;
      }
      if (stage.artifacts[0]?.kind === 'brainstorm') {
        onOpenBrainstormSession(stage.artifacts[0].id);
      } else if (pipeline?.goal) {
        onSendToBrainstorm(pipeline.goal);
      } else {
        onNavigateView('brainstorm');
      }
    } else if (stage.id === 'literature') {
      if (!effectiveLabsEnabled) {
        onNavigateView('library');
      } else {
        onStartLiteratureSearch(pipeline?.goal || pipeline?.project.name || '');
      }
    } else if (stage.id === 'experiments') {
      if (!effectiveLabsEnabled) {
        onNavigateView('replication');
      } else {
        onNavigateView('auto_discovery');
      }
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
  const projectOptions = projects.length ? projects : pipeline ? [pipeline.project] : [];
  const completedStages = pipeline ? pipeline.stages.filter((s) => s.status === 'completed').length : 0;
  const knowledgeTotalCount = (summary?.active_total ?? 0) + (summary?.candidate_total ?? 0);

  const hubTabOptions = useMemo(
    () => [
      { value: 'knowledge' as const, label: '知识与证据', count: knowledgeTotalCount },
      { value: 'pipeline' as const, label: '全流程管道' },
      { value: 'settings' as const, label: '项目设定' },
    ],
    [knowledgeTotalCount],
  );

  const renderProjectMoreMenu = () => (
    <div ref={moreMenuRef} className="relative" data-dl-popover-anchor>
      <button
        type="button"
        aria-label="更多项目操作"
        aria-expanded={moreMenuOpen}
        aria-haspopup="menu"
        onClick={() => setMoreMenuOpen((v) => !v)}
        className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
      >
        <MoreHorizontal className="h-3.5 w-3.5" />
        <span className="hidden sm:inline">更多</span>
      </button>
      {moreMenuOpen && (
        <div
          role="menu"
          className="dl-popover absolute right-0 top-full mt-1.5 w-52 rounded-lg p-1 z-50 space-y-0.5"
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMoreMenuOpen(false);
              void handleToggleAutoInject();
            }}
            className="w-full flex items-center justify-between gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] text-left hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text)' }}
          >
            <span className="inline-flex items-center gap-2">
              <span
                className="h-1.5 w-1.5 rounded-full shrink-0"
                style={{
                  backgroundColor: pipeline?.auto_inject_knowledge ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)',
                }}
              />
              <span>自动注入记忆</span>
            </span>
            <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              {pipeline?.auto_inject_knowledge ? '已开启' : '已暂停'}
            </span>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMoreMenuOpen(false);
              setCtxPreviewOpen((v) => !v);
            }}
            className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] text-left hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text)' }}
          >
            <Eye className="h-3.5 w-3.5 opacity-75" />
            <span>{ctxPreviewOpen ? '关闭注入预览' : '注入预览'}</span>
          </button>
          <button
            type="button"
            role="menuitem"
            disabled={metabolizing}
            onClick={() => {
              setMoreMenuOpen(false);
              void handleMetabolize();
            }}
            className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] text-left hover:bg-[var(--dl-hover)] disabled:opacity-50"
            style={{ color: 'var(--dl-text)' }}
          >
            <RefreshCw className={`h-3.5 w-3.5 opacity-75 ${metabolizing ? 'animate-spin' : ''}`} />
            <span>汇总项目资产</span>
          </button>
          <a
            role="menuitem"
            href={api.projectKnowledgeLedgerUrl(effectivePid)}
            download
            onClick={() => setMoreMenuOpen(false)}
            className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] text-left hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text)' }}
          >
            <Download className="h-3.5 w-3.5 opacity-75" />
            <span>导出台账 (.md)</span>
          </a>
          <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }} />
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMoreMenuOpen(false);
              onCreateProject();
            }}
            className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] text-left hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text)' }}
          >
            <Plus className="h-3.5 w-3.5 opacity-75" />
            <span>新建项目</span>
          </button>
        </div>
      )}
    </div>
  );

  if (loading && !pipeline) {
    return (
      <div className="h-full w-full flex items-center justify-center gap-2 text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
        <Loader2 className="h-4 w-4 animate-spin" />
        <span>正在加载项目科研流程与项目知识记录…</span>
      </div>
    );
  }

  return (
    <div className="h-full w-full flex flex-col overflow-hidden min-w-0" style={{ backgroundColor: 'var(--dl-bg)' }}>
      {/* Unified Global 42px Top Bar Slot */}
      <WorkspaceHeaderSlot
        leading={<FolderKanban className="h-4 w-4" style={{ color: 'var(--dl-text-secondary)' }} />}
        title={
          <select
            aria-label="选择科研项目"
            value={effectivePid}
            onChange={(e) => onSelectProject(e.target.value)}
            className="dl-interactive rounded-md px-1.5 py-0.5 text-[13.5px] font-medium bg-transparent hover:bg-[var(--dl-hover)] outline-none cursor-pointer max-w-[155px] sm:max-w-[210px] truncate"
            style={{ color: 'var(--dl-text)' }}
          >
            {projectOptions.map((p) => (
              <option key={p.id} value={p.id} style={{ background: 'var(--dl-card)', color: 'var(--dl-text)' }}>
                {p.id === 'default' &&
                (p.name === 'Default Research Lab' || p.name === 'Default Research Project' || p.name === 'DeepLab')
                  ? 'ProbeLab 默认项目'
                  : p.name}
              </option>
            ))}
          </select>
        }
        badge={
          pipeline ? (
            <span className="dl-pill-quiet dl-tabular hidden sm:inline-flex items-center rounded-[5px] border border-[var(--dl-border)] px-1.5 py-0.5 text-[11.5px] font-medium whitespace-nowrap">
              {pipeline.overall_progress}% · {completedStages}/{pipeline.stages.length}
            </span>
          ) : undefined
        }
        center={
          <SegmentedControl
            size="sm"
            ariaLabel="项目工作区视图"
            value={hubTab}
            onChange={setHubTab}
            options={hubTabOptions}
          />
        }
        actions={
          !isNarrow ? (
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => void handleDistill()}
                disabled={distilling}
                className="dl-btn dl-btn-primary dl-btn-sm shrink-0"
                title="结合隐私护盾调用大模型对跨会话卡片做高阶综合与冗余归档"
              >
                {distilling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FlaskConical className="h-3.5 w-3.5" />}
                <span>多卡综合</span>
              </button>
              {renderProjectMoreMenu()}
            </div>
          ) : undefined
        }
      />

      {/* Narrow-Screen Compact Wrapping Switcher & Actions (< 768px) */}
      {isNarrow && (
        <div
          className="px-3.5 py-2 border-b space-y-2 shrink-0"
          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-bg)' }}
        >
          <div className="overflow-x-auto no-scrollbar">
            <SegmentedControl
              size="sm"
              ariaLabel="项目工作区视图"
              value={hubTab}
              onChange={setHubTab}
              options={hubTabOptions}
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <button
              type="button"
              onClick={() => void handleDistill()}
              disabled={distilling}
              className="dl-btn dl-btn-primary dl-btn-sm"
            >
              {distilling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FlaskConical className="h-3.5 w-3.5" />}
              <span>多卡综合</span>
            </button>
            {renderProjectMoreMenu()}
          </div>
        </div>
      )}

      {pipelineError && (
        <div className="px-4 pt-3 shrink-0">
          <StatusBanner variant="error" onRetry={() => void loadPipeline(false)}>
            加载项目总控失败：{pipelineError}
          </StatusBanner>
        </div>
      )}

      {/* Portable `.probelab.zip` Project Archive Strip */}
      <div
        data-testid="project-archive-strip"
        className="px-4 py-2 border-b shrink-0 flex flex-wrap items-center justify-between gap-2"
        style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
      >
        <div className="flex items-center gap-2 min-w-0 text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
          <Archive className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          <span className="font-medium shrink-0" style={{ color: 'var(--dl-text)' }}>
            便携归档
          </span>
          <span className="hidden sm:inline truncate" style={{ color: 'var(--dl-text-muted)' }}>
            导出或导入完整 .probelab.zip（含文献、假说、证据卡与校验清单）
          </span>
        </div>
        <ProjectArchiveControls
          compact
          projectId={effectivePid}
          projectName={projectOptions.find((p) => p.id === effectivePid)?.name}
          onImported={(newPid, newName) => {
            onShowToast(`已导入项目归档：${newName}`);
            if (onRefreshProjects) {
              void onRefreshProjects(newPid);
            } else {
              onSelectProject(newPid);
            }
          }}
        />
      </div>

      {/* Optional Live Context Injection Preview Drawer */}
      {ctxPreviewOpen && (
        <div
          className="px-4 sm:px-6 py-3.5 border-b space-y-3 dl-fade-up shrink-0 max-h-[42vh] overflow-y-auto"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-wash-bg)' }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                跨会话记忆注入预览
              </span>
              <SegmentedControl<'chat' | 'brainstorm' | 'paper'>
                size="sm"
                ariaLabel="预览注入目标"
                value={effectiveLabsEnabled ? ctxTarget : ctxTarget === 'brainstorm' ? 'chat' : ctxTarget}
                onChange={setCtxTarget}
                options={
                  effectiveLabsEnabled
                    ? [
                        { value: 'chat', label: '对话 / CLI' },
                        { value: 'brainstorm', label: '头脑风暴' },
                        { value: 'paper', label: '论文工坊' },
                      ]
                    : [
                        { value: 'chat', label: '研究对话' },
                        { value: 'paper', label: '论文工坊' },
                      ]
                }
              />
              {ctxPreview && (
                <span className="text-[12px] font-mono dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                  {ctxPreview.char_count} / {ctxPreview.max_chars} 字符
                </span>
              )}
            </div>

            <div className="flex items-center gap-1.5">
              {ctxPreview?.context && (
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(ctxPreview.context).then(() => {
                      setCopiedCtx(true);
                      window.setTimeout(() => setCopiedCtx(false), 1800);
                    });
                  }}
                  className="dl-btn dl-btn-sm dl-btn-outline"
                >
                  {copiedCtx ? (
                    <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-status-ok)' }} />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  <span>{copiedCtx ? '已复制' : '复制'}</span>
                </button>
              )}
              <button
                type="button"
                aria-label="关闭注入预览"
                onClick={() => setCtxPreviewOpen(false)}
                className="p-1 rounded-md hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {ctxPreview && (
            <div className="text-[12px] flex flex-wrap items-center gap-1.5" style={{ color: 'var(--dl-text-secondary)' }}>
              <ShieldCheck className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />
              <span>
                仅注入已确认结论与活跃卡片；已自动排除 <strong className="font-mono">{ctxPreview.candidate_count ?? summary?.candidate_total ?? 0}</strong> 条待审候选与{' '}
                <strong className="font-mono">{ctxPreview.rejected_count ?? summary?.rejected_total ?? 0}</strong> 条已驳回记录。
              </span>
            </div>
          )}

          {ctxLoading ? (
            <div className="py-3 flex items-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> 正在生成实时注入预览…
            </div>
          ) : !ctxPreview?.auto_inject_knowledge ? (
            <StatusBanner variant="warning" appearance="inline">
              当前项目已暂停「自动注入记忆」，重新开启即可恢复零点击注入。
            </StatusBanner>
          ) : !ctxPreview?.context ? (
            <div className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              当前项目尚无活跃知识卡，暂不注入额外上下文。
            </div>
          ) : (
            <pre
              className="rounded-lg p-3 text-[12px] leading-relaxed overflow-x-auto max-h-48 whitespace-pre-wrap font-mono border"
              style={{
                backgroundColor: 'var(--dl-card)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text-secondary)',
              }}
            >
              {ctxPreview.context}
            </pre>
          )}
        </div>
      )}

      {/* Main 3-Tab Workspace Body */}
      <div
        data-testid="project-hub-scroll"
        className="flex-1 min-h-0 flex flex-col overflow-hidden"
      >
        {hubTab === 'pipeline' && pipeline ? (
          /* ===================== TAB 1: FULL-HEIGHT MASTER-DETAIL PIPELINE ===================== */
          <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-y-auto lg:overflow-hidden min-w-0">
            {/* Left Stage Rail (256px desktop, horizontal strip < lg) */}
            <aside
              aria-label="项目六阶段导轨"
              className="lg:w-[256px] lg:shrink-0 lg:h-full lg:border-r border-b lg:border-b-0 flex flex-col min-w-0 shrink-0"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-bg)' }}
            >
              <div className="hidden lg:flex items-center justify-between px-4 h-[38px] border-b shrink-0" style={{ borderColor: 'var(--dl-border-soft)' }}>
                <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                  全流程管道
                </span>
                <span className="text-[11.5px] font-mono dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                  {completedStages}/{pipeline.stages.length}
                </span>
              </div>

              {/* Desktop Vertical Stage List / Mobile Horizontal Strip */}
              <div
                className="flex lg:flex-col overflow-x-auto lg:overflow-y-auto no-scrollbar lg:flex-1 px-2 py-2 gap-0.5"
                role="tablist"
                aria-label="项目六阶段"
              >
                {pipeline.stages.map((stage) => {
                  const active = selectedStage?.id === stage.id;
                  const stMeta = STAGE_STATUS_META[stage.status];
                  return (
                    <button
                      key={stage.id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => setSelectedStageId(stage.id)}
                      className="dl-interactive rounded-lg px-2.5 py-2 text-left shrink-0 lg:shrink lg:w-full min-w-[138px] lg:min-w-0 hover:bg-[var(--dl-hover)]"
                      style={{
                        backgroundColor: active ? 'var(--dl-sel)' : 'transparent',
                        color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                      }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-2 min-w-0">
                          <span
                            className="h-1.5 w-1.5 rounded-full shrink-0"
                            style={{ backgroundColor: stMeta.dotColor }}
                          />
                          <span className="text-[11.5px] font-mono dl-tabular shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                            0{stage.order}
                          </span>
                          <span className="text-[13px] font-medium truncate" style={{ color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)' }}>
                            {stage.title}
                          </span>
                        </span>
                        <span className="hidden lg:inline text-[11.5px] font-mono dl-tabular shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                          {stage.artifacts.length}
                        </span>
                      </div>
                      <div className="pl-[26px] text-[11.5px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                        {stMeta.label} · {stage.metric_label}
                      </div>
                    </button>
                  );
                })}
              </div>

              {/* Compact Bottom Epistemic Summary Links (desktop) */}
              <div
                className="hidden lg:block px-3 py-2.5 border-t space-y-1 shrink-0"
                style={{ borderColor: 'var(--dl-border-soft)' }}
              >
                <div className="h-1.5 w-full rounded-[5px] overflow-hidden mb-2" style={{ backgroundColor: 'var(--dl-wash-bg)' }}>
                  <div
                    className="h-full rounded-[5px] transition-all duration-300"
                    style={{ width: `${pipeline.overall_progress}%`, backgroundColor: 'var(--dl-accent)' }}
                  />
                </div>
                <div className="flex items-center justify-between text-[12px]">
                  <button
                    type="button"
                    onClick={() => {
                      setKnowledgeFilter('candidate');
                      setPinnedOnly(false);
                      setHubTab('knowledge');
                    }}
                    className="hover:underline"
                    style={{ color: (summary?.candidate_total ?? 0) > 0 ? 'var(--dl-status-warn)' : 'var(--dl-text-muted)' }}
                  >
                    待审候选 <strong className="font-mono dl-tabular">{summary?.candidate_total ?? 0}</strong>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setKnowledgeFilter('verified_finding');
                      setPinnedOnly(false);
                      setHubTab('knowledge');
                    }}
                    className="hover:underline"
                    style={{ color: 'var(--dl-text-secondary)' }}
                  >
                    已确认 <strong className="font-mono dl-tabular">{summary?.verified_finding ?? 0}</strong>
                  </button>
                </div>
              </div>
            </aside>

            {/* Right Detail Canvas */}
            <main className="flex-1 min-w-0 lg:h-full lg:overflow-y-auto px-4 sm:px-6 py-5">
              {selectedStage && (
                <div className="max-w-4xl space-y-5">
                  <div className="flex flex-wrap items-start justify-between gap-3 pb-4 border-b" style={{ borderColor: 'var(--dl-border-soft)' }}>
                    <div className="space-y-1.5 min-w-0 max-w-2xl">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="dl-pill-quiet text-[11.5px] font-mono dl-tabular px-2 py-0.5 rounded-[5px]">
                          0{selectedStage.order}
                        </span>
                        <h2 className="text-[17px] font-semibold tracking-[-0.015em]" style={{ color: 'var(--dl-text)' }}>
                          {selectedStage.title}
                        </h2>
                        <span className={`px-2 py-0.5 rounded-[5px] text-[11.5px] ${STAGE_STATUS_META[selectedStage.status].badgeClass}`}>
                          {STAGE_STATUS_META[selectedStage.status].label}
                          {selectedStage.manual_status ? ' · 手动' : ' · 自动'}
                        </span>
                      </div>
                      <p className="text-[13px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                        {selectedStage.summary}
                      </p>
                    </div>

                    <button
                      type="button"
                      data-testid="pipeline-stage-jump-btn"
                      onClick={() => handleJumpStage(selectedStage)}
                      className="dl-btn dl-btn-primary dl-btn-sm shrink-0"
                    >
                      <span>
                        {selectedStage.id === 'ideation'
                          ? effectiveLabsEnabled
                            ? '进入头脑风暴'
                            : '前往空白与创新查新'
                          : selectedStage.id === 'literature'
                            ? effectiveLabsEnabled
                              ? '发起文献检索'
                              : '打开项目文献库'
                            : selectedStage.id === 'experiments'
                              ? effectiveLabsEnabled
                                ? '打开自主探索'
                                : '前往文献复现'
                              : selectedStage.id === 'figures'
                                ? '打开科研图件库'
                                : '进入论文工坊'}
                      </span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  {/* Stage 6: Submission Readiness Checklist */}
                  {selectedStage.id === 'submission' ? (
                    <div className="space-y-2.5">
                      <div className="flex items-center justify-between text-[12.5px]">
                        <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                          顶会 / 顶刊投稿合规清单
                        </span>
                        <span className="font-mono dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                          {checklistDone} / {pipeline.checklist.length} 已完成
                        </span>
                      </div>
                      <div className="dl-hairline-list rounded-xl border px-3" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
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
                            className="flex items-start gap-3 py-3 text-left transition cursor-pointer hover:bg-[var(--dl-hover)] -mx-3 px-3"
                          >
                            {item.checked ? (
                              <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" style={{ color: 'var(--dl-status-ok)' }} />
                            ) : (
                              <Circle className="h-4 w-4 shrink-0 mt-0.5" style={{ color: 'var(--dl-text-muted)' }} />
                            )}
                            <div className="min-w-0 flex-1 space-y-0.5">
                              <div className="flex flex-wrap items-center gap-2">
                                <span
                                  className={`text-[13px] font-medium ${item.checked ? 'line-through opacity-75' : ''}`}
                                  style={{ color: 'var(--dl-text)' }}
                                >
                                  {item.title}
                                </span>
                                {item.auto_verified && (
                                  <span className="dl-status-ok px-1.5 py-0.5 rounded-[5px] text-[11.5px]">
                                    自动核验
                                  </span>
                                )}
                                {item.manual_override && (
                                  <button
                                    type="button"
                                    onClick={(e) => void handleResetChecklistItem(item.id, e)}
                                    className="px-1.5 py-0.5 rounded-[5px] text-[11.5px] border hover:bg-[var(--dl-hover)]"
                                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                                    title="清除人工勾选并恢复自动核验"
                                  >
                                    恢复自动
                                  </button>
                                )}
                              </div>
                              <p className="text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
                                {item.detail}
                              </p>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : (
                    /* Stages 1-5: Linked Module Artifacts */
                    <div className="space-y-2.5">
                      <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                        当前阶段关联产物（{selectedStage.artifacts.length}）
                      </div>
                      {selectedStage.artifacts.length === 0 ? (
                        <div className="rounded-xl py-8" style={{ backgroundColor: 'var(--dl-wash-bg)' }}>
                          <EmptyState
                            compact
                            icon={STAGE_ICONS[selectedStage.id]}
                            title="暂无该阶段关联产物"
                            description="点击右上角按钮启动对应科研工作台，产出会自动沉淀到这里。"
                          />
                        </div>
                      ) : (
                        <div className="dl-hairline-list rounded-xl border px-3" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
                          {selectedStage.artifacts.map((art) => (
                            <button
                              key={art.id}
                              type="button"
                              onClick={() => {
                                if (art.kind === 'conversation') {
                                  onOpenConversation(art.id);
                                } else if (art.kind === 'brainstorm') {
                                  if (effectiveLabsEnabled) onOpenBrainstormSession(art.id);
                                  else openLibraryGaps();
                                } else if (art.kind === 'figure') {
                                  onOpenPaperTarget({ paperId: art.paper_id, tab: 'figures', figureId: art.id });
                                } else if (art.kind === 'paper') {
                                  onOpenPaperTarget({ paperId: art.id, tab: 'write' });
                                } else if (art.kind === 'knowledge') {
                                  setKnowledgeFilter('literature_evidence');
                                  setSearchQuery(art.title.slice(0, 24));
                                  setHubTab('knowledge');
                                }
                              }}
                              className="w-full py-2.5 px-3 -mx-3 flex items-center justify-between gap-3 text-left transition hover:bg-[var(--dl-hover)] group"
                            >
                              <div className="min-w-0 flex-1 space-y-0.5">
                                <div className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                                  {art.title}
                                </div>
                                <div className="text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                                  {art.meta || art.kind}
                                </div>
                              </div>
                              <ArrowRight
                                className="h-3.5 w-3.5 opacity-0 group-hover:opacity-100 transition shrink-0"
                                style={{ color: 'var(--dl-text-secondary)' }}
                              />
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Stage Status SegmentedControl + Inline Milestone Note */}
                  <div
                    className="pt-4 border-t space-y-3"
                    style={{ borderColor: 'var(--dl-border-soft)' }}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2.5">
                      <span className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                        阶段状态
                      </span>
                      <div className="overflow-x-auto no-scrollbar max-w-full">
                        <SegmentedControl
                          size="sm"
                          ariaLabel="阶段状态"
                          value={selectedStage.manual_status || ''}
                          onChange={(val) => {
                            if (!savingStage) void handleUpdateStageOverride(val, stageNoteDraft);
                          }}
                          options={[
                            { value: '', label: '自动推断' },
                            { value: 'in_progress', label: '进行中' },
                            { value: 'completed', label: '已完成' },
                            { value: 'blocked', label: '受阻' },
                          ]}
                        />
                      </div>
                    </div>

                    <div className="flex items-center gap-2 min-w-0">
                      <input
                        type="text"
                        aria-label="阶段里程碑备注"
                        value={stageNoteDraft}
                        onChange={(e) => setStageNoteDraft(e.target.value)}
                        placeholder="记录该阶段里程碑备注或阻塞原因…"
                        className="flex-1 min-w-0 h-[32px] rounded-lg px-3 text-[12.5px] border outline-none focus:border-[var(--dl-border-strong)]"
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
                        className="dl-btn dl-btn-outline dl-btn-sm h-[32px] shrink-0"
                      >
                        保存备注
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </main>
          </div>
        ) : hubTab === 'settings' && pipeline ? (
          /* ===================== TAB 3: PROJECT SETTINGS (CENTERED SETTINGS GROUP) ===================== */
          <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 py-6">
            <div className="max-w-[760px] mx-auto space-y-6 pb-10">
              <SettingsGroup
                title="核心目标与发表目标"
                description="保存后将同步影响项目总控进度判定、头脑风暴发散与论文工坊模板默认项。"
              >
                <SettingsRow
                  title="核心科研目标 / 主假设"
                  description="一句话描述本研究要验证的中心科学问题或定量目标"
                  align="start"
                  below={
                    <input
                      type="text"
                      aria-label="核心科研目标"
                      value={goalDraft}
                      onChange={(e) => setGoalDraft(e.target.value)}
                      placeholder="例如：构建单细胞多模态扰动预测模型，验证跨批次泛化收益"
                      className="w-full h-[34px] rounded-lg px-3 text-[13px] border outline-none focus:border-[var(--dl-border-strong)]"
                      style={{
                        backgroundColor: 'var(--dl-subtle)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  }
                />
                <SettingsRow
                  title="目标发表顶会 / 期刊"
                  description="指定后各阶段合规检查与论文工坊将对齐该模板规范"
                  control={
                    <select
                      aria-label="目标发表顶会或期刊"
                      value={venueDraft}
                      onChange={(e) => setVenueDraft(e.target.value)}
                      className="h-[30px] max-w-[220px] rounded-lg px-2.5 text-[12.5px] border outline-none"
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
                  }
                />
                <SettingsRow
                  title="保存项目设定"
                  description={metaDirty ? '检测到未保存修改' : '当前设定已与本地项目库同步'}
                  control={
                    <button
                      type="button"
                      disabled={!metaDirty || savingMeta}
                      onClick={() => void handleSaveMeta()}
                      className={`dl-btn dl-btn-sm ${metaDirty ? 'dl-btn-primary' : 'dl-btn-outline'}`}
                    >
                      {savingMeta ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                      <span>保存设定</span>
                    </button>
                  }
                />
              </SettingsGroup>

              <SettingsGroup
                title="项目知识记录与跨会话记忆注入"
                description="仅注入人工已确认的结论与活跃卡片，待审候选与已驳回记录自动隔离。"
              >
                <SettingsRow
                  title="自动注入项目记忆"
                  description="开启后将在对话、头脑风暴、CLI 与论文起草时零点击注入活跃知识上下文"
                  control={
                    <ToggleSwitch
                      checked={Boolean(pipeline.auto_inject_knowledge)}
                      onChange={() => void handleToggleAutoInject()}
                      ariaLabel="自动注入项目记忆"
                    />
                  }
                />
                <SettingsRow
                  title="汇总项目资产"
                  description={`上次同步：${formatTs(pipeline.last_metabolized_at)}`}
                  control={
                    <button
                      type="button"
                      disabled={metabolizing}
                      onClick={() => void handleMetabolize()}
                      className="dl-btn dl-btn-sm dl-btn-outline"
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${metabolizing ? 'animate-spin' : ''}`} />
                      <span>立即同步</span>
                    </button>
                  }
                />
                <SettingsRow
                  title="跨会话注入预览"
                  description="查看当前注入到提示词中的确切文本与字符预算占用"
                  control={
                    <button
                      type="button"
                      onClick={() => setCtxPreviewOpen((v) => !v)}
                      className="dl-btn dl-btn-sm dl-btn-outline"
                    >
                      <Eye className="h-3.5 w-3.5" />
                      <span>{ctxPreviewOpen ? '关闭预览' : '打开预览'}</span>
                    </button>
                  }
                />
                <SettingsRow
                  title="导出研究知识台账"
                  description="下载包含已确认结论、证据溯源与避坑约束的 Markdown 文件"
                  control={
                    <a
                      href={api.projectKnowledgeLedgerUrl(effectivePid)}
                      download
                      className="dl-btn dl-btn-sm dl-btn-outline"
                    >
                      <Download className="h-3.5 w-3.5" />
                      <span>导出 .md</span>
                    </a>
                  }
                />
              </SettingsGroup>

              <SettingsGroup title="项目资产与复核统计">
                <div className="grid grid-cols-2 sm:grid-cols-3 divide-y sm:divide-y-0 sm:divide-x divide-[var(--dl-border-soft)]">
                  {[
                    { label: '全流程完成度', value: `${pipeline.overall_progress}% (${completedStages}/6)` },
                    { label: '待审候选结论', value: String(summary?.candidate_total ?? 0) },
                    { label: '已确认结论', value: String(summary?.verified_finding ?? 0) },
                  ].map((item) => (
                    <div key={item.label} className="px-4 py-3 space-y-0.5">
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        {item.label}
                      </div>
                      <div className="text-[15px] font-semibold font-mono dl-tabular" style={{ color: 'var(--dl-text)' }}>
                        {item.value}
                      </div>
                    </div>
                  ))}
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 divide-y sm:divide-y-0 sm:divide-x divide-[var(--dl-border-soft)]">
                  {[
                    { label: '文献证据卡', value: String(summary?.literature_evidence ?? 0) },
                    { label: '避坑教训卡', value: String(summary?.failure_lesson ?? 0) },
                    { label: '投稿合规清单', value: `${checklistDone}/${pipeline.checklist.length}` },
                  ].map((item) => (
                    <div key={item.label} className="px-4 py-3 space-y-0.5">
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        {item.label}
                      </div>
                      <div className="text-[15px] font-semibold font-mono dl-tabular" style={{ color: 'var(--dl-text)' }}>
                        {item.value}
                      </div>
                    </div>
                  ))}
                </div>
              </SettingsGroup>
            </div>
          </div>
        ) : (
          /* ===================== TAB 2: DEDICATED KNOWLEDGE & EVIDENCE LEDGER ===================== */
          <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 py-5">
            <div className="max-w-[1240px] mx-auto space-y-4 pb-10 min-w-0">
              <StaleLineageBadge projectId={effectivePid} />
              <section ref={knowledgeSectionRef} className="space-y-3.5">
                {/* Prominent restrained pending-candidate callout strip when candidates await human review */}
                {(summary?.candidate_total ?? 0) > 0 && knowledgeFilter !== 'candidate' && (
                  <div
                    data-testid="pending-candidates-banner"
                    className="dl-status-warn rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px]"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <Clock className="h-4 w-4 shrink-0" />
                      <span>
                        当前有 <strong className="font-mono dl-tabular">{summary?.candidate_total}</strong> 条待审候选结论等待人工复核，确认后才会纳入项目知识注入。
                      </span>
                    </div>
                    <button
                      type="button"
                      data-testid="jump-to-candidates-btn"
                      onClick={() => {
                        setKnowledgeFilter('candidate');
                        setPinnedOnly(false);
                      }}
                      className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
                    >
                      <span>前往待审候选</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}

                <FilterBar
                  search={searchQuery}
                  onSearchChange={setSearchQuery}
                  searchPlaceholder="检索结论、DOI 或规则…"
                  searchAriaLabel="检索知识卡片"
                  searchWidthClass="w-full sm:w-64"
                  actions={
                    <div className="flex flex-wrap items-center gap-2">
                      {modelPool.length > 0 && (
                        <select
                          aria-label="提炼模型选择"
                          value={distillModelId}
                          onChange={(e) => setDistillModelId(e.target.value)}
                          className="h-[30px] rounded-lg px-2.5 text-[12px] border outline-none"
                          style={{
                            backgroundColor: 'var(--dl-subtle)',
                            borderColor: 'var(--dl-border)',
                            color: 'var(--dl-text-secondary)',
                          }}
                        >
                          <option value="">提炼：默认主模型</option>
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
                        className={`dl-btn dl-btn-sm ${newCardOpen ? 'dl-btn-outline' : 'dl-btn-primary'}`}
                      >
                        {newCardOpen ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
                        <span>手动沉淀知识卡</span>
                      </button>
                    </div>
                  }
                />

          {/* Inline Manual Knowledge Card Composer */}
          {newCardOpen && (
            <form onSubmit={handleCreateCard} className="dl-card rounded-xl p-5 space-y-3.5 dl-fade-up">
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
                  <label className="text-[12.5px] font-medium flex items-center gap-1.5" style={{ color: 'var(--dl-status-err)' }}>
                    <ShieldAlert className="h-3.5 w-3.5" /> 负向避坑约束（后续头脑风暴与实验会自动避开此坑）
                  </label>
                  <input
                    type="text"
                    value={newCardAvoidRule}
                    onChange={(e) => setNewCardAvoidRule(e.target.value)}
                    placeholder="例如：当有效 batch_size < 8 时改用 GroupNorm / LayerNorm，禁止使用 BatchNorm2d"
                    className="w-full rounded-lg px-3.5 py-2 text-[14px] border outline-none"
                    style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-status-err-border)', color: 'var(--dl-text)' }}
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

          {/* Single-Row Scrollable Filter Tabs */}
          <div className="flex flex-nowrap items-center gap-1 overflow-x-auto no-scrollbar min-w-0" role="tablist" aria-label="知识卡状态与分类筛选">
            {(
              [
                { id: 'candidate', label: '待审候选', count: summary?.candidate_total ?? 0, highlight: (summary?.candidate_total ?? 0) > 0 },
                { id: 'all_active', label: '全部活跃', count: summary?.active_total ?? 0 },
                { id: 'verified_finding', label: '已确认结论', count: summary?.verified_finding ?? 0 },
                { id: 'literature_evidence', label: '文献证据', count: summary?.literature_evidence ?? 0 },
                { id: 'failure_lesson', label: '避坑教训', count: summary?.failure_lesson ?? 0 },
                { id: 'method_decision', label: '方法共识', count: summary?.method_decision ?? 0 },
                { id: 'rejected', label: '已驳回', count: summary?.rejected_total ?? 0 },
                { id: 'archived', label: '已归档', count: summary?.archived_total ?? 0 },
              ] as { id: KnowledgeFilter; label: string; count: number; highlight?: boolean }[]
            ).map((tab) => {
              const active = knowledgeFilter === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setKnowledgeFilter(tab.id)}
                  className="inline-flex items-center gap-1 px-2.5 h-[28px] rounded-md text-[12.5px] whitespace-nowrap shrink-0 transition"
                  style={{
                    backgroundColor: active ? 'var(--dl-sel)' : 'transparent',
                    color: active
                      ? 'var(--dl-text)'
                      : tab.highlight
                        ? 'var(--dl-status-warn)'
                        : 'var(--dl-text-secondary)',
                    fontWeight: active ? 500 : 400,
                  }}
                >
                  <span>{tab.label}</span>
                  <span className="text-[11.5px] opacity-75 font-mono dl-tabular">{tab.count}</span>
                </button>
              );
            })}

            <button
              type="button"
              aria-pressed={pinnedOnly}
              onClick={() => setPinnedOnly((v) => !v)}
              className="inline-flex items-center gap-1 px-2.5 h-[28px] rounded-md text-[12.5px] whitespace-nowrap shrink-0 transition"
              style={{
                backgroundColor: pinnedOnly ? 'var(--dl-sel)' : 'transparent',
                color: pinnedOnly ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                fontWeight: pinnedOnly ? 500 : 400,
              }}
            >
              <Pin className="h-3 w-3" />
              <span>置顶</span>
              <span className="text-[11.5px] opacity-75 font-mono dl-tabular">{summary?.pinned ?? 0}</span>
            </button>
          </div>

          {cardsError && (
            <StatusBanner variant="error" onRetry={() => void loadKnowledgeCards()}>
              加载知识列表失败：{cardsError}
            </StatusBanner>
          )}

          {/* Epistemic Knowledge Cards List */}
          {cardsLoading ? (
            <div className="py-10 flex items-center justify-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
              <Loader2 className="h-4 w-4 animate-spin" /> 正在加载知识卡片…
            </div>
          ) : displayedCards.length === 0 ? (
            <div className="rounded-lg" style={{ backgroundColor: 'var(--dl-wash-bg)' }}>
              <EmptyState
                title={
                  pinnedOnly
                    ? '当前筛选下没有已置顶的知识卡片'
                    : knowledgeFilter === 'candidate'
                      ? '当前没有待复核候选结论'
                      : knowledgeFilter === 'rejected'
                        ? '当前没有已驳回的结论记录'
                        : knowledgeFilter === 'archived'
                          ? '暂无已归档或被替代的知识卡片'
                          : '当前筛选下暂无活跃知识卡片'
                }
                description={
                  knowledgeFilter === 'candidate'
                    ? '运行脚本计算、图件解析、头脑风暴或多卡综合后，新抽取的候选结论会出现在这里等待人工确认或驳回。'
                    : knowledgeFilter === 'rejected'
                      ? '被人工驳回的候选结论会留存审计记录，不会再被自动重新采集复活或注入下一轮提示词。'
                      : '可通过「更多 → 汇总项目资产」汇集记录，或在核验后手动记录知识卡片。'
                }
                action={
                  knowledgeFilter !== 'archived' && knowledgeFilter !== 'rejected' && !pinnedOnly ? (
                    <button
                      type="button"
                      onClick={() => void handleMetabolize()}
                      className="dl-btn dl-btn-primary dl-btn-sm"
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> 立即汇总资产
                    </button>
                  ) : undefined
                }
              />
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 min-w-0">
              {displayedCards.map((card) => {
                const tMeta = CARD_TYPE_META[card.card_type] || CARD_TYPE_META.verified_finding;
                const isCandidate = card.status === 'candidate';
                const isRejected = card.status === 'rejected';
                const isArchived = card.status === 'superseded' || card.status === 'deprecated';
                const isEditing = editingCard?.id === card.id;
                const isBusy = busyCardId === card.id;
                const showEvidence = expandedEvidenceIds[card.id] ?? isCandidate;
                const showHistory = Boolean(expandedHistoryIds[card.id]);
                const history = card.review_history || [];
                const vBadge = getVerificationBadgeStyle(card);
                const actions = card.allowed_actions || {
                  can_confirm: isCandidate || isRejected,
                  can_reject: isCandidate || (card.card_type === 'verified_finding' && card.status === 'active'),
                  can_archive: card.status === 'active' || isCandidate,
                  can_restore: isArchived && (card.card_type !== 'verified_finding' || card.review_state === 'confirmed'),
                  can_pin: card.status === 'active',
                  can_edit_type_to_finding: card.card_type === 'verified_finding',
                };
                const isReviewOpen = reviewComposer?.cardId === card.id;

                if (isEditing && editingCard) {
                  return (
                    <form
                      key={card.id}
                      onSubmit={handleSaveEditCard}
                      className="dl-card rounded-xl p-4 sm:p-5 space-y-3 min-w-0"
                      style={{ borderColor: 'var(--dl-accent)' }}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                          编辑知识卡
                        </span>
                        <select
                          aria-label="卡片分类"
                          value={editingCard.card_type}
                          onChange={(e) => setEditingCard({ ...editingCard, card_type: e.target.value as KnowledgeCardType })}
                          className="rounded-lg px-2.5 py-1 text-[12.5px] border outline-none"
                          style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        >
                          {editingCard.original_type === 'verified_finding' && (
                            <option value="verified_finding">已确认/待审结论</option>
                          )}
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
                    data-card-id={card.id}
                    data-card-status={card.status}
                    className="dl-card rounded-xl p-4 sm:p-5 flex flex-col justify-between gap-3.5 transition min-w-0"
                    style={{
                      opacity: isArchived ? 0.72 : 1,
                      borderColor: isCandidate
                        ? 'var(--dl-status-warn-border)'
                        : isRejected
                          ? 'var(--dl-status-err-border)'
                          : card.pinned
                            ? 'var(--dl-accent-border)'
                            : 'var(--dl-border)',
                    }}
                  >
                    <div className="space-y-2.5 min-w-0">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                          {isCandidate ? (
                            <span className="dl-status-warn inline-flex items-center gap-1 px-2 py-0.5 rounded-[5px] text-[11.5px] font-medium border">
                              <Clock className="h-3 w-3 shrink-0" /> 待审结论候选
                            </span>
                          ) : isRejected ? (
                            <span className="dl-status-err inline-flex items-center gap-1 px-2 py-0.5 rounded-[5px] text-[11.5px] font-medium border">
                              <Ban className="h-3 w-3 shrink-0" /> 已驳回结论
                            </span>
                          ) : (
                            <span className={`px-2 py-0.5 rounded-[5px] text-[11.5px] font-medium ${tMeta.badgeClass}`}>
                              {tMeta.label}
                            </span>
                          )}

                          {(card.card_type === 'verified_finding' || isCandidate || isRejected) && (
                            <span className={`px-2 py-0.5 rounded-[5px] text-[11.5px] font-medium ${vBadge.className}`}>
                              {vBadge.label}
                            </span>
                          )}

                          {card.pinned && (
                            <span
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[5px] text-[11.5px] font-medium"
                              style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
                            >
                              <Pin className="h-3 w-3" /> 置顶注入
                            </span>
                          )}
                          {isArchived && (
                            <span className="dl-pill-quiet px-2 py-0.5 rounded-[5px] text-[11.5px]">
                              {card.status === 'superseded' ? '已被更新版本替代' : '已弃用'}
                            </span>
                          )}
                        </div>
                        <span className="text-[11.5px] font-mono dl-tabular shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                          置信度 {Math.round((card.confidence || 0.8) * 100)}%
                        </span>
                      </div>

                      <h3 className="text-[15px] font-semibold leading-snug break-words" style={{ color: 'var(--dl-text)' }}>
                        {card.title}
                      </h3>

                      {card.summary && (
                        <p className="text-[13.5px] leading-relaxed whitespace-pre-wrap break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                          {card.summary}
                        </p>
                      )}

                      {card.avoid_rule && (
                        <div className="dl-status-err rounded-lg px-3 py-2 flex items-start gap-2">
                          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                          <div className="text-[12.5px] leading-relaxed break-words min-w-0">
                            <span className="font-semibold">避坑约束：</span>
                            {card.avoid_rule}
                          </div>
                        </div>
                      )}

                      {(card.doi_or_ref || (card.metrics && card.metrics.length > 0)) && (
                        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                          {card.doi_or_ref && (
                            <span
                              className="px-2 py-0.5 rounded-lg text-[11.5px] font-mono border max-w-full truncate"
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

                      {/* Evidence Original Text */}
                      <div className="min-w-0">
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedEvidenceIds((prev) => ({ ...prev, [card.id]: !showEvidence }))
                          }
                          className="inline-flex items-center gap-1 text-[12px] hover:underline focus-visible:outline-none focus-visible:ring-2 rounded"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          {showEvidence ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                          <span>{showEvidence ? '收起证据原文' : '查看证据原文'}</span>
                        </button>
                        {showEvidence && (
                          <pre
                            className="mt-1.5 rounded-xl p-2.5 text-[12px] leading-relaxed whitespace-pre-wrap break-words font-mono border max-h-36 overflow-y-auto overflow-x-auto"
                            style={{
                              backgroundColor: 'var(--dl-subtle)',
                              borderColor: 'var(--dl-border)',
                              color: 'var(--dl-text-secondary)',
                            }}
                          >
                            {card.evidence || '（暂无附带原始证据文本，复核前请回看来源或补充核验说明）'}
                          </pre>
                        )}
                      </div>

                      {/* Latest Review Verdict & Audit History */}
                      {(card.review_note || history.length > 0) && (
                        <div
                          className="rounded-lg border px-3 py-2 space-y-1.5 text-[12px]"
                          style={{
                            borderColor: isRejected ? 'var(--dl-status-err-border)' : 'var(--dl-border)',
                            backgroundColor: isRejected ? 'var(--dl-status-err-bg)' : 'var(--dl-wash-bg)',
                          }}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                              {isRejected ? '驳回裁定：' : '复核裁定：'}
                              <span className="font-normal" style={{ color: 'var(--dl-text-secondary)' }}>
                                {card.review_note || history[history.length - 1]?.reason}
                              </span>
                            </span>
                            {card.reviewed_at ? (
                              <span className="font-mono text-[11.5px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                                {card.reviewed_by || 'researcher'} · {formatTs(card.reviewed_at)}
                              </span>
                            ) : null}
                          </div>

                          {history.length > 0 && (
                            <div>
                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedHistoryIds((prev) => ({ ...prev, [card.id]: !showHistory }))
                                }
                                className="inline-flex items-center gap-1 text-[11.5px] hover:underline focus-visible:outline-none focus-visible:ring-2 rounded"
                                style={{ color: 'var(--dl-accent)' }}
                              >
                                <History className="h-3 w-3" />
                                <span>{showHistory ? '收起历史裁定' : `查看历史裁定 (${history.length})`}</span>
                              </button>
                              {showHistory && (
                                <div className="mt-1.5 space-y-1 border-t pt-1.5" style={{ borderColor: 'var(--dl-border)' }}>
                                  {[...history].reverse().map((h, hIdx) => (
                                    <div key={`${card.id}-h-${hIdx}`} className="text-[11.5px] space-y-0.5" style={{ color: 'var(--dl-text-secondary)' }}>
                                      <div className="flex flex-wrap items-center justify-between gap-1">
                                        <span
                                          className="font-medium"
                                          style={{ color: h.decision === 'confirm' ? 'var(--dl-status-ok)' : 'var(--dl-status-err)' }}
                                        >
                                          {h.decision === 'confirm' ? '确认通过' : '驳回'} ({h.prev_status} → {h.next_status})
                                        </span>
                                        <span className="font-mono text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                          {h.actor} · {formatTs(h.ts)}
                                        </span>
                                      </div>
                                      {h.reason && <div className="break-words">理由：{h.reason}</div>}
                                      {h.evidence_note && <div className="break-words">证据说明：{h.evidence_note}</div>}
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      )}

                      {/* Dedicated Inline Review Composer */}
                      {isReviewOpen && reviewComposer && (
                        <div
                          className="rounded-lg border p-3 space-y-2.5 dl-fade-up"
                          style={{
                            borderColor:
                              reviewComposer.decision === 'confirm'
                                ? 'var(--dl-status-ok-border)'
                                : 'var(--dl-status-err-border)',
                            backgroundColor:
                              reviewComposer.decision === 'confirm'
                                ? 'var(--dl-status-ok-bg)'
                                : 'var(--dl-status-err-bg)',
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Escape') {
                              e.stopPropagation();
                              setReviewComposer(null);
                            }
                          }}
                        >
                          <div className="flex items-center justify-between gap-2 text-[12.5px] font-semibold">
                            <span
                              style={{
                                color: reviewComposer.decision === 'confirm' ? 'var(--dl-status-ok)' : 'var(--dl-status-err)',
                              }}
                            >
                              {reviewComposer.decision === 'confirm'
                                ? '人工确认纳入已确认结论（需填写理由或证据说明）'
                                : '人工驳回该结论（驳回后不会进入上下文与台账）'}
                            </span>
                            <button
                              type="button"
                              aria-label="关闭复核表单"
                              onClick={() => setReviewComposer(null)}
                              className="p-0.5 rounded hover:bg-[var(--dl-hover)]"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </div>

                          <input
                            autoFocus
                            type="text"
                            aria-label="复核理由"
                            value={reviewComposer.reason}
                            onChange={(e) =>
                              setReviewComposer((cur) => (cur ? { ...cur, reason: e.target.value, error: '' } : null))
                            }
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') {
                                e.preventDefault();
                                void handleSubmitReview(card);
                              }
                            }}
                            placeholder={
                              reviewComposer.decision === 'confirm'
                                ? '复核理由（例如：已核对原始 CSV 与脚本输出一致）'
                                : '驳回理由（例如：缺少对照基线或仅单次运行观测）'
                            }
                            className="w-full rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none"
                            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          />

                          <input
                            type="text"
                            aria-label="核验证据说明"
                            value={reviewComposer.evidenceNote}
                            onChange={(e) =>
                              setReviewComposer((cur) =>
                                cur ? { ...cur, evidenceNote: e.target.value, error: '' } : null,
                              )
                            }
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') {
                                e.preventDefault();
                                void handleSubmitReview(card);
                              }
                            }}
                            placeholder="补充核验证据文件路径或备注（可选）"
                            className="w-full rounded-lg border px-2.5 py-1.5 text-[12px] outline-none"
                            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          />

                          {reviewComposer.error && (
                            <div className="text-[12px]" style={{ color: 'var(--dl-status-err)' }}>{reviewComposer.error}</div>
                          )}

                          <div className="flex flex-wrap items-center justify-end gap-2">
                            <button
                              type="button"
                              onClick={() => setReviewComposer(null)}
                              className="dl-btn dl-btn-sm dl-btn-outline"
                            >
                              取消
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleSubmitReview(card)}
                              className={`dl-btn dl-btn-sm inline-flex items-center gap-1 border font-medium disabled:opacity-50 ${
                                reviewComposer.decision === 'confirm' ? 'dl-status-ok' : 'dl-status-err'
                              }`}
                            >
                              {isBusy ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : reviewComposer.decision === 'confirm' ? (
                                <Check className="h-3 w-3" />
                              ) : (
                                <XCircle className="h-3 w-3" />
                              )}
                              <span>{reviewComposer.decision === 'confirm' ? '提交确认' : '提交驳回'}</span>
                            </button>
                          </div>
                        </div>
                      )}
                    </div>

                    {/* Card Footer: Source Provenance + Jumpable Link + Streamlined Actions (2 Primary + More Menu) */}
                    <div
                      className="pt-2.5 border-t flex flex-wrap items-center justify-between gap-2 text-[12px]"
                      style={{ borderColor: 'var(--dl-border-soft)' }}
                    >
                      <div className="flex flex-wrap items-center gap-2 min-w-0">
                        <span className="truncate max-w-[200px]" style={{ color: 'var(--dl-text-muted)' }}>
                          {card.source_label || card.source_type} · {formatTs(card.updated_at)}
                        </span>
                        {card.source_nav?.can_jump && (
                          <button
                            type="button"
                            onClick={() => handleJumpCardSource(card)}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11.5px] font-medium hover:bg-[var(--dl-hover)] transition"
                            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-accent)' }}
                          >
                            <ExternalLink className="h-3 w-3 shrink-0" />
                            <span>{card.source_nav.label || '回看来源'}</span>
                          </button>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                        {actions.can_confirm && (isCandidate || isRejected) && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => handleOpenReviewComposer(card, 'confirm')}
                            className="dl-btn dl-btn-sm dl-status-ok border"
                          >
                            <UserCheck className="h-3.5 w-3.5" />
                            <span>{isRejected ? '重新确认' : '人工确认'}</span>
                          </button>
                        )}

                        {actions.can_reject && isCandidate && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => handleOpenReviewComposer(card, 'reject')}
                            className="dl-btn dl-btn-sm dl-status-err border"
                          >
                            <XCircle className="h-3.5 w-3.5" />
                            <span>驳回</span>
                          </button>
                        )}

                        {!isArchived && !isRejected && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => handleStartEditCard(card)}
                            className="dl-btn dl-btn-sm dl-btn-ghost"
                            title="编辑知识卡"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                            <span>编辑</span>
                          </button>
                        )}

                        {actions.can_restore && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleToggleArchiveCard(card)}
                            className="dl-btn dl-btn-sm dl-btn-outline"
                            title="恢复为活跃记忆"
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                            <span>恢复</span>
                          </button>
                        )}

                        {card.status === 'active' && (
                          <>
                            <button
                              type="button"
                              data-testid="hub-card-crystallize-btn"
                              disabled={crystallizingCardId === card.id}
                              onClick={() => void handlePromoteCardToCrystal(card)}
                              className={`dl-btn dl-btn-sm ${
                                crystallizedCardIds[card.id] ? 'dl-status-ok border' : 'dl-btn-outline'
                              }`}
                            >
                              {crystallizingCardId === card.id ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Gem className="h-3.5 w-3.5" />
                              )}
                              <span>{crystallizedCardIds[card.id] ? '已沉淀 ✓' : '沉淀至结晶区'}</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => handleSendCardToChat(card)}
                              className="dl-btn dl-btn-sm dl-btn-outline"
                            >
                              <MessageSquare className="h-3.5 w-3.5" />
                              <span>带入研究对话</span>
                            </button>
                          </>
                        )}

                        {/* Compact overflow menu for Pin / Paper Quote / Archive / Reject / Delete */}
                        <div className="relative" data-card-menu={card.id}>
                          <button
                            type="button"
                            aria-label={`更多操作：${card.title}`}
                            aria-haspopup="menu"
                            aria-expanded={cardMenuId === card.id}
                            disabled={isBusy}
                            onClick={() => setCardMenuId((cur) => (cur === card.id ? null : card.id))}
                            className="dl-btn dl-btn-sm dl-btn-ghost !px-1.5"
                          >
                            <MoreHorizontal className="h-4 w-4" />
                          </button>

                          {cardMenuId === card.id && (
                            <div
                              role="menu"
                              className="dl-popover absolute right-0 bottom-full mb-1.5 w-44 rounded-lg p-1 z-40 space-y-0.5"
                            >
                              {actions.can_pin && (
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() => {
                                    setCardMenuId(null);
                                    void handlePinCard(card);
                                  }}
                                  className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12px] text-left hover:bg-[var(--dl-hover)]"
                                  style={{ color: 'var(--dl-text)' }}
                                >
                                  <Pin className="h-3.5 w-3.5 opacity-75" />
                                  <span>{card.pinned ? '取消置顶' : '置顶优先注入'}</span>
                                </button>
                              )}

                              {card.status === 'active' && (
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() => {
                                    setCardMenuId(null);
                                    onSendToPaper(`${card.title}：${card.summary}`);
                                  }}
                                  className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12px] text-left hover:bg-[var(--dl-hover)]"
                                  style={{ color: 'var(--dl-text)' }}
                                >
                                  <BookOpen className="h-3.5 w-3.5 opacity-75" />
                                  <span>带入论文引用</span>
                                </button>
                              )}

                              {card.status === 'active' && effectiveLabsEnabled && (
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() => {
                                    setCardMenuId(null);
                                    onSendToBrainstorm(
                                      `基于项目知识卡「${card.title}」延伸探索：${card.summary}${
                                        card.avoid_rule ? `\n必须规避：${card.avoid_rule}` : ''
                                      }`,
                                    );
                                  }}
                                  className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12px] text-left hover:bg-[var(--dl-hover)]"
                                  style={{ color: 'var(--dl-text)' }}
                                >
                                  <Lightbulb className="h-3.5 w-3.5 opacity-75" />
                                  <span>带入头脑风暴</span>
                                </button>
                              )}

                              {actions.can_reject && !isCandidate && (
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() => {
                                    setCardMenuId(null);
                                    handleOpenReviewComposer(card, 'reject');
                                  }}
                                  className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12px] text-left hover:bg-[var(--dl-hover)]"
                                  style={{ color: 'var(--dl-status-err)' }}
                                >
                                  <XCircle className="h-3.5 w-3.5" />
                                  <span>撤销驳回</span>
                                </button>
                              )}

                              {actions.can_archive && (
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() => {
                                    setCardMenuId(null);
                                    void handleToggleArchiveCard(card);
                                  }}
                                  className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12px] text-left hover:bg-[var(--dl-hover)]"
                                  style={{ color: 'var(--dl-text)' }}
                                >
                                  <Archive className="h-3.5 w-3.5 opacity-75" />
                                  <span>归档（不再注入）</span>
                                </button>
                              )}

                              <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }} />

                              <button
                                type="button"
                                role="menuitem"
                                onClick={() => {
                                  setCardMenuId(null);
                                  void handleDeleteCard(card);
                                }}
                                className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12px] text-left hover:bg-[var(--dl-status-err-bg)]"
                                style={{ color: 'var(--dl-status-err)' }}
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                                <span>删除知识卡</span>
                              </button>
                            </div>
                          )}
                        </div>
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
        )}
      </div>
    </div>
  );
};
