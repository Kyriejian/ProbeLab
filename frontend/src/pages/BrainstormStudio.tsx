import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Compass,
  Download,
  Edit3,
  ExternalLink,
  FileText,
  FlaskConical,
  GitMerge,
  Image as ImageIcon,
  Lightbulb,
  Loader2,
  MessageSquare,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  RefreshCw,
  Scale,
  Send,
  Terminal,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import { api } from '../api';
import { CouncilView } from '../components/CouncilView';
import { MarkdownRenderer } from '../components/MarkdownRenderer';
import { Badge, SegmentedControl, WorkspaceHeaderSlot, useDialog } from '../components/ui';
import type {
  BrainstormDirection,
  BrainstormLens,
  BrainstormSession,
  CliAgentPublic,
  PublicConfig,
} from '../types';

interface BrainstormStudioProps {
  projectId: string;
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  initialTopic?: string;
  onConsumeInitialTopic?: () => void;
  initialSessionId?: string;
  onConsumeInitialSessionId?: () => void;
  onShowToast: (msg: string) => void;
  onOpenModelPool: () => void;
  onOpenCliSettings: () => void;
  onOpenModelSettings?: () => void;
  onSendToFocused: (prompt: string, title?: string) => void;
  onPromotedToDiscovery: (projectId: string) => void;
  onSendToPaper: (topic: string) => void;
  onSendToImages: (prompt: string) => void;
}

const DISCIPLINES = [
  '通用交叉学科',
  '计算机与 AI',
  '生物医药与生命科学',
  '物理与材料科学',
  '化学与分子工程',
  '临床医学与影像',
];

const LENS_OPTIONS: { id: BrainstormLens; label: string; desc: string }[] = [
  { id: 'multi_angle', label: '多维发散', desc: '机理、跨界、极简与评测四视角并举' },
  { id: 'cross_domain', label: '跨学科迁移', desc: '借用他域成熟理论框架迁移求解' },
  { id: 'first_principles', label: '第一性原理', desc: '回归底层物理/信息论约束重新推导' },
  { id: 'contrarian', label: '反向质疑', desc: '挑战主流默认共识与基线假设' },
  { id: 'bottleneck', label: '瓶颈突破', desc: '直击数据稀缺、泛化或算力核心短板' },
];

const STARTER_TOPICS = [
  {
    label: 'AI 蛋白质设计',
    discipline: '生物医药与生命科学',
    topic: '在低同源序列（orphan protein）场景下，如何结合结构扩散模型与物理能量函数提升从头酶设计的催化活性成功率？',
  },
  {
    label: '多模态推理幻觉',
    discipline: '计算机与 AI',
    topic: '科学图表与实验结果多模态大模型在长链条定量推理中频繁产生视觉幻觉，如何构建可验证的机制化缓解方案？',
  },
  {
    label: '固态电池界面',
    discipline: '物理与材料科学',
    topic: '如何利用高通量机器学习势函数预测固态电解质/锂金属界面的枝晶成核临界条件并指导界面涂层筛选？',
  },
];

const STAGE_STEPS: { id: BrainstormSession['stage']; num: string; label: string }[] = [
  { id: 'diverge', num: '1', label: '议题发散' },
  { id: 'critique', num: '2', label: '审稿与 Elo' },
  { id: 'evolve', num: '3', label: '假说融合' },
  { id: 'commit', num: '4', label: '锁定立项' },
];

interface DocSection {
  heading: string;
  body: string;
}

function parseDocSections(md: string): { preamble: string; sections: DocSection[] } {
  const lines = (md || '').replace(/\r\n/g, '\n').split('\n');
  const preambleLines: string[] = [];
  const sections: DocSection[] = [];
  let current: { heading: string; lines: string[] } | null = null;

  for (const line of lines) {
    const m = /^##\s+(.+)$/.exec(line.trim());
    if (m) {
      if (current) {
        sections.push({ heading: current.heading, body: current.lines.join('\n').trim() });
      }
      current = { heading: m[1].trim(), lines: [] };
    } else if (current) {
      current.lines.push(line);
    } else {
      preambleLines.push(line);
    }
  }
  if (current) {
    sections.push({ heading: current.heading, body: current.lines.join('\n').trim() });
  }
  return { preamble: preambleLines.join('\n').trim(), sections };
}

function buildFocusedPrompt(session: BrainstormSession, dir: BrainstormDirection): string {
  return [
    `[ProbeLab 头脑风暴立项 · 方向 ${dir.letter}] ${dir.title}`,
    `原始议题：${session.topic}`,
    `学科领域：${session.discipline}`,
    `核心假说：${dir.hypothesis}`,
    `验证路径：${dir.method}`,
    dir.literature_gap ? `研究缺口：${dir.literature_gap}` : '',
    dir.critique ? `需重点防御的审稿风险：${dir.critique}` : '',
    dir.next_step ? `首个验证里程碑：${dir.next_step}` : '',
    '',
    '请基于以上锁定方向，系统制定可执行的研究方案与实验代码/文献核验步骤，并输出可复现的阶段性证据。',
  ]
    .filter(Boolean)
    .join('\n');
}

function buildPaperTopic(session: BrainstormSession, dir: BrainstormDirection): string {
  return `研究标题方向：${dir.title}\n核心科学假说：${dir.hypothesis}\n方法与对照设计：${dir.method}\n相对现有文献的研究缺口：${dir.literature_gap}\n需要重点讨论的局限与风险：${dir.critique}\n（源自 ProbeLab 头脑风暴「${session.title}」）`;
}

function buildImagePrompt(session: BrainstormSession, dir: BrainstormDirection): string {
  return `Scientific mechanism overview diagram for a ${session.discipline} research paper: "${dir.title}". Visualize the core hypothesis (${dir.hypothesis}) and experimental validation pipeline (${dir.method}) in clean Nature/Science publication vector style, crisp typography, balanced whitespace, clear labeled stages and causal arrows.`;
}

function isModelRelatedError(err: unknown): boolean {
  const msg = String((err as { message?: string } | null)?.message || err || '');
  return /requires_model|model_error|model|模型|api[\s_-]?key|密钥/i.test(msg);
}

/**
 * Track 1A honest-state contract: when the backend reports `requires_model` /
 * `model_error` (or a legacy `used_model: false` response), we never render
 * template-generated directions, scores or roundtable statements.
 */
function sessionRequiresModelMessage(session?: BrainstormSession | null, usedModel?: boolean): string {
  if (!session) return '';
  if (session.requires_model || session.stage === 'requires_model') {
    return session.model_error || '当前操作需要可用的对话模型，请先在设置中配置模型后重试。';
  }
  if (usedModel === false) {
    return '当前操作需要可用的对话模型，未生成本地替代内容。请先在设置中配置模型后重试。';
  }
  return '';
}

