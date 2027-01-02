import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  Blocks,
  BookMarked,
  BookOpen,
  Clock,
  Compass,
  Diamond,
  FileCheck2,
  FileText,
  FlaskConical,
  FolderKanban,
  Image as ImageIcon,
  KanbanSquare,
  KeyRound,
  Keyboard,
  Lightbulb,
  MessageSquare,
  MessageSquareDashed,
  Moon,
  Plus,
  Radio,
  Search,
  Server,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  Target,
  Terminal,
  Webhook,
  X,
} from 'lucide-react';
import { apiCrystals } from '../apiCrystals';
import type { ResearchCrystal } from '../types/r7Crystals';
import type {
  AppView,
  ConversationItem,
  LibraryPaper,
  ResearchHypothesis,
  WorkflowMode,
} from '../types';
import { CANONICAL_WORKFLOW_MODES, canonicalModeLabel } from '../workflowModes';
import type { SettingsTab } from './SettingsModal';
import { EmptyState } from './ui';

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  conversations: ConversationItem[];
  workflowModes: WorkflowMode[];
  projectId?: string;
  labsEnabled?: boolean;
  isDark?: boolean;
  sidebarMode?: 'research' | 'dispatch';
  onSelectConversation: (id: string) => void;
  onNewSession: (view?: AppView, modeId?: string) => void;
  onNavigate: (view: AppView) => void;
  onOpenWatch: () => void;
  onOpenReplication: () => void;
  onOpenSettings: (tab?: SettingsTab) => void;
  onOpenCrystals?: (query?: string, crystalId?: string) => void;
  onSelectPaper?: (paperId: string) => void;
  onSelectHypothesis?: (hypothesisId: string) => void;
  onToggleTheme?: () => void;
  onToggleSidebarMode?: () => void;
  onToggleSideChat?: () => void;
  supportsSchedule: boolean;
  supportsReplication: boolean;
}

type SourceTag = '工作台' | '会话' | '文献' | '假说' | '结晶' | '设置';

interface PaletteEntry {
  key: string;
  section: '快捷功能' | '科研工坊' | '瞬时操作' | '科研工作流模式' | '结晶区' | '文献库' | '假说' | '会话记录';
  sourceBadge: SourceTag;
  label: string;
  hint?: string;
  keywords?: string;
  shortcut?: string;
  icon: React.ReactNode;
  run: () => void;
}

const PALETTE_SECTIONS: PaletteEntry['section'][] = [
  '结晶区',
  '文献库',
  '假说',
  '快捷功能',
  '科研工坊',
  '瞬时操作',
  '科研工作流模式',
  '会话记录',
];

const renderShortcut = (shortcut: string) => (
  <kbd className="dl-kbd shrink-0">{shortcut}</kbd>
);

