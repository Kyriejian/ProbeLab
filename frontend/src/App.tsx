import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowRight,
  ArrowRightLeft,
  ArrowUp,
  BarChart3,
  Blocks,
  BookOpen,
  BookMarked,
  Check,
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Compass,
  Cpu,
  Crown,
  EyeOff,
  FileCheck2,
  FileSpreadsheet,
  FileText,
  FlaskConical,
  Folder,
  FolderKanban,
  FolderOpen,
  GitBranch,
  GitCompare,
  GraduationCap,
  Image as ImageIcon,
  KanbanSquare,
  Layers,
  Lightbulb,
  Loader2,
  Lock,
  MessageSquare,
  MessageSquareDashed,
  Moon,
  MoreHorizontal,
  Package,
  PanelLeft,
  PanelRight,
  Paperclip,
  PenTool,
  Pencil,
  Pin,
  Plus,
  Radio,
  Search,
  Settings,
  Shield,
  ShieldCheck,
  SlidersHorizontal,
  Square,
  SquarePen,
  Star,
  Sun,
  Target,
  Terminal as TerminalIcon,
  Trash2,
  Users,
  X,
  Zap,
} from 'lucide-react';
import { api } from './api';
import { getDesktopBridge } from './apiCommercial';
import { ContextRingButton } from './components/ContextRingButton';
import { FirstUseStartCard } from './components/FirstUseStartCard';
import { LazyBoundary } from './components/LazyBoundary';
import { LiteratureLibrary, type LibrarySubView } from './components/LiteratureLibrary';
import { OnboardingBanner } from './components/OnboardingBanner';
import { ReferencePicker } from './components/ReferencePicker';
import { ResearchStartCards } from './components/ResearchStartCards';
import { SidebarBottomDock } from './components/SidebarBottomDock';
import { TopbarBreadcrumb } from './components/TopbarBreadcrumb';
import { TopbarTaskQueuePill } from './components/TopbarTaskQueuePill';
import { useGlobalKeyboardFlow, type KeyboardFlowView } from './hooks/useGlobalKeyboardFlow';
import type { EvidencePeekTarget as IntegrityEvidencePeekTarget } from './types/r8Integrity';
import type { EvidencePeekTarget as PlatformEvidencePeekTarget } from './types/r8Platform';
import {
  ErrorBoundary,
  IconButton,
  SplitPaneHandle,
  WorkspaceChromeProvider,
  useDialog,
  useWorkspaceChrome,
} from './components/ui';
import type { LabPlan } from './components/ReplicationLab';
import type { LoopOptions } from './components/ResearchLoop';
import { CliKindGlyph, RuntimeModelPicker, type ActiveRuntimeSelection } from './components/RuntimeModelPicker';
import type { SettingsTab } from './components/SettingsModal';
import { SplashIntro } from './components/SplashIntro';
import { useLabsEnabled } from './labs';
import {
  DEFAULT_APPEARANCE,
  applyAppearanceToDOM,
  buildThreeThemeChange,
  getActivePaperThemeId,
  hasStoredAppearance,
  loadPreferredPaperSurface,
  loadStoredAppearance,
  savePreferredPaperSurface,
  saveStoredAppearance,
  type ThemeMode,
} from './theme';
import {
  CANONICAL_WORKFLOW_MODES,
  canonicalModeId,
  resolveBackendModeId,
  type CanonicalModeId,
} from './workflowModes';
import type {
  AppView,
  AppearanceSettings,
  CaseGalleryItem,
  CliAgentPublic,
  CliPermissionMode,
  ConversationItem,
  HardwareInfo,
  MessageItem,
  MessagePart,
  PaperThemePresetId,
  ProjectItem,
  PublicConfig,
  ReferenceItem,
  SidebarTreeMode,
  SkillItem,
  SseEventFrame,
  VenueItem,
  WorkflowMode,
} from './types';

const initialOptions: LoopOptions = {
  parallel: false,
  parallelism: 2,
  fail_fast: false,
  max_rounds: 3,
  max_calls: 40,
  criteria: '',
  pause_after_plan: false,
  review_model: '',
};

// Lazy-loaded workspaces & heavy feature panels (kept off initial home bundle)
const SplitFileWorkbench = React.lazy(() =>
  import('./components/SplitFileWorkbench').then((m) => ({ default: m.SplitFileWorkbench })),
);
const MessageStream = React.lazy(() =>
  import('./components/MessageStream').then((m) => ({ default: m.MessageStream })),
);
const AgentDispatchSidebar = React.lazy(() =>
  import('./components/AgentDispatchSidebar').then((m) => ({ default: m.AgentDispatchSidebar })),
);
const BackgroundWatch = React.lazy(() => import('./components/BackgroundWatch'));
const CommandPalette = React.lazy(() =>
  import('./components/CommandPalette').then((m) => ({ default: m.CommandPalette })),
);
const EvidencePeekDrawer = React.lazy(() =>
  import('./components/pdf/EvidencePeekDrawer').then((m) => ({ default: m.EvidencePeekDrawer })),
);
const CrystalDrawer = React.lazy(() =>
  import('./components/CrystalDrawer').then((m) => ({ default: m.CrystalDrawer })),
);
const Exploration = React.lazy(() =>
  import('./components/Exploration').then((m) => ({ default: m.Exploration })),
);
const HandoffModal = React.lazy(() =>
  import('./components/HandoffModal').then((m) => ({ default: m.HandoffModal })),
);
const LeadDrawer = React.lazy(() =>
  import('./components/LeadDrawer').then((m) => ({ default: m.LeadDrawer })),
);
const ReplicationLab = React.lazy(() =>
  import('./components/ReplicationLab').then((m) => ({ default: m.ReplicationLab })),
);
const LoopSettings = React.lazy(() =>
  import('./components/ResearchLoop').then((m) => ({ default: m.LoopSettings })),
);
const Checklist = React.lazy(() =>
  import('./components/ResearchLoop').then((m) => ({ default: m.Checklist })),
);
const SettingsModal = React.lazy(() =>
  import('./components/SettingsModal').then((m) => ({ default: m.SettingsModal })),
);
const SideChatDrawer = React.lazy(() =>
  import('./components/SideChatDrawer').then((m) => ({ default: m.SideChatDrawer })),
);
const BrainstormStudio = React.lazy(() =>
  import('./pages/BrainstormStudio').then((m) => ({ default: m.BrainstormStudio })),
);
const ImageStudio = React.lazy(() =>
  import('./pages/ImageStudio').then((m) => ({ default: m.ImageStudio })),
);
const MissionsStudio = React.lazy(() =>
  import('./pages/MissionsStudio').then((m) => ({ default: m.MissionsStudio })),
);
const PaperStudio = React.lazy(() =>
  import('./pages/PaperStudio').then((m) => ({ default: m.PaperStudio })),
);
const PlanWeaveStudio = React.lazy(() =>
  import('./pages/PlanWeaveStudio').then((m) => ({ default: m.PlanWeaveStudio })),
);
const ProjectHub = React.lazy(() =>
  import('./pages/ProjectHub').then((m) => ({ default: m.ProjectHub })),
);
const ReplicationStudio = React.lazy(() =>
  import('./pages/ReplicationStudio').then((m) => ({ default: m.ReplicationStudio })),
);
const ResearchBoard = React.lazy(() =>
  import('./pages/ResearchBoard').then((m) => ({ default: m.ResearchBoard })),
);
const SkillsLab = React.lazy(() =>
  import('./pages/SkillsLab').then((m) => ({ default: m.SkillsLab })),
);

const MODE_ICONS: Record<string, React.ReactNode> = {
  'book-open': <BookOpen className="h-4 w-4" />,
  lightbulb: <Lightbulb className="h-4 w-4" />,
  compass: <Compass className="h-4 w-4" />,
  'flask-conical': <FlaskConical className="h-4 w-4" />,
  'bar-chart-3': <BarChart3 className="h-4 w-4" />,
  'git-branch': <GitBranch className="h-4 w-4" />,
  'graduation-cap': <GraduationCap className="h-4 w-4" />,
  'pen-tool': <PenTool className="h-4 w-4" />,
};

const SPLIT_PREF_KEY = 'deeplab-split-ratio-v1';
const SIDEBAR_WIDTH_KEY = 'probelab-sidebar-width-v1';
const SIDEBAR_STUDIOS_KEY = 'probelab-sidebar-studios-open-v1';
const SIDEBAR_TREE_MODE_KEY = 'probelab-sidebar-tree-mode-v1';
const SIDEBAR_DEFAULT_WIDTH = 238;
const SIDEBAR_MIN_WIDTH = 210;