export const BrainstormStudio: React.FC<BrainstormStudioProps> = ({
  projectId,
  config,
  cliAgents,
  initialTopic,
  onConsumeInitialTopic,
  initialSessionId,
  onConsumeInitialSessionId,
  onShowToast,
  onOpenModelPool,
  onOpenCliSettings,
  onOpenModelSettings,
  onSendToFocused,
  onPromotedToDiscovery,
  onSendToPaper,
  onSendToImages,
}) => {
  const { confirm } = useDialog();
  const effectiveProject = projectId === 'all' ? 'default' : projectId;

  const [sessions, setSessions] = useState<BrainstormSession[]>([]);
  const [activeSession, setActiveSession] = useState<BrainstormSession | null>(null);
  const [creatingNew, setCreatingNew] = useState(false);
  const [loadingList, setLoadingList] = useState(true);
  // Track 1A honest-state: restrained notice when the backend requires a configured model
  const [modelNotice, setModelNotice] = useState('');

  // Seed composer state
  const [topicInput, setTopicInput] = useState('');
  const [discipline, setDiscipline] = useState('通用交叉学科');
  const [lens, setLens] = useState<BrainstormLens>('multi_angle');
  const [groundLiterature, setGroundLiterature] = useState(true);
  const [submittingSeed, setSubmittingSeed] = useState(false);

  // Interactive workspace state
  const [busyAction, setBusyAction] = useState<
    null | 'critique' | 'evolve' | 'discuss' | 'doc' | 'promote' | 'select' | 'roundtable'
  >(null);
  const [checkedIds, setCheckedIds] = useState<string[]>([]);
  const [evolvePanelOpen, setEvolvePanelOpen] = useState(false);
  const [evolveFocus, setEvolveFocus] = useState('');
  const [roundtableOpen, setRoundtableOpen] = useState(false);
  const [selectedCouncilModels, setSelectedCouncilModels] = useState<string[]>([]);
  const [councilQuestion, setCouncilQuestion] = useState('');
  const [councilCritique, setCouncilCritique] = useState(true);
  const [councilPromoteDir, setCouncilPromoteDir] = useState(false);
  const [showLitDrawer, setShowLitDrawer] = useState(false);
  const [showHistoryMenu, setShowHistoryMenu] = useState(false);
  const [showDocPane, setShowDocPane] = useState(() => (typeof window !== 'undefined' ? window.innerWidth >= 1220 : true));

  // Section discussion state (TapNow "讨论")
  const [discussSection, setDiscussSection] = useState('');
  const [discussInput, setDiscussInput] = useState('');
  const [showMessages, setShowMessages] = useState(true);
  const discussInputRef = useRef<HTMLInputElement>(null);

  // Living document editor state
  const [editingDoc, setEditingDoc] = useState(false);
  const [docDraft, setDocDraft] = useState('');

  const loadSessions = useCallback(async () => {
    setLoadingList(true);
    try {
      const res = await api.listBrainstorms(effectiveProject);
      setSessions(res.sessions);
      setActiveSession((prev) => {
        if (creatingNew) return null;
        if (prev) {
          const found = res.sessions.find((s) => s.id === prev.id);
          if (found) return found;
        }
        return res.sessions[0] || null;
      });
    } catch (err: any) {
      onShowToast(err.message || '加载头脑风暴记录失败');
    } finally {
      setLoadingList(false);
    }
  }, [effectiveProject, creatingNew, onShowToast]);

  useEffect(() => {
    void loadSessions();
  }, [effectiveProject]);

  // Accept incoming topic from Home "/" command or shortcut
  useEffect(() => {
    if (initialTopic && initialTopic.trim()) {
      setCreatingNew(true);
      setActiveSession(null);
      setTopicInput(initialTopic.trim());
      onConsumeInitialTopic?.();
    }
  }, [initialTopic, onConsumeInitialTopic]);

  // Accept deep-link session ID from ProjectHub
  useEffect(() => {
    if (!initialSessionId) return;
    let cancelled = false;
    api
      .getBrainstorm(initialSessionId)
      .then((res) => {
        if (cancelled) return;
        setCreatingNew(false);
        setActiveSession(res.session);
        setSessions((prev) =>
          prev.some((s) => s.id === res.session.id) ? prev : [res.session, ...prev],
        );
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) onConsumeInitialSessionId?.();
      });
    return () => {
      cancelled = true;
    };
  }, [initialSessionId, onConsumeInitialSessionId]);

  const syncSessionInList = useCallback((updated: BrainstormSession) => {
    setActiveSession(updated);
    setCreatingNew(false);
    setSessions((prev) => {
      const exists = prev.some((s) => s.id === updated.id);
      if (exists) return [updated, ...prev.filter((s) => s.id !== updated.id)];
      return [updated, ...prev];
    });
  }, []);

  const handleCreateSession = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const cleaned = topicInput.trim();
    if (cleaned.length < 2 || submittingSeed) return;
    setSubmittingSeed(true);
    try {
      const res = await api.createBrainstorm({
        project_id: effectiveProject,
        topic: cleaned,
        discipline,
        lens,
        ground_literature: groundLiterature,
      });
      const notice = sessionRequiresModelMessage(res.session, res.used_model);
      if (notice) {
        setModelNotice(notice);
        onShowToast('需要先配置可用的对话模型');
        return;
      }
      setModelNotice('');
      syncSessionInList(res.session);
      setTopicInput('');
      setCheckedIds([]);
      setDiscussSection('');
      setEditingDoc(false);
      onShowToast(`已生成 ${res.session.directions.length} 个科研方向并同步 brainstorm.md`);
    } catch (err: any) {
      if (isModelRelatedError(err)) setModelNotice(String(err?.message || '需要先配置可用的对话模型'));
      onShowToast(err.message || '启动头脑风暴失败');
    } finally {
      setSubmittingSeed(false);
    }
  };

  const handleSelectDirection = async (directionId: string) => {
    if (!activeSession || busyAction) return;
    setBusyAction('select');
    try {
      const res = await api.selectBrainstormDirection(activeSession.id, directionId);
      syncSessionInList(res.session);
      const picked = res.session.directions.find((d) => d.id === directionId);
      onShowToast(`已锁定主攻方向 ${picked?.letter || ''}，并同步更新 brainstorm.md`);
    } catch (err: any) {
      onShowToast(err.message || '选定方向失败');
    } finally {
      setBusyAction(null);
    }
  };

  const handleCritique = async () => {
    if (!activeSession || busyAction) return;
    setBusyAction('critique');
    try {
      const res = await api.critiqueBrainstorm(activeSession.id, {
        direction_ids: checkedIds.length ? checkedIds : [],
        ground_literature: activeSession.literature.length === 0,
      });
      const notice = sessionRequiresModelMessage(res.session, res.used_model);
      if (notice) {
        setModelNotice(notice);
        onShowToast('需要先配置可用的对话模型');
        return;
      }
      setModelNotice('');
      syncSessionInList(res.session);
      onShowToast('已完成虚拟审稿对抗与 Elo 排位更新');
    } catch (err: any) {
      if (isModelRelatedError(err)) setModelNotice(String(err?.message || '需要先配置可用的对话模型'));
      onShowToast(err.message || '审稿对抗失败');
    } finally {
      setBusyAction(null);
    }
  };

  const handleEvolve = async () => {
    if (!activeSession || checkedIds.length < 2 || busyAction) return;
    setBusyAction('evolve');
    try {
      const res = await api.evolveBrainstorm(activeSession.id, {
        direction_ids: checkedIds,
        focus: evolveFocus.trim(),
      });
      const notice = sessionRequiresModelMessage(res.session, res.used_model);
      if (notice) {
        setModelNotice(notice);
        onShowToast('需要先配置可用的对话模型');
        return;
      }
      setModelNotice('');
      syncSessionInList(res.session);
      setCheckedIds([]);
      setEvolveFocus('');
      setEvolvePanelOpen(false);
      onShowToast(`已跨方向融合出新方案：方向 ${res.new_direction.letter}「${res.new_direction.title}」`);
    } catch (err: any) {
      if (isModelRelatedError(err)) setModelNotice(String(err?.message || '需要先配置可用的对话模型'));
      onShowToast(err.message || '假说融合失败');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDiscuss = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!activeSession || !discussInput.trim() || busyAction) return;
    setBusyAction('discuss');
    try {
      const res = await api.discussBrainstorm(activeSession.id, {
        message: discussInput.trim(),
        section: discussSection,
      });
      const notice = sessionRequiresModelMessage(res.session, res.used_model);
      if (notice) {
        setModelNotice(notice);
        onShowToast('需要先配置可用的对话模型');
        return;
      }
      setModelNotice('');
      syncSessionInList(res.session);
      setDiscussInput('');
      setShowMessages(true);
      onShowToast('已回应讨论并同步至 brainstorm.md');
    } catch (err: any) {
      if (isModelRelatedError(err)) setModelNotice(String(err?.message || '需要先配置可用的对话模型'));
      onShowToast(err.message || '讨论请求失败');
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveDoc = async () => {
    if (!activeSession || busyAction) return;
    setBusyAction('doc');
    try {
      const res = await api.updateBrainstormDocument(activeSession.id, { document_md: docDraft });
      syncSessionInList(res.session);
      setEditingDoc(false);
      onShowToast('已保存 brainstorm.md 修改');
    } catch (err: any) {
      onShowToast(err.message || '保存文档失败');
    } finally {
      setBusyAction(null);
    }
  };

  const handleResyncDoc = async () => {
    if (!activeSession || busyAction) return;
    setBusyAction('doc');
    try {
      const res = await api.updateBrainstormDocument(activeSession.id, { resync: true });
      syncSessionInList(res.session);
      setDocDraft(res.session.document_md);
      onShowToast('已按最新方向与审稿状态重新同步 brainstorm.md');
    } catch (err: any) {
      onShowToast(err.message || '同步文档失败');
    } finally {
      setBusyAction(null);
    }
  };

  const handlePromoteExploration = async () => {
    if (!activeSession || busyAction) return;
    setBusyAction('promote');
    try {
      const res = await api.promoteBrainstormToExploration(activeSession.id);
      onShowToast(`已推送「${res.node.title}」到自主探索树`);
      onPromotedToDiscovery(res.project_id);
    } catch (err: any) {
      onShowToast(err.message || '推送至自主探索树失败');
    } finally {
      setBusyAction(null);
    }
  };

  const availableCouncilModels = useMemo(() => {
    const list: {
      id: string;
      engine: 'api' | 'cli';
      name: string;
      model: string;
      role: string;
      isLocal: boolean;
      ready: boolean;
      version?: string;
    }[] = [];
    if (config) {
      list.push({
        id: 'primary',
        engine: 'api',
        name: `主模型 · ${config.chat.model}`,
        model: config.chat.model,
        role: '主模型综合推演',
        isLocal: config.chat.base_url.startsWith('http://127.0.0.1') || config.chat.base_url.startsWith('http://localhost'),
        ready: config.chat.has_api_key || config.chat.base_url.startsWith('http://127.0.0.1') || config.chat.base_url.startsWith('http://localhost'),
      });
      for (const mp of config.model_pool || []) {
        if (!mp.enabled) continue;
        list.push({
          id: mp.id,
          engine: 'api',
          name: mp.name,
          model: mp.model,
          role: mp.role_hint,
          isLocal: mp.is_local,
          ready: mp.has_api_key || mp.is_local,
        });
      }
    }
    for (const a of cliAgents || []) {
      if (!a.enabled) continue;
      list.push({
        id: `cli:${a.id}`,
        engine: 'cli',
        name: a.name,
        model: a.default_model || a.kind,
        role: a.role_hint,
        isLocal: a.is_local,
        ready: Boolean(a.detected),
        version: a.version,
      });
    }
    return list;
  }, [config, cliAgents]);

  useEffect(() => {
    if (selectedCouncilModels.length === 0 && availableCouncilModels.length > 0) {
      const readyIds = availableCouncilModels.filter((m) => m.ready).map((m) => m.id);
      setSelectedCouncilModels((readyIds.length ? readyIds : availableCouncilModels.map((m) => m.id)).slice(0, 4));
    }
  }, [availableCouncilModels]);

  const handleRunRoundtable = async () => {
    if (!activeSession || busyAction) return;
    setBusyAction('roundtable');
    try {
      const res = await api.roundtableBrainstorm(activeSession.id, {
        profile_ids: selectedCouncilModels,
        question: councilQuestion.trim(),
        section: discussSection,
        enable_critique: councilCritique,
        promote_as_direction: councilPromoteDir,
      });
      const rt = res.roundtable;
      const hasRealRoundtableEntry = Boolean(rt?.entries?.some((e) => e.source !== 'offline_role'));
      const rtNotice =
        rt && (rt.requires_model || rt.phase === 'requires_model')
          ? rt.model_error || '当前操作需要可用的对话模型，请先在设置中配置模型后重试。'
          : rt && rt.entries.length > 0 && !hasRealRoundtableEntry
            ? '当前操作需要可用的对话模型，未生成本地替代圆桌发言。请先在设置中配置模型后重试。'
            : sessionRequiresModelMessage(res.session);
      if (rtNotice) {
        setModelNotice(rtNotice);
        setRoundtableOpen(false);
        onShowToast('需要先配置可用的对话模型');
        return;
      }
      setModelNotice('');
      syncSessionInList(res.session);
      setCouncilQuestion('');
      setRoundtableOpen(false);
      setShowMessages(true);
      onShowToast(
        councilPromoteDir
          ? `多模型圆桌完成（${res.roundtable.entries.length} 位模型），已沉淀新共识方向并同步 brainstorm.md`
          : `多模型圆桌完成（${res.roundtable.entries.length} 位模型），已同步 brainstorm.md`,
      );
    } catch (err: any) {
      if (isModelRelatedError(err)) setModelNotice(String(err?.message || '需要先配置可用的对话模型'));
      onShowToast(err.message || '多模型圆桌讨论失败');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteSession = async (id: string, e?: React.MouseEvent) => {
    e?.stopPropagation();
    const ok = await confirm({
      title: '删除这条头脑风暴记录？',
      description: '删除后无法恢复该讨论记录。',
      confirmLabel: '确认删除',
      danger: true,
    });
    if (!ok) return;
    try {
      await api.deleteBrainstorm(id);
      setSessions((prev) => {
        const remaining = prev.filter((s) => s.id !== id);
        if (activeSession?.id === id) {
          setActiveSession(remaining[0] || null);
          if (!remaining.length) setCreatingNew(true);
        }
        return remaining;
      });
      onShowToast('已删除头脑风暴记录');
    } catch (err: any) {
      onShowToast(err.message || '删除失败');
    }
  };

  const triggerSectionDiscuss = (sectionLabel: string, presetPrompt?: string) => {
    setDiscussSection(sectionLabel);
    if (presetPrompt) setDiscussInput(presetPrompt);
    window.setTimeout(() => discussInputRef.current?.focus(), 40);
  };

  const toggleChecked = (dirId: string) => {
    setCheckedIds((prev) => (prev.includes(dirId) ? prev.filter((x) => x !== dirId) : [...prev, dirId]));
  };

  const primaryDirection = useMemo(() => {
    if (!activeSession?.directions.length) return null;
    return (
      activeSession.directions.find((d) => d.id === activeSession.selected_direction_id) ||
      [...activeSession.directions].sort((a, b) => b.elo - a.elo)[0]
    );
  }, [activeSession]);

  const parsedDoc = useMemo(() => parseDocSections(activeSession?.document_md || ''), [activeSession?.document_md]);

  const activeStageIndex = activeSession
    ? STAGE_STEPS.findIndex((s) => s.id === activeSession.stage)
    : 0;

  const renderModelNotice = (text: string) => (
    <div
      data-testid="brainstorm-model-required"
      role="status"
      className="rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px] dl-status-warn"
    >
      <span className="flex items-start gap-2 min-w-0">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
        <span className="min-w-0 leading-relaxed">{text}</span>
      </span>
      {onOpenModelSettings && (
        <button
          type="button"
          onClick={onOpenModelSettings}
          className="dl-btn dl-btn-sm dl-btn-primary shrink-0"
        >
          前往设置配置模型
        </button>
      )}
    </div>
  );

  const activeNotice =
    modelNotice || (activeSession ? sessionRequiresModelMessage(activeSession) : '');

  // =========================================================================
  // VIEW 1: Empty / New Brainstorm Seed View (serene opening)
  // =========================================================================
  if (creatingNew || (!activeSession && !loadingList)) {
    return (
      <div className="h-full overflow-y-auto flex flex-col items-center justify-center px-5 sm:px-8 py-10">
        <WorkspaceHeaderSlot
          leading={<Lightbulb className="h-4 w-4" style={{ color: 'var(--dl-text-secondary)' }} />}
          title="头脑风暴"
          badge={sessions.length > 0 ? <Badge size="sm" mono>{sessions.length}</Badge> : undefined}
          actions={
            sessions.length > 0 ? (
              <button
                type="button"
                onClick={() => {
                  setCreatingNew(false);
                  setActiveSession(sessions[0]);
                }}
                className="dl-btn dl-btn-outline dl-btn-sm"
              >
                <ChevronRight className="h-3.5 w-3.5 rotate-180" />
                <span className="hidden sm:inline">返回最近</span>
              </button>
            ) : (
              <span className="hidden lg:inline text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                {config?.chat.has_api_key ? config.chat.model : '需先配置对话模型'}
              </span>
            )
          }
        />

        {modelNotice && (
          <div className="w-full max-w-[680px] mb-3 dl-fade-up">{renderModelNotice(modelNotice)}</div>
        )}

        <div className="w-full max-w-[680px] flex flex-col items-center dl-fade-up">
          {/* Calm Home-Aligned Headline */}
          <h1 className="dl-page-title text-[20px] font-semibold text-center mb-2">
            从模糊灵感到可证伪假说
          </h1>
          <p className="text-[13px] text-center max-w-lg mb-6" style={{ color: 'var(--dl-text-secondary)' }}>
            输入初步想法，自动锚定公开文献、对比 4 个差异化方向并沉淀为实时可讨论的 <code className="font-mono text-[12px]">brainstorm.md</code>。
          </p>

          {/* Main Floating Seed Composer */}
          <form onSubmit={handleCreateSession} className="w-full dl-composer rounded-xl px-4 pt-3.5 pb-3 space-y-3">
            <textarea
              rows={3}
              value={topicInput}
              onChange={(e) => setTopicInput(e.target.value)}
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                  e.preventDefault();
                  void handleCreateSession();
                }
              }}
              placeholder="描述你的初步研究灵感、想攻克的实验难题，或觉得现有方法不对劲的地方…"
              className="dl-input-bare w-full bg-transparent text-[14.5px] leading-[1.6] outline-none resize-none placeholder:text-[var(--dl-text-muted)]"
              style={{ color: 'var(--dl-text)', minHeight: 78 }}
            />

            {/* Lens Switcher */}
            <div className="overflow-x-auto no-scrollbar">
              <SegmentedControl
                mode="radiogroup"
                size="sm"
                ariaLabel="思考视角"
                value={lens}
                onChange={setLens}
                options={LENS_OPTIONS.map((opt) => ({
                  value: opt.id,
                  label: opt.label,
                  title: opt.desc,
                }))}
              />
            </div>

            {/* Bottom controls inside card */}
            <div
              className="flex flex-wrap items-center justify-between gap-2.5 pt-2.5 border-t"
              style={{ borderColor: 'var(--dl-border-soft)' }}
            >
              <div className="flex flex-wrap items-center gap-3">
                <select
                  aria-label="学科领域"
                  value={discipline}
                  onChange={(e) => setDiscipline(e.target.value)}
                  className="h-[28px] rounded-md px-2.5 text-[12.5px] border outline-none cursor-pointer"
                  style={{
                    backgroundColor: 'var(--dl-wash-bg)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text)',
                  }}
                >
                  {DISCIPLINES.map((d) => (
                    <option key={d} value={d} style={{ backgroundColor: 'var(--dl-card)', color: 'var(--dl-text)' }}>
                      {d}
                    </option>
                  ))}
                </select>

                <label className="inline-flex items-center gap-1.5 text-[12.5px] cursor-pointer select-none" style={{ color: 'var(--dl-text-secondary)' }}>
                  <input
                    type="checkbox"
                    checked={groundLiterature}
                    onChange={(e) => setGroundLiterature(e.target.checked)}
                    style={{ accentColor: 'var(--dl-accent)' }}
                  />
                  <span>锚定公开文献</span>
                </label>
              </div>

              <button
                type="submit"
                disabled={submittingSeed || topicInput.trim().length < 2}
                className="dl-btn dl-btn-primary dl-btn-sm"
              >
                {submittingSeed ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    发散中…
                  </>
                ) : (
                  <>
                    <Lightbulb className="h-3.5 w-3.5" />
                    开始头脑风暴
                  </>
                )}
              </button>
            </div>
          </form>

          {/* Quiet Hairline Starter Topic Strips */}
          <div className="w-full mt-6 space-y-1.5">
            <div className="text-[11.5px] pl-1" style={{ color: 'var(--dl-text-muted)' }}>
              示范议题
            </div>
            <div className="dl-hairline-list">
              {STARTER_TOPICS.map((st) => (
                <button
                  key={st.label}
                  type="button"
                  onClick={() => {
                    setDiscipline(st.discipline);
                    setTopicInput(st.topic);
                  }}
                  className="w-full px-2 py-2.5 flex items-center justify-between gap-3 text-left rounded-md"
                >
                  <div className="min-w-0 flex items-center gap-2.5">
                    <span className="text-[12.5px] font-medium shrink-0" style={{ color: 'var(--dl-text)' }}>
                      {st.label}
                    </span>
                    <span className="text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                      {st.topic}
                    </span>
                  </div>
                  <ChevronRight className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (loadingList && !activeSession) {
    return (
      <div className="h-full flex items-center justify-center gap-2 text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载头脑风暴工作台…
      </div>
    );
  }

  if (!activeSession) return null;

  // =========================================================================
  // VIEW 2: Active 2-Pane Brainstorm Canvas + Living brainstorm.md Sidecar
  // =========================================================================
  return (
    <div className="h-full flex flex-col overflow-hidden relative">
      <WorkspaceHeaderSlot
        leading={<Lightbulb className="h-4 w-4" style={{ color: 'var(--dl-text-secondary)' }} />}
        title={
          <button
            type="button"
            onClick={() => setShowHistoryMenu((v) => !v)}
            className="inline-flex items-center gap-1.5 px-1.5 py-0.5 -ml-1.5 rounded-md max-w-[240px] sm:max-w-[300px] dl-interactive hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text)' }}
          >
            <span className="truncate text-[13.5px] font-medium">{activeSession.title}</span>
            <ChevronDown className="h-3.5 w-3.5 shrink-0 opacity-65" />
          </button>
        }
        center={
          <div className="hidden xl:flex items-center gap-1">
            {STAGE_STEPS.map((st, idx) => {
              const passed = idx <= activeStageIndex;
              const current = idx === activeStageIndex;
              return (
                <React.Fragment key={st.id}>
                  <span
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[5px] text-[11.5px]"
                    style={{
                      backgroundColor: current ? 'var(--dl-sel)' : 'transparent',
                      color: current ? 'var(--dl-text)' : passed ? 'var(--dl-text-secondary)' : 'var(--dl-text-muted)',
                      fontWeight: current ? 500 : 400,
                    }}
                  >
                    <span className="dl-tabular">{st.num}</span>
                    <span>{st.label}</span>
                  </span>
                  {idx < STAGE_STEPS.length - 1 && (
                    <ChevronRight className="h-3 w-3" style={{ color: 'var(--dl-border-strong)' }} />
                  )}
                </React.Fragment>
              );
            })}
          </div>
        }
        actions={
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => {
                setCreatingNew(true);
                setShowHistoryMenu(false);
                setCheckedIds([]);
                setDiscussSection('');
                setEditingDoc(false);
              }}
              className="dl-btn dl-btn-outline dl-btn-sm"
            >
              <Plus className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">新构思</span>
            </button>
            <button
              type="button"
              onClick={() => setShowDocPane((v) => !v)}
              className="dl-btn dl-btn-outline dl-btn-sm"
              style={
                showDocPane
                  ? { borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-sel)' }
                  : undefined
              }
              title="切换 brainstorm.md 文档侧栏"
            >
              {showDocPane ? <PanelRightClose className="h-3.5 w-3.5" /> : <PanelRightOpen className="h-3.5 w-3.5" />}
              <span className="hidden md:inline font-mono text-[12px]">brainstorm.md</span>
            </button>
          </div>
        }
      />

      {showHistoryMenu && (
        <div className="dl-popover dl-pop-in absolute left-3 top-2 z-40 w-80 rounded-xl p-2 space-y-1">
          <div className="px-2.5 py-1 flex items-center justify-between">
            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              历史头脑风暴 ({sessions.length})
            </span>
            <button
              type="button"
              onClick={() => setShowHistoryMenu(false)}
              className="p-0.5 rounded hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="max-h-64 overflow-y-auto dl-hairline-list">
            {sessions.map((s) => {
              const isCur = s.id === activeSession.id;
              return (
                <div
                  key={s.id}
                  onClick={() => {
                    setActiveSession(s);
                    setCheckedIds([]);
                    setDiscussSection('');
                    setEditingDoc(false);
                    setShowHistoryMenu(false);
                  }}
                  className="group flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg cursor-pointer dl-interactive hover:bg-[var(--dl-hover)]"
                  style={{
                    backgroundColor: isCur ? 'var(--dl-sel)' : undefined,
                  }}
                >
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                      {s.title}
                    </div>
                    <div className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                      {s.discipline} · {s.directions.length} 个方向
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={(e) => void handleDeleteSession(s.id, e)}
                    className="opacity-0 group-hover:opacity-100 p-1 rounded hover:text-[var(--dl-status-err)] transition"
                    title="删除记录"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Main 2-Pane Split Content */}
      <div className="flex-1 min-h-0 flex overflow-hidden">
        {/* LEFT PANE: Direction Cards + Co-Scientist Actions + Section Discuss */}
        <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
          <div className="flex-1 overflow-y-auto px-5 sm:px-6 py-5 space-y-5">
            {activeNotice && renderModelNotice(activeNotice)}

            {/* Topic Summary & Co-Scientist Toolbar */}
            <div className="dl-card rounded-xl p-4 space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1 min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    <span>{activeSession.discipline}</span>
                    <span>·</span>
                    <span>{LENS_OPTIONS.find((l) => l.id === activeSession.lens)?.label || '多维发散'}</span>
                    <span>·</span>
                    <span>{activeSession.directions.length} 个候选方向</span>
                  </div>
                  <p className="text-[14.5px] leading-relaxed" style={{ color: 'var(--dl-text)' }}>
                    {activeSession.topic}
                  </p>
                </div>
              </div>

              {/* Action Buttons Row */}
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={() => void handleCritique()}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[13.5px] font-medium border transition hover:bg-[var(--dl-hover)] disabled:opacity-50"
                  style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                >
                  {busyAction === 'critique' ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Scale className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                  )}
                  审稿对抗与 Elo 排位
                </button>

                <button
                  type="button"
                  disabled={checkedIds.length < 2 || Boolean(busyAction)}
                  onClick={() => setEvolvePanelOpen((v) => !v)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[13.5px] font-medium border transition disabled:opacity-45"
                  style={{
                    borderColor: checkedIds.length >= 2 ? 'var(--dl-accent)' : 'var(--dl-border)',
                    backgroundColor: checkedIds.length >= 2 ? 'var(--dl-accent-soft)' : undefined,
                    color: 'var(--dl-text)',
                  }}
                  title="勾选 2 个以上方向卡片即可进行交叉融合演化"
                >
                  <GitMerge className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                  跨方向融合演化 {checkedIds.length > 0 ? `(${checkedIds.length})` : ''}
                </button>

                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={() => setRoundtableOpen((v) => !v)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[13.5px] font-medium border transition hover:bg-[var(--dl-hover)]"
                  style={{
                    borderColor: roundtableOpen ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
                    backgroundColor: roundtableOpen ? 'var(--dl-accent-soft)' : undefined,
                    color: 'var(--dl-text)',
                  }}
                >
                  {busyAction === 'roundtable' ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Users className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                  )}
                  多模型圆桌讨论
                </button>

                <button
                  type="button"
                  onClick={() => setShowLitDrawer((v) => !v)}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-[13.5px] border transition hover:bg-[var(--dl-hover)] ml-auto"
                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                >
                  <BookOpen className="h-4 w-4" />
                  文献锚点 ({activeSession.literature.length})
                  <ChevronDown className={`h-3.5 w-3.5 transition-transform ${showLitDrawer ? 'rotate-180' : ''}`} />
                </button>
              </div>

              {/* Inline Evolve Fusion Bar */}
              {evolvePanelOpen && checkedIds.length >= 2 && (
                <div
                  className="rounded-lg p-3 flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5 dl-fade-up"
                  style={{ backgroundColor: 'var(--dl-wash-bg)' }}
                >
                  <input
                    value={evolveFocus}
                    onChange={(e) => setEvolveFocus(e.target.value)}
                    placeholder="可选：填写希望重点保留或融合的约束（如「低样本高效」「可解释性优先」）…"
                    className="flex-1 bg-transparent text-[13.5px] outline-none px-1"
                    style={{ color: 'var(--dl-text)' }}
                  />
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => setEvolvePanelOpen(false)}
                      className="px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                      style={{ color: 'var(--dl-text-secondary)' }}
                    >
                      取消
                    </button>
                    <button
                      type="button"
                      disabled={busyAction === 'evolve'}
                      onClick={() => void handleEvolve()}
                      className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-[13px] font-medium"
                      style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                    >
                      {busyAction === 'evolve' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <GitMerge className="h-3.5 w-3.5" />}
                      生成融合方向
                    </button>
                  </div>
                </div>
              )}

              {/* Inline Multi-Model Roundtable Drawer */}
              {roundtableOpen && (
                <div
                  className="rounded-lg p-3.5 space-y-3 dl-fade-up"
                  style={{ backgroundColor: 'var(--dl-wash-bg)' }}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[13.5px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                      <Users className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                      选择参与圆桌的 API 模型与本机 CLI 智能体（可自由混搭）
                    </span>
                    <div className="flex items-center gap-3">
                      <button
                        type="button"
                        onClick={onOpenModelPool}
                        className="text-[12.5px] hover:underline"
                        style={{ color: 'var(--dl-accent)' }}
                      >
                        + 多模型池
                      </button>
                      <button
                        type="button"
                        onClick={onOpenCliSettings}
                        className="text-[12.5px] hover:underline"
                        style={{ color: 'var(--dl-accent)' }}
                      >
                        + CLI 智能体与密钥
                      </button>
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="flex flex-wrap gap-1.5">
                      {availableCouncilModels
                        .filter((m) => m.engine === 'api')
                        .map((m) => {
                          const picked = selectedCouncilModels.includes(m.id);
                          return (
                            <button
                              key={m.id}
                              type="button"
                              onClick={() =>
                                setSelectedCouncilModels((prev) =>
                                  prev.includes(m.id) ? prev.filter((x) => x !== m.id) : [...prev, m.id],
                                )
                              }
                              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[5px] text-[12px] border transition ${
                                picked ? 'dl-btn-primary' : ''
                              }`}
                              style={{
                                backgroundColor: picked ? undefined : 'var(--dl-card)',
                                color: picked ? undefined : 'var(--dl-text-secondary)',
                                borderColor: picked ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
                              }}
                            >
                              {picked && <Check className="h-3 w-3" />}
                              <span>{m.name}</span>
                              {!m.ready && <span className="opacity-70">(未填密钥)</span>}
                            </button>
                          );
                        })}
                    </div>

                    {availableCouncilModels.some((m) => m.engine === 'cli') && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11.5px] font-medium mr-1" style={{ color: 'var(--dl-text-muted)' }}>
                          本机 CLI 智能体:
                        </span>
                        {availableCouncilModels
                          .filter((m) => m.engine === 'cli')
                          .map((m) => {
                            const picked = selectedCouncilModels.includes(m.id);
                            return (
                              <button
                                key={m.id}
                                type="button"
                                onClick={() =>
                                  setSelectedCouncilModels((prev) =>
                                    prev.includes(m.id) ? prev.filter((x) => x !== m.id) : [...prev, m.id],
                                  )
                                }
                                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[5px] text-[12px] border transition ${
                                  picked ? 'dl-btn-primary' : ''
                                }`}
                                style={{
                                  backgroundColor: picked ? undefined : 'var(--dl-card)',
                                  color: picked ? undefined : 'var(--dl-text-secondary)',
                                  borderColor: picked ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
                                  opacity: m.ready ? 1 : 0.6,
                                }}
                                title={m.ready ? `${m.role} (${m.version || '已探测'})` : '未检测到本机安装'}
                              >
                                <span
                                  className="h-1.5 w-1.5 rounded-full"
                                  style={{ backgroundColor: m.ready ? 'var(--dl-status-ok)' : 'var(--dl-status-warn)' }}
                                />
                                <Terminal className="h-3 w-3" />
                                <span>{m.name}</span>
                                {!m.ready && <span className="opacity-70">(未安装)</span>}
                              </button>
                            );
                          })}
                      </div>
                    )}
                  </div>

                  <input
                    value={councilQuestion}
                    onChange={(e) => setCouncilQuestion(e.target.value)}
                    placeholder="可选：输入圆桌聚焦辩题（留空则对比当前全部候选方向并指出核心实验破绽）…"
                    className="w-full rounded-xl border px-3 py-2 text-[13.5px] outline-none"
                    style={{
                      backgroundColor: 'var(--dl-card)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  />

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-4 text-[13px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      <label className="inline-flex items-center gap-1.5 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={councilCritique}
                          onChange={(e) => setCouncilCritique(e.target.checked)}
                          style={{ accentColor: 'var(--dl-accent)' }}
                        />
                        <span>启用模型间交叉质询</span>
                      </label>
                      <label className="inline-flex items-center gap-1.5 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={councilPromoteDir}
                          onChange={(e) => setCouncilPromoteDir(e.target.checked)}
                          style={{ accentColor: 'var(--dl-accent)' }}
                        />
                        <span>将圆桌共识转为新候选方向卡</span>
                      </label>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setRoundtableOpen(false)}
                        className="px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                        style={{ color: 'var(--dl-text-secondary)' }}
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        disabled={busyAction === 'roundtable'}
                        onClick={() => void handleRunRoundtable()}
                        className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-[13px] font-medium"
                        style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                      >
                        {busyAction === 'roundtable' ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <GitMerge className="h-3.5 w-3.5" />
                        )}
                        启动多模型圆桌
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {/* Collapsible Grounded Literature Anchors */}
              {showLitDrawer && (
                <div className="pt-2 border-t space-y-2 dl-fade-up" style={{ borderColor: 'var(--dl-border)' }}>
                  {activeSession.literature.length === 0 ? (
                    <div className="text-[13px] py-2" style={{ color: 'var(--dl-text-muted)' }}>
                      当前尚未拉取公开文献。点击「审稿对抗与 Elo 排位」时会自动尝试检索 OpenAlex / arXiv 锚点文献。
                    </div>
                  ) : (
                    activeSession.literature.map((paper) => (
                      <div
                        key={`${paper.number}-${paper.title}`}
                        className="rounded-lg p-3 text-[13px] space-y-1"
                        style={{ backgroundColor: 'var(--dl-wash-bg)' }}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="font-medium leading-snug" style={{ color: 'var(--dl-text)' }}>
                            [{paper.number}] {paper.title}
                          </div>
                          {paper.url && (
                            <a
                              href={paper.url}
                              target="_blank"
                              rel="noreferrer"
                              className="shrink-0 p-1 rounded hover:bg-[var(--dl-hover)]"
                              style={{ color: 'var(--dl-accent)' }}
                              title="打开文献来源"
                            >
                              <ExternalLink className="h-3.5 w-3.5" />
                            </a>
                          )}
                        </div>
                        <div className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                          {[paper.year, paper.venue, paper.authors.slice(0, 3).join(', ')].filter(Boolean).join(' · ')}
                        </div>
                        {paper.abstract && (
                          <p className="text-[12.5px] line-clamp-2 leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                            {paper.abstract}
                          </p>
                        )}
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>

            {/* Direction Choice Cards Grid (only real model-generated directions are rendered) */}
            {!activeNotice && activeSession.directions.length > 0 && (
            <div className={`grid gap-4 ${showDocPane ? 'grid-cols-1 2xl:grid-cols-2' : 'grid-cols-1 xl:grid-cols-2'}`}>
              {activeSession.directions.map((dir) => {
                const isSelected = activeSession.selected_direction_id === dir.id;
                const isChecked = checkedIds.includes(dir.id);
                return (
                  <article
                    key={dir.id}
                    className="dl-card rounded-xl p-4 flex flex-col justify-between gap-3.5 transition"
                    style={{
                      borderColor: isSelected
                        ? 'var(--dl-accent)'
                        : isChecked
                          ? 'var(--dl-accent-border)'
                          : 'var(--dl-border)',
                      boxShadow: isSelected ? '0 0 0 1px var(--dl-accent)' : undefined,
                    }}
                  >
                    <div className="space-y-3">
                      {/* Card Header */}
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <span
                            className="inline-flex items-center justify-center h-6 px-2 rounded-lg text-[12.5px] font-semibold shrink-0"
                            style={{
                              backgroundColor: isSelected ? 'var(--dl-accent)' : 'var(--dl-subtle)',
                              color: isSelected ? 'var(--dl-accent-fg)' : 'var(--dl-text)',
                            }}
                          >
                            方向 {dir.letter}
                          </span>
                          <span
                            className="text-[12.5px] truncate px-2 py-0.5 rounded-md"
                            style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                          >
                            {dir.angle}
                          </span>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <span
                            className="font-mono text-[12.5px] font-medium px-2 py-0.5 rounded-md"
                            style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-text)' }}
                            title="虚拟审稿 Elo 排位分"
                          >
                            Elo {dir.elo}
                          </span>
                          <label
                            className="inline-flex items-center gap-1 text-[12.5px] cursor-pointer select-none"
                            style={{ color: 'var(--dl-text-muted)' }}
                            title="勾选参与多方向融合演化"
                          >
                            <input
                              type="checkbox"
                              checked={isChecked}
                              onChange={() => toggleChecked(dir.id)}
                              style={{ accentColor: 'var(--dl-accent)' }}
                            />
                            <span>融合</span>
                          </label>
                        </div>
                      </div>

                      {/* Title */}
                      <h3 className="text-[16px] font-semibold leading-snug" style={{ color: 'var(--dl-text)' }}>
                        {dir.title}
                      </h3>

                      {/* Compact 3-Metric Score Strip */}
                      <div className="grid grid-cols-3 gap-2">
                        {[
                          { label: '新颖性', val: dir.novelty },
                          { label: '可行性', val: dir.feasibility },
                          { label: '影响力', val: dir.impact },
                        ].map((metric) => (
                          <div key={metric.label} className="space-y-1">
                            <div className="flex items-center justify-between text-[12.5px]">
                              <span style={{ color: 'var(--dl-text-muted)' }}>{metric.label}</span>
                              <span className="font-mono font-medium" style={{ color: 'var(--dl-text)' }}>
                                {metric.val}
                              </span>
                            </div>
                            <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--dl-subtle)' }}>
                              <div
                                className="h-full rounded-full"
                                style={{
                                  width: `${Math.min(100, metric.val * 10)}%`,
                                  backgroundColor: 'var(--dl-accent)',
                                  opacity: 0.8,
                                }}
                              />
                            </div>
                          </div>
                        ))}
                      </div>

                      {/* Hypothesis & Method */}
                      <div className="space-y-2 text-[13.5px] leading-relaxed">
                        <div>
                          <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                            核心假说：
                          </span>
                          <span style={{ color: 'var(--dl-text-secondary)' }}>{dir.hypothesis}</span>
                        </div>
                        <div>
                          <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                            验证路径：
                          </span>
                          <span style={{ color: 'var(--dl-text-secondary)' }}>{dir.method}</span>
                        </div>
                        {dir.critique && (
                          <div
                            className="rounded-lg px-3 py-2 text-[12.5px]"
                            style={{
                              backgroundColor: 'var(--dl-wash-bg)',
                              color: 'var(--dl-text-secondary)',
                            }}
                          >
                            <span className="font-medium" style={{ color: 'var(--dl-status-warn)' }}>审稿视角：</span>
                            {dir.critique}
                          </div>
                        )}
                      </div>
                    </div>

                    {/* Card Footer Actions */}
                    <div
                      className="flex items-center justify-between gap-2 pt-3 border-t"
                      style={{ borderColor: 'var(--dl-border)' }}
                    >
                      <button
                        type="button"
                        onClick={() => triggerSectionDiscuss(`方向 ${dir.letter}：${dir.title}`)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[13px] transition hover:bg-[var(--dl-hover)]"
                        style={{ color: 'var(--dl-text-secondary)' }}
                      >
                        <MessageSquare className="h-3.5 w-3.5" />
                        讨论此方向
                      </button>

                      <button
                        type="button"
                        disabled={busyAction === 'select'}
                        onClick={() => void handleSelectDirection(dir.id)}
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-[13.5px] font-medium transition"
                        style={{
                          backgroundColor: isSelected ? 'var(--dl-accent)' : 'var(--dl-subtle)',
                          color: isSelected ? 'var(--dl-accent-fg)' : 'var(--dl-text)',
                        }}
                      >
                        {isSelected ? (
                          <>
                            <Check className="h-3.5 w-3.5" />
                            已锁定主攻
                          </>
                        ) : (
                          <>
                            选定此方向
                            <ArrowUpRight className="h-3.5 w-3.5" />
                          </>
                        )}
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
            )}

            {/* Downstream Research Execution Handoff Strip */}
            {!activeNotice && primaryDirection && (
              <div
                className="dl-card rounded-xl p-4 space-y-3"
                style={{
                  borderColor: activeSession.selected_direction_id ? 'var(--dl-accent-border)' : 'var(--dl-border)',
                }}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[14px] font-medium" style={{ color: 'var(--dl-text)' }}>
                    {activeSession.selected_direction_id
                      ? `立项流转 · 已锁定「方向 ${primaryDirection.letter}：${primaryDirection.title}」`
                      : `快速立项 · 当前 Elo 最高「方向 ${primaryDirection.letter}：${primaryDirection.title}」`}
                  </div>
                  <span className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    一键将假说与验证路径送入下游科研模块
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      onSendToFocused(buildFocusedPrompt(activeSession, primaryDirection), primaryDirection.title)
                    }
                    className="inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-xl text-[13.5px] font-medium transition"
                    style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                  >
                    <FlaskConical className="h-4 w-4 shrink-0" />
                    送入专注科研
                  </button>

                  <button
                    type="button"
                    disabled={busyAction === 'promote'}
                    onClick={() => void handlePromoteExploration()}
                    className="inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-xl text-[13.5px] font-medium border transition hover:bg-[var(--dl-hover)] disabled:opacity-50"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    {busyAction === 'promote' ? (
                      <Loader2 className="h-4 w-4 animate-spin shrink-0" />
                    ) : (
                      <Compass className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                    )}
                    <span className="whitespace-nowrap">送入探索树</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => onSendToPaper(buildPaperTopic(activeSession, primaryDirection))}
                    className="inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-xl text-[13.5px] font-medium border transition hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    <BookOpen className="h-4 w-4 shrink-0" />
                    前往论文工坊
                  </button>

                  <button
                    type="button"
                    onClick={() => onSendToImages(buildImagePrompt(activeSession, primaryDirection))}
                    className="inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-xl text-[13.5px] font-medium border transition hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    <ImageIcon className="h-4 w-4 shrink-0" />
                    转入科研绘图
                  </button>
                </div>
              </div>
            )}

            {/* Discussion Thread (if any) */}
            {activeSession.messages.length > 0 && (
              <div className="dl-card rounded-xl p-4 space-y-3">
                <button
                  type="button"
                  onClick={() => setShowMessages((v) => !v)}
                  className="w-full flex items-center justify-between text-[13.5px] font-medium"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <span className="flex items-center gap-2">
                    <MessageSquare className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                    分节研讨记录 ({activeSession.messages.length})
                  </span>
                  <ChevronDown className={`h-4 w-4 transition-transform ${showMessages ? 'rotate-180' : ''}`} />
                </button>
                {showMessages && (
                  <div className="space-y-3 pt-1">
                    {activeSession.messages.slice(-8).map((msg) => (
                      <div
                        key={msg.id}
                        className="rounded-xl p-3 text-[13.5px] leading-relaxed"
                        style={{
                          backgroundColor: msg.role === 'user' ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        <div className="flex items-center gap-2 text-[12px] mb-1" style={{ color: 'var(--dl-text-muted)' }}>
                          <span>{msg.role === 'user' ? '研究者' : 'ProbeLab 顾问'}</span>
                          {msg.section && (
                            <span
                              className="px-2 py-0.5 rounded-[5px] text-[11.5px]"
                              style={{ backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-secondary)' }}
                            >
                              {msg.section}
                            </span>
                          )}
                        </div>
                        {msg.roundtable ? (
                          <CouncilView council={msg.roundtable} showSynthesis onOpenSettings={onOpenModelSettings} />
                        ) : msg.role === 'assistant' ? (
                          <MarkdownRenderer content={msg.content} />
                        ) : (
                          <div>{msg.content}</div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Bottom Floating Section-Discuss Composer */}
          <form
            onSubmit={handleDiscuss}
            className="px-5 sm:px-6 py-3 border-t shrink-0"
            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-bg)' }}
          >
            {discussSection && (
              <div className="mb-2 flex items-center gap-2">
                <span
                  className="inline-flex items-center gap-1.5 rounded-[5px] px-2.5 py-0.5 text-[12px] border"
                  style={{
                    backgroundColor: 'var(--dl-accent-soft)',
                    borderColor: 'var(--dl-accent-border)',
                    color: 'var(--dl-text)',
                  }}
                >
                  <MessageSquare className="h-3 w-3" style={{ color: 'var(--dl-accent)' }} />
                  <span>正在讨论：{discussSection}</span>
                  <button
                    type="button"
                    onClick={() => setDiscussSection('')}
                    className="opacity-70 hover:opacity-100"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              </div>
            )}

            <div className="dl-composer rounded-xl px-3.5 py-2 flex items-center gap-2">
              <input
                ref={discussInputRef}
                value={discussInput}
                onChange={(e) => setDiscussInput(e.target.value)}
                placeholder={
                  discussSection
                    ? `针对「${discussSection}」提出质疑、补充约束或实验细节…`
                    : '对任意方向或 brainstorm.md 章节追问、质疑或细化实验对照…'
                }
                className="flex-1 bg-transparent text-[14.5px] outline-none placeholder:text-[var(--dl-text-muted)]"
                style={{ color: 'var(--dl-text)' }}
              />
              <button
                type="submit"
                disabled={!discussInput.trim() || busyAction === 'discuss'}
                className="h-8 px-3.5 rounded-xl inline-flex items-center gap-1.5 text-[13.5px] font-medium transition disabled:opacity-40"
                style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
              >
                {busyAction === 'discuss' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                研讨
              </button>
            </div>
          </form>
        </div>

        {/* RIGHT SIDECAR PANE: Auto-Synced Living brainstorm.md (TapNow Signature UX) */}
        {showDocPane && (
          <aside
            className="w-[34%] min-w-[290px] max-w-[420px] border-l flex flex-col shrink-0 overflow-hidden"
            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
          >
            {/* Doc Toolbar */}
            <div
              className="px-4 py-3 border-b flex items-center justify-between gap-2 shrink-0"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div className="flex items-center gap-2 min-w-0">
                <FileText className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                <span className="font-mono text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                  brainstorm.md
                </span>
              </div>

              <div className="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  disabled={busyAction === 'doc'}
                  onClick={() => void handleResyncDoc()}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[12.5px] transition hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                  title="依据最新方向、锁定状态与研讨记录重新同步文档"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${busyAction === 'doc' ? 'animate-spin' : ''}`} />
                  同步
                </button>

                <button
                  type="button"
                  onClick={() => {
                    if (editingDoc) {
                      setEditingDoc(false);
                    } else {
                      setDocDraft(activeSession.document_md);
                      setEditingDoc(true);
                    }
                  }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[12.5px] transition hover:bg-[var(--dl-hover)]"
                  style={{
                    color: editingDoc ? 'var(--dl-accent)' : 'var(--dl-text-secondary)',
                    backgroundColor: editingDoc ? 'var(--dl-accent-soft)' : undefined,
                  }}
                >
                  <Edit3 className="h-3.5 w-3.5" />
                  {editingDoc ? '预览' : '编辑'}
                </button>

                <button
                  type="button"
                  onClick={() =>
                    api
                      .exportMarkdown(activeSession.document_md, 'md', `brainstorm-${activeSession.id}`)
                      .catch((e) => onShowToast(e.message))
                  }
                  className="p-1.5 rounded-lg transition hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                  title="导出 Markdown (.md)"
                >
                  <Download className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {/* Doc Body: Preview with Per-Section "讨论" OR Direct Markdown Editor */}
            {editingDoc ? (
              <div className="flex-1 flex flex-col p-4 gap-3 min-h-0">
                <textarea
                  value={docDraft}
                  onChange={(e) => setDocDraft(e.target.value)}
                  className="flex-1 w-full rounded-xl border p-3.5 font-mono text-[13px] leading-relaxed outline-none resize-none"
                  style={{
                    backgroundColor: 'var(--dl-card)',
                    borderColor: 'var(--dl-border-strong)',
                    color: 'var(--dl-text)',
                  }}
                />
                <div className="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setEditingDoc(false)}
                    className="px-3.5 py-1.5 rounded-xl text-[13.5px] hover:bg-[var(--dl-hover)]"
                    style={{ color: 'var(--dl-text-secondary)' }}
                  >
                    取消
                  </button>
                  <button
                    type="button"
                    disabled={busyAction === 'doc'}
                    onClick={() => void handleSaveDoc()}
                    className="px-4 py-1.5 rounded-xl text-[13.5px] font-medium"
                    style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                  >
                    保存修改
                  </button>
                </div>
              </div>
            ) : (
              <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
                {parsedDoc.preamble && (
                  <div className="px-1">
                    <MarkdownRenderer content={parsedDoc.preamble} />
                  </div>
                )}

                {parsedDoc.sections.length > 0 ? (
                  parsedDoc.sections.map((sec) => (
                    <section
                      key={sec.heading}
                      className="rounded-lg p-3.5 space-y-2"
                      style={{ backgroundColor: 'var(--dl-card)' }}
                    >
                      <div className="flex items-center justify-between gap-2 pb-1.5 border-b" style={{ borderColor: 'var(--dl-border)' }}>
                        <h2 className="text-[14.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                          {sec.heading}
                        </h2>
                        <button
                          type="button"
                          onClick={() => triggerSectionDiscuss(sec.heading)}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[5px] text-[12px] border transition hover:bg-[var(--dl-hover)] shrink-0"
                          style={{
                            borderColor: discussSection === sec.heading ? 'var(--dl-accent)' : 'var(--dl-border)',
                            backgroundColor: discussSection === sec.heading ? 'var(--dl-accent-soft)' : undefined,
                            color: 'var(--dl-text-secondary)',
                          }}
                          title={`针对「${sec.heading}」发起分节讨论`}
                        >
                          <MessageSquare className="h-3 w-3" />
                          讨论
                        </button>
                      </div>
                      <MarkdownRenderer content={sec.body} />
                    </section>
                  ))
                ) : (
                  <div className="dl-card rounded-xl p-4">
                    <MarkdownRenderer content={activeSession.document_md} />
                  </div>
                )}
              </div>
            )}
          </aside>
        )}
      </div>
    </div>
  );
};