const BADGE_STYLE: Record<SourceTag, React.CSSProperties> = {
  工作台: { backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-muted)' },
  会话: { backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' },
  文献: {
    backgroundColor: 'var(--dl-status-info-bg)',
    color: 'var(--dl-status-info)',
    border: '1px solid var(--dl-status-info-border)',
  },
  假说: {
    backgroundColor: 'var(--dl-status-warn-bg)',
    color: 'var(--dl-status-warn)',
    border: '1px solid var(--dl-status-warn-border)',
  },
  结晶: {
    backgroundColor: 'var(--dl-status-ok-bg)',
    color: 'var(--dl-status-ok)',
    border: '1px solid var(--dl-status-ok-border)',
  },
  设置: { backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' },
};

async function fetchQuietJson<T>(url: string, signal: AbortSignal): Promise<T | null> {
  try {
    const res = await fetch(url, { signal });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  open,
  onClose,
  conversations,
  workflowModes,
  projectId,
  labsEnabled = false,
  isDark,
  sidebarMode,
  onSelectConversation,
  onNewSession,
  onNavigate,
  onOpenWatch,
  onOpenReplication,
  onOpenSettings,
  onOpenCrystals,
  onSelectPaper,
  onSelectHypothesis,
  onToggleTheme,
  onToggleSidebarMode,
  onToggleSideChat,
  supportsSchedule,
  supportsReplication,
}) => {
  const [query, setQuery] = useState('');
  const [activeIdx, setActiveIdx] = useState(0);
  const [rendered, setRendered] = useState(open);
  const [closing, setClosing] = useState(false);

  // Live cross-object search state (silent fallback on offline / 404).
  const [crystalHits, setCrystalHits] = useState<ResearchCrystal[]>([]);
  const [paperHits, setPaperHits] = useState<LibraryPaper[]>([]);
  const [hypothesisHits, setHypothesisHits] = useState<ResearchHypothesis[]>([]);
  const papersCacheRef = useRef<{ projectId: string; items: LibraryPaper[] } | null>(null);
  const hypCacheRef = useRef<{ projectId: string; items: ResearchHypothesis[] } | null>(null);

  const inputRef = useRef<HTMLInputElement>(null);
  const itemRefs = useRef<Map<number, HTMLButtonElement>>(new Map());

  const resolvedProjectId = useMemo(() => {
    if (projectId && projectId.trim()) return projectId.trim();
    const convWithProject = conversations.find((c) => c.project_id && c.project_id.trim());
    return convWithProject?.project_id?.trim() || 'default';
  }, [projectId, conversations]);

  useEffect(() => {
    if (open) {
      setRendered(true);
      setClosing(false);
      setQuery('');
      setActiveIdx(0);
      setCrystalHits([]);
      setPaperHits([]);
      setHypothesisHits([]);
      papersCacheRef.current = null;
      hypCacheRef.current = null;
      window.setTimeout(() => inputRef.current?.focus(), 24);
    } else if (rendered) {
      setClosing(true);
      const t = window.setTimeout(() => {
        setRendered(false);
        setClosing(false);
      }, 155);
      return () => window.clearTimeout(t);
    }
  }, [open, rendered]);

  // Parallel debounced cross-object lookup only when user types a query.
  useEffect(() => {
    if (!open) return;
    const trimmed = query.trim();
    if (!trimmed) {
      setCrystalHits([]);
      setPaperHits([]);
      setHypothesisHits([]);
      return;
    }

    const controller = new AbortController();
    const lowerQ = trimmed.toLowerCase();

    const timer = window.setTimeout(() => {
      const crystalTask = apiCrystals
        .list(
          {
            project_id: resolvedProjectId,
            q: trimmed,
            include_global: true,
            limit: 6,
          },
          controller.signal,
        )
        .then((res) => {
          if (!controller.signal.aborted) {
            setCrystalHits(Array.isArray(res.crystals) ? res.crystals.slice(0, 6) : []);
          }
        })
        .catch(() => {
          if (!controller.signal.aborted) setCrystalHits([]);
        });

      const papersTask = (async () => {
        let items: LibraryPaper[];
        if (papersCacheRef.current?.projectId === resolvedProjectId) {
          items = papersCacheRef.current.items;
        } else {
          const data = await fetchQuietJson<{ papers?: LibraryPaper[] }>(
            `/api/projects/${encodeURIComponent(resolvedProjectId)}/library/papers`,
            controller.signal,
          );
          items = Array.isArray(data?.papers) ? data.papers : [];
          if (!controller.signal.aborted) {
            papersCacheRef.current = { projectId: resolvedProjectId, items };
          }
        }
        if (controller.signal.aborted) return;
        const matched = items
          .filter((p) => {
            const authorsText = Array.isArray(p.authors) ? p.authors.join(' ') : p.authors || '';
            const hay = `${p.title || ''} ${p.doi || ''} ${p.venue || p.journal || ''} ${p.year || ''} ${authorsText}`.toLowerCase();
            return hay.includes(lowerQ);
          })
          .slice(0, 5);
        setPaperHits(matched);
      })();

      const hypTask = (async () => {
        let items: ResearchHypothesis[];
        if (hypCacheRef.current?.projectId === resolvedProjectId) {
          items = hypCacheRef.current.items;
        } else {
          const data = await fetchQuietJson<{ hypotheses?: ResearchHypothesis[] }>(
            `/api/projects/${encodeURIComponent(resolvedProjectId)}/library/hypotheses`,
            controller.signal,
          );
          items = Array.isArray(data?.hypotheses) ? data.hypotheses : [];
          if (!controller.signal.aborted) {
            hypCacheRef.current = { projectId: resolvedProjectId, items };
          }
        }
        if (controller.signal.aborted) return;
        const matched = items
          .filter((h) => {
            const hay = `${h.title || ''} ${h.hypothesis_statement || ''} ${h.mechanism_rationale || ''} ${h.gap_summary || ''} ${h.status || ''}`.toLowerCase();
            return hay.includes(lowerQ);
          })
          .slice(0, 4);
        setHypothesisHits(matched);
      })();

      void Promise.allSettled([crystalTask, papersTask, hypTask]);
    }, 180);

    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [open, query, resolvedProjectId]);

  const entries = useMemo<PaletteEntry[]>(() => {
    const q = query.trim().toLowerCase();
    const list: PaletteEntry[] = [];

    const openCrystals = (crystalQuery?: string, crystalId?: string) => {
      if (onOpenCrystals) {
        onOpenCrystals(crystalQuery, crystalId);
        return;
      }
      window.dispatchEvent(
        new CustomEvent('probelab:open-crystals', {
          detail: {
            projectId: resolvedProjectId,
            q: crystalQuery || '',
            crystalId,
          },
        }),
      );
    };

    const navActions: PaletteEntry[] = [
      {
        key: 'act:chat',
        section: '快捷功能',
        sourceBadge: '工作台',
        label: '返回研究对话',
        hint: '当前对话',
        keywords: 'chat conversation 草稿 项目',
        icon: <MessageSquare className="h-3.5 w-3.5" />,
        run: () => onNavigate('focused'),
      },
      {
        key: 'act:new',
        section: '快捷功能',
        sourceBadge: '工作台',
        label: '新建科研会话',
        hint: '空白会话',
        keywords: 'new session chat 新建',
        icon: <Plus className="h-3.5 w-3.5" />,
        run: () => onNewSession('focused', 'auto'),
      },
      {
        key: 'act:crystals',
        section: '快捷功能',
        sourceBadge: '结晶',
        label: '结晶区（审阅与自动召回）',
        hint: '已核验记忆',
        keywords: 'crystal memory 结晶 记忆 审阅 召回 结论 避坑',
        icon: <Diamond className="h-3.5 w-3.5" />,
        run: () => openCrystals(''),
      },
      {
        key: 'act:library',
        section: '快捷功能',
        sourceBadge: '工作台',
        label: '文献库',
        hint: '自动建库 · 原文溯源',
        keywords: 'library literature papers pdf zotero bibtex 文献库 原文 溯源',
        icon: <BookMarked className="h-3.5 w-3.5" />,
        run: () => onNavigate('library'),
      },
      ...(supportsReplication
        ? [
            {
              key: 'act:replication',
              section: '快捷功能' as const,
              sourceBadge: '工作台' as const,
              label: '文献复现',
              hint: '复现核验',
              keywords: 'replication reproduce 复现 复算 文献',
              icon: <FlaskConical className="h-3.5 w-3.5" />,
              run: () => onNavigate('replication'),
            },
          ]
        : []),
      {
        key: 'studio:paper',
        section: '快捷功能',
        sourceBadge: '工作台',
        label: '论文工坊',
        hint: '起草审稿',
        keywords: 'paper bibtex writing 论文 审稿 工坊',
        icon: <BookOpen className="h-3.5 w-3.5" />,
        run: () => onNavigate('paper'),
      },
      {
        key: 'act:projects',
        section: '快捷功能',
        sourceBadge: '工作台',
        label: '项目证据',
        hint: '证据与知识',
        keywords: 'project hub evidence 项目 证据 知识 阶段 投稿',
        icon: <FolderKanban className="h-3.5 w-3.5" />,
        run: () => onNavigate('projects'),
      },
      ...(supportsReplication
        ? [
            {
              key: 'act:replication-lab',
              section: '快捷功能' as const,
              sourceBadge: '工作台' as const,
              label: '全文阅读与实验复现',
              hint: 'PDF 复算',
              keywords: 'replication lab pdf ocr pca 复现 复算 全文',
              icon: <FlaskConical className="h-3.5 w-3.5" />,
              run: () => onOpenReplication(),
            },
          ]
        : []),
      ...(labsEnabled
        ? [
            {
              key: 'studio:plans',
              section: '科研工坊' as const,
              sourceBadge: '工作台' as const,
              label: '方案编排',
              hint: '审阅批注',
              keywords: 'plan dag 方案 编排 修订 工坊',
              icon: <FileCheck2 className="h-3.5 w-3.5" />,
              run: () => onNavigate('plans'),
            },
            {
              key: 'studio:boards',
              section: '科研工坊' as const,
              sourceBadge: '工作台' as const,
              label: '科研看板',
              hint: '任务流转',
              keywords: 'board kanban multi agent 看板 待办 工坊',
              icon: <KanbanSquare className="h-3.5 w-3.5" />,
              run: () => onNavigate('boards'),
            },
            {
              key: 'studio:missions',
              section: '科研工坊' as const,
              sourceBadge: '工作台' as const,
              label: '科研冲刺',
              hint: '契约验收',
              keywords: 'mission sprint isolated 冲刺 验收 工坊',
              icon: <Target className="h-3.5 w-3.5" />,
              run: () => onNavigate('missions'),
            },
            {
              key: 'studio:brainstorm',
              section: '科研工坊' as const,
              sourceBadge: '工作台' as const,
              label: '头脑风暴',
              hint: '圆桌发散',
              keywords: 'brainstorm hypothesis 假说 圆桌 工坊',
              icon: <Lightbulb className="h-3.5 w-3.5" />,
              run: () => onNavigate('brainstorm'),
            },
            {
              key: 'studio:images',
              section: '科研工坊' as const,
              sourceBadge: '工作台' as const,
              label: '科研绘图与离线 SVG',
              hint: '机制图',
              keywords: 'image svg vector 绘图 矢量 工坊',
              icon: <ImageIcon className="h-3.5 w-3.5" />,
              run: () => onNavigate('images'),
            },
            {
              key: 'studio:skills',
              section: '科研工坊' as const,
              sourceBadge: '工作台' as const,
              label: '技能中心',
              hint: 'SKILL.md',
              keywords: 'skills 技能 挂载 工坊',
              icon: <Blocks className="h-3.5 w-3.5" />,
              run: () => onNavigate('skills'),
            },
            {
              key: 'studio:discovery',
              section: '科研工坊' as const,
              sourceBadge: '工作台' as const,
              label: '自主探索',
              hint: '方向探索',
              keywords: 'discovery explore tree 探索 工坊',
              icon: <Compass className="h-3.5 w-3.5" />,
              run: () => onNavigate('auto_discovery'),
            },
            ...(supportsSchedule
              ? [
                  {
                    key: 'studio:watch',
                    section: '科研工坊' as const,
                    sourceBadge: '工作台' as const,
                    label: '定时任务与文献监测',
                    hint: '后台监测',
                    keywords: 'schedule watch cron 定时 文献 工坊',
                    icon: <Clock className="h-3.5 w-3.5" />,
                    run: () => onOpenWatch(),
                  },
                ]
              : []),
          ]
        : []),
    ];

    const quickToggles: PaletteEntry[] = [
      ...(onToggleTheme
        ? [
            {
              key: 'quick:theme',
              section: '瞬时操作' as const,
              sourceBadge: '设置' as const,
              label: isDark ? '切换为浅色外观模式' : '切换为深色外观模式',
              hint: '明暗切换',
              keywords: 'theme dark light 主题 浅色 深色',
              icon: isDark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />,
              run: () => onToggleTheme(),
            },
          ]
        : []),
      ...(onToggleSidebarMode && labsEnabled
        ? [
            {
              key: 'quick:sidebar',
              section: '瞬时操作' as const,
              sourceBadge: '工作台' as const,
              label: sidebarMode === 'dispatch' ? '侧边栏切回：科研目录' : '侧边栏切至：多 Agent 调度台',
              hint: '调度台',
              keywords: 'sidebar dispatch 调度 侧边栏',
              shortcut: 'Ctrl+Shift+A',
              icon: <Radio className="h-3.5 w-3.5" />,
              run: () => onToggleSidebarMode(),
            },
          ]
        : []),
      ...(onToggleSideChat
        ? [
            {
              key: 'quick:sidechat',
              section: '瞬时操作' as const,
              sourceBadge: '工作台' as const,
              label: '切换旁白追问抽屉',
              hint: '旁白问答',
              keywords: 'sidechat 旁白 追问',
              shortcut: 'Ctrl+Alt+S',
              icon: <MessageSquareDashed className="h-3.5 w-3.5" />,
              run: () => onToggleSideChat(),
            },
          ]
        : []),
      {
        key: 'quick:set-chat',
        section: '瞬时操作',
        sourceBadge: '设置',
        label: '设置 › 模型配置',
        hint: '主对话模型',
        keywords: 'model api key openai anthropic ollama 模型 配置 接口',
        icon: <Settings className="h-3.5 w-3.5" />,
        run: () => onOpenSettings('chat'),
      },
      {
        key: 'quick:set-privacy',
        section: '瞬时操作',
        sourceBadge: '设置',
        label: '设置 › 密钥与隐私护盾',
        hint: '脱敏演练',
        keywords: 'privacy shield 隐私 脱敏',
        icon: <ShieldCheck className="h-3.5 w-3.5" />,
        run: () => onOpenSettings('privacy'),
      },
      {
        key: 'quick:set-cli',
        section: '瞬时操作',
        sourceBadge: '设置',
        label: '设置 › 本机 CLI 智能体',
        hint: 'CLI 探测',
        keywords: 'cli claude codex opencode pi',
        icon: <Terminal className="h-3.5 w-3.5" />,
        run: () => onOpenSettings('cli'),
      },
      ...(labsEnabled
        ? [
            {
              key: 'quick:set-mcp',
              section: '瞬时操作' as const,
              sourceBadge: '设置' as const,
              label: '设置 › MCP 工具服务',
              hint: '工具接入',
              keywords: 'mcp stdio sse jsonrpc',
              icon: <Server className="h-3.5 w-3.5" />,
              run: () => onOpenSettings('mcp'),
            },
            {
              key: 'quick:set-usage',
              section: '瞬时操作' as const,
              sourceBadge: '设置' as const,
              label: '设置 › 分流与 Token 用量',
              hint: '用量统计',
              keywords: 'usage token cost 费用 用量 分流',
              icon: <Activity className="h-3.5 w-3.5" />,
              run: () => onOpenSettings('usage'),
            },
            {
              key: 'quick:set-secrets',
              section: '瞬时操作' as const,
              sourceBadge: '设置' as const,
              label: '设置 › 凭据保险箱',
              hint: '只写凭据',
              keywords: 'secret vault 保险箱 密钥',
              icon: <KeyRound className="h-3.5 w-3.5" />,
              run: () => onOpenSettings('secrets'),
            },
            {
              key: 'quick:set-hooks',
              section: '瞬时操作' as const,
              sourceBadge: '设置' as const,
              label: '设置 › 生命周期 Hooks',
              hint: '脚本门控',
              keywords: 'hooks lifecycle 钩子 拦截',
              icon: <Webhook className="h-3.5 w-3.5" />,
              run: () => onOpenSettings('hooks'),
            },
          ]
        : []),
      {
        key: 'quick:set-appearance',
        section: '瞬时操作',
        sourceBadge: '设置',
        label: '设置 › 外观与配色',
        hint: '主题外观',
        keywords: 'appearance theme warm paper 外观 配色 暖纸 纯白 深曜',
        shortcut: 'Ctrl+,',
        icon: <Settings className="h-3.5 w-3.5" />,
        run: () => onOpenSettings('appearance'),
      },
      {
        key: 'quick:set-shortcuts',
        section: '瞬时操作',
        sourceBadge: '设置',
        label: '设置 › 快捷键总览',
        hint: '键盘映射',
        keywords: 'shortcuts hotkey 快捷键',
        icon: <Keyboard className="h-3.5 w-3.5" />,
        run: () => onOpenSettings('shortcuts'),
      },
    ];

    const match = (s: string) => !q || s.toLowerCase().includes(q);
    for (const a of navActions) {
      if (match(`${a.label} ${a.hint || ''} ${a.keywords || ''}`)) list.push(a);
    }
    for (const t of quickToggles) {
      if (match(`${t.label} ${t.hint || ''} ${t.keywords || ''}`)) list.push(t);
    }

    if (q) {
      for (const c of crystalHits) {
        const originLabel = c.source_kind === 'literature_quote' ? '文献摘录' : '内部结晶';
        list.push({
          key: `cry:${c.id}`,
          section: '结晶区',
          sourceBadge: '结晶',
          label: c.title,
          hint: `${c.status === 'verified' ? '已核验' : c.status === 'superseded' ? '已过时' : '待审'} · ${originLabel}`,
          icon: <Diamond className="h-3.5 w-3.5" />,
          run: () => openCrystals(query.trim(), c.id),
        });
      }

      for (const p of paperHits) {
        const yearVenue = [p.year, p.venue].filter(Boolean).join(' · ');
        list.push({
          key: `paper:${p.id}`,
          section: '文献库',
          sourceBadge: '文献',
          label: p.title,
          hint: yearVenue || p.doi || '文献记录',
          icon: <BookMarked className="h-3.5 w-3.5" />,
          run: () => {
            if (onSelectPaper) {
              onSelectPaper(p.id);
              return;
            }
            onNavigate('library');
            window.dispatchEvent(
              new CustomEvent('probelab:focus-paper', {
                detail: { projectId: resolvedProjectId, paperId: p.id, q: query.trim() },
              }),
            );
          },
        });
      }

      for (const h of hypothesisHits) {
        list.push({
          key: `hyp:${h.id}`,
          section: '假说',
          sourceBadge: '假说',
          label: h.title || (h.hypothesis_statement || '').slice(0, 60) || '科研假说',
          hint: h.status || '科研假说',
          icon: <Lightbulb className="h-3.5 w-3.5" />,
          run: () => {
            if (onSelectHypothesis) {
              onSelectHypothesis(h.id);
              return;
            }
            onNavigate('library');
            window.dispatchEvent(
              new CustomEvent('probelab:focus-hypothesis', {
                detail: { projectId: resolvedProjectId, hypothesisId: h.id },
              }),
            );
          },
        });
      }

      for (const m of CANONICAL_WORKFLOW_MODES) {
        if (match(`${m.name} ${m.label} ${m.description}`)) {
          list.push({
            key: `mode:${m.id}`,
            section: '科研工作流模式',
            sourceBadge: '工作台',
            label: `${m.label} (${m.name})`,
            hint: m.name,
            icon: <SlidersHorizontal className="h-3.5 w-3.5" />,
            run: () => onNewSession('focused', m.id),
          });
        }
      }
    }

    const convs = q
      ? conversations
          .filter((c) => `${c.title} ${c.workflow_mode} ${canonicalModeLabel(c.workflow_mode)}`.toLowerCase().includes(q))
          .slice(0, 14)
      : conversations.slice(0, 8);
    for (const c of convs) {
      list.push({
        key: `conv:${c.id}`,
        section: '会话记录',
        sourceBadge: '会话',
        label: c.title,
        hint: c.metadata?.isolated
          ? '盲审隔离'
          : c.metadata?.is_lead
            ? '主从线程'
            : canonicalModeLabel(c.workflow_mode),
        icon: <FileText className="h-3.5 w-3.5" />,
        run: () => onSelectConversation(c.id),
      });
    }
    const sectionOrder = new Map<PaletteEntry['section'], number>(
      PALETTE_SECTIONS.map((sec, idx) => [sec, idx]),
    );
    list.sort((a, b) => (sectionOrder.get(a.section) ?? 99) - (sectionOrder.get(b.section) ?? 99));
    return list;
  }, [
    query,
    workflowModes,
    labsEnabled,
    conversations,
    crystalHits,
    paperHits,
    hypothesisHits,
    resolvedProjectId,
    isDark,
    sidebarMode,
    supportsSchedule,
    supportsReplication,
    onNewSession,
    onNavigate,
    onOpenWatch,
    onOpenReplication,
    onOpenSettings,
    onOpenCrystals,
    onSelectPaper,
    onSelectHypothesis,
    onToggleTheme,
    onToggleSidebarMode,
    onToggleSideChat,
    onSelectConversation,
  ]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    if (activeIdx >= entries.length && entries.length > 0) {
      setActiveIdx(0);
    }
  }, [entries.length, activeIdx, open]);

  useEffect(() => {
    if (!open) return;
    const node = itemRefs.current.get(activeIdx);
    node?.scrollIntoView({ block: 'nearest' });
  }, [activeIdx, open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActiveIdx((i) => (entries.length ? (i + 1) % entries.length : 0));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActiveIdx((i) => (entries.length ? (i - 1 + entries.length) % entries.length : 0));
      } else if (e.key === 'Enter' && entries[activeIdx]) {
        e.preventDefault();
        const item = entries[activeIdx];
        onClose();
        item.run();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose, entries, activeIdx]);

  if (!rendered) return null;

  const sections = PALETTE_SECTIONS;

  return (
    <div
      className={`fixed inset-0 z-50 flex items-start justify-center pt-[11vh] px-4 bg-black/40 ${
        closing ? 'dl-overlay-out' : 'dl-overlay-in'
      }`}
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="全局搜索与快捷跳转"
        onClick={(e) => e.stopPropagation()}
        className={`dl-popover w-full max-w-[660px] rounded-[13px] overflow-hidden ${
          closing ? 'dl-sheet-out' : 'dl-sheet-in'
        }`}
      >
        <div
          className="flex items-center gap-2.5 h-[46px] px-3.5 border-b"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <Search className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索会话、文献、假说、结晶或设置…"
            aria-label="搜索命令与会话"
            className="dl-input-bare flex-1 min-w-0 bg-transparent text-[14px] outline-none"
            style={{ color: 'var(--dl-text)' }}
          />
          {query ? (
            <button
              type="button"
              aria-label="清空搜索"
              onClick={() => setQuery('')}
              className="p-1 rounded-md hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          ) : (
            <kbd className="dl-kbd">ESC</kbd>
          )}
        </div>

        <div className="max-h-[min(472px,62vh)] overflow-y-auto px-1.5 pt-1.5 pb-2 scroll-pb-2 space-y-2">
          {entries.length === 0 ? (
            <EmptyState
              compact
              title="没有匹配的结果"
              description="尝试搜索视图名称、文献标题、结晶关键词、设置项或会话标题。"
            />
          ) : (
            sections.map((sec) => {
              const group = entries
                .map((item, idx) => ({ item, idx }))
                .filter(({ item }) => item.section === sec);
              if (!group.length) return null;
              const isConv = sec === '会话记录' || sec === '文献库' || sec === '结晶区' || sec === '假说';
              return (
                <div key={sec}>
                  <div
                    className="px-2.5 py-1 text-[11.5px] font-medium flex items-center justify-between"
                    style={{ color: 'var(--dl-text-muted)' }}
                  >
                    <span>{sec}</span>
                    {query.trim() && (sec === '结晶区' || sec === '文献库' || sec === '假说') && (
                      <span className="dl-tabular">{group.length}</span>
                    )}
                  </div>
                  <div className="space-y-px">
                    {group.map(({ item, idx }) => {
                      const active = idx === activeIdx;
                      return (
                        <button
                          key={item.key}
                          ref={(el) => {
                            if (el) itemRefs.current.set(idx, el);
                            else itemRefs.current.delete(idx);
                          }}
                          type="button"
                          onMouseEnter={() => setActiveIdx(idx)}
                          onClick={() => {
                            onClose();
                            item.run();
                          }}
                          className={`w-full flex items-center justify-between gap-3 px-2.5 rounded-md text-left dl-interactive ${
                            isConv ? 'h-[36px]' : 'h-[31px]'
                          }`}
                          style={{
                            backgroundColor: active ? 'var(--dl-sel)' : 'transparent',
                          }}
                        >
                          <div className="flex items-center gap-2 min-w-0 flex-1">
                            <span
                              className="shrink-0 flex items-center"
                              style={{ color: active ? 'var(--dl-text)' : 'var(--dl-text-muted)' }}
                            >
                              {item.icon}
                            </span>
                            <span
                              className="text-[13px] font-medium truncate"
                              style={{ color: 'var(--dl-text)' }}
                            >
                              {item.label}
                            </span>
                            <span
                              className="shrink-0 rounded px-1.5 py-px text-[11.5px] leading-[1.35]"
                              style={BADGE_STYLE[item.sourceBadge]}
                            >
                              {item.sourceBadge}
                            </span>
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            {item.hint && (
                              <span
                                className="text-[11.5px] whitespace-nowrap hidden sm:inline max-w-[180px] truncate"
                                style={{ color: 'var(--dl-text-muted)' }}
                              >
                                {item.hint}
                              </span>
                            )}
                            {item.shortcut && renderShortcut(item.shortcut)}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div
          className="px-3.5 py-2 border-t flex items-center justify-between text-[11.5px]"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)', color: 'var(--dl-text-muted)' }}
        >
          <span className="inline-flex items-center gap-1.5">
            <kbd className="dl-kbd">↑↓</kbd>
            <span>选择</span>
            <kbd className="dl-kbd">Enter</kbd>
            <span>执行</span>
            <kbd className="dl-kbd">Esc</kbd>
            <span>关闭</span>
          </span>
          <span>跨对象检索 · 工作台 / 文献 / 结晶 / 设置</span>
        </div>
      </div>
    </div>
  );
};