const formatRelativeAge = (ts?: number): string => {
  if (!ts || !Number.isFinite(ts) || ts <= 0) return '';
  const ms = ts > 1e12 ? ts : ts * 1000;
  const diffSec = Math.max(0, Math.floor((Date.now() - ms) / 1000));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h`;
  if (diffSec < 604800) return `${Math.floor(diffSec / 86400)}d`;
  return `${Math.floor(diffSec / 604800)}w`;
};

const getConversationStageLabel = (conv: ConversationItem): string => {
  if ((conv.metadata?.thread_status as string | undefined) === 'done') return '已完成';
  const mode = canonicalModeId(conv.workflow_mode || 'auto_pilot');
  if (mode === 'literature_research') return '文献深研';
  if (mode === 'gap_hypothesis') return '空白查新';
  if (mode === 'data_experiment') return '实验分析';
  if (mode === 'verify_manuscript') return '复现核验';
  return '综合推演';
};

const getConversationCategoryLabel = (conv: ConversationItem): string => {
  if (conv.metadata?.pinned || conv.metadata?.favorite) return '置顶与收藏';
  if (conv.metadata?.isolated) return '盲审隔离';
  if ((conv.metadata?.thread_status as string | undefined) === 'done') return '已完成';
  return '进行中';
};
const STUDIO_VIEWS = new Set<AppView>([
  'paper',
  'plans',
  'boards',
  'missions',
  'brainstorm',
  'images',
  'skills',
  'auto_discovery',
]);
// Heavy software-engineering orchestration views hidden behind the "实验室 / 高级编排功能" toggle.
const ADVANCED_VIEWS = new Set<AppView>([
  'boards',
  'missions',
  'plans',
  'brainstorm',
  'images',
  'skills',
  'auto_discovery',
]);
const CANONICAL_MODE_ICONS: Record<string, React.ReactNode> = {
  'book-open': <BookOpen className="h-4 w-4" />,
  lightbulb: <Lightbulb className="h-4 w-4" />,
  'flask-conical': <FlaskConical className="h-4 w-4" />,
  'file-check': <FileCheck2 className="h-4 w-4" />,
};

type NavEntry = { view: AppView; convId: string | null };

interface HeaderSlotBridgeProps {
  projectName: string;
  fallbackTitle: string;
  isChatView: boolean;
  isolated: boolean;
  isRunning: boolean;
  onProjectClick: () => void;
}

const HeaderSlotBridge: React.FC<HeaderSlotBridgeProps> = ({
  projectName,
  fallbackTitle,
  isChatView,
  isolated,
  isRunning,
  onProjectClick,
}) => {
  const chrome = useWorkspaceChrome();
  const hasSlot = Boolean(chrome?.hasHeaderSlot);
  return (
    <>
      <div
        id="dl-header-left-slot"
        ref={chrome?.setLeftSlotEl}
        className={`flex items-center gap-2 min-w-0 ${hasSlot ? 'flex-1' : 'hidden'}`}
      />
      {!hasSlot && (
        <TopbarBreadcrumb
          projectName={projectName}
          currentLabel={fallbackTitle}
          isChatView={isChatView}
          isolated={isolated}
          isRunning={isRunning}
          onProjectClick={onProjectClick}
        />
      )}
      <div
        id="dl-header-center-slot"
        ref={chrome?.setCenterSlotEl}
        className="hidden md:flex items-center justify-center gap-1 min-w-0 shrink-0"
      />
    </>
  );
};

const HeaderRightSlotAnchor: React.FC = () => {
  const chrome = useWorkspaceChrome();
  return (
    <div
      id="dl-header-right-slot"
      ref={chrome?.setRightSlotEl}
      className="flex items-center gap-1 shrink-0"
    />
  );
};
const SIDEBAR_MAX_WIDTH = 340;
const SIDEBAR_NARROW_BREAKPOINT = 1120;
const DEFAULT_HERO_SLOGAN = '严谨、可复现的科研工作台';
const LEGACY_HERO_SLOGANS = new Set(['做你所想，严谨致知']);

const normalizeProjectId = (pid?: string | null) => (!pid || pid === 'all' ? 'default' : pid);
const getDraftKey = (pid: string, conv: ConversationItem | null, targetView: AppView) =>
  conv
    ? `conv:${conv.id}`
    : `proj:${normalizeProjectId(pid)}:${targetView === 'auto_discovery' ? 'auto_discovery' : 'focused'}`;

const DISPLAY_PROJECT_NAME = (p?: ProjectItem) => {
  if (!p) return 'ProbeLab';
  if (
    p.id === 'default' &&
    (p.name === 'Default Research Lab' ||
      p.name === 'Default Research Project' ||
      p.name === 'DeepLab' ||
      p.name === 'default')
  ) {
    return 'ProbeLab';
  }
  return p.name;
};

type ActivePopover =
  | null
  | 'plus'
  | 'mode'
  | 'mode_params'
  | 'permission'
  | 'advanced'
  | 'strategy'
  | 'skills'
  | 'project'
  | 'workspace'
  | 'more';

type PartDeltaFrame = {
  t: 'part_delta';
  conversationId?: string;
  runId?: string;
  messageId?: string;
  part_id?: string;
  partId?: string;
  field?: 'text' | 'reasoning' | 'output' | string;
  delta?: string;
  part_type?: MessagePart['type'];
  ts?: number;
};

const CONTROL_OPTION_LABELS: Record<string, string> = {
  '1 year': '近 1 年',
  '3 years': '近 3 年',
  '5 years': '近 5 年',
  '10 years': '近 10 年',
  'All time': '不限年份',
  Comprehensive: '全面综述',
  'Methods & Benchmarks': '方法与基准',
  'Open Problems': '开放问题',
  Applications: '应用场景',
  report: '结构化报告',
  paper: '论文综述稿',
  ppt: '汇报大纲 (PPT)',
  'From Topic': '按研究主题',
  'From Dataset': '按实验数据',
  'From Paper': '按指定论文',
  Conservative: '稳健保守',
  Balanced: '均衡务实',
  'High-Risk Novel': '高风险前沿',
  'AI / ML': '人工智能 / 机器学习',
  'Materials / Chemistry': '材料 / 化学',
  Physics: '物理',
  Medicine: '生物医学',
  'Cross-disciplinary': '跨学科',
  'AI Prediction': 'AI 预测建模',
  'Computational Chemistry': '计算化学',
  'General Experimental Data': '通用实验数据',
  'R² / RMSE / MAE': '回归指标 (R² / RMSE)',
  'Accuracy / F1 / AUC': '分类指标 (Acc / F1 / AUC)',
  'Kinetics / Isotherm': '动力学 / 等温线',
  'p-value / Effect Size': '显著性 (p 值 / 效应量)',
  'Report + CSV': '分析报告 + CSV',
  'SVG + PNG Figures': '出版级图表 (SVG/PNG)',
  'Reproducible Python': '可复现 Python 脚本',
  'Key results': '核心指标复现',
  'Full paper': '全文复核',
  'Specific tables': '指定表格核验',
  'Ablations only': '仅消融实验',
  Auto: '自动选择',
  Custom: '自定义框架',
};

const localizeControlOption = (opt: string): string => CONTROL_OPTION_LABELS[opt] || opt;

export default function App() {
  const { confirm, prompt } = useDialog();
  // Appearance & Splash state
  const initialTheme = useMemo(() => loadStoredAppearance(), []);
  const [themeMode, setThemeMode] = useState<ThemeMode>(initialTheme.mode);
  const [appearance, setAppearance] = useState<AppearanceSettings>(initialTheme.appearance);
  const [isDark, setIsDark] = useState(() => applyAppearanceToDOM(initialTheme.mode, initialTheme.appearance));
  const [splashVisible, setSplashVisible] = useState(() => {
    if (typeof window !== 'undefined') {
      const qs = new URLSearchParams(window.location.search);
      if (qs.get('native_splash') === '1') return false;
    }
    return Boolean(initialTheme.appearance.splash_enabled);
  });
  const splashMountTimeRef = useRef<number>(Date.now());
  const [backendCrashNotice, setBackendCrashNotice] = useState<string | null>(null);
  // Round 1: "实验室 / 高级编排功能" toggle (default off, persisted in localStorage)
  const [labsEnabled, setLabsEnabled] = useLabsEnabled();

  // Navigation & shell state
  const [isNarrowViewport, setIsNarrowViewport] = useState(() => window.innerWidth < SIDEBAR_NARROW_BREAKPOINT);
  const desktopSidebarPrefRef = useRef<boolean>(true);
  const splitAutoHidSidebarRef = useRef<boolean>(false);
  const prevNarrowRef = useRef<boolean>(window.innerWidth < SIDEBAR_NARROW_BREAKPOINT);
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth >= SIDEBAR_NARROW_BREAKPOINT);
  const [sidebarWidth, setSidebarWidth] = useState<number>(() => {
    const saved = Number(localStorage.getItem(SIDEBAR_WIDTH_KEY));
    if (Number.isFinite(saved) && saved >= SIDEBAR_MIN_WIDTH && saved <= SIDEBAR_MAX_WIDTH) {
      return Math.round(saved);
    }
    return SIDEBAR_DEFAULT_WIDTH;
  });
  const [sidebarDragging, setSidebarDragging] = useState(false);
  const [convMenuId, setConvMenuId] = useState<string | null>(null);
  const setUserSidebarOpen = useCallback((nextOrUpdater: boolean | ((cur: boolean) => boolean)) => {
    splitAutoHidSidebarRef.current = false;
    setSidebarOpen((cur) => {
      const next = typeof nextOrUpdater === 'function' ? nextOrUpdater(cur) : nextOrUpdater;
      if (typeof window !== 'undefined' && window.innerWidth >= SIDEBAR_NARROW_BREAKPOINT) {
        desktopSidebarPrefRef.current = next;
      }
      return next;
    });
  }, []);
  const [sidebarMode, setSidebarMode] = useState<'research' | 'dispatch'>('research');
  const [sidebarTreeMode, setSidebarTreeMode] = useState<SidebarTreeMode>(() => {
    try {
      const raw = localStorage.getItem(SIDEBAR_TREE_MODE_KEY);
      if (raw === 'compact' || raw === 'project' || raw === 'stage' || raw === 'category') return raw;
    } catch {
      // ignore storage errors
    }
    return 'project';
  });
  const handleSidebarTreeModeChange = useCallback((next: SidebarTreeMode) => {
    setSidebarTreeMode(next);
    try {
      localStorage.setItem(SIDEBAR_TREE_MODE_KEY, next);
    } catch {
      // ignore storage errors
    }
  }, []);
  const [crystalDrawerOpen, setCrystalDrawerOpen] = useState(false);
  const [crystalSeedContent, setCrystalSeedContent] = useState('');
  const [crystalInitialQuery, setCrystalInitialQuery] = useState('');
  const [crystalInitialId, setCrystalInitialId] = useState<string | null>(null);
  const [studiosExpanded, setStudiosExpanded] = useState<boolean>(() => {
    try {
      return localStorage.getItem(SIDEBAR_STUDIOS_KEY) === 'true';
    } catch {
      return false;
    }
  });
  const [convSearchOpen, setConvSearchOpen] = useState(false);
  const [convSearchQuery, setConvSearchQuery] = useState('');
  const navHistoryRef = useRef<NavEntry[]>([{ view: 'focused', convId: null }]);
  const navIndexRef = useRef(0);
  const isRestoringNavRef = useRef(false);
  const [navBounds, setNavBounds] = useState<{ back: boolean; forward: boolean }>({
    back: false,
    forward: false,
  });
  const syncNavBounds = useCallback(() => {
    setNavBounds({
      back: navIndexRef.current > 0,
      forward: navIndexRef.current < navHistoryRef.current.length - 1,
    });
  }, []);
  const pushNavHistory = useCallback(
    (next: NavEntry) => {
      if (isRestoringNavRef.current) return;
      const cur = navHistoryRef.current[navIndexRef.current];
      if (cur && cur.view === next.view && cur.convId === next.convId) return;
      const sliced = navHistoryRef.current.slice(0, navIndexRef.current + 1);
      sliced.push(next);
      if (sliced.length > 50) sliced.shift();
      navHistoryRef.current = sliced;
      navIndexRef.current = sliced.length - 1;
      syncNavBounds();
    },
    [syncNavBounds],
  );
  const [sideChatOpen, setSideChatOpen] = useState(false);
  const [leadDrawerOpen, setLeadDrawerOpen] = useState(false);
  const [evidencePeekTarget, setEvidencePeekTarget] = useState<PlatformEvidencePeekTarget | null>(null);
  const [evidencePeekChunks, setEvidencePeekChunks] = useState<import('./types').LibraryChunk[]>([]);
  const [evidencePeekLoading, setEvidencePeekLoading] = useState(false);
  const [evidencePeekNotice, setEvidencePeekNotice] = useState('');
  const paperDirtyRef = useRef(false);
  const evidencePeekTargetRef = useRef<PlatformEvidencePeekTarget | null>(evidencePeekTarget);
  evidencePeekTargetRef.current = evidencePeekTarget;
  const modKeyPrefix = useMemo(() => {
    const isMac =
      typeof navigator !== 'undefined' &&
      /mac|iphone|ipad|ipod/i.test(navigator.platform || navigator.userAgent || '');
    return isMac ? '⌘' : 'Ctrl+';
  }, []);
  const [handoffOpen, setHandoffOpen] = useState(false);
  const [view, setView] = useState<AppView>('focused');
  const viewRef = useRef<AppView>(view);
  viewRef.current = view;
  const [commandOpen, setCommandOpen] = useState(false);
  const [watchModalOpen, setWatchModalOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsInitialTab, setSettingsInitialTab] = useState<SettingsTab>('appearance');
  const [showInspiration, setShowInspiration] = useState(false);
  const [brainstormSeed, setBrainstormSeed] = useState('');
  const [brainstormTargetSessionId, setBrainstormTargetSessionId] = useState('');
  const [boardTargetId, setBoardTargetId] = useState('');
  const [planTargetId, setPlanTargetId] = useState('');
  const [replicationTargetId, setReplicationTargetId] = useState('');
  const [libraryTargetSubView, setLibraryTargetSubView] = useState<LibrarySubView | null>(null);
  const [paperSeed, setPaperSeed] = useState('');
  const [paperTarget, setPaperTarget] = useState<{
    paperId?: string;
    tab?: 'setup' | 'figures' | 'write' | 'audit';
    figureId?: string;
  } | null>(null);
  const [imageSeed, setImageSeed] = useState('');
  const [expandedProjects, setExpandedProjects] = useState<Record<string, boolean>>({ default: true });

  // Server & metadata state
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [hardware, setHardware] = useState<HardwareInfo | null>(null);
  const [workflowModes, setWorkflowModes] = useState<WorkflowMode[]>([]);
  const [caseGallery, setCaseGallery] = useState<CaseGalleryItem[]>([]);
  const [supportsLoop, setSupportsLoop] = useState(false);
  const [supportsTree, setSupportsTree] = useState(false);
  const [scheduling, setScheduling] = useState(false);
  const [supportsReplication, setSupportsReplication] = useState(false);
  const [labSource, setLabSource] = useState<string>();
  const [candidate, setCandidate] = useState<{ id: string; revision: number; project: string; title: string; reference?: string }>();
  const [pendingLoop, setPendingLoop] = useState<{ task: string; mode?: string; session: number }>();
  const [checks, setChecks] = useState<string[]>([]);
  const [loopOptions, setLoopOptions] = useState(initialOptions);
  const [venues, setVenues] = useState<VenueItem[]>([]);
  const [allVenues, setAllVenues] = useState<VenueItem[]>([]);

  // Projects & Conversations
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [activeProjectId, setActiveProjectId] = useState('default');
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [batchMode, setBatchMode] = useState(false);
  const [batchSelected, setBatchSelected] = useState<Set<string>>(new Set());
  const [renamingConvId, setRenamingConvId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');

  // Active Chat & SSE state
  const [activeConv, setActiveConv] = useState<ConversationItem | null>(null);
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [liveParts, setLiveParts] = useState<MessagePart[]>([]);
  const [isRunning, setIsRunning] = useState(false);
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [modelOverride, setModelOverride] = useState('');
  const [cliAgents, setCliAgents] = useState<CliAgentPublic[]>([]);
  const [refreshingCli, setRefreshingCli] = useState(false);
  const [runtimeSelection, setRuntimeSelection] = useState<ActiveRuntimeSelection>({
    kind: 'api',
    engineId: 'primary',
    model: '',
    effort: 'high',
    permissionMode: 'workspace',
    useWorktree: false,
  });
  const [roundtableEnabled, setRoundtableEnabled] = useState(false);
  const [roundtableModels, setRoundtableModels] = useState<string[]>([]);
  const [roundtableCritique, setRoundtableCritique] = useState(true);
  const [sources, setSources] = useState(['OpenAlex', 'arXiv', 'PubMed', 'Crossref']);
  const session = useRef(0);
  const version = useRef(0);
  const busy = useRef(false);
  const [streamDown, setStreamDown] = useState(false);
  const [instance, setInstance] = useState<'loading' | 'legacy' | 'research' | 'preview' | 'main' | 'offline'>('loading');
  const [appVersion, setAppVersion] = useState('1.1.0');

  // Composer state
  const [workflowMode, setWorkflowMode] = useState<CanonicalModeId>('auto');
  const [modeParams, setModeParams] = useState<Record<string, string>>({});
  const [paperUrlInput, setPaperUrlInput] = useState('');
  const [inputText, setInputTextState] = useState('');
  const inputTextRef = useRef('');
  const draftsByScopeRef = useRef<Record<string, string>>({});
  const currentDraftKeyRef = useRef<string>('proj:default:focused');
  const lastChatViewRef = useRef<'focused' | 'auto_discovery'>('focused');
  const setInputText = useCallback((next: React.SetStateAction<string>) => {
    setInputTextState((prev) => {
      const resolved = typeof next === 'function' ? next(prev) : next;
      inputTextRef.current = resolved;
      draftsByScopeRef.current[currentDraftKeyRef.current] = resolved;
      return resolved;
    });
  }, []);
  const switchDraftContext = useCallback((nextKey: string, overrideText?: string) => {
    if (currentDraftKeyRef.current !== nextKey) {
      draftsByScopeRef.current[currentDraftKeyRef.current] = inputTextRef.current;
    }
    currentDraftKeyRef.current = nextKey;
    const resolved = overrideText !== undefined ? overrideText : (draftsByScopeRef.current[nextKey] ?? '');
    draftsByScopeRef.current[nextKey] = resolved;
    inputTextRef.current = resolved;
    setInputTextState(resolved);
  }, []);
  const [executionStyle, setExecutionStyle] = useState<'auto' | 'discuss' | 'task' | 'loop'>('auto');
  const [topology, setTopology] = useState<'single' | 'master_worker' | 'novix_5_agent'>('single');
  const [computeTarget, setComputeTarget] = useState<'cpu' | 'gpu'>('cpu');
  const [attachments, setAttachments] = useState<string[]>([]);
  const [selectedRefs, setSelectedRefs] = useState<ReferenceItem[]>([]);
  const [refPickerOpen, setRefPickerOpen] = useState(false);
  const [refQuery, setRefQuery] = useState('');
  const [queuedPrompt, setQueuedPrompt] = useState<{ cid: string; text: string } | null>(null);
  const [stashedDraft, setStashedDraft] = useState<string>('');
  const [steering, setSteering] = useState(false);
  const [steerLogByConv, setSteerLogByConv] = useState<Record<string, { id: string; text: string; ts: number }[]>>({});
  const [runElapsedSec, setRunElapsedSec] = useState(0);
  const runStartedAtRef = useRef<number>(Date.now());
  const [composerDragOver, setComposerDragOver] = useState(false);
  const [selectedSkills, setSelectedSkills] = useState<string[]>([]);
  const [skillsCatalog, setSkillsCatalog] = useState<SkillItem[]>([]);
  const [skillPickerQuery, setSkillPickerQuery] = useState('');
  const [openPopover, setOpenPopover] = useState<ActivePopover>(null);
  const [loopDrawerOpen, setLoopDrawerOpen] = useState(false);

  // Split workbench
  const [splitOpen, setSplitOpen] = useState(false);
  const [splitTab, setSplitTab] = useState<'preview' | 'changes' | 'terminal'>('preview');
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [fileRefreshSignal, setFileRefreshSignal] = useState(0);
  const [splitRatio, setSplitRatio] = useState<number>(() => {
    const saved = Number(localStorage.getItem(SPLIT_PREF_KEY));
    return saved >= 0.28 && saved <= 0.78 ? saved : 0.52;
  });

  const workspaceRef = useRef<HTMLDivElement>(null);
  const composerRef = useRef<HTMLDivElement>(null);
  const pickerTriggerRef = useRef<HTMLButtonElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const appearanceSyncTimer = useRef<number | null>(null);
  const chatScrollRef = useRef<HTMLDivElement>(null);
  const chatContentRef = useRef<HTMLDivElement>(null);
  const scrollRafRef = useRef<number | null>(null);
  const nearBottomRef = useRef(true);
  const [showJumpBottom, setShowJumpBottom] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const [toast, setToast] = useState<{ msg: string; variant: 'info' | 'success' | 'warning' | 'error' } | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((msg: string, variant?: 'info' | 'success' | 'warning' | 'error') => {
    const inferred: 'info' | 'success' | 'warning' | 'error' =
      variant ||
      (/失败|错误|异常|阻断|不可用/.test(msg)
        ? 'error'
        : /警告|受阻|待配置|未找到|缺失/.test(msg)
          ? 'warning'
          : /已创建|已保存|已删除|已清空|已批准|已完成|已更名|已切换|已将|已装载|已发送/.test(msg)
            ? 'success'
            : 'info');
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    setToast({ msg, variant: inferred });
    const ms = inferred === 'error' ? 5000 : 3200;
    toastTimerRef.current = window.setTimeout(() => setToast((cur) => (cur?.msg === msg ? null : cur)), ms);
  }, []);

  const closeRightDrawers = useCallback(() => {
    setSideChatOpen(false);
    setLeadDrawerOpen(false);
    setSplitOpen(false);
    setEvidencePeekTarget(null);
  }, []);

  const openSideChatDrawer = useCallback(() => {
    setLeadDrawerOpen(false);
    setSplitOpen(false);
    setEvidencePeekTarget(null);
    setSideChatOpen(true);
  }, []);

  const toggleSideChatDrawer = useCallback(() => {
    setSideChatOpen((cur) => {
      const next = !cur;
      if (next) {
        setLeadDrawerOpen(false);
        setSplitOpen(false);
        setEvidencePeekTarget(null);
      }
      return next;
    });
  }, []);

  const toggleLeadDrawer = useCallback(() => {
    setLeadDrawerOpen((cur) => {
      const next = !cur;
      if (next) {
        setSideChatOpen(false);
        setSplitOpen(false);
        setEvidencePeekTarget(null);
      }
      return next;
    });
  }, []);

  const openEvidencePeekDrawer = useCallback((target: PlatformEvidencePeekTarget) => {
    setSideChatOpen(false);
    setLeadDrawerOpen(false);
    setSplitOpen(false);
    setEvidencePeekTarget(target);
  }, []);

  const openSplitWorkbench = useCallback((tab: 'preview' | 'changes' | 'terminal', filePath?: string | null) => {
    if (typeof window !== 'undefined' && window.innerWidth < 1680) {
      if (window.innerWidth >= SIDEBAR_NARROW_BREAKPOINT && desktopSidebarPrefRef.current) {
        splitAutoHidSidebarRef.current = true;
      }
      setSidebarOpen(false);
    }
    // Enforce <= 2 column mutual exclusion across all right-side drawers
    setSideChatOpen(false);
    setLeadDrawerOpen(false);
    setEvidencePeekTarget(null);
    setSplitTab(tab);
    if (filePath !== undefined) setSelectedFile(filePath);
    setSplitOpen(true);
  }, []);

  // Restore desktop sidebar automatically when split workbench closes if it was auto-hidden
  const prevSplitOpenRef = useRef(false);
  useEffect(() => {
    if (prevSplitOpenRef.current && !splitOpen) {
      if (splitAutoHidSidebarRef.current && !isNarrowViewport) {
        splitAutoHidSidebarRef.current = false;
        setSidebarOpen(desktopSidebarPrefRef.current);
      }
    }
    prevSplitOpenRef.current = splitOpen;
  }, [splitOpen, isNarrowViewport]);

  // Apply appearance changes to DOM + persist to localStorage & debounced backend sync
  const handleAppearanceChange = useCallback(
    (nextMode: ThemeMode, nextAppearance: AppearanceSettings, syncBackend = true) => {
      setThemeMode(nextMode);
      setAppearance(nextAppearance);
      saveStoredAppearance(nextMode, nextAppearance);
      setIsDark(applyAppearanceToDOM(nextMode, nextAppearance));
      if (syncBackend) {
        if (appearanceSyncTimer.current) window.clearTimeout(appearanceSyncTimer.current);
        appearanceSyncTimer.current = window.setTimeout(() => {
          api
            .updateConfig({ theme: nextMode, appearance: nextAppearance })
            .then((res) => setConfig(res.config))
            .catch(() => {});
        }, 320);
      }
    },
    [],
  );

  // Strict binary light <-> dark toggle preserving remembered warm/pure paper surface
  const handleBinaryThemeToggle = useCallback(() => {
    if (isDark) {
      const preferredSurface = loadPreferredPaperSurface();
      handleAppearanceChange('light', {
        ...appearance,
        preset: preferredSurface === 'warm' ? 'warm' : 'percho',
        surface_tint: preferredSurface,
        custom_bg: preferredSurface === 'warm' ? '#FAF8F2' : '#FFFFFF',
      });
    } else {
      const currentSurface = appearance.surface_tint === 'warm' ? 'warm' : 'pure';
      savePreferredPaperSurface(currentSurface);
      handleAppearanceChange('dark', {
        ...appearance,
        preset: 'obsidian',
        surface_tint: 'pure',
      });
    }
  }, [isDark, appearance, handleAppearanceChange]);

  const handleSelectThemePreset = useCallback(
    (preset: PaperThemePresetId) => {
      const next = buildThreeThemeChange(preset, appearance);
      handleAppearanceChange(next.mode, next.appearance);
    },
    [appearance, handleAppearanceChange],
  );

  // Listen for bottom-dock / cross-module Crystal Zone events
  useEffect(() => {
    const onOpenCrystals = (event: Event) => {
      const detail = (event as CustomEvent<{
        seedContent?: string;
        content?: string;
        title?: string;
        q?: string;
        crystalId?: string;
      }>).detail;
      const seed =
        detail?.seedContent ||
        (detail?.content ? (detail.title ? `${detail.title}\n${detail.content}` : detail.content) : '');
      if (seed) setCrystalSeedContent(seed);
      setCrystalInitialQuery(typeof detail?.q === 'string' ? detail.q : '');
      setCrystalInitialId(detail?.crystalId || null);
      setCrystalDrawerOpen(true);
    };
    window.addEventListener('probelab:open-crystals', onOpenCrystals);
    return () => window.removeEventListener('probelab:open-crystals', onOpenCrystals);
  }, []);

  useEffect(() => {
    setIsDark(applyAppearanceToDOM(themeMode, appearance));
    if (themeMode !== 'system') return;
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => setIsDark(applyAppearanceToDOM('system', appearance));
    mq.addEventListener?.('change', onChange);
    return () => mq.removeEventListener?.('change', onChange);
  }, [themeMode, appearance]);

  // Responsive sidebar auto-yield on narrow screens while preserving desktop user preference
  useEffect(() => {
    const syncViewport = () => {
      const nowNarrow = window.innerWidth < SIDEBAR_NARROW_BREAKPOINT;
      setIsNarrowViewport(nowNarrow);
      if (nowNarrow !== prevNarrowRef.current) {
        prevNarrowRef.current = nowNarrow;
        if (nowNarrow) {
          setSidebarOpen(false);
        } else {
          setSidebarOpen(desktopSidebarPrefRef.current);
        }
      }
    };
    const mq = window.matchMedia(`(max-width: ${SIDEBAR_NARROW_BREAKPOINT - 1}px)`);
    window.addEventListener('resize', syncViewport);
    mq.addEventListener?.('change', syncViewport);
    syncViewport();
    return () => {
      window.removeEventListener('resize', syncViewport);
      mq.removeEventListener?.('change', syncViewport);
    };
  }, []);

  const goBackRef = useRef<() => void>(() => {});
  const goForwardRef = useRef<() => void>(() => {});
  const newTaskShortcutRef = useRef<() => void>(() => {});

  // Global keyboard shortcuts (Ctrl+K, Ctrl+,, Ctrl+B, Ctrl+N, Alt+Left/Right, Ctrl+Shift+A, Ctrl+Alt+B/S, Ctrl+J, Ctrl+D, Ctrl+Shift+S, Escape)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      const k = e.key.toLowerCase();
      if (e.altKey && !mod && !e.shiftKey && e.key === 'ArrowLeft') {
        e.preventDefault();
        goBackRef.current();
      } else if (e.altKey && !mod && !e.shiftKey && e.key === 'ArrowRight') {
        e.preventDefault();
        goForwardRef.current();
      } else if (mod && !e.shiftKey && !e.altKey && k === 'k') {
        e.preventDefault();
        setCommandOpen((v) => !v);
      } else if (mod && !e.shiftKey && !e.altKey && k === 'n') {
        e.preventDefault();
        newTaskShortcutRef.current();
      } else if (mod && !e.shiftKey && !e.altKey && e.key === ',') {
        e.preventDefault();
        setSettingsOpen((v) => !v);
      } else if (mod && !e.shiftKey && !e.altKey && k === 'b') {
        e.preventDefault();
        setUserSidebarOpen((v) => !v);
      } else if (e.key === 'Escape' && isNarrowViewport && sidebarOpen) {
        setSidebarOpen(false);
      } else if (mod && e.shiftKey && !e.altKey && k === 'a') {
        if (!labsEnabled) return;
        e.preventDefault();
        setSidebarOpen(true);
        setSidebarMode((m) => (m === 'research' ? 'dispatch' : 'research'));
      } else if (mod && e.altKey && !e.shiftKey && k === 'b') {
        e.preventDefault();
        if (activeConv) {
          if (splitOpen) setSplitOpen(false);
          else openSplitWorkbench(splitTab);
        }
      } else if (mod && e.altKey && !e.shiftKey && k === 's') {
        e.preventDefault();
        toggleSideChatDrawer();
      } else if (mod && !e.shiftKey && !e.altKey && k === 'j') {
        if (view === 'focused' || view === 'auto_discovery') {
          e.preventDefault();
          if (activeConv) {
            if (splitOpen && splitTab === 'terminal') setSplitOpen(false);
            else openSplitWorkbench('terminal');
          }
        }
      } else if (mod && !e.shiftKey && !e.altKey && k === 'd') {
        if (view === 'focused' || view === 'auto_discovery') {
          e.preventDefault();
          if (activeConv) {
            if (splitOpen && splitTab === 'changes') setSplitOpen(false);
            else openSplitWorkbench('changes');
          }
        }
      } else if (mod && e.shiftKey && !e.altKey && k === 's') {
        if (activeConv && !activeConv.running) {
          e.preventDefault();
          void handleToggleConvMeta(activeConv, { thread_status: 'done' }, true);
        }
      } else if (e.key === 'Escape') {
        setOpenPopover(null);
        setRefPickerOpen(false);
        setConvMenuId(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [activeConv, view, splitOpen, splitTab, openSplitWorkbench, toggleSideChatDrawer, isNarrowViewport, sidebarOpen, setUserSidebarOpen, labsEnabled]);

  // Click outside composer/popover/conv menu closes popovers
  useEffect(() => {
    if (!openPopover && !convMenuId) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (composerRef.current && composerRef.current.contains(target)) {
        if (convMenuId) setConvMenuId(null);
        return;
      }
      if ((target as HTMLElement)?.closest?.('[data-dl-popover-anchor]')) return;
      setOpenPopover(null);
      setConvMenuId(null);
    };
    window.addEventListener('mousedown', onDown);
    return () => window.removeEventListener('mousedown', onDown);
  }, [openPopover, convMenuId]);

  // Auto-resize composer textarea
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    const minH = messages.length === 0 ? 74 : 44;
    el.style.height = `${Math.max(minH, Math.min(220, el.scrollHeight))}px`;
  }, [inputText, messages.length, view]);

  // Initial bootstrap + splash transition finish
  useEffect(() => {
    const bridge = getDesktopBridge();
    const nativeSplashParam =
      typeof window !== 'undefined' &&
      new URLSearchParams(window.location.search).get('native_splash') === '1';

    if (nativeSplashParam) {
      setSplashVisible(false);
    } else if (bridge?.getSplashState) {
      bridge
        .getSplashState()
        .then((res) => {
          if (res?.nativeSplashShown) setSplashVisible(false);
        })
        .catch(() => {});
    }

    const unsubscribeCrash = bridge?.onBackendCrashed?.((payload) => {
      let detail = '后端进程异常退出，可前往设置中心重启服务';
      if (payload && typeof payload === 'object') {
        const p = payload as { detail?: unknown; reason?: unknown };
        const raw = p.detail ?? p.reason;
        if (raw !== undefined && raw !== null && String(raw).trim()) {
          detail = String(raw).trim();
        }
      }
      setBackendCrashNotice(detail);
    });

    const finishSplash = () => {
      if (nativeSplashParam) {
        setSplashVisible(false);
        return;
      }
      const elapsed = Date.now() - splashMountTimeRef.current;
      const remain = Math.max(0, 1050 - elapsed);
      window.setTimeout(() => setSplashVisible(false), remain);
    };
    const safetyTimer = window.setTimeout(() => setSplashVisible(false), 1850);

    api
      .health()
      .then((info) => {
        setSupportsLoop(Boolean(info.research_loop));
        setSupportsTree(Boolean(info.research_tree));
        setScheduling(Boolean(info.scheduling));
        setSupportsReplication(Boolean(info.replication));
        if (info.version) setAppVersion(info.version);
        setInstance(
          info.version === '1.0.0'
            ? 'legacy'
            : info.instance === 'preview' || info.instance === 'research'
              ? info.instance
              : 'main',
        );
      })
      .catch(() => setInstance('offline'))
      .finally(finishSplash);

    return () => {
      window.clearTimeout(safetyTimer);
      if (typeof unsubscribeCrash === 'function') unsubscribeCrash();
    };
  }, []);

  const refreshConversations = useCallback(async () => {
    const res = await api.listConversations();
    setConversations(res.conversations);
  }, []);

  const refreshProjects = useCallback(async (selectProjectId?: string) => {
    try {
      const projRes = await api.listProjects();
      setProjects(projRes.projects);
      setExpandedProjects((prev) => {
        const next = { ...prev };
        for (const p of projRes.projects) {
          if (next[p.id] === undefined) next[p.id] = p.id === 'default' || p.id === selectProjectId;
        }
        return next;
      });
      if (selectProjectId) {
        setActiveProjectId(selectProjectId);
        setExpandedProjects((prev) => ({ ...prev, [selectProjectId]: true }));
      }
    } catch {
      // ignore transient error
    }
  }, []);

  const refreshCliAgents = useCallback(async (force = false) => {
    setRefreshingCli(true);
    try {
      const res = force ? await api.refreshCliAgents() : await api.listCliAgents(false);
      setCliAgents(res.agents);
      if (force) {
        const count = res.agents.filter((a) => a.detected).length;
        showToast(`已刷新本机 CLI 探测：${count} 个可用智能体`);
      }
    } catch {
      // ignore offline probe error
    } finally {
      setRefreshingCli(false);
    }
  }, [showToast]);

  useEffect(() => {
    Promise.all([api.meta(), api.getConfig(), api.listProjects(), api.listSkills(), api.listVenues(), api.listCliAgents()])
      .then(([m, cfgRes, projRes, skRes, vRes, cliRes]) => {
        setWorkflowModes(m.workflow_modes);
        setCaseGallery(m.case_gallery);
        setHardware(m.hardware);
        setConfig(cfgRes.config);
        setCliAgents(cliRes.agents);
        // Sync backend appearance on first run if no local override was saved
        if (!hasStoredAppearance() && cfgRes.config.appearance) {
          const merged = { ...DEFAULT_APPEARANCE, ...cfgRes.config.appearance };
          const mode: ThemeMode =
            merged.preset === 'obsidian' ? 'dark' : cfgRes.config.theme === 'system' ? 'system' : 'light';
          handleAppearanceChange(mode, merged, false);
        }
        setProjects(projRes.projects);
        setExpandedProjects((prev) => {
          const next = { ...prev };
          for (const p of projRes.projects) {
            if (next[p.id] === undefined) next[p.id] = p.id === 'default';
          }
          return next;
        });
        setSkillsCatalog(skRes.skills);
        setAllVenues(vRes.venues);
        setVenues(vRes.venues.filter((v) => v.days_left !== null && v.days_left !== undefined && v.days_left > 0));
      })
      .catch(() => {});
  }, [handleAppearanceChange]);

  useEffect(() => {
    refreshConversations().catch(() => {});
  }, [refreshConversations]);

  // Resolve canonical research mode -> backend-known mode id at the API boundary
  const backendModeId = useCallback(
    (mode: CanonicalModeId | string) => resolveBackendModeId(mode, workflowModes),
    [workflowModes],
  );

  // Sync mode default params when workflowMode changes
  const activeModeObj = useMemo(
    () => workflowModes.find((m) => m.id === backendModeId(workflowMode)) || workflowModes[0],
    [workflowModes, workflowMode, backendModeId],
  );

  useEffect(() => {
    if (!activeModeObj) return;
    const defaults: Record<string, string> = {};
    for (const c of activeModeObj.controls) {
      defaults[c.key] = c.default;
    }
    setModeParams(defaults);
  }, [activeModeObj?.id]);

  const confirmLeaveDirtyPaper = useCallback(async (nextView?: AppView): Promise<boolean> => {
    if (view !== 'paper' || !paperDirtyRef.current || nextView === 'paper') return true;
    const leave = await confirm({
      title: '论文草稿尚未保存',
      description: '当前论文稿件或参考文献存在未保存的修改。直接离开将会丢失这些改动，确定要离开论文工坊吗？',
      confirmLabel: '放弃更改并离开',
      cancelLabel: '留在当前稿件',
      danger: true,
    });
    if (leave) {
      paperDirtyRef.current = false;
    }
    return leave;
  }, [view, confirm]);

  const handlePaperDirtyChange = useCallback((dirty: boolean) => {
    paperDirtyRef.current = dirty;
  }, []);

  const handlePaperOpenEvidencePeek = useCallback(
    (target: IntegrityEvidencePeekTarget) => {
      openEvidencePeekDrawer({
        paperId: target.paperId,
        title: target.paperId ? '文献原文定位' : '引文证据',
        pageNumber: target.pageNumber ?? null,
        exactQuote: target.quote,
        status: 'unverified',
      });
    },
    [openEvidencePeekDrawer],
  );

  // Load fallback chunks & paper metadata when global EvidencePeekDrawer opens for a library paper
  useEffect(() => {
    const paperId = evidencePeekTarget?.paperId;
    if (!paperId) {
      setEvidencePeekChunks([]);
      setEvidencePeekNotice('');
      setEvidencePeekLoading(false);
      return;
    }
    let disposed = false;
    const pid = activeProjectId === 'all' ? 'default' : activeProjectId;
    setEvidencePeekLoading(true);
    setEvidencePeekNotice('');
    Promise.all([
      api.getLibraryChunks(pid, paperId, evidencePeekTarget?.pageNumber ?? undefined).catch(() => null),
      api.listLibraryPapers(pid).catch(() => null),
    ])
      .then(([chunkRes, listRes]) => {
        if (disposed) return;
        const matched = listRes?.papers?.find((p) => p.id === paperId);
        if (matched) {
          setEvidencePeekTarget((cur) => {
            if (!cur || cur.paperId !== paperId) return cur;
            const hasLocalPdf = Boolean(matched.local_pdf_path);
            if (cur.title !== '文献原文定位' && cur.hasLocalPdf === hasLocalPdf && cur.doi === (matched.doi || cur.doi)) {
              return cur;
            }
            return {
              ...cur,
              title: cur.title === '文献原文定位' && matched.title ? matched.title : cur.title,
              doi: cur.doi || matched.doi || undefined,
              year: cur.year ?? matched.year ?? null,
              hasLocalPdf: cur.hasLocalPdf ?? hasLocalPdf,
              abstract: cur.abstract || matched.abstract || undefined,
              authors:
                cur.authors ||
                (Array.isArray(matched.authors)
                  ? matched.authors
                  : matched.authors
                    ? [matched.authors]
                    : undefined),
              venue: cur.venue || matched.journal || undefined,
              status:
                cur.status && cur.status !== 'unverified'
                  ? cur.status
                  : matched.fulltext_status === 'indexed'
                    ? 'fulltext'
                    : matched.abstract
                      ? 'abstract'
                      : 'unverified',
            };
          });
        }
        if (chunkRes?.chunks && chunkRes.chunks.length > 0) {
          setEvidencePeekChunks(chunkRes.chunks);
        } else {
          setEvidencePeekChunks([]);
          if (!matched?.abstract) {
            setEvidencePeekNotice('该文献当前页尚未提取出结构化原文块。');
          }
        }
      })
      .finally(() => {
        if (!disposed) setEvidencePeekLoading(false);
      });
    return () => {
      disposed = true;
    };
  }, [evidencePeekTarget?.paperId, evidencePeekTarget?.pageNumber, activeProjectId]);

  // Load selected conversation + SSE subscription
  const openConversation = useCallback(
    async (cid: string) => {
      if (!(await confirmLeaveDirtyPaper('focused'))) return;
      setEvidencePeekTarget(null);
      if (cid === activeConv?.id) {
        const nextView: 'focused' | 'auto_discovery' =
          activeConv.workspace_mode === 'auto_discovery' ? 'auto_discovery' : 'focused';
        lastChatViewRef.current = nextView;
        switchDraftContext(`conv:${activeConv.id}`);
        pushNavHistory({ view: nextView, convId: activeConv.id });
        setView(nextView);
        return;
      }
      const current = ++session.current;
      const res = await api.getConversation(cid);
      if (current !== session.current) return;
      const nextView: 'focused' | 'auto_discovery' =
        res.conversation.workspace_mode === 'auto_discovery' ? 'auto_discovery' : 'focused';
      lastChatViewRef.current = nextView;
      switchDraftContext(`conv:${res.conversation.id}`);
      setModelOverride(res.conversation.model || '');
      setSelectedFile(null);
      setSplitOpen(false);
      setSelectedRefs([]);
      setRefPickerOpen(false);
      setRefQuery('');
      setSelectedSkills([]);
      setPaperUrlInput('');
      setStashedDraft('');
      setActiveConv(res.conversation);
      setActiveProjectId(res.conversation.project_id || 'default');
      setMessages(res.messages);
      setIsRunning(Boolean(res.conversation.running));
      setWorkflowMode(canonicalModeId(res.conversation.workflow_mode || 'auto_pilot'));
      setExecutionStyle(res.conversation.execution_style || 'auto');
      const last = [...res.messages].reverse().find((msg) => msg.role === 'user' && msg.metadata.mode_params);
      setCandidate(undefined);
      setPendingLoop(undefined);
      setChecks((last?.metadata.mode_params as { checklist?: string[] })?.checklist || []);
      const opts = last?.metadata.mode_params as Partial<typeof initialOptions> | undefined;
      setLoopOptions({
        ...initialOptions,
        max_rounds: opts?.max_rounds ?? initialOptions.max_rounds,
        parallel: opts?.parallel ?? false,
        parallelism: opts?.parallelism ?? 2,
        fail_fast: opts?.fail_fast ?? false,
        task_graph: opts?.task_graph,
        max_calls: opts?.max_calls ?? initialOptions.max_calls,
        criteria: opts?.criteria ?? '',
        review_model: opts?.review_model ?? '',
        pause_after_plan: opts?.pause_after_plan ?? false,
      });
      setTopology(res.conversation.topology || 'single');
      setComputeTarget(res.conversation.compute_target || 'cpu');
      setLiveParts([]);
      setAttachments([]);
      pushNavHistory({ view: nextView, convId: res.conversation.id });
      setView(nextView);
    },
    [activeConv, switchDraftContext, pushNavHistory, confirmLeaveDirtyPaper],
  );

  const syncConversation = useCallback(async (cid: string) => {
    const expected = session.current;
    const ticket = ++version.current;
    const res = await api.getConversation(cid);
    if (expected !== session.current || ticket !== version.current) return;
    setActiveConv(res.conversation);
    setMessages(res.messages);
    setIsRunning(!!res.conversation.running);
    if (!res.conversation.running) {
      setLiveParts([]);
      setFileRefreshSignal((n) => n + 1);
    }
  }, []);

  useEffect(() => {
    if (!activeConv?.id) return;
    let closed = false;
    const expected = session.current;
    setStreamDown(false);
    const cid = activeConv.id;
    const es = new EventSource(api.eventsUrl(cid));
    es.onerror = () => {
      if (!closed) setStreamDown(true);
    };
    es.onopen = () => {
      if (!closed) setStreamDown(false);
    };
    es.onmessage = (ev) => {
      if (closed || expected !== session.current) return;
      try {
        const frame = JSON.parse(ev.data) as SseEventFrame | PartDeltaFrame;
        if (frame.t === 'snapshot') {
          setIsRunning(Boolean(frame.running));
          void syncConversation(cid).catch(() => setStreamDown(true));
          if (Array.isArray(frame.parts)) setLiveParts(frame.parts);
        } else if (frame.t === 'run-started') {
          setIsRunning(true);
          runStartedAtRef.current = Date.now();
          setRunElapsedSec(0);
          void syncConversation(cid).catch(() => setStreamDown(true));
          setLiveParts([]);
        } else if (frame.t === 'part' && frame.part) {
          const incoming: MessagePart = frame.part;
          setLiveParts((prev) => {
            const idx = prev.findIndex((p) => p.id === incoming.id);
            if (idx >= 0) {
              const copy = [...prev];
              copy[idx] = incoming;
              return copy;
            }
            return [...prev, incoming];
          });
          if (incoming.type === 'artifact' && incoming.path) {
            setFileRefreshSignal((n) => n + 1);
            if (
              (viewRef.current === 'focused' || viewRef.current === 'auto_discovery') &&
              !evidencePeekTargetRef.current &&
              !/^(literature|analysis|runs|workers)\//.test(incoming.path)
            ) {
              openSplitWorkbench('preview', incoming.path);
            }
          }
        } else if (frame.t === 'part_delta') {
          const pid = frame.part_id || frame.partId || '';
          const delta = typeof frame.delta === 'string' ? frame.delta : '';
          const field = frame.field || 'text';
          if (pid && delta) {
            setLiveParts((prev) => {
              const idx = prev.findIndex((p) => p.id === pid);
              if (idx >= 0) {
                const cur = prev[idx];
                const copy = [...prev];
                if (field === 'output') {
                  copy[idx] = { ...cur, output: (cur.output || '') + delta, status: cur.status || 'running' };
                } else {
                  copy[idx] = { ...cur, text: (cur.text || '') + delta, status: cur.status || 'running' };
                }
                return copy;
              }
              const inferredType: MessagePart['type'] =
                frame.part_type || (field === 'reasoning' ? 'reasoning' : field === 'output' ? 'tool' : 'text');
              const created: MessagePart =
                field === 'output'
                  ? { id: pid, type: inferredType, output: delta, status: 'running' }
                  : { id: pid, type: inferredType, text: delta, status: 'running' };
              return [...prev, created];
            });
          }
        } else if (frame.t === 'done') {
          const final = frame.message;
          if (final) {
            setMessages((prev) => prev.some((m) => m.id === final.id)
              ? prev.map((m) => m.id === final.id ? final : m)
              : [...prev, final]);
            setLiveParts([]);
          }
          setIsRunning(false);
          setSteerLogByConv((prev) => {
            if (!prev[cid]?.length) return prev;
            const next = { ...prev };
            delete next[cid];
            return next;
          });
          if (frame.error) showToast(frame.error);
          void syncConversation(cid).catch(() => setStreamDown(true));
          void refreshConversations().catch(() => {});
        }
      } catch {
        // ignore keepalive/malformed
      }
    };
    return () => {
      closed = true;
      es.close();
    };
  }, [activeConv?.id, refreshConversations, syncConversation, openSplitWorkbench, showToast]);

  // Live elapsed timer for the explicit running Steer status bar
  useEffect(() => {
    if (!isRunning) {
      setRunElapsedSec(0);
      return;
    }
    const baseMs = activeConv?.running_since ? activeConv.running_since * 1000 : Date.now();
    runStartedAtRef.current = baseMs;
    const sync = () => setRunElapsedSec(Math.max(0, Math.floor((Date.now() - runStartedAtRef.current) / 1000)));
    sync();
    const timer = window.setInterval(sync, 1000);
    return () => window.clearInterval(timer);
  }, [isRunning, activeConv?.id, activeConv?.running_since]);

  const scheduleFollowBottom = useCallback(() => {
    if (!nearBottomRef.current) return;
    if (scrollRafRef.current !== null) return;
    scrollRafRef.current = window.requestAnimationFrame(() => {
      scrollRafRef.current = null;
      const el = chatScrollRef.current;
      if (!el || !nearBottomRef.current) return;
      const targetTop = Math.max(0, el.scrollHeight - el.clientHeight);
      if (Math.abs(targetTop - el.scrollTop) > 1) {
        el.scrollTo({ top: targetTop, behavior: 'auto' });
      }
    });
  }, []);

  useEffect(() => {
    return () => {
      if (scrollRafRef.current !== null) {
        window.cancelAnimationFrame(scrollRafRef.current);
      }
    };
  }, []);

  const lastChatTopRef = useRef(0);
  const handleChatScroll = useCallback(() => {
    const el = chatScrollRef.current;
    if (!el) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    // A small upward gesture must stay detached, even inside the bottom margin.
    // Track direction for keyboard, touch and scrollbar scrolling as well.
    if (distance <= 1) nearBottomRef.current = true;
    else if (el.scrollTop < lastChatTopRef.current) nearBottomRef.current = false;
    lastChatTopRef.current = el.scrollTop;
    setShowJumpBottom(!nearBottomRef.current);
  }, []);

  const handleChatWheel = useCallback((e: React.WheelEvent<HTMLDivElement>) => {
    if (e.deltaY < 0 && e.currentTarget.scrollTop > 0) {
      nearBottomRef.current = false;
    }
  }, []);

  const scrollToBottom = useCallback((behavior: ScrollBehavior = 'smooth') => {
    nearBottomRef.current = true;
    setShowJumpBottom(false);
    const el = chatScrollRef.current;
    if (el) {
      el.scrollTo({ top: el.scrollHeight, behavior });
    } else {
      bottomRef.current?.scrollIntoView({ behavior });
    }
  }, []);

  // Track latest streaming text/reasoning/output lengths so auto-scroll tracks every token chunk
  const streamContentDigest = useMemo(() => {
    let total = 0;
    for (const p of liveParts) {
      if (p.text) total += p.text.length;
      if (p.output) total += p.output.length;
    }
    return `${liveParts.length}:${total}`;
  }, [liveParts]);

  useEffect(() => {
    if (nearBottomRef.current) {
      scheduleFollowBottom();
    }
  }, [messages.length, streamContentDigest, isRunning, scheduleFollowBottom]);

  // Observe content height growth (tables, KaTeX, syntax blocks, Mermaid, expanded cards) while pinned
  useEffect(() => {
    const contentEl = chatContentRef.current;
    if (!contentEl || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => {
      if (nearBottomRef.current) {
        scheduleFollowBottom();
      }
    });
    ro.observe(contentEl);
    if (chatScrollRef.current) ro.observe(chatScrollRef.current);
    return () => ro.disconnect();
  }, [activeConv?.id, view, messages.length > 0, scheduleFollowBottom]);

  useEffect(() => {
    lastChatTopRef.current = 0;
    nearBottomRef.current = true;
    setShowJumpBottom(false);
    scheduleFollowBottom();
  }, [activeConv?.id, scheduleFollowBottom]);

  const startNewTask = useCallback(
    async (
      targetView: AppView = 'focused',
      modeId: CanonicalModeId | string = 'auto',
      projectIdOverride?: string,
    ): Promise<boolean> => {
      if (!labsEnabled && ADVANCED_VIEWS.has(targetView)) {
        showToast('该功能属于实验室高级编排，可在 设置 › 外观与偏好 中开启「实验室 / 高级编排功能」');
        return false;
      }
      if (!(await confirmLeaveDirtyPaper(targetView))) return false;
      setEvidencePeekTarget(null);
      session.current++;
      const targetPid = normalizeProjectId(projectIdOverride ?? activeProjectId);
      const chatMode: 'focused' | 'auto_discovery' = targetView === 'auto_discovery' ? 'auto_discovery' : 'focused';
      lastChatViewRef.current = chatMode;
      const nextKey = getDraftKey(targetPid, null, chatMode);
      switchDraftContext(nextKey, '');
      setModelOverride('');
      setSelectedRefs([]);
      setRefPickerOpen(false);
      setRefQuery('');
      setPaperUrlInput('');
      setSelectedSkills([]);
      setStashedDraft('');
      setStreamDown(false);
      setActiveConv(null);
      setMessages([]);
      setLiveParts([]);
      setIsRunning(false);
      setAttachments([]);
      setSelectedFile(null);
      setSplitOpen(false);
      setOpenPopover(null);
      pushNavHistory({ view: targetView, convId: null });
      setView(targetView);
      setWorkflowMode(canonicalModeId(modeId));
      setLoopOptions(initialOptions);
      setChecks([]);
      setCandidate(undefined);
      setPendingLoop(undefined);
      setTopology(targetView === 'auto_discovery' ? 'novix_5_agent' : 'single');
      setExecutionStyle(targetView === 'auto_discovery' ? 'loop' : 'auto');
      if (typeof window !== 'undefined' && window.innerWidth < SIDEBAR_NARROW_BREAKPOINT) {
        setSidebarOpen(false);
      }
      return true;
    },
    [activeProjectId, switchDraftContext, pushNavHistory, labsEnabled, showToast, confirmLeaveDirtyPaper],
  );

  const selectProject = useCallback(
    async (rawPid: string): Promise<boolean> => {
      const curPid = normalizeProjectId(activeProjectId);
      const nextPid = normalizeProjectId(rawPid);
      if (curPid === nextPid) return true;
      if (view === 'paper' && !(await confirmLeaveDirtyPaper())) return false;
      let nextConv = activeConv;
      if (activeConv && normalizeProjectId(activeConv.project_id) !== nextPid) {
        session.current++;
        nextConv = null;
        setActiveConv(null);
        setMessages([]);
        setLiveParts([]);
        setIsRunning(false);
        setAttachments([]);
        setSelectedFile(null);
        setSplitOpen(false);
        setStreamDown(false);
      }
      setSelectedRefs([]);
      setRefPickerOpen(false);
      setRefQuery('');
      setSelectedSkills([]);
      setPaperUrlInput('');
      setStashedDraft('');
      setCandidate(undefined);
      setPendingLoop(undefined);
      setActiveProjectId(nextPid);
      const chatMode: AppView = view === 'auto_discovery' ? 'auto_discovery' : lastChatViewRef.current;
      const nextKey = getDraftKey(nextPid, nextConv, chatMode);
      switchDraftContext(nextKey);
      return true;
    },
    [activeProjectId, activeConv, view, switchDraftContext, confirmLeaveDirtyPaper],
  );

  const switchWorkspace = useCallback(
    async (next: AppView): Promise<boolean> => {
      setOpenPopover(null);
      if (!labsEnabled && ADVANCED_VIEWS.has(next)) {
        showToast('该功能属于实验室高级编排，可在 设置 › 外观与偏好 中开启「实验室 / 高级编排功能」');
        return false;
      }
      if (!(await confirmLeaveDirtyPaper(next))) return false;
      setEvidencePeekTarget(null);
      if (next !== 'focused' && next !== 'auto_discovery') {
        setSideChatOpen(false);
        setLeadDrawerOpen(false);
      }
      if (next === 'focused' || next === 'auto_discovery') {
        lastChatViewRef.current = next;
        if (activeConv && (activeConv.workspace_mode === 'auto_discovery') !== (next === 'auto_discovery')) {
          startNewTask(next);
          return true;
        }
        const nextKey = getDraftKey(activeProjectId, activeConv, next);
        switchDraftContext(nextKey);
        if (!activeConv) {
          setTopology(next === 'auto_discovery' ? 'novix_5_agent' : 'single');
          setExecutionStyle(next === 'auto_discovery' ? 'loop' : 'auto');
        }
      }
      if (typeof window !== 'undefined' && window.innerWidth < SIDEBAR_NARROW_BREAKPOINT) {
        setSidebarOpen(false);
      }
      pushNavHistory({
        view: next,
        convId: next === 'focused' || next === 'auto_discovery' ? activeConv?.id || null : null,
      });
      setView(next);
      return true;
    },
    [activeConv, activeProjectId, startNewTask, switchDraftContext, pushNavHistory, labsEnabled, showToast, confirmLeaveDirtyPaper],
  );

  // Round 8 global keyboard flow: Ctrl+\ sidebar toggle & safe G+C/L/R/P/E view chords
  const handleKeyboardFlowNavigate = useCallback(
    (target: KeyboardFlowView) => {
      if (target === 'chat') void switchWorkspace('focused');
      else void switchWorkspace(target);
    },
    [switchWorkspace],
  );
  useGlobalKeyboardFlow({
    onToggleSidebar: () => setUserSidebarOpen((v) => !v),
    onNavigateView: handleKeyboardFlowNavigate,
  });

  // When the labs toggle is turned off, quietly fall back to the core research surface
  useEffect(() => {
    if (labsEnabled) return;
    if (ADVANCED_VIEWS.has(view)) setView('focused');
    setSidebarMode((m) => (m === 'dispatch' ? 'research' : m));
    setLeadDrawerOpen(false);
  }, [labsEnabled, view]);

  const applyNavEntry = useCallback(
    async (entry: NavEntry) => {
      isRestoringNavRef.current = true;
      try {
        if ((entry.view === 'focused' || entry.view === 'auto_discovery') && entry.convId) {
          await openConversation(entry.convId);
        } else if (entry.view === 'focused' || entry.view === 'auto_discovery') {
          startNewTask(entry.view);
        } else {
          switchWorkspace(entry.view);
        }
      } catch {
        switchWorkspace(entry.view);
      } finally {
        isRestoringNavRef.current = false;
      }
    },
    [openConversation, startNewTask, switchWorkspace],
  );

  const goBack = useCallback(() => {
    if (navIndexRef.current <= 0) return;
    const target = navHistoryRef.current[navIndexRef.current - 1];
    void (async () => {
      if (!(await confirmLeaveDirtyPaper(target.view))) return;
      navIndexRef.current -= 1;
      syncNavBounds();
      await applyNavEntry(target);
    })();
  }, [applyNavEntry, syncNavBounds, confirmLeaveDirtyPaper]);

  const goForward = useCallback(() => {
    if (navIndexRef.current >= navHistoryRef.current.length - 1) return;
    const target = navHistoryRef.current[navIndexRef.current + 1];
    void (async () => {
      if (!(await confirmLeaveDirtyPaper(target.view))) return;
      navIndexRef.current += 1;
      syncNavBounds();
      await applyNavEntry(target);
    })();
  }, [applyNavEntry, syncNavBounds, confirmLeaveDirtyPaper]);

  useEffect(() => {
    goBackRef.current = goBack;
    goForwardRef.current = goForward;
    newTaskShortcutRef.current = () => startNewTask('focused', 'auto');
  }, [goBack, goForward, startNewTask]);

  const ensureConversation = async (): Promise<ConversationItem> => {
    if (activeConv) return activeConv;
    const current = session.current;
    const res = await api.createConversation({
      project_id: activeProjectId === 'all' ? 'default' : activeProjectId,
      workspace_mode: view === 'auto_discovery' ? 'auto_discovery' : 'focused',
      workflow_mode: backendModeId(workflowMode),
      model: modelOverride.trim(),
      execution_style: labsEnabled ? executionStyle : 'auto',
      topology: labsEnabled ? (view === 'auto_discovery' ? 'novix_5_agent' : topology) : 'single',
      compute_target: labsEnabled ? computeTarget : 'cpu',
    });
    if (current !== session.current) throw new Error('已切换会话');
    const oldKey = currentDraftKeyRef.current;
    const curText = inputTextRef.current;
    const newKey = `conv:${res.conversation.id}`;
    draftsByScopeRef.current[oldKey] = '';
    draftsByScopeRef.current[newKey] = curText;
    currentDraftKeyRef.current = newKey;
    setActiveConv(res.conversation);
    refreshConversations().catch(() => {});
    return res.conversation;
  };

  const uploadFilesList = async (files: File[]) => {
    if (!files.length || uploading || busy.current) return;
    const current = session.current;
    setUploading(true);
    try {
      const conv = await ensureConversation();
      for (const file of files) {
        const uploaded = await api.uploadFile(conv.id, file, 'uploads');
        if (current !== session.current) return;
        setAttachments((prev) => [...new Set([...prev, uploaded.path])]);
      }
      setFileRefreshSignal((n) => n + 1);
      showToast(`已上传 ${files.length} 个文件`);
    } catch (err: any) {
      showToast(`上传失败：${err.message}`);
    } finally {
      setUploading(false);
    }
  };

  const handleAttachFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    await uploadFilesList(files);
  };

  const isDiscovery =
    labsEnabled && (view === 'auto_discovery' || (topology === 'novix_5_agent' && executionStyle !== 'loop'));
  const master =
    labsEnabled && scheduling && topology === 'master_worker' && executionStyle !== 'loop' && !isDiscovery;
  const researchEnabled =
    labsEnabled && activeConv?.workspace_mode !== 'paper' && (isDiscovery || executionStyle === 'loop' || master);
  const callLimit = Math.max(1, Math.min(160, config?.chat.max_turns ?? 40));
  const treeProject = activeConv?.project_id || (activeProjectId === 'all' ? 'default' : activeProjectId);

  async function startReplication(plan: LabPlan, pause: boolean, associate: boolean) {
    if (isRunning || busy.current || uploading) throw new Error('请等待当前任务完成。');
    const current = session.current;
    busy.current = true;
    setSending(true);
    try {
      const conv = await ensureConversation();
      if (current !== session.current) throw new Error('已切换会话');
      const linked = associate && candidate?.project === treeProject && view === 'auto_discovery' ? candidate : undefined;
      const labels = {
        auto: '自动提取实验方案并复算可验证的指标',
        train: '监督训练与独立评估',
        demo:
          plan.architecture === 'imagecnn'
            ? '手写数字图像分类'
            : plan.architecture === 'textcnn'
              ? '评论情感分类'
              : '企鹅物种分类训练示例',
        example: '复算 R Journal 企鹅数据的主成分、缺失值和分组相关',
        read: '建立论文全文索引',
        pearson: '复算 Pearson 相关系数',
        pca: '复算前两项主成分解释率',
      };
      const files = [plan.paper, plan.data].filter(Boolean);
      const { conversation: updated } = await api.updateConversation(conv.id, { model: modelOverride.trim() });
      if (current !== session.current) throw new Error('已切换会话');
      setActiveConv(updated);
      setLiveParts([]);
      await api.sendMessage(conv.id, {
        text: [labels[plan.method], plan.paper || plan.identifier, plan.query].filter(Boolean).join(' · '),
        attachments: files,
        explicit_skills: [],
        mode_params: {
          replication: plan,
          pause_after_plan: pause,
          ...(linked ? { candidate_id: linked.id, candidate_revision: linked.revision, candidate_approved: true } : {}),
        },
      });
      if (current !== session.current) return;
      setLabSource(undefined);
      setAttachments((old) => old.filter((p) => !files.includes(p)));
      if (linked) setCandidate(undefined);
      setFileRefreshSignal((n) => n + 1);
      await syncConversation(conv.id).catch(() => setStreamDown(true));
      void refreshConversations().catch(() => {});
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  const withReferences = (text: string) => {
    const tokens = selectedRefs.map(({ label, uri }) =>
      '@[' + label.replace(/[\r\n]/g, ' ').replace(/\]/g, '\\]') + '](' + uri + ')',
    );
    return [tokens.join(' '), text.trim()].filter(Boolean).join('\n\n');
  };

  const queueFollowUp = () => {
    const text = withReferences(inputText);
    if (!activeConv || !text) return;
    setQueuedPrompt({ cid: activeConv.id, text });
    setInputText('');
    setSelectedRefs([]);
    showToast('已加入当前会话下一轮发送队列');
  };

  const handleSend = async (overrideText?: string, overrideMode?: string, checklist?: string[]) => {
    const raw = (overrideText ?? inputText).trim();
    if (/^\/brainstorm(\s|$)/i.test(raw)) {
      const seed = raw.replace(/^\/brainstorm\s*/i, '').trim();
      setInputText('');
      setOpenPopover(null);
      if (labsEnabled) {
        if (seed) setBrainstormSeed(seed);
        setView('brainstorm');
        return;
      }
      // Labs off: route the slash command into the research-first "创新查新" chat mode
      setWorkflowMode('gap_hypothesis');
      if (seed) setInputText(seed);
      showToast('已切换为「创新查新」研究模式；如需头脑风暴工作台，可在 设置 › 外观与偏好 开启实验室功能');
      return;
    }
    if (instance === 'legacy' && /^\/(search|analyze|compact)(\s|$)/i.test(raw)) {
      showToast('旧版后端不支持这条指令，请使用新版预览。');
      return;
    }
    const baseText =
      !checklist && !raw.startsWith('/') && canonicalModeId(overrideMode || workflowMode) === 'verify_manuscript' && paperUrlInput.trim()
        ? `目标论文 URL/DOI：${paperUrlInput.trim()}\n\n${raw || '请解析该论文核心方法并在本地复现关键实验与指标。'}`
        : raw;
    const combined = overrideText === undefined ? withReferences(baseText) : baseText;
    if (!combined || isRunning || uploading || busy.current) return;
    const direct = /^\/(search|analyze|compact)(\s|$)/i.test(combined);
    if (researchEnabled && !direct && !config?.chat.has_api_key) {
      showToast('自主研究需要先配置对话模型，公开检索和本地统计可直接使用。');
      setSettingsInitialTab('chat');
      setSettingsOpen(true);
      return;
    }
    const useGraph = scheduling && researchEnabled && (master || loopOptions.parallel);
    if (useGraph && !direct && loopOptions.task_graph?.some((row) => !row.scope.trim() || !row.name.trim())) {
      showToast('请填写所有子任务的角色和任务描述。');
      return;
    }
    if (supportsTree && researchEnabled && !isDiscovery && !master && !direct && !checklist) {
      setPendingLoop({ task: combined, mode: overrideMode, session: session.current });
      return;
    }
    const linked = !direct && view === 'auto_discovery' && candidate?.project === treeProject ? candidate : undefined;
    const current = session.current;
    busy.current = true;
    setSending(true);
    setOpenPopover(null);

    try {
      const chosenMode = backendModeId(overrideMode || workflowMode);
      const initial = await ensureConversation();
      if (current !== session.current) return;
      const { conversation: conv } = await api.updateConversation(initial.id, {
        workflow_mode: chosenMode,
        execution_style: labsEnabled ? executionStyle : 'auto',
        topology: labsEnabled ? (view === 'auto_discovery' ? 'novix_5_agent' : topology) : 'single',
        compute_target: labsEnabled ? computeTarget : 'cpu',
        model: modelOverride.trim(),
      });
      if (current !== session.current) return;
      setActiveConv(conv);
      setLiveParts([]);
      await api.sendMessage(conv.id, {
        text: combined,
        mode_params: {
          ...modeParams,
          sources,
          ...(roundtableEnabled
            ? {
                roundtable_enabled: true,
                roundtable_models: roundtableModels,
                roundtable_critique: roundtableCritique,
              }
            : runtimeSelection.kind === 'cli'
              ? {
                  runtime_kind: 'cli',
                  cli_agent_id: runtimeSelection.engineId,
                  cli_model: runtimeSelection.model,
                  cli_effort: runtimeSelection.effort,
                  cli_permission: runtimeSelection.permissionMode,
                  cli_worktree: runtimeSelection.useWorktree,
                }
              : {
                  permission_mode: runtimeSelection.permissionMode,
                  ...(runtimeSelection.engineId !== 'primary' ? { model_profile_id: runtimeSelection.engineId } : {}),
                }),
          ...(supportsLoop && researchEnabled
            ? {
                ...loopOptions,
                parallel: useGraph,
                task_graph: useGraph ? loopOptions.task_graph : undefined,
                max_calls: Math.min(callLimit, loopOptions.max_calls),
              }
            : {}),
          ...(linked ? { candidate_id: linked.id, candidate_revision: linked.revision, candidate_approved: true } : {}),
          ...(checklist ? { checklist, checklist_confirmed: true } : {}),
        },
        attachments,
        explicit_skills: selectedSkills,
      });
      if (current !== session.current) return;
      setInputText('');
      setSelectedRefs([]);
      setRefPickerOpen(false);
      setPaperUrlInput('');
      setAttachments([]);
      setCandidate(undefined);
      await syncConversation(conv.id).catch(() => setStreamDown(true));
      void refreshConversations().catch(() => {});
    } catch (err: any) {
      showToast(err.message || '发送失败');
    } finally {
      busy.current = false;
      setSending(false);
    }
  };

  // Auto-dispatch queued follow-up prompt strictly for the conversation it was queued on
  useEffect(() => {
    if (
      !isRunning &&
      !sending &&
      !busy.current &&
      queuedPrompt &&
      activeConv?.id === queuedPrompt.cid &&
      queuedPrompt.text.trim()
    ) {
      const nextMsg = queuedPrompt.text;
      setQueuedPrompt(null);
      void handleSend(nextMsg);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isRunning, sending, queuedPrompt, activeConv?.id]);

  const handleSteerNow = async () => {
    const txt = withReferences(inputText);
    if (!txt || !activeConv || !isRunning || steering) return;
    setSteering(true);
    try {
      await api.steerConversation(activeConv.id, txt);
      const cid = activeConv.id;
      setSteerLogByConv((prev) => ({
        ...prev,
        [cid]: [...(prev[cid] || []), { id: `local_steer_${Date.now()}`, text: txt, ts: Date.now() }],
      }));
      setInputText('');
      setSelectedRefs([]);
      showToast('已将实时纠偏指令注入运行中的研究流程');
    } catch (err: any) {
      showToast(err.message || '纠偏发送失败');
    } finally {
      setSteering(false);
    }
  };

  const handleSaveEvidenceFromChat = async (text: string, titleHint?: string): Promise<boolean> => {
    const pid = activeConv?.project_id || (activeProjectId === 'all' ? 'default' : activeProjectId);
    const cleanTitle = (
      titleHint ||
      activeConv?.title ||
      text.replace(/[#*`>\-\s]+/g, ' ').trim().slice(0, 48) ||
      '研究对话结论摘录'
    ).slice(0, 80);
    try {
      await api.createProjectKnowledge(pid, {
        card_type: 'literature_evidence',
        title: cleanTitle,
        summary: text.slice(0, 420),
        evidence: text.slice(0, 1800),
        tags: ['chat-evidence'],
      });
      showToast('已沉淀至「项目证据」知识库');
      return true;
    } catch (err: any) {
      showToast(err?.message || '沉淀为项目证据失败');
      return false;
    }
  };

  const handleRegenerateLatest = () => {
    if (disabled) return;
    const lastUser = [...messages].reverse().find((m) => m.role === 'user' && m.content.trim());
    if (!lastUser) {
      showToast('未找到可重新生成的上一条问题');
      return;
    }
    void handleSend(lastUser.content);
  };

  const handleToggleConvMeta = async (
    conv: ConversationItem,
    patch: Record<string, unknown>,
    openNextOnDone = false,
  ) => {
    try {
      const res = await api.updateConversation(conv.id, { metadata: patch });
      setConversations((list) => list.map((c) => (c.id === conv.id ? { ...c, metadata: res.conversation.metadata } : c)));
      if (activeConv?.id === conv.id) {
        setActiveConv((prev) => (prev ? { ...prev, metadata: res.conversation.metadata } : prev));
      }
      if (patch.pinned !== undefined) showToast(patch.pinned ? '已置顶至侧边栏顶部' : '已取消置顶');
      else if (patch.favorite !== undefined) showToast(patch.favorite ? '已加入收藏会话' : '已取消收藏');
      else if (patch.thread_status === 'done') {
        showToast(`已将「${conv.title}」标记为完成`);
        if (openNextOnDone) {
          const nextConv = conversations.find(
            (c) => c.id !== conv.id && (c.metadata?.thread_status as string | undefined) !== 'done',
          );
          if (nextConv) void openConversation(nextConv.id);
        }
      }
    } catch (err: any) {
      showToast(err.message || '更新会话标记失败');
    }
  };

  const handleQuickStartCli = (cliId: string) => {
    const target = cliAgents.find((a) => a.id === cliId);
    setRuntimeSelection({
      kind: 'cli',
      engineId: cliId,
      model: target?.default_model || '',
      effort: target?.effort || 'high',
      permissionMode: target?.permission_mode || 'workspace',
      useWorktree: false,
    });
    setRoundtableEnabled(false);
    startNewTask('focused', 'auto');
    showToast(`已切换至 ${target?.name || cliId}，直接输入科研指令即可启动`);
    window.setTimeout(() => textareaRef.current?.focus(), 60);
  };

  const handleLaunchPaperTask = async ({
    venue,
    action,
    topic,
    files,
  }: {
    venue: VenueItem;
    action: 'draft' | 'adapt';
    topic: string;
    files: File[];
  }) => {
    if (busy.current) return;
    const current = session.current;
    busy.current = true;
    setSending(true);
    try {
      const convRes = await api.createConversation({
        title: `${venue.short_name} · ${action === 'draft' ? '论文起草' : '会议改排'}`,
        project_id: activeProjectId === 'all' ? 'default' : activeProjectId,
        workspace_mode: 'paper',
        workflow_mode: backendModeId('auto'),
        execution_style: 'loop',
        topology: 'novix_5_agent',
        compute_target: computeTarget,
        metadata: { venue_id: venue.id, venue_name: venue.short_name, paper_action: action },
      });
      const conv = convRes.conversation;
      const paths: string[] = [];
      for (const file of files) paths.push((await api.uploadFile(conv.id, file, 'materials')).path);
      if (current !== session.current) return;
      session.current++;
      setLiveParts([]);
      setSelectedSkills([]);
      setSelectedFile(null);
      setSplitTab('preview');
      setModelOverride('');
      setAttachments([]);
      lastChatViewRef.current = 'focused';
      switchDraftContext(`conv:${conv.id}`, '');
      setWorkflowMode('auto');
      setActiveConv(conv);
      setMessages([]);
      setView('focused');
      setTopology('novix_5_agent');
      setExecutionStyle('loop');
      setSplitOpen(true);

      const prompt = `[Paper Preparation · ${venue.short_name} (${venue.template_format}) · ${
        action === 'draft' ? 'Draft a Paper' : 'Adapt to Conference'
      }]\n目标会议要求：${venue.notes}\n\n研究内容与指令：\n${topic}`;
      const paperSession = session.current;
      await api.sendMessage(conv.id, {
        attachments: paths,
        text: prompt,
        mode_params: { venue_id: venue.id, action },
      });
      if (session.current === paperSession) await syncConversation(conv.id);
    } catch (err: any) {
      showToast(err.message || '启动论文任务失败');
    } finally {
      busy.current = false;
      setSending(false);
      void refreshConversations().catch(() => {});
    }
  };

  const handleCreateProject = async (stayInView = false) => {
    const name = await prompt({
      title: '新建科研项目',
      placeholder: '输入项目名称',
      confirmLabel: '创建',
    });
    if (!name?.trim()) return;
    try {
      const res = await api.createProject(name.trim());
      setProjects((p) => [...p, res.project]);
      setExpandedProjects((e) => ({ ...e, [res.project.id]: true }));
      if (!stayInView) {
        if (await startNewTask('focused', 'auto', res.project.id)) {
          setActiveProjectId(res.project.id);
        }
      } else {
        void selectProject(res.project.id);
      }
      showToast(`已创建项目「${res.project.name}」`);
    } catch (err: any) {
      showToast(err.message || '创建项目失败');
    }
  };

  const handleRenameProject = async (proj: ProjectItem, e: React.MouseEvent) => {
    e.stopPropagation();
    const next = await prompt({
      title: '重命名科研项目',
      defaultValue: DISPLAY_PROJECT_NAME(proj),
      confirmLabel: '保存',
    });
    if (!next?.trim() || next.trim() === proj.name) return;
    try {
      const res = await api.updateProject(proj.id, { name: next.trim() });
      setProjects((list) => list.map((p) => (p.id === proj.id ? res.project : p)));
      showToast(`项目已更名为「${res.project.name}」`);
    } catch (err: any) {
      showToast(err.message || '重命名项目失败');
    }
  };

  const commitRenameConversation = async (cid: string) => {
    const trimmed = renameDraft.trim();
    setRenamingConvId(null);
    if (!trimmed) return;
    try {
      const res = await api.updateConversation(cid, { title: trimmed });
      setConversations((list) => list.map((c) => (c.id === cid ? { ...c, title: res.conversation.title } : c)));
      if (activeConv?.id === cid) setActiveConv((prev) => (prev ? { ...prev, title: res.conversation.title } : prev));
    } catch (err: any) {
      showToast(err.message || '重命名会话失败');
    }
  };

  const handleQuickDeleteConv = async (cid: string, e: React.MouseEvent) => {
    e.stopPropagation();
    const ok = await confirm({
      title: '删除这条会话记录？',
      description: '工作区已生成的产物文件仍会保留。',
      confirmLabel: '确认删除',
      danger: true,
    });
    if (!ok) return;
    try {
      await api.batchDeleteConversations([cid]);
      if (activeConv?.id === cid) startNewTask('focused');
      refreshConversations();
    } catch (err: any) {
      showToast(err.message || '删除失败');
    }
  };

  const hasTable = attachments.some((path) => /\.(csv|tsv)$/i.test(path));
  const disabled = sending || uploading || isRunning;
  const isEmptyChat = messages.length === 0;
  const activeProject = projects.find((p) => p.id === activeProjectId) || projects[0];
  const activeCliObj =
    runtimeSelection.kind === 'cli' ? cliAgents.find((a) => a.id === runtimeSelection.engineId) || null : null;
  const activePoolObj =
    runtimeSelection.kind === 'api' && runtimeSelection.engineId !== 'primary'
      ? (config?.model_pool || []).find((m) => m.id === runtimeSelection.engineId) || null
      : null;
  const activeCliModelLabel = useMemo(() => {
    if (runtimeSelection.kind !== 'cli' || !activeCliObj) return '';
    if (!runtimeSelection.model) return activeCliObj.name;
    for (const grp of activeCliObj.model_groups || []) {
      const hit = grp.models.find((m) => m.id === runtimeSelection.model);
      if (hit?.label) return hit.label;
    }
    return runtimeSelection.model;
  }, [runtimeSelection.kind, runtimeSelection.model, activeCliObj]);
  const effectiveModel = roundtableEnabled
    ? `多 Agent 圆桌 (${roundtableModels.length || '自动'})`
    : runtimeSelection.kind === 'cli'
      ? activeCliModelLabel || activeCliObj?.name || runtimeSelection.engineId
      : activePoolObj
        ? activePoolObj.name
        : modelOverride.trim() || config?.chat.model || '未配置模型';
  const privacyMode = config?.privacy?.mode || 'shield';
  const effortDisplay =
    runtimeSelection.effort === 'max'
      ? '极高'
      : runtimeSelection.effort === 'high'
        ? '高'
        : runtimeSelection.effort === 'medium'
          ? '中'
          : '低';
  const shortStrategyLabel =
    runtimeSelection.kind === 'cli'
      ? effortDisplay
      : view === 'auto_discovery' || topology === 'novix_5_agent'
        ? '探索'
        : master
          ? '并行'
          : executionStyle === 'loop'
            ? '迭代'
            : executionStyle === 'discuss'
              ? '探讨'
              : executionStyle === 'task'
                ? '执行'
                : effortDisplay;

  const modeTriggerLabel =
    workflowMode === 'auto'
      ? '智能默认'
      : CANONICAL_WORKFLOW_MODES.find((m) => m.id === workflowMode)?.label || '智能默认';

  const filteredSkills = useMemo(
    () =>
      skillsCatalog.filter(
        (s) => s.enabled && `${s.slug} ${s.description}`.toLowerCase().includes(skillPickerQuery.toLowerCase()),
      ),
    [skillsCatalog, skillPickerQuery],
  );

  // Inline slash command suggestions when user starts typing "/"
  const slashQuery = inputText.startsWith('/') && !inputText.includes('\n') && !inputText.includes(' ') ? inputText.slice(1).toLowerCase() : null;
  const slashCommands = useMemo(() => {
    if (slashQuery === null) return [];
    const base = [
      ...(labsEnabled
        ? [{ cmd: '/brainstorm ', label: '科研头脑风暴', desc: '进入假说发散、审稿对抗与 brainstorm.md 孵化工作台' }]
        : []),
      { cmd: '/search ', label: '公开文献检索', desc: '直接检索 OpenAlex / arXiv / PubMed / Crossref（免密钥）' },
      { cmd: '/analyze', label: '本地数据统计', desc: '对已上传的 CSV / TSV 执行本地描述统计（免密钥）' },
      { cmd: '/compact', label: '压缩上下文', desc: '总结当前对话释放上下文窗口' },
    ];
    return base.filter((c) => c.cmd.toLowerCase().includes(slashQuery) || c.label.includes(slashQuery));
  }, [slashQuery, labsEnabled]);

  const headerTitle =
    view === 'projects'
      ? '项目证据'
      : view === 'library'
        ? '文献库'
        : view === 'boards'
        ? '科研看板'
        : view === 'missions'
          ? '科研冲刺'
          : view === 'plans'
            ? '方案编排'
            : view === 'replication'
              ? '文献复现'
              : view === 'brainstorm'
              ? '头脑风暴'
              : view === 'paper'
                ? '论文工坊'
                : view === 'images'
                  ? '科研绘图'
                  : view === 'skills'
                    ? '技能中心'
                    : activeConv?.title || (view === 'auto_discovery' ? '自主探索' : '新会话');

  const canSubmit =
    !disabled &&
    (Boolean(inputText.trim()) || selectedRefs.length > 0 || (workflowMode === 'verify_manuscript' && Boolean(paperUrlInput.trim())));

  // Reusable flat hairline composer card (used on Home Hero 660px & Bottom of Active Chat 820px)
  const renderComposerCard = (compact: boolean) => (
    <div ref={composerRef} className={`w-full relative ${compact ? 'max-w-[820px] mx-auto' : 'max-w-[660px]'}`}>
      <input
        ref={fileInputRef}
        type="file"
        multiple
        disabled={uploading || sending}
        className="hidden"
        onChange={handleAttachFile}
      />

      {/* Inline Slash Command Menu */}
      {slashCommands.length > 0 && (
        <div
          className={`dl-popover dl-pop-in absolute left-0 right-0 z-40 rounded-2xl p-1.5 ${
            compact ? 'bottom-full mb-2' : 'bottom-full mb-2'
          }`}
        >
          <div className="px-3 py-1 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
            快捷指令
          </div>
          {slashCommands.map((item) => (
            <button
              key={item.cmd}
              type="button"
              onClick={() => {
                if (item.cmd === '/analyze' || item.cmd === '/compact') {
                  void handleSend(item.cmd);
                } else {
                  setInputText(item.cmd);
                  textareaRef.current?.focus();
                }
              }}
              className="w-full flex items-center justify-between gap-3 px-3 py-2 rounded-xl text-left hover:bg-[var(--dl-hover)] transition"
            >
              <span className="font-mono text-[13.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
                {item.cmd.trim()}
              </span>
              <span className="text-[13px] truncate" style={{ color: 'var(--dl-text-secondary)' }}>
                {item.label} · {item.desc}
              </span>
            </button>
          ))}
        </div>
      )}

      {/* Inline @ Scientific Object Reference Picker */}
      {refPickerOpen && (
        <ReferencePicker
          projectId={activeProjectId}
          conversationId={activeConv?.id}
          query={refQuery}
          compact={compact}
          onClose={() => setRefPickerOpen(false)}
          onSelect={(item) => {
            setInputText((prev) => prev.replace(/(^|\s)@[^\s]*$/, '$1'));
            if (item.kind === 'skill') {
              const slug = item.label.replace(/^\//, '');
              setSelectedSkills((prev) => (prev.includes(slug) ? prev : [...prev, slug]));
            } else {
              setSelectedRefs((prev) => (prev.some((r) => r.uri === item.uri) ? prev : [...prev, item]));
            }
            setRefPickerOpen(false);
            textareaRef.current?.focus();
          }}
        />
      )}

      {/* Explicit Live Steer Status Strip While Task Is Running */}
      {isRunning && (
        <div
          data-testid="live-steer-bar"
          className="mb-1.5 rounded-xl border px-3 py-1.5 flex flex-wrap items-center justify-between gap-2 text-[12px]"
          style={{
            borderColor: 'var(--dl-border)',
            backgroundColor: 'var(--dl-subtle)',
            color: 'var(--dl-text-secondary)',
          }}
        >
          <div className="flex items-center gap-2 min-w-0">
            <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" style={{ color: 'var(--dl-text)' }} />
            <span className="font-medium dl-tabular shrink-0" style={{ color: 'var(--dl-text)' }}>
              推演进行中 · {Math.floor(runElapsedSec / 60)}:{String(runElapsedSec % 60).padStart(2, '0')}
            </span>
            <span className="truncate" style={{ color: 'var(--dl-text-muted)' }}>
              输入即可实时纠偏，或回车排队执行
            </span>
          </div>
          <button
            type="button"
            onClick={() => activeConv && api.stopConversation(activeConv.id).catch((e) => showToast(e.message))}
            className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11.5px] font-medium transition hover:opacity-90 shrink-0 dl-status-err border"
          >
            <Square className="h-2.5 w-2.5 fill-current" />
            <span>停止</span>
          </button>
        </div>
      )}

      {/* Main Hairline Composer Card */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!composerDragOver) setComposerDragOver(true);
        }}
        onDragLeave={() => setComposerDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setComposerDragOver(false);
          const dropped = Array.from(e.dataTransfer.files || []);
          if (dropped.length > 0) void uploadFilesList(dropped);
        }}
        className={`dl-composer rounded-[18px] ${compact ? 'px-4 pt-3 pb-2.5' : 'px-4 pt-3.5 pb-3'}`}
        style={composerDragOver ? { borderColor: 'var(--dl-accent)' } : undefined}
      >
        {/* Queued / Stashed Banner */}
        {((queuedPrompt && queuedPrompt.cid === activeConv?.id) || stashedDraft) && (
          <div className="flex flex-wrap items-center gap-2 pb-2 text-[12px]">
            {queuedPrompt && queuedPrompt.cid === activeConv?.id && (
              <div className="inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 border dl-status-info max-w-full">
                <Clock className="h-3 w-3 shrink-0" />
                <span className="truncate max-w-[260px]">已排队：{queuedPrompt.text}</span>
                <button type="button" onClick={() => setQueuedPrompt(null)} className="hover:opacity-100 opacity-75">
                  <X className="h-3 w-3" />
                </button>
              </div>
            )}
            {stashedDraft && (
              <button
                type="button"
                onClick={() => {
                  setInputText(stashedDraft);
                  setStashedDraft('');
                  textareaRef.current?.focus();
                }}
                className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 border hover:bg-[var(--dl-hover)]"
                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                title="点击或按 Ctrl+S 取回暂存草稿"
              >
                <span>已暂存草稿 · 点击取回</span>
              </button>
            )}
          </div>
        )}

        {/* Conditional Active Chips / Paper URL (mode controls tucked into mode-options popover) */}
        {(roundtableEnabled ||
          selectedRefs.length > 0 ||
          selectedSkills.length > 0 ||
          attachments.length > 0 ||
          candidate?.project === treeProject ||
          workflowMode === 'verify_manuscript') && (
          <div className="flex flex-wrap items-center gap-1.5 pb-2.5">
            {selectedRefs.map((ref) => (
              <span
                key={ref.uri}
                className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[12px] border"
                style={{
                  backgroundColor: 'var(--dl-accent-soft)',
                  borderColor: 'var(--dl-accent-border)',
                  color: 'var(--dl-text)',
                }}
                title={ref.uri}
              >
                <span className="text-[11.5px] font-medium opacity-75 whitespace-nowrap shrink-0">{ref.badge}</span>
                <span className="max-w-[160px] truncate font-medium">@{ref.label}</span>
                <button
                  type="button"
                  onClick={() => setSelectedRefs((list) => list.filter((x) => x.uri !== ref.uri))}
                  className="opacity-60 hover:opacity-100"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
            {roundtableEnabled && (
              <span
                className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[12.5px] border"
                style={{
                  backgroundColor: 'var(--dl-accent-soft)',
                  borderColor: 'var(--dl-accent-border)',
                  color: 'var(--dl-text)',
                }}
              >
                <Users className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                <span>多模型圆桌 · {roundtableModels.length ? `${roundtableModels.length} 位模型` : '自动多视角'}</span>
                <button type="button" onClick={() => setRoundtableEnabled(false)} className="opacity-60 hover:opacity-100">
                  <X className="h-3 w-3" />
                </button>
              </span>
            )}
            {candidate?.project === treeProject && (
              <span
                className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[12.5px] border"
                style={{
                  background: 'var(--dl-accent-soft)',
                  borderColor: 'var(--dl-accent-border)',
                  color: 'var(--dl-text)',
                }}
              >
                <Compass className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                <span className="max-w-[200px] truncate">{candidate.title}</span>
                <button type="button" onClick={() => setCandidate(undefined)} className="opacity-60 hover:opacity-100">
                  <X className="h-3 w-3" />
                </button>
              </span>
            )}
            {selectedSkills.map((slug) => (
              <span
                key={slug}
                className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[12.5px] font-mono border"
                style={{
                  background: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border-strong)',
                  color: 'var(--dl-text)',
                }}
              >
                @{slug}
                <button
                  type="button"
                  onClick={() => setSelectedSkills((s) => s.filter((x) => x !== slug))}
                  className="opacity-60 hover:opacity-100"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
            {attachments.map((att) => (
              <span
                key={att}
                className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[12.5px] font-mono border"
                style={{
                  background: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border-strong)',
                  color: 'var(--dl-text-secondary)',
                }}
              >
                <Paperclip className="h-3 w-3" />
                <span className="max-w-[180px] truncate">{att}</span>
                <button
                  type="button"
                  onClick={() => setAttachments((a) => a.filter((x) => x !== att))}
                  className="opacity-60 hover:opacity-100"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
            {workflowMode === 'verify_manuscript' && (
              <input
                value={paperUrlInput}
                onChange={(e) => setPaperUrlInput(e.target.value)}
                placeholder="粘贴目标论文 URL 或 DOI（如 https://arxiv.org/abs/2106.09685）"
                className="dl-input-bare w-full mt-1 rounded-xl px-3 py-2 text-[13.5px] font-mono outline-none border focus:border-[var(--dl-border-strong)]"
                style={{
                  background: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              />
            )}
          </div>
        )}

        {/* Textarea */}
        <textarea
          ref={textareaRef}
          rows={compact ? 1 : 2}
          value={inputText}
          onChange={(e) => {
            const val = e.target.value;
            setInputText(val);
            const atMatch = /(?:^|\s)@([^\s@]*)$/.exec(val);
            if (atMatch) {
              setRefQuery(atMatch[1] || '');
              setRefPickerOpen(true);
            } else {
              setRefPickerOpen(false);
            }
          }}
          onKeyDown={(e) => {
            if (refPickerOpen && ['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(e.key)) {
              return;
            }
            if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 's') {
              e.preventDefault();
              if (inputText.trim()) {
                setStashedDraft(inputText);
                setInputText('');
                showToast('已暂存输入草稿（再按 Ctrl+S 取回）');
              } else if (stashedDraft) {
                setInputText(stashedDraft);
                setStashedDraft('');
                showToast('已取回暂存草稿');
              }
              return;
            }
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (isRunning && (inputText.trim() || selectedRefs.length) && activeConv) {
                queueFollowUp();
              } else {
                void handleSend();
              }
            }
          }}
          placeholder={
            isRunning
              ? '任务运行中：可输入新指令点击「纠偏」即时注入，或回车「排队」…'
              : workflowMode === 'auto'
                ? '输入研究问题、粘贴 DOI/arXiv、拖入 PDF/CSV，或 @ 引用文献与证据…'
                : activeModeObj?.placeholder || '输入研究问题、粘贴 DOI/arXiv、拖入 PDF/CSV，或 @ 引用文献与证据…'
          }
          className="dl-input-bare w-full bg-transparent text-[15px] leading-[1.6] outline-none resize-none placeholder:text-[var(--dl-text-muted)]"
          style={{ color: 'var(--dl-text)', minHeight: compact ? 44 : 74 }}
        />

        {/* Bottom Action Bar inside Floating Card */}
        <div className="flex flex-wrap sm:flex-nowrap items-center justify-between gap-x-1.5 gap-y-1.5 pt-2">
          {/* Left: "+" & Mode trigger & optional CLI permission pill */}
          <div className="flex items-center gap-0.5 sm:gap-1 relative shrink-0">
            {/* "+" Button */}
            <div className="relative">
              <button
                type="button"
                aria-label="添加文件、技能或科研工具"
                onClick={() => setOpenPopover((cur) => (cur === 'plus' ? null : 'plus'))}
                className="h-7 w-7 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-secondary)' }}
                title="添加文件、技能或科研工具"
              >
                <Plus className="h-[16px] w-[16px]" strokeWidth={1.85} />
              </button>

              {openPopover === 'plus' && (
                <div
                  className={`dl-popover dl-pop-in absolute left-0 z-40 w-64 rounded-2xl p-1.5 space-y-0.5 ${
                    compact ? 'bottom-10' : 'top-10'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => {
                      setOpenPopover(null);
                      fileInputRef.current?.click();
                    }}
                    className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[14px] hover:bg-[var(--dl-hover)] transition text-left"
                  >
                    <Paperclip className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                    <span>上传文件 / 论文 / 数据表</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSkillPickerQuery('');
                      setOpenPopover('skills');
                    }}
                    className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[14px] hover:bg-[var(--dl-hover)] transition text-left"
                  >
                    <Package className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                    <span>装载 @科研技能</span>
                    <span className="ml-auto text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                      {skillsCatalog.length}
                    </span>
                  </button>
                  {supportsReplication && activeConv?.workspace_mode !== 'paper' && (
                    <button
                      type="button"
                      onClick={() => {
                        setOpenPopover(null);
                        setLabSource(
                          (view === 'auto_discovery' && candidate?.project === treeProject && candidate.reference) ||
                            paperUrlInput,
                        );
                      }}
                      className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[14px] hover:bg-[var(--dl-hover)] transition text-left"
                    >
                      <FlaskConical className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                      <span>全文阅读与实验复现</span>
                    </button>
                  )}
                  <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border)' }} />
                  <button
                    type="button"
                    onClick={() => {
                      setOpenPopover(null);
                      if (inputText.trim()) {
                        void handleSend('/search ' + inputText.trim().replace(/^\/search\s+/i, ''));
                      } else {
                        setInputText('/search ');
                        textareaRef.current?.focus();
                      }
                    }}
                    className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[14px] hover:bg-[var(--dl-hover)] transition text-left"
                  >
                    <Search className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                    <span>仅检索公开文献</span>
                  </button>
                  {hasTable && (
                    <button
                      type="button"
                      onClick={() => {
                        setOpenPopover(null);
                        void handleSend('/analyze');
                      }}
                      className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[14px] hover:bg-[var(--dl-hover)] transition text-left"
                    >
                      <FileSpreadsheet className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                      <span>本地表格统计 (/analyze)</span>
                    </button>
                  )}
                  {!isEmptyChat && (
                    <button
                      type="button"
                      onClick={() => {
                        setOpenPopover(null);
                        void handleSend('/compact');
                      }}
                      className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[14px] hover:bg-[var(--dl-hover)] transition text-left"
                    >
                      <Layers className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                      <span>压缩上下文 (/compact)</span>
                    </button>
                  )}
                </div>
              )}

              {/* Skill Picker Popover */}
              {openPopover === 'skills' && (
                <div
                  className={`dl-popover dl-pop-in absolute left-0 z-40 w-80 rounded-2xl p-2.5 space-y-2 ${
                    compact ? 'bottom-10' : 'top-10'
                  }`}
                >
                  <div className="flex items-center gap-2 px-2">
                    <Search className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-muted)' }} />
                    <input
                      autoFocus
                      value={skillPickerQuery}
                      onChange={(e) => setSkillPickerQuery(e.target.value)}
                      placeholder="搜索科研技能（如 rdkit / slides / arxiv）…"
                      className="dl-input-bare flex-1 bg-transparent text-[13.5px] py-1 outline-none"
                      style={{ color: 'var(--dl-text)' }}
                    />
                  </div>
                  <div className="max-h-56 overflow-y-auto space-y-0.5 border-t pt-1.5" style={{ borderColor: 'var(--dl-border)' }}>
                    {filteredSkills.slice(0, 32).map((s) => {
                      const picked = selectedSkills.includes(s.slug);
                      return (
                        <button
                          key={s.slug}
                          type="button"
                          onClick={() => {
                            setSelectedSkills((prev) =>
                              prev.includes(s.slug) ? prev.filter((x) => x !== s.slug) : [...prev, s.slug],
                            );
                            if (inputText.endsWith('@')) setInputText((t) => t.slice(0, -1));
                            setOpenPopover(null);
                          }}
                          className="w-full text-left px-2.5 py-2 rounded-xl hover:bg-[var(--dl-hover)] transition flex items-start justify-between gap-2"
                        >
                          <div className="min-w-0">
                            <div className="font-mono text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
                              /{s.slug}
                            </div>
                            <div className="text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                              {s.description}
                            </div>
                          </div>
                          {picked && <Check className="h-4 w-4 shrink-0 mt-0.5" style={{ color: 'var(--dl-accent)' }} />}
                        </button>
                      );
                    })}
                    {filteredSkills.length === 0 && (
                      <div className="py-6 text-center text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                        未找到匹配技能
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* Workflow Mode Selector (5 canonical research modes) */}
            <div className="relative shrink-0">
              <button
                type="button"
                data-testid="composer-mode-btn"
                aria-label={`科研工作流模式：${modeTriggerLabel}`}
                onClick={() => setOpenPopover((cur) => (cur === 'mode' ? null : 'mode'))}
                className="h-7 inline-flex items-center gap-1 rounded-lg px-2 text-[12.5px] whitespace-nowrap shrink-0 transition hover:bg-[var(--dl-hover)]"
                style={{
                  color: workflowMode === 'auto' ? 'var(--dl-text-secondary)' : 'var(--dl-text)',
                  background: workflowMode === 'auto' ? 'transparent' : 'var(--dl-accent-soft)',
                  fontWeight: workflowMode === 'auto' ? 400 : 500,
                }}
              >
                <span>{modeTriggerLabel}</span>
                <ChevronDown className="h-3 w-3 opacity-70" />
              </button>

              {openPopover === 'mode' && (
                <div
                  className={`dl-popover dl-pop-in absolute left-0 z-40 w-[340px] sm:w-[440px] rounded-2xl p-2 ${
                    compact ? 'bottom-10' : 'top-10'
                  }`}
                >
                  <div className="px-2.5 py-1.5 text-[12.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                    科研工作流模式
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-1">
                    {CANONICAL_WORKFLOW_MODES.map((m) => {
                      const active = workflowMode === m.id;
                      return (
                        <button
                          key={m.id}
                          type="button"
                          data-testid={`composer-mode-option-${m.id}`}
                          onClick={() => {
                            setWorkflowMode(m.id);
                            setOpenPopover(null);
                          }}
                          className="flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-left transition hover:bg-[var(--dl-hover)]"
                          style={{
                            background: active ? 'var(--dl-accent-soft)' : undefined,
                          }}
                        >
                          <span style={{ color: active ? 'var(--dl-accent)' : 'var(--dl-text-secondary)' }}>
                            {CANONICAL_MODE_ICONS[m.icon] || <SlidersHorizontal className="h-4 w-4" />}
                          </span>
                          <div className="min-w-0 flex-1">
                            <div className="text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                              {m.name}
                            </div>
                            <div className="text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                              {m.description}
                            </div>
                          </div>
                          {active && <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>

            {/* Compact Mode Options Popover (tucks mode-specific controls out of composer top bar, fully localized in Chinese) */}
            {activeModeObj && workflowMode !== 'auto' && activeModeObj.controls.length > 0 && (() => {
              const nonDefaults = activeModeObj.controls.filter(
                (ctrl) => (modeParams[ctrl.key] || ctrl.default) !== ctrl.default,
              );
              return (
                <div className="relative shrink-0">
                  <button
                    type="button"
                    data-testid="composer-mode-options-btn"
                    aria-label="当前模式参数选项"
                    onClick={() => setOpenPopover((cur) => (cur === 'mode_params' ? null : 'mode_params'))}
                    className="h-7 inline-flex items-center gap-1 rounded-lg px-2 text-[12px] whitespace-nowrap shrink-0 transition hover:bg-[var(--dl-hover)] border"
                    style={{
                      borderColor:
                        openPopover === 'mode_params' || nonDefaults.length > 0
                          ? 'var(--dl-border-strong)'
                          : 'var(--dl-border-soft)',
                      backgroundColor:
                        openPopover === 'mode_params' || nonDefaults.length > 0
                          ? 'var(--dl-subtle)'
                          : 'transparent',
                      color: nonDefaults.length > 0 ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    }}
                    title="配置当前科研模式的范围、侧重与输出形式"
                  >
                    <span>
                      {nonDefaults.length === 1
                        ? localizeControlOption(modeParams[nonDefaults[0].key] || nonDefaults[0].default)
                        : nonDefaults.length > 1
                          ? `模式选项 · ${nonDefaults.length}`
                          : '模式选项'}
                    </span>
                    <ChevronDown className="h-3 w-3 opacity-65" />
                  </button>

                  {openPopover === 'mode_params' && (
                    <div
                      className={`dl-popover dl-pop-in absolute left-0 z-50 w-64 rounded-2xl p-3 space-y-2.5 text-[12.5px] ${
                        compact ? 'bottom-10' : 'top-10'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                          {modeTriggerLabel} · 参数
                        </span>
                        {nonDefaults.length > 0 && (
                          <button
                            type="button"
                            onClick={() => {
                              const reset: Record<string, string> = {};
                              for (const c of activeModeObj.controls) reset[c.key] = c.default;
                              setModeParams(reset);
                            }}
                            className="text-[11.5px] hover:underline"
                            style={{ color: 'var(--dl-text-muted)' }}
                          >
                            恢复默认
                          </button>
                        )}
                      </div>
                      <div className="space-y-2">
                        {activeModeObj.controls.map((ctrl) => (
                          <label key={ctrl.key} className="block space-y-1">
                            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                              {ctrl.label}
                            </span>
                            <select
                              value={modeParams[ctrl.key] || ctrl.default}
                              onChange={(e) => setModeParams((p) => ({ ...p, [ctrl.key]: e.target.value }))}
                              className="w-full h-[30px] rounded-lg px-2 border text-[12.5px] outline-none cursor-pointer"
                              style={{
                                backgroundColor: 'var(--dl-subtle)',
                                borderColor: 'var(--dl-border)',
                                color: 'var(--dl-text)',
                              }}
                            >
                              {ctrl.options.map((opt) => (
                                <option
                                  key={opt}
                                  value={opt}
                                  style={{ background: 'var(--dl-card)', color: 'var(--dl-text)' }}
                                >
                                  {localizeControlOption(opt)}
                                </option>
                              ))}
                            </select>
                          </label>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              );
            })()}

            {/* Unified Permission Control */}
            {!roundtableEnabled && (
              <div className="relative shrink-0">
                <button
                  type="button"
                  onClick={() => setOpenPopover((cur) => (cur === 'permission' ? null : 'permission'))}
                  className="h-7 inline-flex items-center gap-1 rounded-lg px-2 text-[12.5px] whitespace-nowrap shrink-0 transition hover:bg-[var(--dl-hover)]"
                  style={{
                    color:
                      runtimeSelection.permissionMode === 'full_access'
                        ? 'var(--dl-status-warn)'
                        : 'var(--dl-text-secondary)',
                    backgroundColor: openPopover === 'permission' ? 'var(--dl-hover)' : 'transparent',
                  }}
                  title="智能体终端与文件操作权限（同时作用于 ProbeLab 原生 Agent 与外部 CLI）"
                >
                  <Shield className="h-3.5 w-3.5 shrink-0" />
                  <span className="hidden sm:inline">
                    {runtimeSelection.permissionMode === 'full_access'
                      ? '完全权限'
                      : runtimeSelection.permissionMode === 'ask'
                        ? '逐次审批'
                        : '工作区自主'}
                  </span>
                  <ChevronDown className="h-3 w-3 opacity-60 hidden sm:inline" />
                </button>

                {openPopover === 'permission' && (
                  <div
                    className={`dl-popover dl-pop-in absolute left-0 z-50 w-64 rounded-2xl p-1.5 space-y-0.5 ${
                      compact ? 'bottom-10' : 'top-10'
                    }`}
                  >
                    {(
                      [
                        ['ask', '逐次审批 (Ask)', '每次运行终端或 Python 脚本前弹窗确认'],
                        ['workspace', '工作区自主 (Workspace)', '推荐：自主读写文件与运行安全脚本，破坏性命令仍审批'],
                        ['full_access', '完全权限 (Full access)', '完全自主调用终端、Python 与本机科研工具，适合深度科研自动化'],
                      ] as [CliPermissionMode, string, string][]
                    ).map(([val, title, desc]) => (
                      <button
                        key={val}
                        type="button"
                        onClick={() => {
                          setRuntimeSelection((s) => ({ ...s, permissionMode: val }));
                          setOpenPopover(null);
                        }}
                        className="w-full text-left px-3 py-2 rounded-xl hover:bg-[var(--dl-hover)] transition space-y-0.5"
                        style={{
                          backgroundColor: runtimeSelection.permissionMode === val ? 'var(--dl-accent-soft)' : undefined,
                        }}
                      >
                        <div className="text-[13px] font-medium flex items-center justify-between" style={{ color: 'var(--dl-text)' }}>
                          <span>{title}</span>
                          {runtimeSelection.permissionMode === val && (
                            <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                          )}
                        </div>
                        <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                          {desc}
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Compact Advanced Parameters Popover Button with non-default count badge */}
            {(() => {
              const nonDefaultCount =
                (labsEnabled && executionStyle !== 'auto' ? 1 : 0) +
                (labsEnabled && topology !== 'single' ? 1 : 0) +
                (labsEnabled && computeTarget !== 'cpu' ? 1 : 0) +
                (runtimeSelection.kind === 'cli' && runtimeSelection.useWorktree ? 1 : 0) +
                (sources.length !== 4 ? 1 : 0);
              return (
                <div className="relative shrink-0">
                  <button
                    type="button"
                    aria-label="高级参数与策略选项"
                    onClick={() => setOpenPopover((cur) => (cur === 'advanced' ? null : 'advanced'))}
                    className="h-7 px-2 rounded-lg inline-flex items-center gap-1 text-[12.5px] transition hover:bg-[var(--dl-hover)] whitespace-nowrap"
                    style={{
                      color:
                        openPopover === 'advanced' || nonDefaultCount > 0
                          ? 'var(--dl-text)'
                          : 'var(--dl-text-secondary)',
                      backgroundColor:
                        openPopover === 'advanced' || nonDefaultCount > 0
                          ? 'var(--dl-hover)'
                          : 'transparent',
                    }}
                    title={labsEnabled ? '执行深度、拓扑结构、算力设备、文献库与隔离选项' : '文献库与运行选项'}
                  >
                    <SlidersHorizontal className="h-3.5 w-3.5 shrink-0" />
                    <span className="hidden sm:inline dl-tabular">
                      {nonDefaultCount > 0 ? `参数 · ${nonDefaultCount}` : '参数'}
                    </span>
                    {nonDefaultCount > 0 && (
                      <span className="sm:hidden font-mono text-[11.5px] dl-tabular">{nonDefaultCount}</span>
                    )}
                  </button>

              {openPopover === 'advanced' && (
                <div
                  className={`dl-popover dl-pop-in absolute left-0 z-50 w-72 rounded-2xl p-3.5 space-y-3 text-[12.5px] ${
                    compact ? 'bottom-10' : 'top-10'
                  }`}
                >
                  {labsEnabled && (
                    <>
                      <div className="space-y-1.5">
                        <div className="font-medium" style={{ color: 'var(--dl-text)' }}>
                          执行深度
                        </div>
                        <div className="grid grid-cols-4 gap-1 p-1 rounded-xl" style={{ backgroundColor: 'var(--dl-subtle)' }}>
                          {(
                            [
                              ['auto', '自动'],
                              ['discuss', '探讨'],
                              ['task', '执行'],
                              ['loop', '迭代'],
                            ] as const
                          ).map(([val, lbl]) => {
                            const cur = view === 'auto_discovery' ? 'loop' : executionStyle;
                            const active = cur === val;
                            return (
                              <button
                                key={val}
                                type="button"
                                disabled={view === 'auto_discovery'}
                                onClick={() => setExecutionStyle(val)}
                                className="py-1 rounded-lg transition disabled:opacity-50"
                                style={{
                                  backgroundColor: active ? 'var(--dl-card)' : 'transparent',
                                  color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                                  fontWeight: active ? 500 : 400,
                                }}
                              >
                                {lbl}
                              </button>
                            );
                          })}
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-2">
                        <select
                          disabled={view === 'auto_discovery' || executionStyle === 'loop'}
                          value={view === 'auto_discovery' ? 'novix_5_agent' : executionStyle === 'loop' ? 'single' : topology}
                          onChange={(e) => setTopology(e.target.value as 'single' | 'master_worker' | 'novix_5_agent')}
                          className="rounded-xl px-2.5 py-1.5 border outline-none"
                          style={{
                            backgroundColor: 'var(--dl-subtle)',
                            borderColor: 'var(--dl-border)',
                            color: 'var(--dl-text)',
                          }}
                        >
                          <option value="single">单智能体</option>
                          <option value="master_worker">主从并行</option>
                          <option value="novix_5_agent">五角色闭环</option>
                        </select>
                        <button
                          type="button"
                          onClick={() => setComputeTarget((c) => (c === 'cpu' ? 'gpu' : 'cpu'))}
                          className="inline-flex items-center justify-center gap-1 rounded-xl px-2.5 py-1.5 border font-mono"
                          style={{
                            backgroundColor: computeTarget === 'gpu' ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                            borderColor: computeTarget === 'gpu' ? 'var(--dl-accent-border)' : 'var(--dl-border)',
                            color: 'var(--dl-text)',
                          }}
                        >
                          <Cpu className="h-3.5 w-3.5" />
                          {computeTarget.toUpperCase()}
                        </button>
                      </div>
                    </>
                  )}

                  {runtimeSelection.kind === 'cli' && (
                    <label className="inline-flex items-center gap-2 cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
                      <input
                        type="checkbox"
                        checked={runtimeSelection.useWorktree}
                        onChange={(e) => setRuntimeSelection((s) => ({ ...s, useWorktree: e.target.checked }))}
                        style={{ accentColor: 'var(--dl-accent)' }}
                      />
                      <GitBranch className="h-3.5 w-3.5" />
                      <span>CLI 使用 Git Worktree 独立目录</span>
                    </label>
                  )}

                  <div className="space-y-1">
                    <div style={{ color: 'var(--dl-text-secondary)' }}>公开文献库（/search）</div>
                    <div className="grid grid-cols-2 gap-1">
                      {['OpenAlex', 'arXiv', 'PubMed', 'Crossref'].map((name) => (
                        <label key={name} className="inline-flex items-center gap-1.5 cursor-pointer py-0.5" style={{ color: 'var(--dl-text-secondary)' }}>
                          <input
                            type="checkbox"
                            checked={sources.includes(name)}
                            onChange={(e) =>
                              setSources(e.target.checked ? [...sources, name] : sources.filter((s) => s !== name))
                            }
                            style={{ accentColor: 'var(--dl-accent)' }}
                          />
                          <span>{name}</span>
                        </label>
                      ))}
                    </div>
                  </div>

                  {researchEnabled && supportsLoop && (
                    <button
                      type="button"
                      onClick={() => {
                        setOpenPopover(null);
                        setLoopDrawerOpen((v) => !v);
                      }}
                      className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-xl border hover:bg-[var(--dl-hover)]"
                      style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                    >
                      <span>迭代轮次与验收标准</span>
                      <span style={{ color: 'var(--dl-text-muted)' }}>最多 {loopOptions.max_rounds} 轮</span>
                    </button>
                  )}
                </div>
              )}
            </div>
              );
            })()}

            {uploading && (
              <span className="text-[13px] pl-1 flex items-center gap-1" style={{ color: 'var(--dl-text-muted)' }}>
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> 上传中…
              </span>
            )}
          </div>

          {/* Right: Unified Runtime & Model Picker + Circular Send / Stop */}
          <div className="flex items-center justify-end gap-1 sm:gap-1.5 min-w-0 flex-1 relative">
            <div className="relative min-w-0 max-w-[168px] sm:max-w-[240px]">
              <button
                ref={pickerTriggerRef}
                type="button"
                data-testid="composer-model-picker-btn"
                aria-label={`当前运行模型：${effectiveModel}（${shortStrategyLabel}）`}
                title={`${effectiveModel} · ${shortStrategyLabel}`}
                onClick={() => setOpenPopover((cur) => (cur === 'strategy' ? null : 'strategy'))}
                className="h-7 inline-flex items-center gap-1.5 rounded-lg px-2 text-[12.5px] transition hover:bg-[var(--dl-hover)] max-w-full min-w-0 overflow-hidden border whitespace-nowrap"
                style={{
                  borderColor: openPopover === 'strategy' ? 'var(--dl-border-strong)' : 'var(--dl-border-soft)',
                  backgroundColor: runtimeSelection.kind === 'cli' || roundtableEnabled ? 'var(--dl-subtle)' : 'transparent',
                }}
              >
                <span className="shrink-0 flex items-center" style={{ color: 'var(--dl-text)' }}>
                  {roundtableEnabled ? (
                    <Users className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                  ) : (
                    <CliKindGlyph
                      kind={runtimeSelection.kind === 'cli' ? activeCliObj?.kind || 'custom' : 'api'}
                      className="h-3.5 w-3.5"
                    />
                  )}
                </span>
                <span className="truncate min-w-0 font-medium" style={{ color: 'var(--dl-text)' }}>
                  {effectiveModel}
                </span>
                <span className="shrink-0" style={{ color: 'var(--dl-text-muted)' }}>·</span>
                <span className="shrink-0 font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                  {shortStrategyLabel}
                </span>
                <ChevronDown className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
              </button>

              {openPopover === 'strategy' && (
                <RuntimeModelPicker
                  anchorRef={pickerTriggerRef}
                  preferredSide={compact ? 'top' : 'bottom'}
                  config={config}
                  cliAgents={cliAgents}
                  refreshingCli={refreshingCli}
                  onRefreshCli={() => void refreshCliAgents(true)}
                  selection={runtimeSelection}
                  onChangeSelection={(next) => {
                    setRuntimeSelection(next);
                    if (next.kind === 'api') {
                      setModelOverride(next.engineId === 'primary' && next.model !== config?.chat.model ? next.model : '');
                    } else {
                      setModelOverride('');
                    }
                  }}
                  onClose={() => setOpenPopover(null)}
                  onOpenSettings={(tab) => {
                    setSettingsInitialTab(tab);
                    setSettingsOpen(true);
                  }}
                  roundtableEnabled={roundtableEnabled}
                  onToggleRoundtable={setRoundtableEnabled}
                  roundtableParticipants={roundtableModels}
                  onChangeRoundtableParticipants={setRoundtableModels}
                  roundtableCritique={roundtableCritique}
                  onChangeRoundtableCritique={setRoundtableCritique}
                />
              )}
            </div>

            {/* Context Usage Ring */}
            <ContextRingButton
              conversationId={activeConv?.id || null}
              messageCount={messages.length}
              disabled={disabled}
              onCompactNow={() => void handleSend('/compact')}
            />

            {isRunning ? (
              <div className="flex items-center gap-1.5 shrink-0">
                {(inputText.trim() || selectedRefs.length > 0) && (
                  <>
                    <button
                      type="button"
                      disabled={steering}
                      onClick={() => void handleSteerNow()}
                      className="h-8 px-2.5 rounded-full text-[12.5px] font-medium inline-flex items-center gap-1 transition"
                      style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                      title="实时纠偏：将指令注入正在运行的 Agent 下一轮"
                    >
                      <Zap className="h-3 w-3" /> 纠偏
                    </button>
                    <button
                      type="button"
                      onClick={queueFollowUp}
                      className="h-8 px-2.5 rounded-full border text-[12.5px] inline-flex items-center gap-1 hover:bg-[var(--dl-hover)]"
                      style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                      title="排队：等待当前任务结束后自动发送"
                    >
                      排队
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => activeConv && api.stopConversation(activeConv.id).catch((e) => showToast(e.message))}
                  className="h-8 px-3 rounded-full bg-rose-600 hover:bg-rose-500 text-white text-[13px] font-medium inline-flex items-center gap-1.5 transition"
                  title="停止当前任务"
                >
                  <Square className="h-3 w-3 fill-current" /> 停止
                </button>
              </div>
            ) : (
              <button
                type="button"
                aria-label="发送"
                onClick={() => void handleSend()}
                disabled={!canSubmit}
                className="h-8 w-8 shrink-0 rounded-full flex items-center justify-center transition-all duration-150"
                style={{
                  backgroundColor: canSubmit
                    ? 'var(--dl-accent)'
                    : isDark
                      ? 'rgba(255,255,255,0.16)'
                      : '#c4c4c8',
                  color: canSubmit ? 'var(--dl-accent-fg)' : '#ffffff',
                  cursor: canSubmit ? 'pointer' : 'default',
                }}
                title="发送 (Enter)"
              >
                <ArrowUp className="h-4 w-4" strokeWidth={2.2} />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Expandable Loop / Multi-Agent Settings Drawer */}
      {loopDrawerOpen && researchEnabled && supportsLoop && (
        <div className="mt-3 dl-fade-up">
          <LazyBoundary label="循环验证配置" compact>
            <LoopSettings
              master={master}
              scheduling={scheduling}
              options={loopOptions}
              setOptions={setLoopOptions}
              discovery={isDiscovery}
              limit={callLimit}
              disabled={disabled}
            />
          </LazyBoundary>
        </div>
      )}
    </div>
  );

  // Offline / Loading fallback (after splash exits)
  if (instance === 'offline' && !splashVisible) {
    return (
      <main
        className="h-screen w-screen flex flex-col items-center justify-center gap-4 px-6 text-center"
        style={{ background: 'var(--dl-bg)', color: 'var(--dl-text)' }}
      >
        <div className="text-xl font-semibold">无法连接本机 ProbeLab 科研后端</div>
        <p className="text-sm max-w-md" style={{ color: 'var(--dl-text-secondary)' }}>
          请确认后端服务已在本地端口运行，然后重试连接。
        </p>
        <button
          type="button"
          onClick={() => location.reload()}
          className="px-5 py-2.5 rounded-full text-sm font-medium transition"
          style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
        >
          重新连接
        </button>
      </main>
    );
  }

  const dispatchNeedsCount = conversations.filter((c) => c.needs_input).length;
  const dispatchRunningCount = conversations.filter((c) => c.running).length;
  const studioNavItems: Array<{
    id: AppView | 'watch';
    label: string;
    icon: React.ReactNode;
    count?: number;
    onClick: () => void;
    active: boolean;
  }> = [
    {
      id: 'plans',
      label: '方案编排',
      icon: <FileCheck2 className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.75} />,
      onClick: () => switchWorkspace('plans'),
      active: view === 'plans',
    },
    {
      id: 'boards',
      label: '科研看板',
      icon: <KanbanSquare className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.75} />,
      onClick: () => switchWorkspace('boards'),
      active: view === 'boards',
    },
    {
      id: 'missions',
      label: '科研冲刺',
      icon: <Target className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.75} />,
      onClick: () => switchWorkspace('missions'),
      active: view === 'missions',
    },
    {
      id: 'brainstorm',
      label: '头脑风暴',
      icon: <Lightbulb className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.75} />,
      onClick: () => switchWorkspace('brainstorm'),
      active: view === 'brainstorm',
    },
    {
      id: 'images',
      label: '科研绘图',
      icon: <ImageIcon className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.75} />,
      onClick: () => switchWorkspace('images'),
      active: view === 'images',
    },
    {
      id: 'skills',
      label: '技能中心',
      icon: <Blocks className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.75} />,
      count: skillsCatalog.length > 0 ? skillsCatalog.length : undefined,
      onClick: () => switchWorkspace('skills'),
      active: view === 'skills',
    },
    {
      id: 'auto_discovery',
      label: '自主探索',
      icon: <Compass className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.75} />,
      onClick: () => switchWorkspace('auto_discovery'),
      active: view === 'auto_discovery',
    },
    ...(scheduling
      ? [
          {
            id: 'watch' as const,
            label: '定时任务',
            icon: <Clock className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.75} />,
            onClick: () => setWatchModalOpen(true),
            active: false,
          },
        ]
      : []),
  ];
  const activeStudioItem = STUDIO_VIEWS.has(view)
    ? studioNavItems.find((item) => item.id === view)
    : undefined;
  const trimmedConvQuery = convSearchQuery.trim().toLowerCase();

  return (
    <ErrorBoundary fallbackTitle="ProbeLab 界面加载异常">
    <WorkspaceChromeProvider>
    <div
      className="h-screen w-screen overflow-hidden flex dl-window-shell"
      style={{ color: 'var(--dl-text)' }}
    >
      {/* Optional Startup Intro (disabled by default) */}
      <SplashIntro
        visible={splashVisible}
        brandName={appearance.brand_name || 'ProbeLab'}
      />

      {/* Narrow-screen overlay backdrop when user explicitly opens sidebar */}
      {isNarrowViewport && sidebarOpen && (
        <div
          aria-hidden="true"
          data-testid="sidebar-backdrop"
          onClick={() => setSidebarOpen(false)}
          className="fixed inset-0 z-30 bg-black/35"
        />
      )}

      {/* Floating Rounded Left Sidebar (3-band native desktop layout) */}
      <aside
        data-testid="app-sidebar"
        aria-hidden={!sidebarOpen}
        className={
          isNarrowViewport
            ? 'fixed inset-y-0 left-0 z-40 flex flex-col overflow-hidden transition-[width,opacity] duration-200 ease-out select-none shadow-2xl dl-sidebar-pane'
            : `shrink-0 flex flex-col overflow-hidden select-none dl-sidebar-pane ${
                sidebarDragging ? '' : 'transition-[width,opacity] duration-150 ease-out'
              }`
        }
        style={{
          width: sidebarOpen ? sidebarWidth : 0,
          opacity: sidebarOpen ? 1 : 0,
          pointerEvents: sidebarOpen ? 'auto' : 'none',
          borderWidth: !isNarrowViewport && !sidebarOpen ? 0 : undefined,
          borderRight: sidebarOpen && isNarrowViewport ? '1px solid var(--dl-border)' : undefined,
        }}
      >
        <div className="h-full flex flex-col" style={{ width: sidebarWidth }}>
          {/* Band 1: Minimal Serene Top Strip (<div>, not <header>, aligned flush with main 42px top bar) */}
          <div className="h-[42px] px-2 flex items-center justify-between gap-1 shrink-0">
            <div className="flex items-center gap-1 min-w-0">
              <IconButton
                size="sm"
                label="收起侧边栏"
                title="收起侧边栏 (Ctrl+B)"
                icon={<PanelLeft className="h-[15px] w-[15px]" strokeWidth={1.7} />}
                onClick={() => setUserSidebarOpen(false)}
              />
              <button
                type="button"
                onClick={() => startNewTask('focused', 'auto')}
                className="inline-flex items-center px-1.5 h-[26px] rounded-md text-[13px] font-medium tracking-[-0.01em] hover:bg-[var(--dl-hover)] transition truncate cursor-pointer"
                style={{ color: 'var(--dl-text-secondary)' }}
                title="回到首页并新建会话"
              >
                <span className="truncate">{appearance.brand_name || 'ProbeLab'}</span>
              </button>
            </div>

            <div className="flex items-center gap-0.5 shrink-0">
              <IconButton
                size="sm"
                label="全局搜索"
                title="搜索会话与功能 (Ctrl+K)"
                icon={<Search className="h-[14.5px] w-[14.5px]" strokeWidth={1.7} />}
                onClick={() => setCommandOpen(true)}
              />
              <IconButton
                size="sm"
                data-testid="sidebar-new-session-btn"
                label="新建会话"
                title="新建会话 (Ctrl+N)"
                icon={<SquarePen className="h-[14.5px] w-[14.5px]" strokeWidth={1.7} />}
                onClick={() => startNewTask('focused', 'auto')}
              />
            </div>
          </div>

          {sidebarMode === 'dispatch' && labsEnabled ? (
            <div className="flex-1 min-h-0 flex flex-col">
              <div className="px-2 pb-1 shrink-0">
                <button
                  type="button"
                  onClick={() => setSidebarMode('research')}
                  className="w-full h-[28px] px-2 rounded-[7px] flex items-center gap-1.5 text-[12px] hover:bg-[var(--dl-hover)] transition"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  <span>返回项目与会话</span>
                </button>
              </div>
              <LazyBoundary label="调度侧栏" compact>
                <AgentDispatchSidebar
                  activeConvId={activeConv?.id}
                  onOpenConversation={(cid) => void openConversation(cid)}
                  onQuickStartCli={handleQuickStartCli}
                  onShowToast={showToast}
                />
              </LazyBoundary>
            </div>
          ) : (
            <div className="flex-1 min-h-0 flex flex-col">
              {/* Band 2A: Five Core Research Entries */}
              <nav aria-label="核心导航" className="px-2 pb-1.5 space-y-0.5 shrink-0">
                <button
                  type="button"
                  data-testid="sidebar-nav-chat"
                  onClick={() => switchWorkspace('focused')}
                  className="w-full h-[28px] flex items-center justify-between gap-2 px-2 rounded-[7px] text-[13px] transition hover:bg-[var(--dl-hover)] cursor-pointer"
                  style={{
                    color: view === 'focused' ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    backgroundColor: view === 'focused' ? 'var(--dl-sel)' : undefined,
                    fontWeight: view === 'focused' ? 500 : 400,
                  }}
                >
                  <span className="flex items-center gap-2 min-w-0">
                    <MessageSquare className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} />
                    <span className="truncate">研究对话</span>
                  </span>
                  {view !== 'focused' && view !== 'auto_discovery' && inputText.trim().length > 0 && (
                    <span
                      data-testid="sidebar-draft-indicator"
                      className="dl-pill-quiet text-[11.5px] px-1.5 py-0.5 rounded-[5px] shrink-0"
                    >
                      草稿
                    </span>
                  )}
                </button>
                <button
                  type="button"
                  data-testid="nav-library"
                  onClick={() => switchWorkspace('library')}
                  className="w-full h-[28px] flex items-center gap-2 px-2 rounded-[7px] text-[13px] transition hover:bg-[var(--dl-hover)] cursor-pointer"
                  style={{
                    color: view === 'library' ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    backgroundColor: view === 'library' ? 'var(--dl-sel)' : undefined,
                    fontWeight: view === 'library' ? 500 : 400,
                  }}
                >
                  <BookMarked className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} />
                  <span>文献库</span>
                </button>
                <button
                  type="button"
                  data-testid="sidebar-nav-replication"
                  onClick={() => switchWorkspace('replication')}
                  className="w-full h-[28px] flex items-center gap-2 px-2 rounded-[7px] text-[13px] transition hover:bg-[var(--dl-hover)] cursor-pointer"
                  style={{
                    color: view === 'replication' ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    backgroundColor: view === 'replication' ? 'var(--dl-sel)' : undefined,
                    fontWeight: view === 'replication' ? 500 : 400,
                  }}
                >
                  <FlaskConical className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} />
                  <span>文献复现</span>
                </button>
                <button
                  type="button"
                  data-testid="sidebar-nav-paper"
                  onClick={() => switchWorkspace('paper')}
                  className="w-full h-[28px] flex items-center gap-2 px-2 rounded-[7px] text-[13px] transition hover:bg-[var(--dl-hover)] cursor-pointer"
                  style={{
                    color: view === 'paper' ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    backgroundColor: view === 'paper' ? 'var(--dl-sel)' : undefined,
                    fontWeight: view === 'paper' ? 500 : 400,
                  }}
                >
                  <BookOpen className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} />
                  <span>论文工坊</span>
                </button>
                <button
                  type="button"
                  data-testid="sidebar-nav-projects"
                  onClick={() => switchWorkspace('projects')}
                  className="w-full h-[28px] flex items-center gap-2 px-2 rounded-[7px] text-[13px] transition hover:bg-[var(--dl-hover)] cursor-pointer"
                  style={{
                    color: view === 'projects' ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    backgroundColor: view === 'projects' ? 'var(--dl-sel)' : undefined,
                    fontWeight: view === 'projects' ? 500 : 400,
                  }}
                >
                  <FolderKanban className="h-[14px] w-[14px] shrink-0" strokeWidth={1.75} />
                  <span>项目证据</span>
                </button>
              </nav>

              {/* Band 2B: Labs / Advanced orchestration (hidden unless the labs toggle is on) */}
              {labsEnabled && (
                <div className="px-2 pb-1.5 pt-1.5 border-t shrink-0" style={{ borderColor: 'var(--dl-border-soft)' }}>
                  <button
                    type="button"
                    data-testid="sidebar-studios-toggle"
                    aria-expanded={studiosExpanded}
                    onClick={() => {
                      setStudiosExpanded((prev) => {
                        const next = !prev;
                        try {
                          localStorage.setItem(SIDEBAR_STUDIOS_KEY, String(next));
                        } catch {
                          // ignore
                        }
                        return next;
                      });
                    }}
                    className="w-full h-[30px] flex items-center justify-between gap-2 px-2.5 rounded-[7px] text-[12px] font-medium transition hover:bg-[var(--dl-hover)]"
                    style={{ color: 'var(--dl-text-muted)' }}
                  >
                    <span className="flex items-center gap-1.5 min-w-0">
                      <Layers className="h-[13.5px] w-[13.5px] shrink-0" strokeWidth={1.75} />
                      <span>实验室</span>
                      <span className="dl-tabular text-[11.5px] opacity-80">{studioNavItems.length}</span>
                    </span>
                    {studiosExpanded ? (
                      <ChevronDown className="h-3.5 w-3.5 shrink-0" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5 shrink-0" />
                    )}
                  </button>

                  {!studiosExpanded && activeStudioItem && (
                    <div className="pt-0.5 pl-2">
                      <button
                        type="button"
                        onClick={activeStudioItem.onClick}
                        className="w-full h-[30px] flex items-center justify-between gap-2 px-2.5 rounded-[7px] text-[13px] transition"
                        style={{
                          color: 'var(--dl-text)',
                          backgroundColor: 'var(--dl-sel)',
                          fontWeight: 500,
                        }}
                      >
                        <span className="flex items-center gap-2 min-w-0">
                          {activeStudioItem.icon}
                          <span className="truncate">{activeStudioItem.label}</span>
                        </span>
                        {activeStudioItem.count !== undefined && (
                          <span className="text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                            {activeStudioItem.count}
                          </span>
                        )}
                      </button>
                    </div>
                  )}

                  {studiosExpanded && (
                    <div className="pt-0.5 pl-2 space-y-0.5 dl-fade-up">
                      {studioNavItems.map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          onClick={item.onClick}
                          className="w-full h-[30px] flex items-center justify-between gap-2 px-2.5 rounded-[7px] text-[13px] transition hover:bg-[var(--dl-hover)]"
                          style={{
                            color: item.active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                            backgroundColor: item.active ? 'var(--dl-sel)' : undefined,
                            fontWeight: item.active ? 500 : 400,
                          }}
                        >
                          <span className="flex items-center gap-2 min-w-0">
                            {item.icon}
                            <span className="truncate">{item.label}</span>
                          </span>
                          {item.count !== undefined && (
                            <span className="text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                              {item.count}
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Band 2C: Hero Projects & Conversations Tree (65%+ vertical height) */}
              <div className="flex-1 min-h-0 flex flex-col pt-1.5 border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                <div className="px-2 pb-1 flex items-center justify-between shrink-0">
                  <span className="px-2.5 text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                    项目与会话
                  </span>
                  <div className="flex items-center gap-0.5">
                    <IconButton
                      size="xs"
                      label="筛选会话"
                      active={convSearchOpen}
                      icon={<Search className="h-3.5 w-3.5" />}
                      onClick={() => {
                        setConvSearchOpen((v) => {
                          if (v) setConvSearchQuery('');
                          return !v;
                        });
                      }}
                    />
                    {conversations.length > 0 && (
                      <IconButton
                        size="xs"
                        label="批量管理会话"
                        active={batchMode}
                        danger={batchMode}
                        icon={<CheckSquare className="h-3.5 w-3.5" />}
                        onClick={() => {
                          setBatchMode((v) => !v);
                          setBatchSelected(new Set());
                        }}
                      />
                    )}
                    <IconButton
                      size="xs"
                      label="新建科研项目"
                      icon={<Plus className="h-3.5 w-3.5" />}
                      onClick={() => void handleCreateProject(false)}
                    />
                  </div>
                </div>

                {convSearchOpen && (
                  <div className="px-2.5 pb-1.5 shrink-0">
                    <div
                      className="flex items-center gap-1.5 h-[28px] px-2 rounded-[7px] border"
                      style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
                    >
                      <Search className="h-3 w-3 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                      <input
                        autoFocus
                        type="text"
                        value={convSearchQuery}
                        onChange={(e) => setConvSearchQuery(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Escape') {
                            e.stopPropagation();
                            setConvSearchQuery('');
                            setConvSearchOpen(false);
                          }
                        }}
                        placeholder="过滤会话标题…"
                        aria-label="过滤会话标题"
                        className="dl-input-bare flex-1 min-w-0 bg-transparent text-[12px] outline-none"
                        style={{ color: 'var(--dl-text)' }}
                      />
                      {convSearchQuery && (
                        <button
                          type="button"
                          aria-label="清空过滤"
                          onClick={() => setConvSearchQuery('')}
                          className="opacity-65 hover:opacity-100"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          <X className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  </div>
                )}

                {batchMode && batchSelected.size > 0 && (
                  <div className="px-2.5 pb-1.5 shrink-0">
                    <button
                      type="button"
                      onClick={async () => {
                        const ids = Array.from(batchSelected);
                        const ok = await confirm({
                          title: `删除选中的 ${ids.length} 条会话记录？`,
                          description: '工作区已生成的产物文件将保留。',
                          confirmLabel: '确认删除',
                          danger: true,
                        });
                        if (!ok) return;
                        try {
                          await api.batchDeleteConversations(ids);
                          if (activeConv && batchSelected.has(activeConv.id)) startNewTask('focused');
                          setBatchSelected(new Set());
                          setBatchMode(false);
                          refreshConversations();
                        } catch (err: any) {
                          showToast(err.message);
                        }
                      }}
                      className="w-full inline-flex items-center justify-center gap-1.5 rounded-[7px] bg-rose-600 hover:bg-rose-500 text-white py-1.5 text-[12.5px] font-medium"
                    >
                      <Trash2 className="h-3.5 w-3.5" /> 删除所选 ({batchSelected.size})
                    </button>
                  </div>
                )}

                {/* 4-mode Project & Conversation Tree (compact / project / stage / category) */}
                <div
                  className="flex-1 min-h-0 overflow-y-auto px-2 pb-2 space-y-1.5"
                  data-sidebar-tree-mode={sidebarTreeMode}
                >
                  {(() => {
                    const renderConvRow = (
                      c: ConversationItem,
                      isChild: boolean,
                      childCount: number,
                    ) => {
                      const selected = activeConv?.id === c.id;
                      const isPinned = Boolean(c.metadata?.pinned);
                      const isFavorite = Boolean(c.metadata?.favorite);
                      const isLead = Boolean(c.metadata?.is_lead) || childCount > 0;
                      const isIsolated = Boolean(c.metadata?.isolated);
                      const metaMsgCount =
                        typeof c.metadata?.message_count === 'number' && c.metadata.message_count > 0
                          ? c.metadata.message_count
                          : 0;
                      const badgeCount = childCount > 0 ? childCount : metaMsgCount;
                      const ageLabel = formatRelativeAge(c.updated_at || c.created_at);
                      return (
                        <div
                          key={c.id}
                          onClick={() => {
                            if (batchMode) {
                              if (c.running) return;
                              setBatchSelected((prev) => {
                                const next = new Set(prev);
                                if (next.has(c.id)) next.delete(c.id);
                                else next.add(c.id);
                                return next;
                              });
                            } else {
                              void openConversation(c.id);
                            }
                          }}
                          className={`group relative flex items-center gap-1.5 pr-1.5 h-[28px] rounded-[7px] text-[12.5px] cursor-pointer transition hover:bg-[var(--dl-hover)] ${
                            isChild ? 'pl-4' : 'pl-2'
                          }`}
                          style={{
                            background: selected ? 'var(--dl-sel)' : undefined,
                            color: selected ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                            fontWeight: selected ? 500 : 400,
                          }}
                        >
                          {isChild && (
                            <span className="text-[11.5px] opacity-45 -ml-1.5 select-none">↳</span>
                          )}
                          {batchMode && (
                            <input
                              type="checkbox"
                              checked={batchSelected.has(c.id)}
                              disabled={!!c.running}
                              onChange={() => {}}
                              className="shrink-0"
                            />
                          )}
                          {c.running && (
                            <span
                              className="h-1.5 w-1.5 rounded-full animate-pulse shrink-0"
                              style={{ backgroundColor: 'var(--dl-accent)' }}
                              title="运行中"
                            />
                          )}
                          {!c.running && isPinned && (
                            <span title="置顶会话" className="shrink-0 inline-flex">
                              <Pin className="h-3 w-3" style={{ color: 'var(--dl-accent)' }} />
                            </span>
                          )}
                          {!c.running && !isPinned && isFavorite && (
                            <span title="收藏会话" className="shrink-0 inline-flex">
                              <Star className="h-3 w-3 fill-current" style={{ color: 'var(--dl-status-warn)' }} />
                            </span>
                          )}
                          {!c.running && !isPinned && !isFavorite && isLead && (
                            <span title="主从编排主线程" className="shrink-0 inline-flex">
                              <Crown className="h-3 w-3" style={{ color: 'var(--dl-text-muted)' }} />
                            </span>
                          )}
                          {!c.running && !isPinned && !isFavorite && !isLead && isIsolated && (
                            <span title="独立盲审隔离线程" className="shrink-0 inline-flex">
                              <EyeOff className="h-3 w-3" style={{ color: 'var(--dl-text-muted)' }} />
                            </span>
                          )}
                          {!c.running && !isPinned && !isFavorite && !isLead && !isIsolated && (c.metadata?.thread_status as string | undefined) === 'done' && (
                            <CheckCircle2 className="h-3 w-3 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />
                          )}
                          {renamingConvId === c.id ? (
                            <input
                              autoFocus
                              value={renameDraft}
                              onClick={(e) => e.stopPropagation()}
                              onChange={(e) => setRenameDraft(e.target.value)}
                              onBlur={() => void commitRenameConversation(c.id)}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') {
                                  e.preventDefault();
                                  void commitRenameConversation(c.id);
                                } else if (e.key === 'Escape') {
                                  setRenamingConvId(null);
                                }
                              }}
                              className="dl-input-bare flex-1 min-w-0 rounded-[5px] px-1.5 py-0.5 text-[12.5px] outline-none border focus:border-[var(--dl-border-strong)]"
                              style={{
                                background: 'var(--dl-card)',
                                borderColor: 'var(--dl-border-strong)',
                                color: 'var(--dl-text)',
                              }}
                            />
                          ) : (
                            <>
                              <span
                                onDoubleClick={(e) => {
                                  if (batchMode) return;
                                  e.stopPropagation();
                                  setRenamingConvId(c.id);
                                  setRenameDraft(c.title);
                                }}
                                className="truncate flex-1 min-w-0"
                                title={c.title}
                              >
                                {c.title}
                              </span>

                              {/* Right-aligned count (↳ N) & calm relative time, hidden on hover actions */}
                              <span
                                className={`flex items-center gap-1.5 shrink-0 text-[11.5px] dl-tabular transition-opacity ${
                                  !batchMode && !c.running
                                    ? convMenuId === c.id
                                      ? 'hidden'
                                      : 'group-hover:hidden group-focus-within:hidden'
                                    : ''
                                }`}
                                style={{ color: 'var(--dl-text-muted)' }}
                              >
                                {badgeCount > 0 && (
                                  <span className="opacity-85">↳ {badgeCount}</span>
                                )}
                                {ageLabel && <span>{ageLabel}</span>}
                              </span>

                              {!batchMode && !c.running && (
                                <div
                                  data-dl-popover-anchor
                                  className={`items-center gap-0.5 shrink-0 ${
                                    convMenuId === c.id
                                      ? 'flex'
                                      : 'hidden group-hover:flex group-focus-within:flex'
                                  }`}
                                  onClick={(e) => e.stopPropagation()}
                                >
                                  <IconButton
                                    size="xs"
                                    label="重命名会话"
                                    icon={<Pencil className="h-3 w-3" />}
                                    onClick={() => {
                                      setConvMenuId(null);
                                      setRenamingConvId(c.id);
                                      setRenameDraft(c.title);
                                    }}
                                  />
                                  <IconButton
                                    size="xs"
                                    danger
                                    label="删除会话"
                                    icon={<Trash2 className="h-3 w-3" />}
                                    onClick={(e) => {
                                      setConvMenuId(null);
                                      void handleQuickDeleteConv(c.id, e);
                                    }}
                                  />
                                  <IconButton
                                    size="xs"
                                    label="更多会话操作"
                                    active={convMenuId === c.id}
                                    icon={<MoreHorizontal className="h-3 w-3" />}
                                    onClick={() => setConvMenuId((cur) => (cur === c.id ? null : c.id))}
                                  />
                                  {convMenuId === c.id && (
                                    <div
                                      role="menu"
                                      className="dl-popover dl-pop-in absolute right-0 top-[28px] z-50 w-36 rounded-lg py-1 text-[12px]"
                                    >
                                      <button
                                        type="button"
                                        role="menuitem"
                                        onClick={() => {
                                          setConvMenuId(null);
                                          void handleToggleConvMeta(c, { pinned: !c.metadata?.pinned });
                                        }}
                                        className="w-full flex items-center gap-2 px-2.5 py-1.5 text-left hover:bg-[var(--dl-hover)]"
                                        style={{ color: 'var(--dl-text)' }}
                                      >
                                        <Pin className="h-3.5 w-3.5" style={{ color: c.metadata?.pinned ? 'var(--dl-accent)' : 'var(--dl-text-muted)' }} />
                                        <span>{c.metadata?.pinned ? '取消置顶' : '置顶'}</span>
                                      </button>
                                      <button
                                        type="button"
                                        role="menuitem"
                                        onClick={() => {
                                          setConvMenuId(null);
                                          void handleToggleConvMeta(c, { favorite: !c.metadata?.favorite });
                                        }}
                                        className="w-full flex items-center gap-2 px-2.5 py-1.5 text-left hover:bg-[var(--dl-hover)]"
                                        style={{ color: 'var(--dl-text)' }}
                                      >
                                        <Star className="h-3.5 w-3.5" style={{ color: c.metadata?.favorite ? 'var(--dl-status-warn)' : 'var(--dl-text-muted)' }} />
                                        <span>{c.metadata?.favorite ? '取消收藏' : '收藏'}</span>
                                      </button>
                                      <button
                                        type="button"
                                        role="menuitem"
                                        onClick={() => {
                                          setConvMenuId(null);
                                          const nextSt = c.metadata?.thread_status === 'done' ? 'active' : 'done';
                                          void handleToggleConvMeta(c, { thread_status: nextSt });
                                        }}
                                        className="w-full flex items-center gap-2 px-2.5 py-1.5 text-left hover:bg-[var(--dl-hover)]"
                                        style={{ color: 'var(--dl-text)' }}
                                      >
                                        <CheckCircle2 className="h-3.5 w-3.5" style={{ color: c.metadata?.thread_status === 'done' ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)' }} />
                                        <span>{c.metadata?.thread_status === 'done' ? '恢复进行中' : '标记完成'}</span>
                                      </button>
                                    </div>
                                  )}
                                </div>
                              )}
                            </>
                          )}
                        </div>
                      );
                    };

                    const filteredAll = trimmedConvQuery
                      ? conversations.filter((c) => (c.title || '').toLowerCase().includes(trimmedConvQuery))
                      : conversations;

                    const sortConvs = (items: ConversationItem[]) =>
                      [...items].sort((a, b) => {
                        const rankA = a.metadata?.pinned ? 2 : a.metadata?.favorite ? 1 : 0;
                        const rankB = b.metadata?.pinned ? 2 : b.metadata?.favorite ? 1 : 0;
                        if (rankA !== rankB) return rankB - rankA;
                        return (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0);
                      });

                    // Compact mode: serene flat recent stream
                    if (sidebarTreeMode === 'compact') {
                      const ordered = sortConvs(filteredAll);
                      if (ordered.length === 0) {
                        return (
                          <div className="px-2.5 py-2 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                            暂无会话
                          </div>
                        );
                      }
                      return (
                        <div className="space-y-0.5">
                          {ordered.map((c) => renderConvRow(c, false, 0))}
                        </div>
                      );
                    }

                    // Stage / Category grouped modes
                    if (sidebarTreeMode === 'stage' || sidebarTreeMode === 'category') {
                      const labelFn =
                        sidebarTreeMode === 'stage'
                          ? getConversationStageLabel
                          : getConversationCategoryLabel;
                      const groupOrder =
                        sidebarTreeMode === 'stage'
                          ? ['综合推演', '文献深研', '空白查新', '实验分析', '复现核验', '已完成']
                          : ['置顶与收藏', '进行中', '盲审隔离', '已完成'];
                      const grouped = new Map<string, ConversationItem[]>();
                      for (const item of sortConvs(filteredAll)) {
                        const key = labelFn(item);
                        const bucket = grouped.get(key) || [];
                        bucket.push(item);
                        grouped.set(key, bucket);
                      }
                      const keys = groupOrder.filter((k) => (grouped.get(k)?.length || 0) > 0);
                      if (keys.length === 0) {
                        return (
                          <div className="px-2.5 py-2 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                            暂无会话
                          </div>
                        );
                      }
                      return keys.map((grp) => {
                        const items = grouped.get(grp) || [];
                        return (
                          <div key={grp} className="space-y-0.5">
                            <div
                              className="h-[24px] px-2 flex items-center justify-between text-[11.5px] font-medium"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              <span>{grp}</span>
                              <span className="dl-tabular opacity-75">{items.length}</span>
                            </div>
                            <div className="dl-tree-guide space-y-0.5">
                              {items.map((c) => renderConvRow(c, false, 0))}
                            </div>
                          </div>
                        );
                      });
                    }

                    // Default 'project' mode: collapsible folders + left hairline guide + child counts
                    return (projects.length
                      ? projects
                      : [{ id: 'default', name: 'ProbeLab', cwd: '', description: '', created_at: 0 }]
                    ).map((proj) => {
                      const rawConvs = conversations.filter((c) => (c.project_id || 'default') === proj.id);
                      const projConvs = trimmedConvQuery
                        ? rawConvs.filter((c) => (c.title || '').toLowerCase().includes(trimmedConvQuery))
                        : rawConvs;
                      if (trimmedConvQuery && projConvs.length === 0) return null;
                      const isExpanded = trimmedConvQuery ? true : expandedProjects[proj.id] !== false;
                      return (
                        <div key={proj.id} className="space-y-0.5">
                          <div
                            onClick={() => {
                              void selectProject(proj.id).then((ok) => {
                                if (ok) {
                                  setExpandedProjects((prev) => ({ ...prev, [proj.id]: !isExpanded }));
                                }
                              });
                            }}
                            className="group w-full h-[28px] flex items-center gap-1.5 px-1.5 rounded-[7px] text-[13px] cursor-pointer transition hover:bg-[var(--dl-hover)]"
                            style={{ color: 'var(--dl-text)' }}
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-3.5 w-3.5 shrink-0 opacity-55" strokeWidth={1.75} />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5 shrink-0 opacity-55" strokeWidth={1.75} />
                            )}
                            {isExpanded ? (
                              <FolderOpen className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.65} style={{ color: 'var(--dl-text-secondary)' }} />
                            ) : (
                              <Folder className="h-[14.5px] w-[14.5px] shrink-0" strokeWidth={1.65} style={{ color: 'var(--dl-text-secondary)' }} />
                            )}
                            <span className="truncate font-medium flex-1">{DISPLAY_PROJECT_NAME(proj)}</span>
                            <span
                              className="dl-tabular text-[11.5px] opacity-60 group-hover:opacity-0 transition-opacity"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              {projConvs.length > 0 ? projConvs.length : ''}
                            </span>
                            {proj.id !== 'default' && (
                              <button
                                type="button"
                                onClick={(e) => void handleRenameProject(proj, e)}
                                className="opacity-0 group-hover:opacity-100 -ml-4 p-1 rounded-md hover:bg-[var(--dl-hover)] transition"
                                style={{ color: 'var(--dl-text-muted)' }}
                                title="重命名项目"
                              >
                                <Pencil className="h-3 w-3" />
                              </button>
                            )}
                          </div>

                          {isExpanded && (
                            <div className="dl-tree-guide space-y-0.5">
                              {projConvs.length === 0 ? (
                                <div className="pl-2 pr-2 py-1 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                                  暂无会话
                                </div>
                              ) : (
                                (() => {
                                  const convIdSet = new Set(projConvs.map((x) => x.id));
                                  const childrenByParent = new Map<string, ConversationItem[]>();
                                  const topLevel: ConversationItem[] = [];
                                  for (const item of projConvs) {
                                    const parentId = String(item.metadata?.parent_lead_id || '');
                                    if (parentId && convIdSet.has(parentId)) {
                                      const arr = childrenByParent.get(parentId) || [];
                                      arr.push(item);
                                      childrenByParent.set(parentId, arr);
                                    } else {
                                      topLevel.push(item);
                                    }
                                  }
                                  const orderedRoots = sortConvs(topLevel);
                                  return orderedRoots.map((root) => {
                                    const kids = childrenByParent.get(root.id) || [];
                                    return (
                                      <React.Fragment key={root.id}>
                                        {renderConvRow(root, false, kids.length)}
                                        {kids.map((k) => renderConvRow(k, true, 0))}
                                      </React.Fragment>
                                    );
                                  });
                                })()
                              )}
                            </div>
                          )}
                        </div>
                      );
                    });
                  })()}
                </div>
              </div>
            </div>
          )}

          {/* Optional slim strip above dock for labs dispatch pill / missing API key hint */}
          {(labsEnabled || (config && !config.chat.has_api_key)) && (
            <div
              className="h-[28px] px-2 border-t flex items-center justify-between gap-1 shrink-0"
              style={{ borderColor: 'var(--dl-border-soft)' }}
            >
              <div className="flex items-center gap-1 min-w-0">
                {labsEnabled && (
                  <button
                    type="button"
                    data-testid="sidebar-dispatch-toggle"
                    onClick={() => setSidebarMode((m) => (m === 'dispatch' ? 'research' : 'dispatch'))}
                    className="dl-pill-quiet h-[22px] px-2 rounded-full inline-flex items-center gap-1 text-[11.5px] font-medium transition hover:opacity-90 shrink-0 cursor-pointer"
                    style={
                      sidebarMode === 'dispatch'
                        ? { backgroundColor: 'var(--dl-sel)', color: 'var(--dl-text)' }
                        : undefined
                    }
                    title="多 Agent / CLI 实时调度监控台 (Ctrl+Shift+A)"
                  >
                    <Radio className="h-3 w-3 shrink-0" />
                    <span>调度台</span>
                    {dispatchNeedsCount > 0 ? (
                      <span className="inline-flex items-center gap-0.5 dl-tabular" style={{ color: 'var(--dl-status-warn)' }}>
                        <span className="h-1.5 w-1.5 rounded-full shrink-0" style={{ backgroundColor: 'var(--dl-status-warn)' }} />
                        {dispatchNeedsCount}
                      </span>
                    ) : dispatchRunningCount > 0 ? (
                      <span className="dl-tabular opacity-80">{dispatchRunningCount}</span>
                    ) : null}
                  </button>
                )}
              </div>

              {config && !config.chat.has_api_key && (
                <button
                  type="button"
                  onClick={() => {
                    setSettingsInitialTab('chat');
                    setSettingsOpen(true);
                  }}
                  className="inline-flex items-center gap-1 px-1.5 h-[22px] rounded-md text-[11.5px] shrink-0 hover:bg-[var(--dl-hover)] transition cursor-pointer"
                  style={{ color: 'var(--dl-text-muted)' }}
                  title="尚未配置对话大模型 API Key，点击前往配置"
                >
                  <span
                    aria-hidden="true"
                    className="h-1.5 w-1.5 rounded-full shrink-0"
                    style={{ backgroundColor: 'var(--dl-status-warn)' }}
                  />
                  <span>配置密钥</span>
                </button>
              )}
            </div>
          )}

          {/* Band 3: 36px Minimalist Bottom Dock */}
          <SidebarBottomDock
            activeProjectId={activeProjectId}
            activeProjectName={DISPLAY_PROJECT_NAME(activeProject)}
            activeConvId={activeConv?.id || null}
            messageCount={messages.length}
            sidebarTreeMode={sidebarTreeMode}
            onSidebarTreeModeChange={handleSidebarTreeModeChange}
            activeThemeId={getActivePaperThemeId(themeMode, appearance)}
            onSelectThemePreset={handleSelectThemePreset}
            disabled={disabled}
            onOpenSettings={() => {
              setSettingsInitialTab(config && !config.chat.has_api_key ? 'chat' : 'appearance');
              setSettingsOpen(true);
            }}
            onOpenCommand={() => setCommandOpen(true)}
            onCreateProject={() => void handleCreateProject(false)}
            onOpenLibraryMatrix={() => {
              setLibraryTargetSubView('matrix');
              switchWorkspace('library');
            }}
            onOpenPaperFigures={() => {
              setPaperTarget({ tab: 'figures' });
              switchWorkspace('paper');
            }}
            onCompactContext={() => void handleSend('/compact')}
            onShowToast={showToast}
          />
        </div>
      </aside>

      {/* Desktop Resizable 6px Floating Seam Handle (210px ~ 340px, double-click resets) */}
      {!isNarrowViewport && sidebarOpen && (
        <div className="dl-pane-gap flex shrink-0">
          <SplitPaneHandle
            orientation="vertical"
            ariaLabel="拖拽调整侧边栏宽度"
            valueNow={sidebarWidth}
            valueMin={SIDEBAR_MIN_WIDTH}
            valueMax={SIDEBAR_MAX_WIDTH}
            onDragStart={() => setSidebarDragging(true)}
            onDragDelta={(delta) => {
              setSidebarWidth((w) => Math.max(SIDEBAR_MIN_WIDTH, Math.min(SIDEBAR_MAX_WIDTH, Math.round(w + delta))));
            }}
            onDragEnd={() => {
              setSidebarDragging(false);
              setSidebarWidth((w) => {
                localStorage.setItem(SIDEBAR_WIDTH_KEY, String(w));
                return w;
              });
            }}
            onStep={(delta) => {
              setSidebarWidth((w) => {
                const next = Math.max(SIDEBAR_MIN_WIDTH, Math.min(SIDEBAR_MAX_WIDTH, Math.round(w + delta)));
                localStorage.setItem(SIDEBAR_WIDTH_KEY, String(next));
                return next;
              });
            }}
            onReset={() => {
              setSidebarWidth(SIDEBAR_DEFAULT_WIDTH);
              localStorage.setItem(SIDEBAR_WIDTH_KEY, String(SIDEBAR_DEFAULT_WIDTH));
            }}
          />
        </div>
      )}

      {/* Main + Flush Right Floating Workbench/Drawer Row */}
      <div ref={workspaceRef} className="flex-1 min-w-0 h-full flex overflow-hidden relative">
      {/* Center Floating Main Pane */}
      <div className="dl-floating-pane flex-1 min-w-0 h-full flex flex-col overflow-hidden">
        {/* Unified Single 42px Top Bar (supports <WorkspaceHeaderSlot> Portal) */}
        <header
          data-testid="app-topbar"
          className="h-[42px] px-2.5 flex items-center justify-between gap-2 shrink-0 select-none border-b"
          style={{
            borderColor:
              isEmptyChat && (view === 'focused' || view === 'auto_discovery')
                ? 'transparent'
                : 'var(--dl-border-soft)',
            backgroundColor: 'var(--dl-bg)',
          }}
        >
          <div className="flex items-center gap-1 min-w-0 flex-1">
            {(isNarrowViewport || !sidebarOpen) && (
              <>
                <IconButton
                  size="sm"
                  label="切换侧边栏"
                  aria-expanded={sidebarOpen}
                  active={!sidebarOpen && !isNarrowViewport}
                  icon={<PanelLeft className="h-[15px] w-[15px]" strokeWidth={1.75} />}
                  onClick={() => setUserSidebarOpen((v) => !v)}
                  title={sidebarOpen ? '收起侧边栏 (Ctrl+B)' : '展开侧边栏 (Ctrl+B)'}
                />
                <span className="hidden sm:inline-flex shrink-0">
                  <IconButton
                    size="sm"
                    label="全局搜索"
                    icon={<Search className="h-[15px] w-[15px]" strokeWidth={1.75} />}
                    onClick={() => setCommandOpen(true)}
                    title="搜索会话与功能 (Ctrl+K)"
                  />
                </span>
              </>
            )}

            {/* Back / Forward Navigation History */}
            <div className="hidden sm:flex items-center gap-0.5 shrink-0 pr-0.5">
              <IconButton
                size="xs"
                label="后退"
                title="后退 (Alt+←)"
                disabled={!navBounds.back}
                icon={<ChevronLeft className="h-[14px] w-[14px]" strokeWidth={1.75} />}
                onClick={goBack}
              />
              <IconButton
                size="xs"
                label="前进"
                title="前进 (Alt+→)"
                disabled={!navBounds.forward}
                icon={<ChevronRight className="h-[14px] w-[14px]" strokeWidth={1.75} />}
                onClick={goForward}
              />
            </div>

            <HeaderSlotBridge
              projectName={DISPLAY_PROJECT_NAME(activeProject)}
              fallbackTitle={headerTitle}
              isChatView={view === 'focused' || view === 'auto_discovery'}
              isolated={Boolean(activeConv?.metadata?.isolated)}
              isRunning={isRunning}
              onProjectClick={() => switchWorkspace('projects')}
            />
          </div>

          <div className="flex items-center gap-1 shrink-0" data-dl-popover-anchor>
            <HeaderRightSlotAnchor />

            <TopbarTaskQueuePill
              projectId={activeProjectId === 'all' ? 'default' : activeProjectId}
              onStopActiveConversation={() => {
                if (activeConv) {
                  api.stopConversation(activeConv.id).catch(() => {});
                }
              }}
              onShowToast={showToast}
            />

            {/* Desktop Privacy Status Dot */}
            <button
              type="button"
              aria-label={
                privacyMode === 'local_only'
                  ? '隐私状态：纯本地隔离'
                  : privacyMode === 'shield'
                    ? '隐私状态：隐私护盾'
                    : '隐私状态：标准直连'
              }
              onClick={() => {
                setSettingsInitialTab('privacy');
                setSettingsOpen(true);
              }}
              className="hidden sm:inline-flex h-[26px] w-[26px] items-center justify-center rounded-md relative transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-secondary)' }}
              title={
                privacyMode === 'local_only'
                  ? '纯本地隔离 · 点击配置隐私护盾'
                  : privacyMode === 'shield'
                    ? '隐私护盾已开启 · 点击配置'
                    : '标准直连 · 点击配置隐私护盾'
              }
            >
              {privacyMode === 'local_only' ? (
                <Lock className="h-[14px] w-[14px]" strokeWidth={1.75} />
              ) : privacyMode === 'shield' ? (
                <ShieldCheck className="h-[14px] w-[14px]" strokeWidth={1.75} />
              ) : (
                <Shield className="h-[14px] w-[14px]" strokeWidth={1.75} />
              )}
              <span
                aria-hidden="true"
                className="absolute right-1 top-1 h-[5px] w-[5px] rounded-full"
                style={{
                  backgroundColor:
                    privacyMode === 'local_only'
                      ? 'var(--dl-status-warn)'
                      : privacyMode === 'shield'
                        ? 'var(--dl-status-ok)'
                        : 'var(--dl-text-muted)',
                }}
              />
            </button>

            <IconButton
              size="sm"
              label="切换浅色或深色主题"
              icon={
                isDark ? (
                  <Sun className="h-[15px] w-[15px]" strokeWidth={1.75} />
                ) : (
                  <Moon className="h-[15px] w-[15px]" strokeWidth={1.75} />
                )
              }
              onClick={handleBinaryThemeToggle}
              title={isDark ? '切换到浅色模式' : '切换到深色模式'}
            />

            {(view === 'focused' || view === 'auto_discovery') && (
              <>
                <span className="hidden sm:inline-flex shrink-0">
                  <IconButton
                    size="sm"
                    data-testid="topbar-side-chat-btn"
                    label="旁白追问"
                    active={sideChatOpen}
                    icon={<MessageSquareDashed className="h-[15px] w-[15px]" strokeWidth={1.75} />}
                    onClick={() => {
                      toggleSideChatDrawer();
                    }}
                    title="旁白追问 · 不污染主实验流 (Ctrl+Alt+S)"
                  />
                </span>
                <span className="hidden sm:inline-flex shrink-0">
                  <IconButton
                    size="sm"
                    label="切换科学分屏工作台"
                    active={splitOpen}
                    icon={<PanelRight className="h-[15px] w-[15px]" strokeWidth={1.75} />}
                    onClick={async () => {
                      if (splitOpen) {
                        setSplitOpen(false);
                      } else {
                        await ensureConversation();
                        openSplitWorkbench('preview');
                      }
                    }}
                    title="打开/收起科学文件与 3D 分屏工作台 (Ctrl+Alt+B)"
                  />
                </span>
              </>
            )}

            <div className="relative">
              <IconButton
                size="sm"
                label="更多操作"
                active={openPopover === 'more'}
                aria-haspopup="menu"
                aria-expanded={openPopover === 'more'}
                icon={<MoreHorizontal className="h-[15px] w-[15px]" strokeWidth={1.75} />}
                onClick={() => setOpenPopover((cur) => (cur === 'more' ? null : 'more'))}
              />

              {openPopover === 'more' && (
                <div
                  role="menu"
                  className="dl-popover dl-pop-in absolute right-0 top-[32px] z-50 w-52 rounded-xl p-1.5 text-[12.5px] space-y-0.5"
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setOpenPopover(null);
                      setCommandOpen(true);
                    }}
                    className="sm:hidden w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)]"
                    style={{ color: 'var(--dl-text)' }}
                  >
                    <span className="flex items-center gap-2">
                      <Search className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-secondary)' }} />
                      <span>全局搜索</span>
                    </span>
                    <span className="dl-kbd">{modKeyPrefix}K</span>
                  </button>

                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setOpenPopover(null);
                      startNewTask('focused', 'auto');
                    }}
                    className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)]"
                    style={{ color: 'var(--dl-text)' }}
                  >
                    <SquarePen className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-secondary)' }} />
                    <span>新建会话</span>
                  </button>

                  {(view === 'focused' || view === 'auto_discovery') && (
                    <>
                      <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }} />
                      {labsEnabled && (
                        <button
                          type="button"
                          role="menuitem"
                          onClick={() => {
                            setOpenPopover(null);
                            toggleLeadDrawer();
                          }}
                          className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)]"
                          style={{ color: leadDrawerOpen ? 'var(--dl-accent)' : 'var(--dl-text)' }}
                        >
                          <span className="flex items-center gap-2">
                            <Crown className="h-3.5 w-3.5" style={{ color: leadDrawerOpen ? 'var(--dl-accent)' : 'var(--dl-text-secondary)' }} />
                            <span>主从编排</span>
                          </span>
                          {leadDrawerOpen && <Check className="h-3.5 w-3.5" />}
                        </button>
                      )}

                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          setOpenPopover(null);
                          toggleSideChatDrawer();
                        }}
                        className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)]"
                        style={{ color: sideChatOpen ? 'var(--dl-accent)' : 'var(--dl-text)' }}
                      >
                        <span className="flex items-center gap-2">
                          <MessageSquareDashed className="h-3.5 w-3.5" style={{ color: sideChatOpen ? 'var(--dl-accent)' : 'var(--dl-text-secondary)' }} />
                          <span>旁白追问</span>
                        </span>
                        {sideChatOpen && <Check className="h-3.5 w-3.5" />}
                      </button>

                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          setOpenPopover(null);
                          if (!activeConv) {
                            showToast('请先在当前会话发送至少一条消息后再交接');
                            return;
                          }
                          setHandoffOpen(true);
                        }}
                        className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)]"
                        style={{ color: 'var(--dl-text)' }}
                      >
                        <ArrowRightLeft className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-secondary)' }} />
                        <span>跨智能体交接</span>
                      </button>

                      <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }} />

                      <button
                        type="button"
                        role="menuitem"
                        onClick={async () => {
                          setOpenPopover(null);
                          await ensureConversation();
                          if (splitOpen && splitTab === 'changes') setSplitOpen(false);
                          else openSplitWorkbench('changes');
                        }}
                        className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)]"
                        style={{ color: splitOpen && splitTab === 'changes' ? 'var(--dl-accent)' : 'var(--dl-text)' }}
                      >
                        <span className="flex items-center gap-2">
                          <GitCompare className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-secondary)' }} />
                          <span>工作区变更</span>
                        </span>
                        <span className="dl-kbd">{modKeyPrefix}D</span>
                      </button>

                      <button
                        type="button"
                        role="menuitem"
                        onClick={async () => {
                          setOpenPopover(null);
                          await ensureConversation();
                          if (splitOpen && splitTab === 'terminal') setSplitOpen(false);
                          else openSplitWorkbench('terminal');
                        }}
                        className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)]"
                        style={{ color: splitOpen && splitTab === 'terminal' ? 'var(--dl-accent)' : 'var(--dl-text)' }}
                      >
                        <span className="flex items-center gap-2">
                          <TerminalIcon className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-secondary)' }} />
                          <span>内置终端</span>
                        </span>
                        <span className="dl-kbd">{modKeyPrefix}J</span>
                      </button>

                      <button
                        type="button"
                        role="menuitem"
                        onClick={async () => {
                          setOpenPopover(null);
                          await ensureConversation();
                          if (splitOpen && splitTab === 'preview') setSplitOpen(false);
                          else openSplitWorkbench('preview');
                        }}
                        className="sm:hidden w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)]"
                        style={{ color: splitOpen && splitTab === 'preview' ? 'var(--dl-accent)' : 'var(--dl-text)' }}
                      >
                        <PanelRight className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-secondary)' }} />
                        <span>分屏工作台</span>
                      </button>
                    </>
                  )}

                  <div className="sm:hidden my-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }} />
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setOpenPopover(null);
                      setSettingsInitialTab('privacy');
                      setSettingsOpen(true);
                    }}
                    className="sm:hidden w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-left hover:bg-[var(--dl-hover)]"
                    style={{ color: 'var(--dl-text)' }}
                  >
                    <ShieldCheck className="h-3.5 w-3.5" style={{ color: privacyMode === 'local_only' ? 'var(--dl-status-warn)' : privacyMode === 'shield' ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)' }} />
                    <span>
                      {privacyMode === 'local_only'
                        ? '纯本地隔离'
                        : privacyMode === 'shield'
                          ? '隐私护盾'
                          : '标准直连'}
                    </span>
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        {instance === 'legacy' && (
          <div className="px-4 py-2 text-[13px] bg-amber-500/15 text-amber-700 dark:text-amber-300 text-center">
            当前连接的是旧版后端，部分新版指令不可用。
          </div>
        )}

        {/* Workspace Body (keyed by view so switching views always recovers any isolated boundary) */}
        {backendCrashNotice && (
          <div
            role="status"
            data-testid="backend-crash-notice"
            className="mx-3 mt-2 px-3 py-2 rounded-lg border flex items-center justify-between gap-2 text-[12px] shrink-0"
            style={{
              backgroundColor: 'var(--dl-card)',
              borderColor: 'var(--dl-status-err)',
              color: 'var(--dl-text)',
            }}
          >
            <span className="min-w-0 truncate">桌面后端服务异常：{backendCrashNotice}</span>
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => {
                  setSettingsInitialTab('workspace');
                  setSettingsOpen(true);
                }}
                className="dl-btn dl-btn-sm dl-btn-outline"
              >
                打开设置
              </button>
              <button
                type="button"
                aria-label="忽略提示"
                onClick={() => setBackendCrashNotice(null)}
                className="p-1 rounded hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
        <ErrorBoundary key={view} fallbackTitle="当前视图加载异常">
        <div className="flex-1 min-h-0 flex overflow-hidden relative">
          {view === 'projects' ? (
            <div className="flex-1 min-w-0 h-full overflow-hidden dl-fade-up">
              <LazyBoundary label="项目总控">
                <ProjectHub
                  projects={projects}
                  activeProjectId={activeProjectId}
                  venues={allVenues}
                  config={config}
                  onSelectProject={(pid) => void selectProject(pid)}
                  onRefreshProjects={(pid) => void refreshProjects(pid)}
                  onCreateProject={() => void handleCreateProject(true)}
                  onNavigateView={(nextView) => switchWorkspace(nextView)}
                  onOpenConversation={(cid) => void openConversation(cid)}
                  onOpenBrainstormSession={(sid) => {
                    if (!labsEnabled) {
                      showToast('头脑风暴工作台属于实验室高级功能，可在 设置 › 外观与偏好 开启');
                      return;
                    }
                    setBrainstormTargetSessionId(sid);
                    setView('brainstorm');
                  }}
                  onOpenPaperTarget={(target) => {
                    setPaperTarget(target);
                    setView('paper');
                  }}
                  onSendToBrainstorm={(topic) => {
                    if (!labsEnabled) {
                      showToast('头脑风暴工作台属于实验室高级功能，可在 设置 › 外观与偏好 开启');
                      return;
                    }
                    setBrainstormSeed(topic);
                    setView('brainstorm');
                    showToast('已将项目目标/知识卡带入头脑风暴工作台');
                  }}
                  onSendToPaper={(seed) => {
                    setPaperSeed(seed);
                    setView('paper');
                    showToast('已将项目结论带入论文工坊');
                  }}
                  onStartLiteratureSearch={(q) => {
                    startNewTask('focused', 'auto');
                    setInputText(q ? `/search ${q}` : '/search ');
                    showToast('已就绪公开文献检索指令，按回车立即搜索');
                    window.setTimeout(() => textareaRef.current?.focus(), 60);
                  }}
                  onShowToast={showToast}
                />
              </LazyBoundary>
            </div>
          ) : view === 'boards' ? (
            <div className="flex-1 min-w-0 h-full overflow-hidden dl-fade-up">
              <LazyBoundary label="科研看板">
                <ResearchBoard
                  projectId={activeProjectId}
                  config={config}
                  cliAgents={cliAgents}
                  initialBoardId={boardTargetId}
                  onConsumeInitialBoardId={() => setBoardTargetId('')}
                  onOpenConversation={(cid) => void openConversation(cid)}
                  onOpenPlan={(pid) => {
                    setPlanTargetId(pid);
                    switchWorkspace('plans');
                  }}
                  onShowToast={showToast}
                />
              </LazyBoundary>
            </div>
          ) : view === 'missions' ? (
            <div className="flex-1 min-w-0 h-full overflow-hidden dl-fade-up">
              <LazyBoundary label="科研冲刺">
                <MissionsStudio
                  projectId={activeProjectId}
                  config={config}
                  cliAgents={cliAgents}
                  onOpenConversation={(cid) => void openConversation(cid)}
                  onShowToast={showToast}
                />
              </LazyBoundary>
            </div>
          ) : view === 'plans' ? (
            <div className="flex-1 min-w-0 h-full overflow-hidden dl-fade-up">
              <LazyBoundary label="方案编排">
                <PlanWeaveStudio
                  projectId={activeProjectId}
                  config={config}
                  cliAgents={cliAgents}
                  initialPlanId={planTargetId}
                  onConsumeInitialPlanId={() => setPlanTargetId('')}
                  onOpenConversation={(cid) => void openConversation(cid)}
                  onNavigateBoards={(bid) => {
                    if (bid) setBoardTargetId(bid);
                    switchWorkspace('boards');
                  }}
                  onShowToast={showToast}
                />
              </LazyBoundary>
            </div>
          ) : view === 'library' ? (
            <div className="flex-1 min-w-0 h-full flex overflow-hidden dl-fade-up">
              <LiteratureLibrary
                projectId={activeProjectId}
                projectName={projects.find((p) => p.id === activeProjectId)?.name}
                hasModelKey={Boolean(
                  config?.chat.has_api_key ||
                    (/^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?(\/|$)/i.test(config?.chat.base_url || '') &&
                      (config?.chat.model || '').trim()),
                )}
                initialSubView={libraryTargetSubView}
                onConsumeInitialSubView={() => setLibraryTargetSubView(null)}
                onStartConversationWithPrompt={(promptText, mode) => {
                  const targetMode =
                    !mode || mode === 'ideation' ? 'data_experiment' : canonicalModeId(mode);
                  startNewTask('focused', targetMode);
                  setInputText(promptText);
                  showToast('已将假说与最小验证方案带入研究对话，补充参数后可直接发送');
                  window.setTimeout(() => {
                    const el = textareaRef.current;
                    if (!el) return;
                    el.focus();
                    const end = el.value.length;
                    try {
                      el.setSelectionRange(end, end);
                    } catch {
                      // ignore
                    }
                  }, 80);
                }}
                onOpenSettings={(tab) => {
                  setSettingsInitialTab((tab as SettingsTab) || 'chat');
                  setSettingsOpen(true);
                }}
                onShowToast={showToast}
              />
            </div>
          ) : view === 'replication' ? (
            <div className="flex-1 min-w-0 h-full overflow-hidden dl-fade-up">
              <LazyBoundary label="文献复算">
                <ReplicationStudio
                  projectId={activeProjectId}
                  hasModelKey={Boolean(
                    config?.chat.has_api_key ||
                      (/^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?(\/|$)/i.test(config?.chat.base_url || '') &&
                        (config?.chat.model || '').trim()),
                  )}
                  initialRunId={replicationTargetId}
                  onConsumeInitialRunId={() => setReplicationTargetId('')}
                  onOpenConversation={(cid) => void openConversation(cid)}
                  onOpenReplicationLab={() => setLabSource('')}
                  onOpenSettings={(tab) => {
                    setSettingsInitialTab(tab || 'chat');
                    setSettingsOpen(true);
                  }}
                  onShowToast={showToast}
                />
              </LazyBoundary>
            </div>
          ) : view === 'brainstorm' ? (
            <div className="flex-1 min-w-0 h-full overflow-hidden dl-fade-up">
              <LazyBoundary label="头脑风暴">
                <BrainstormStudio
                  projectId={activeProjectId}
                  config={config}
                  cliAgents={cliAgents}
                  initialTopic={brainstormSeed}
                  onConsumeInitialTopic={() => setBrainstormSeed('')}
                  initialSessionId={brainstormTargetSessionId}
                  onConsumeInitialSessionId={() => setBrainstormTargetSessionId('')}
                  onShowToast={showToast}
                  onOpenModelPool={() => {
                    setSettingsInitialTab('pool');
                    setSettingsOpen(true);
                  }}
                  onOpenCliSettings={() => {
                    setSettingsInitialTab('cli');
                    setSettingsOpen(true);
                  }}
                  onOpenModelSettings={() => {
                    setSettingsInitialTab('chat');
                    setSettingsOpen(true);
                  }}
                  onSendToFocused={(prompt) => {
                    startNewTask('focused', 'auto');
                    setInputText(prompt);
                    showToast('已带入锁定假说与验证路径，核对后直接发送');
                    window.setTimeout(() => textareaRef.current?.focus(), 60);
                  }}
                  onPromotedToDiscovery={(pid) => {
                    setActiveProjectId(pid);
                    startNewTask('auto_discovery', 'auto', pid);
                  }}
                  onSendToPaper={(topic) => {
                    setPaperSeed(topic);
                    setView('paper');
                    showToast('已将假说要点送入论文工坊');
                  }}
                  onSendToImages={(prompt) => {
                    setImageSeed(prompt);
                    setView('images');
                    showToast('已生成机制图提示词并转入科研绘图');
                  }}
                />
              </LazyBoundary>
            </div>
          ) : view === 'paper' ? (
            <div className="flex-1 min-w-0 h-full overflow-hidden dl-fade-up">
              <LazyBoundary label="论文工坊">
                <PaperStudio
                  projectId={activeProjectId}
                  config={config}
                  busy={sending}
                  initialTopic={paperSeed}
                  onConsumeInitialTopic={() => setPaperSeed('')}
                  initialPaperId={paperTarget?.paperId}
                  initialTab={paperTarget?.tab}
                  initialFigureId={paperTarget?.figureId}
                  onConsumeInitialTarget={() => setPaperTarget(null)}
                  onShowToast={showToast}
                  onDirtyChange={handlePaperDirtyChange}
                  onOpenEvidencePeek={handlePaperOpenEvidencePeek}
                  onLaunchPaperTask={handleLaunchPaperTask}
                  onOpenHandoffConversation={async ({ conversationId, prompt, copiedFiles }) => {
                    paperDirtyRef.current = false;
                    await refreshConversations();
                    await openConversation(conversationId);
                    setView('focused');
                    setInputText(prompt);
                    closeRightDrawers();
                    setSplitOpen(true);
                    setSplitTab('preview');
                    setSelectedFile('paper/main.tex');
                    setFileRefreshSignal((n) => n + 1);
                    showToast(`已同步 ${copiedFiles.length} 个论文资产至会话工作区，核对后直接发送`);
                    window.setTimeout(() => textareaRef.current?.focus(), 80);
                  }}
                />
              </LazyBoundary>
            </div>
          ) : view === 'images' ? (
            <div className="flex-1 overflow-y-auto dl-fade-up">
              <LazyBoundary label="科研绘图">
                <ImageStudio
                  config={config}
                  initialPrompt={imageSeed}
                  onConsumeInitialPrompt={() => setImageSeed('')}
                  onOpenSettings={() => {
                    setSettingsInitialTab('image');
                    setSettingsOpen(true);
                  }}
                />
              </LazyBoundary>
            </div>
          ) : view === 'skills' ? (
            <div className="flex-1 overflow-y-auto dl-fade-up">
              <LazyBoundary label="技能中心">
                <SkillsLab
                  onUseSkillInChat={(slug) => {
                    setSelectedSkills((prev) => (prev.includes(slug) ? prev : [...prev, slug]));
                    switchWorkspace('focused');
                    showToast(`已将技能 /${slug} 装载至当前科研对话`);
                  }}
                />
              </LazyBoundary>
            </div>
          ) : (
            <>
              {/* Main Chat / Serene Home Column */}
              <main className="flex-1 min-w-0 flex flex-col overflow-hidden">
                {isEmptyChat ? (
                  /* Serene Minimalist Home Canvas */
                  <div
                    data-testid="home-scroll"
                    className="flex-1 overflow-y-auto overflow-x-hidden flex flex-col items-center px-4 sm:px-8 py-6 sm:py-10"
                  >
                    <div className="w-full max-w-[660px] flex flex-col items-center dl-fade-up min-w-0 sm:my-auto">
                      {/* Hero Headline */}
                      <div className="flex flex-col items-center gap-1.5 mb-5 select-none">
                        <h1
                          data-testid="home-hero-heading"
                          className="text-[21px] sm:text-[26px] tracking-[-0.025em] leading-[1.3] text-center font-medium [text-wrap:balance]"
                        >
                          <span className="inline-block" style={{ color: 'var(--dl-text-muted)' }}>
                            {appearance.brand_name || 'ProbeLab'}
                          </span>{' '}
                          <span className="inline-block" style={{ color: 'var(--dl-text)' }}>
                            {labsEnabled && view === 'auto_discovery'
                              ? '自主探索，严谨验证'
                              : !appearance.hero_slogan || LEGACY_HERO_SLOGANS.has(appearance.hero_slogan.trim())
                                ? DEFAULT_HERO_SLOGAN
                                : appearance.hero_slogan}
                          </span>
                        </h1>
                      </div>

                      {/* Unified Context Micro-Bar Directly Attached Above Composer */}
                      <div className="w-full flex flex-wrap items-center justify-between gap-2 px-1 pb-2 text-[12.5px] select-none">
                        <div className="flex flex-wrap items-center gap-1">
                          {/* Project Switcher */}
                          <div className="relative" data-dl-popover-anchor>
                            <button
                              type="button"
                              data-testid="home-project-switcher"
                              onClick={() => setOpenPopover((cur) => (cur === 'project' ? null : 'project'))}
                              className="inline-flex items-center gap-1 h-[24px] px-2 rounded-md transition hover:bg-[var(--dl-hover)]"
                              style={{ color: 'var(--dl-text-secondary)' }}
                            >
                              <Folder className="h-3 w-3 opacity-70" />
                              <span>{DISPLAY_PROJECT_NAME(activeProject)}</span>
                              <ChevronDown className="h-3 w-3 opacity-65" />
                            </button>

                            {openPopover === 'project' && (
                              <div className="dl-popover dl-pop-in absolute left-0 top-7 z-40 w-56 rounded-xl p-1.5 space-y-0.5">
                                {projects.map((p) => (
                                  <button
                                    key={p.id}
                                    type="button"
                                    onClick={() => {
                                      void selectProject(p.id);
                                      setOpenPopover(null);
                                    }}
                                    className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)] transition"
                                  >
                                    <span className="truncate">{DISPLAY_PROJECT_NAME(p)}</span>
                                    {activeProjectId === p.id && (
                                      <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                                    )}
                                  </button>
                                ))}
                                <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border)' }} />
                                <button
                                  type="button"
                                  onClick={() => {
                                    setOpenPopover(null);
                                    void handleCreateProject();
                                  }}
                                  className="w-full flex items-center gap-2 px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)] transition"
                                  style={{ color: 'var(--dl-accent)' }}
                                >
                                  <Plus className="h-3.5 w-3.5" /> 新建科研项目
                                </button>
                              </div>
                            )}
                          </div>

                          {labsEnabled && (
                            <>
                              <span aria-hidden="true" style={{ color: 'var(--dl-border-strong)' }}>/</span>

                              {/* Workspace / Mode Switcher (only shown when Labs advanced workspaces are enabled) */}
                              <div className="relative" data-dl-popover-anchor>
                                <button
                                  type="button"
                                  onClick={() => setOpenPopover((cur) => (cur === 'workspace' ? null : 'workspace'))}
                                  className="inline-flex items-center gap-1 h-[24px] px-2 rounded-md transition hover:bg-[var(--dl-hover)]"
                                  style={{ color: 'var(--dl-text-secondary)' }}
                                >
                                  <GitBranch className="h-3 w-3 opacity-70" />
                                  <span>{view === 'auto_discovery' ? '自主探索' : '专注科研'}</span>
                                  <ChevronDown className="h-3 w-3 opacity-65" />
                                </button>

                                {openPopover === 'workspace' && (
                                  <div className="dl-popover dl-pop-in absolute left-0 top-7 z-40 w-56 rounded-xl p-1.5 space-y-0.5">
                                    <button
                                      type="button"
                                      onClick={() => switchWorkspace('focused')}
                                      className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                                    >
                                      <span>专注科研</span>
                                      {view === 'focused' && <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />}
                                    </button>
                                    <button
                                      type="button"
                                      data-testid="home-switch-library"
                                      onClick={() => switchWorkspace('library')}
                                      className="w-full flex items-center gap-2 px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                                    >
                                      <span className="flex items-center gap-2">
                                        <BookMarked className="h-3.5 w-3.5" /> 文献库
                                      </span>
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => switchWorkspace('replication')}
                                      className="w-full flex items-center justify-between gap-2 px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                                    >
                                      <span className="flex items-center gap-2">
                                        <FlaskConical className="h-3.5 w-3.5" /> 文献复现
                                      </span>
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => switchWorkspace('paper')}
                                      className="w-full flex items-center justify-between gap-2 px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                                    >
                                      <span className="flex items-center gap-2">
                                        <BookOpen className="h-3.5 w-3.5" /> 论文工坊
                                      </span>
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => switchWorkspace('projects')}
                                      className="w-full flex items-center justify-between gap-2 px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                                    >
                                      <span className="flex items-center gap-2">
                                        <FolderKanban className="h-3.5 w-3.5" /> 项目证据
                                      </span>
                                    </button>
                                    {supportsReplication && (
                                      <button
                                        type="button"
                                        onClick={() => {
                                          setOpenPopover(null);
                                          setLabSource(paperUrlInput || '');
                                        }}
                                        className="w-full flex items-center gap-2 px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                                      >
                                        <FlaskConical className="h-3.5 w-3.5" /> 全文与实验复现
                                      </button>
                                    )}
                                    <div className="my-1 border-t" style={{ borderColor: 'var(--dl-border)' }} />
                                    <button
                                      type="button"
                                      onClick={() => switchWorkspace('brainstorm')}
                                      className="w-full flex items-center gap-2 px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                                    >
                                      <Lightbulb className="h-3.5 w-3.5" /> 科研头脑风暴
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => switchWorkspace('auto_discovery')}
                                      className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-[13px] hover:bg-[var(--dl-hover)]"
                                    >
                                      <span>自主探索 (5-Agent)</span>
                                      {view === 'auto_discovery' && <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />}
                                    </button>
                                  </div>
                                )}
                              </div>
                            </>
                          )}
                        </div>

                        {(caseGallery.length > 0 || supportsReplication) && (
                          <button
                            type="button"
                            data-testid="home-inspiration-toggle"
                            onClick={() => setShowInspiration((v) => !v)}
                            className="inline-flex items-center gap-1 h-[24px] px-2 rounded-md transition hover:bg-[var(--dl-hover)]"
                            style={{ color: showInspiration ? 'var(--dl-text)' : 'var(--dl-text-muted)' }}
                          >
                            <span>灵感案例与示例</span>
                            {showInspiration ? (
                              <ChevronDown className="h-3 w-3" />
                            ) : (
                              <ChevronRight className="h-3 w-3" />
                            )}
                          </button>
                        )}
                      </div>

                      {/* Focused 660px Hairline Composer */}
                      {renderComposerCard(false)}

                      {/* Round 1: Four restrained research start cards (fill a clear prompt, zero form friction) */}
                      {view === 'focused' && (
                        <div className="w-full mt-4 dl-fade-up">
                          <div
                            className="text-[12px] font-medium px-1 mb-1.5"
                            style={{ color: 'var(--dl-text-muted)' }}
                          >
                            从研究任务开始
                          </div>
                          <ResearchStartCards
                            disabled={disabled}
                            onOpenLibrary={() => {
                              setLibraryTargetSubView('papers');
                              switchWorkspace('library');
                            }}
                            onOpenGaps={() => {
                              setLibraryTargetSubView('gaps');
                              switchWorkspace('library');
                            }}
                            onOpenReplication={() => switchWorkspace('replication')}
                            onOpenPaper={() => switchWorkspace('paper')}
                            onPick={(mode, prompt) => {
                              setWorkflowMode(mode);
                              setInputText(prompt);
                              showToast('已填入研究任务模板，补充你的主题后直接发送');
                              window.setTimeout(() => {
                                const el = textareaRef.current;
                                if (!el) return;
                                el.focus();
                                const end = el.value.length;
                                try {
                                  el.setSelectionRange(end, end);
                                } catch {
                                  // ignore
                                }
                              }, 60);
                            }}
                          />
                          <OnboardingBanner
                            compact
                            className="w-full mt-3"
                            onOpenDemoProject={(demoPid) => {
                              void (async () => {
                                await refreshProjects(demoPid);
                                if (!(await selectProject(demoPid))) return;
                                await switchWorkspace('projects');
                                showToast('已打开示例科研项目');
                              })();
                            }}
                            onOpenLibrary={() => {
                              setLibraryTargetSubView('papers');
                              switchWorkspace('library');
                            }}
                            onOpenSettings={() => {
                              setSettingsInitialTab('chat');
                              setSettingsOpen(true);
                            }}
                            onNavigateData={() => switchWorkspace('replication')}
                          />
                        </div>
                      )}

                      {/* Auto-Discovery Exploration Tree Entry (only shown when in Auto-Discovery view with labs on) */}
                      {labsEnabled && supportsTree && view === 'auto_discovery' && (
                        <div className="w-full mt-5 dl-fade-up">
                          <LazyBoundary label="自主探索树" compact>
                            <Exploration
                              key={treeProject}
                              project={treeProject}
                              scheduling={scheduling}
                              cid={activeConv?.id}
                              files={attachments}
                              attach={handleAttachFile}
                              hasModel={Boolean(config?.chat.has_api_key)}
                              model={modelOverride}
                              disabled={disabled}
                              openConversation={openConversation}
                              onOpenSettings={() => {
                                setSettingsInitialTab('chat');
                                setSettingsOpen(true);
                              }}
                              active={candidate?.project === treeProject ? candidate.id : undefined}
                              choose={(node, revision) => {
                                setInputText(node.task);
                                setWorkflowMode('auto');
                                setLoopOptions((prev) => ({ ...prev, criteria: node.criteria }));
                                const reference = 'reference' in node && typeof node.reference === 'string' ? node.reference : '';
                                setCandidate({ id: node.id, revision, project: treeProject, title: node.title, reference });
                                if (node.file_cid && node.file_cid === activeConv?.id) {
                                  setAttachments((old) => [...new Set([...old, ...node.files])]);
                                }
                                showToast('已填入研究目标与验收标准，核对后直接发送');
                              }}
                            />
                          </LazyBoundary>
                        </div>
                      )}

                      {/* Optional Collapsible Research Inspiration Drawer (hidden by default for maximum serenity) */}
                      {showInspiration && (
                        <div className="w-full mt-4 space-y-2.5 dl-fade-up">
                          {venues[0] && (
                            <div className="dl-card rounded-2xl px-4 py-3 flex items-center justify-between gap-3">
                              <div className="text-[13.5px] truncate" style={{ color: 'var(--dl-text-secondary)' }}>
                                <strong style={{ color: 'var(--dl-text)' }}>{venues[0].short_name}</strong> · 距截稿还有{' '}
                                <span style={{ color: 'var(--dl-accent)', fontWeight: 500 }}>{venues[0].days_left} 天</span>
                              </div>
                              <button
                                type="button"
                                onClick={() => switchWorkspace('paper')}
                                className="inline-flex items-center gap-1 text-[13px] font-medium shrink-0 hover:underline"
                                style={{ color: 'var(--dl-accent)' }}
                              >
                                前往论文工坊 <ArrowRight className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          )}
                          {caseGallery.length > 0 && (
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                              {caseGallery.slice(0, 6).map((item, idx) => (
                                <button
                                  key={idx}
                                  type="button"
                                  onClick={() => {
                                    setWorkflowMode(canonicalModeId(item.workflow_mode));
                                    setInputText(item.prompt);
                                    setShowInspiration(false);
                                    textareaRef.current?.focus();
                                  }}
                                  className="dl-card rounded-2xl p-4 text-left transition hover:border-[var(--dl-border-strong)] space-y-1.5"
                                >
                                  <div className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                                    {item.tag}
                                  </div>
                                  <div className="text-[14.5px] font-medium leading-snug" style={{ color: 'var(--dl-text)' }}>
                                    {item.title}
                                  </div>
                                </button>
                              ))}
                            </div>
                          )}
                          {supportsReplication && (
                            <div className="space-y-1.5">
                              <div className="text-[12px] font-medium px-1" style={{ color: 'var(--dl-text-muted)' }}>
                                示例模板
                              </div>
                              <FirstUseStartCard
                                hasModelKey={Boolean(config?.chat.has_api_key)}
                                onOpenReplication={() => switchWorkspace('replication')}
                                onOpenCustomLab={() => setLabSource('')}
                                onShowToast={showToast}
                              />
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                ) : (
                  /* Active Conversation Stream + Quiet Hairline Composer */
                  <>
                    <div className="relative flex-1 min-h-0 flex flex-col">
                      <div
                        aria-hidden="true"
                        className="dl-chat-fade-top pointer-events-none absolute inset-x-0 top-0 h-4 z-10"
                      />
                      <div
                        ref={chatScrollRef}
                        onScroll={handleChatScroll}
                        onWheel={handleChatWheel}
                        className="flex-1 overflow-y-auto px-4 sm:px-8 pt-6 pb-14"
                      >
                        <div ref={chatContentRef} className="max-w-[820px] mx-auto">
                          <LazyBoundary label="对话流" compact>
                            <MessageStream
                              onRead={
                                supportsReplication && !disabled && activeConv?.workspace_mode !== 'paper'
                                  ? setLabSource
                                  : undefined
                              }
                              projectId={activeConv?.project_id || (activeProjectId === 'all' ? 'default' : activeProjectId)}
                              onOpenReplication={(rid) => {
                                if (rid) setReplicationTargetId(rid);
                                switchWorkspace('replication');
                              }}
                              onOpenSettings={(tab) => {
                                setSettingsInitialTab(tab || 'chat');
                                setSettingsOpen(true);
                              }}
                              onUse={(text) => setInputText((old) => (old ? `${old}\n${text}` : text))}
                              onSaveEvidence={handleSaveEvidenceFromChat}
                              onSendToPaper={(text) => {
                                setPaperSeed(text.slice(0, 3000));
                                switchWorkspace('paper');
                                showToast('已将研究结论带入论文工坊');
                              }}
                              onOpenSideChat={() => {
                                openSideChatDrawer();
                              }}
                              onOpenEvidencePeek={openEvidencePeekDrawer}
                              onRegenerate={handleRegenerateLatest}
                              steerLog={activeConv ? steerLogByConv[activeConv.id] : undefined}
                              messages={messages}
                              liveParts={liveParts}
                              isRunning={isRunning}
                              onOpenArtifact={(path) => {
                                openSplitWorkbench('preview', path);
                                setFileRefreshSignal((n) => n + 1);
                              }}
                            />
                          </LazyBoundary>
                          <div ref={bottomRef} className="h-2" />
                        </div>
                      </div>
                      <div
                        aria-hidden="true"
                        className="dl-chat-fade-bottom pointer-events-none absolute inset-x-0 bottom-0 h-6 z-10"
                      />

                      {showJumpBottom && (
                        <button
                          type="button"
                          data-testid="chat-jump-bottom-btn"
                          aria-label="回到底部"
                          title="回到底部"
                          onClick={() => scrollToBottom('smooth')}
                          className="dl-popover dl-pop-in absolute right-5 bottom-3 z-20 h-8 w-8 rounded-full inline-flex items-center justify-center cursor-pointer transition hover:bg-[var(--dl-hover)]"
                          style={{ color: 'var(--dl-text-secondary)', borderColor: 'var(--dl-border-strong)' }}
                        >
                          <ArrowDown className="h-4 w-4" />
                        </button>
                      )}
                    </div>

                    <div className="px-4 sm:px-8 pb-4 pt-1 shrink-0">
                      {streamDown && (
                        <div className="max-w-[820px] mx-auto mb-2 text-[12.5px] rounded-lg border px-3 py-1.5 dl-status-warn">
                          正在恢复实时任务流连接…
                        </div>
                      )}
                      {renderComposerCard(true)}
                    </div>
                  </>
                )}
              </main>
            </>
          )}
        </div>
        </ErrorBoundary>
      </div>

      {/* Right Floating Sibling Drawers & Split Workbench (flush with top of main 42px topbar on desktop; overlay sheet on mobile) */}
      {(view === 'focused' || view === 'auto_discovery') && sideChatOpen && (
        <>
          <div
            aria-hidden="true"
            onClick={() => setSideChatOpen(false)}
            className="md:hidden fixed inset-0 z-30 bg-black/30"
          />
          <div className="hidden md:block w-[6px] shrink-0" />
          <div className="dl-floating-pane fixed inset-y-0 right-0 z-40 max-w-[92vw] md:static md:inset-auto md:z-auto md:max-w-none h-full shrink-0 overflow-hidden [&>aside]:border-l-0 max-md:shadow-2xl">
            <LazyBoundary label="侧边快问" compact>
              <SideChatDrawer
                open={sideChatOpen}
                conversationId={activeConv?.id || null}
                conversationTitle={activeConv?.title || '新会话'}
                config={config}
                onClose={() => setSideChatOpen(false)}
                onInsertToComposer={(txt) => setInputText((old) => (old ? `${old}\n${txt}` : txt))}
                onShowToast={showToast}
              />
            </LazyBoundary>
          </div>
        </>
      )}

      {(view === 'focused' || view === 'auto_discovery') && labsEnabled && leadDrawerOpen && (
        <>
          <div
            aria-hidden="true"
            onClick={() => setLeadDrawerOpen(false)}
            className="md:hidden fixed inset-0 z-30 bg-black/30"
          />
          <div className="hidden md:block w-[6px] shrink-0" />
          <div className="dl-floating-pane fixed inset-y-0 right-0 z-40 max-w-[94vw] md:static md:inset-auto md:z-auto md:max-w-none h-full shrink-0 overflow-hidden [&>aside]:border-l-0 max-md:shadow-2xl">
            <LazyBoundary label="多智能体主控抽屉" compact>
              <LeadDrawer
                open={leadDrawerOpen}
                conversationId={activeConv?.id || null}
                conversationTitle={activeConv?.title || '新会话'}
                config={config}
                cliAgents={cliAgents}
                onClose={() => setLeadDrawerOpen(false)}
                onOpenChildConversation={(cid) => {
                  setLeadDrawerOpen(false);
                  void openConversation(cid);
                }}
                onInjectReportToComposer={(reportMd) => {
                  setInputText((old) => (old ? `${old}\n\n${reportMd}` : `请综合以下各子线程与盲审汇报，给出最终收敛结论：\n\n${reportMd}`));
                  textareaRef.current?.focus();
                }}
                onRefreshConversations={() => void refreshConversations()}
                onShowToast={showToast}
              />
            </LazyBoundary>
          </div>
        </>
      )}

      {(view === 'focused' || view === 'auto_discovery') && splitOpen && activeConv && (
        <>
          <div
            aria-hidden="true"
            onClick={() => setSplitOpen(false)}
            className="md:hidden fixed inset-0 z-30 bg-black/30"
          />
          <div className="hidden md:flex dl-pane-gap shrink-0">
            <SplitPaneHandle
              orientation="vertical"
              ariaLabel="拖拽调整分屏工作台宽度"
              valueNow={Math.round(splitRatio * 100)}
              valueMin={28}
              valueMax={78}
              onDragDelta={(delta) => {
                const host = workspaceRef.current;
                if (!host) return;
                const width = host.getBoundingClientRect().width;
                if (width <= 0) return;
                setSplitRatio((cur) => Math.max(0.28, Math.min(0.78, cur - delta / width)));
              }}
              onDragEnd={() => {
                setSplitRatio((cur) => {
                  localStorage.setItem(SPLIT_PREF_KEY, String(cur));
                  return cur;
                });
              }}
              onStep={(delta) => {
                const host = workspaceRef.current;
                const width = host?.getBoundingClientRect().width || 1200;
                setSplitRatio((cur) => {
                  const next = Math.max(0.28, Math.min(0.78, cur - delta / width));
                  localStorage.setItem(SPLIT_PREF_KEY, String(next));
                  return next;
                });
              }}
              onReset={() => {
                setSplitRatio(0.48);
                localStorage.setItem(SPLIT_PREF_KEY, '0.48');
              }}
            />
          </div>
          <section
            style={{ width: isNarrowViewport ? 'min(94vw, 480px)' : `${Math.round(splitRatio * 100)}%` }}
            className="dl-floating-pane fixed inset-y-0 right-0 z-40 md:static md:inset-auto md:z-auto md:min-w-[340px] md:max-w-[78%] h-full shrink-0 overflow-hidden max-md:shadow-2xl"
          >
            <LazyBoundary label="科学分屏工作台">
              <SplitFileWorkbench
                key={activeConv.id}
                conversationId={activeConv.id}
                selectedPath={selectedFile}
                onSelectPath={setSelectedFile}
                onClose={() => setSplitOpen(false)}
                refreshSignal={fileRefreshSignal}
                initialTab={splitTab}
              />
            </LazyBoundary>
          </section>
        </>
      )}
      {/* Global Evidence Peek Drawer (mutually exclusive with right-side drawers) */}
      {evidencePeekTarget && (
        <>
          <div className="hidden md:block w-[6px] shrink-0" />
          <LazyBoundary label="原文溯源阅读器" compact>
            <EvidencePeekDrawer
              projectId={activeProjectId === 'all' ? 'default' : activeProjectId}
              target={evidencePeekTarget}
              fallbackChunks={evidencePeekChunks}
              fallbackLoading={evidencePeekLoading}
              fallbackNotice={evidencePeekNotice}
              variant="split"
              onClose={() => setEvidencePeekTarget(null)}
              onShowToast={showToast}
            />
          </LazyBoundary>
        </>
      )}
      </div>

      {/* Global Command Palette (Ctrl+K) */}
      {commandOpen && (
        <LazyBoundary label="命令面板" compact>
          <CommandPalette
            open={commandOpen}
            onClose={() => setCommandOpen(false)}
            conversations={conversations}
            workflowModes={workflowModes}
            projectId={activeProjectId === 'all' ? 'default' : activeProjectId}
            labsEnabled={labsEnabled}
            isDark={isDark}
            sidebarMode={sidebarMode}
            onSelectConversation={(id) => void openConversation(id)}
            onNewSession={startNewTask}
            onNavigate={switchWorkspace}
            onOpenWatch={() => setWatchModalOpen(true)}
            onOpenReplication={() => setLabSource('')}
            onOpenSettings={(tab) => {
              setSettingsInitialTab(tab || 'appearance');
              setSettingsOpen(true);
            }}
            onOpenCrystals={(crystalQuery, crystalId) => {
              setCrystalInitialQuery(crystalQuery || '');
              setCrystalInitialId(crystalId || null);
              setCrystalSeedContent('');
              setCrystalDrawerOpen(true);
            }}
            onSelectPaper={(paperId) => {
              setLibraryTargetSubView('papers');
              switchWorkspace('library');
              window.setTimeout(() => {
                window.dispatchEvent(
                  new CustomEvent('probelab:focus-paper', {
                    detail: {
                      projectId: activeProjectId === 'all' ? 'default' : activeProjectId,
                      paperId,
                    },
                  }),
                );
              }, 80);
            }}
            onSelectHypothesis={(hypothesisId) => {
              setLibraryTargetSubView('gaps');
              switchWorkspace('library');
              window.setTimeout(() => {
                window.dispatchEvent(
                  new CustomEvent('probelab:focus-hypothesis', {
                    detail: {
                      projectId: activeProjectId === 'all' ? 'default' : activeProjectId,
                      hypothesisId,
                    },
                  }),
                );
              }, 80);
            }}
            onToggleTheme={handleBinaryThemeToggle}
            onToggleSidebarMode={() => {
              setSidebarOpen(true);
              setSidebarMode((m) => (m === 'research' ? 'dispatch' : 'research'));
            }}
            onToggleSideChat={() => {
              toggleSideChatDrawer();
            }}
            supportsSchedule={scheduling}
            supportsReplication={supportsReplication}
          />
        </LazyBoundary>
      )}

      {/* Cross-Agent Handoff Modal */}
      {handoffOpen && (
        <LazyBoundary label="跨智能体交接" compact>
          <HandoffModal
            open={handoffOpen}
            conversationId={activeConv?.id || null}
            conversationTitle={activeConv?.title || ''}
            config={config}
            cliAgents={cliAgents}
            onClose={() => setHandoffOpen(false)}
            onHandoffComplete={async (res, opts) => {
              await refreshConversations();
              await openConversation(res.conversation.id);
              if (opts.runtimeKind === 'cli') {
                const target = cliAgents.find((a) => a.id === opts.engineId);
                setRuntimeSelection({
                  kind: 'cli',
                  engineId: opts.engineId,
                  model: target?.default_model || '',
                  effort: target?.effort || 'high',
                  permissionMode: target?.permission_mode || 'workspace',
                  useWorktree: false,
                });
              } else {
                setRuntimeSelection({
                  kind: 'api',
                  engineId: opts.engineId || 'primary',
                  model: config?.chat.model || '',
                  effort: 'high',
                  permissionMode: 'workspace',
                  useWorktree: false,
                });
              }
              if (!opts.autoRun) {
                setInputText(res.handoff_prompt);
                showToast(`已交接至 ${res.target_label}，核对交接简报后直接发送`);
                window.setTimeout(() => textareaRef.current?.focus(), 60);
              } else {
                showToast(`已交接至 ${res.target_label} 并启动执行`);
              }
            }}
            onShowToast={showToast}
          />
        </LazyBoundary>
      )}

      {/* Scheduled Background Watch Modal */}
      {scheduling && watchModalOpen && (
        <LazyBoundary label="定时任务" compact>
          <BackgroundWatch
            project={treeProject}
            hasModel={Boolean(config?.chat.has_api_key)}
            go={(cid) => void openConversation(cid)}
            refreshTree={() => void refreshConversations()}
            externalOpen={watchModalOpen}
            onExternalClose={() => setWatchModalOpen(false)}
            hideTrigger
          />
        </LazyBoundary>
      )}

      {/* Fulltext & Experiment Replication Lab Modal */}
      {labSource !== undefined && (
        <LazyBoundary label="全文与实验复现面板" compact>
          <ReplicationLab
            files={attachments}
            initialURL={labSource}
            hasModel={!!config?.chat.has_api_key}
            busy={uploading || sending}
            upload={handleAttachFile}
            close={() => setLabSource(undefined)}
            candidate={view === 'auto_discovery' && candidate?.project === treeProject ? candidate.title : undefined}
            start={startReplication}
          />
        </LazyBoundary>
      )}

      {/* Pre-execution Checklist Modal for Loop */}
      {pendingLoop && (
        <LazyBoundary label="执行前核对清单" compact>
          <Checklist
            task={pendingLoop.task}
            items={
              checks.length
                ? checks
                : [
                    loopOptions.criteria.trim().slice(0, 240) || '用本轮实际工具证据支持关键判断',
                    '核对数据来源和复现步骤，指出结论适用范围与局限',
                  ]
            }
            close={() => setPendingLoop(undefined)}
            confirm={(items) => {
              setPendingLoop(undefined);
              if (session.current !== pendingLoop.session) return;
              setChecks(items);
              void handleSend(pendingLoop.task, pendingLoop.mode, items);
            }}
          />
        </LazyBoundary>
      )}

      {/* Tabbed Settings Modal */}
      {settingsOpen && (
        <LazyBoundary label="系统设置" compact>
          <SettingsModal
            open={settingsOpen}
            initialTab={settingsInitialTab}
            labsEnabled={labsEnabled}
            onLabsChange={setLabsEnabled}
            appVersion={appVersion}
            onClose={() => setSettingsOpen(false)}
            config={config}
            themeMode={themeMode}
            appearance={appearance}
            hardware={hardware}
            onAppearanceChange={handleAppearanceChange}
            onReplaySplash={() => {
              setSettingsOpen(false);
              setSplashVisible(true);
              window.setTimeout(() => setSplashVisible(false), 1450);
            }}
            onSaved={(c) => {
              setConfig(c);
              void refreshCliAgents(true);
              showToast('设置已保存并生效');
            }}
          />
        </LazyBoundary>
      )}

      {/* Research Crystal Drawer */}
      {crystalDrawerOpen && (
        <LazyBoundary label="科研结晶区" compact>
          <CrystalDrawer
            open={crystalDrawerOpen}
            projectId={activeProjectId === 'all' ? 'default' : activeProjectId}
            seedContent={crystalSeedContent}
            initialQuery={crystalInitialQuery}
            initialCrystalId={crystalInitialId}
            onClose={() => {
              setCrystalDrawerOpen(false);
              setCrystalSeedContent('');
              setCrystalInitialQuery('');
              setCrystalInitialId(null);
            }}
            onInsert={async (text, crystal) => {
              if (view !== 'focused') {
                const switched = await switchWorkspace('focused');
                if (!switched) return false;
              }
              const mention = crystal ? `@[${crystal.title}](probelab://crystal/${crystal.id})` : text;
              setInputText((old) => (old ? `${old}\n${mention}` : mention));
              setCrystalDrawerOpen(false);
              setCrystalSeedContent('');
              setCrystalInitialQuery('');
              setCrystalInitialId(null);
              window.setTimeout(() => textareaRef.current?.focus(), 60);
              showToast('已将科研结晶插入对话输入框');
              return true;
            }}
          />
        </LazyBoundary>
      )}

      {/* Floating Toast with semantic severity — anchored below top bar to avoid blocking bottom-right action bars */}
      {toast && (
        <div
          role={toast.variant === 'error' ? 'alert' : 'status'}
          aria-live={toast.variant === 'error' ? 'assertive' : 'polite'}
          className={`dl-popover dl-pop-in fixed top-14 left-1/2 -translate-x-1/2 z-50 max-w-[calc(100vw-2rem)] rounded-xl border px-3.5 py-2 text-[13px] flex items-center gap-2 ${
            toast.variant === 'error'
              ? 'dl-status-err'
              : toast.variant === 'warning'
                ? 'dl-status-warn'
                : toast.variant === 'success'
                  ? 'dl-status-ok'
                  : ''
          }`}
        >
          <span
            className="h-1.5 w-1.5 rounded-full shrink-0"
            style={{
              backgroundColor:
                toast.variant === 'error'
                  ? 'var(--dl-status-err)'
                  : toast.variant === 'warning'
                    ? 'var(--dl-status-warn)'
                    : toast.variant === 'success'
                      ? 'var(--dl-status-ok)'
                      : 'var(--dl-accent)',
            }}
          />
          <span className="break-words">{toast.msg}</span>
          <button
            type="button"
            onClick={() => setToast(null)}
            aria-label="关闭提示"
            className="ml-1 rounded p-0.5 opacity-70 hover:opacity-100 shrink-0"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
    </div>
    </WorkspaceChromeProvider>
    </ErrorBoundary>
  );
}
