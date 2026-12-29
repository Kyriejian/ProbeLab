import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  Blocks,
  BookOpen,
  Clock,
  Compass,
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
  Sparkles,
  Sun,
  Target,
  Terminal,
  Webhook,
  X,
} from 'lucide-react';
import type { AppView, ConversationItem, WorkflowMode } from '../types';
import type { SettingsTab } from './SettingsModal';

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  conversations: ConversationItem[];
  workflowModes: WorkflowMode[];
  isDark?: boolean;
  sidebarMode?: 'research' | 'dispatch';
  onSelectConversation: (id: string) => void;
  onNewSession: (view?: AppView, modeId?: string) => void;
  onNavigate: (view: AppView) => void;
  onOpenWatch: () => void;
  onOpenReplication: () => void;
  onOpenSettings: (tab?: SettingsTab) => void;
  onToggleTheme?: () => void;
  onToggleSidebarMode?: () => void;
  onToggleSideChat?: () => void;
  supportsSchedule: boolean;
  supportsReplication: boolean;
}

interface PaletteEntry {
  key: string;
  section: '快捷功能' | '瞬时操作' | '科研工作流模式' | '会话记录';
  label: string;
  hint?: string;
  shortcut?: string;
  icon: React.ReactNode;
  run: () => void;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  open,
  onClose,
  conversations,
  workflowModes,
  isDark,
  sidebarMode,
  onSelectConversation,
  onNewSession,
  onNavigate,
  onOpenWatch,
  onOpenReplication,
  onOpenSettings,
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
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setRendered(true);
      setClosing(false);
      setQuery('');
      setActiveIdx(0);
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

  const entries = useMemo<PaletteEntry[]>(() => {
    const q = query.trim().toLowerCase();
    const list: PaletteEntry[] = [];

    const navActions: PaletteEntry[] = [
      {
        key: 'act:chat',
        section: '快捷功能',
        label: '返回研究对话',
        hint: '回到当前项目的对话与未提交草稿',
        icon: <MessageSquare className="h-4 w-4" />,
        run: () => onNavigate('focused'),
      },
      {
        key: 'act:new',
        section: '快捷功能',
        label: '新建科研会话',
        hint: '开启空白新会话（不带入旧草稿）',
        icon: <Plus className="h-4 w-4" />,
        run: () => onNewSession('focused', 'auto_pilot'),
      },
      {
        key: 'act:boards',
        section: '快捷功能',
        label: '科研看板 (Research Board)',
        hint: '多 Agent 并发任务看板：待办 / 进行中 / 审阅 / 完成',
        icon: <KanbanSquare className="h-4 w-4" />,
        run: () => onNavigate('boards'),
      },
      {
        key: 'act:missions',
        section: '快捷功能',
        label: '科研冲刺 (Missions & 独立盲审验收)',
        hint: '版本化验收契约、执行器推进与独立 --isolated 逐条打分',
        icon: <Target className="h-4 w-4" />,
        run: () => onNavigate('missions'),
      },
      {
        key: 'act:plans',
        section: '快捷功能',
        label: '方案编排 (Plan Weave & 行内批注)',
        hint: '逐行实验方案审阅批注、一键修订与文件落盘 DAG 门控',
        icon: <FileCheck2 className="h-4 w-4" />,
        run: () => onNavigate('plans'),
      },
      {
        key: 'act:projects',
        section: '快捷功能',
        label: '项目总控台 (Project Pipeline & 知识代谢)',
        hint: '6 阶段科研进度看板、投稿合规清单与持续知识代谢',
        icon: <FolderKanban className="h-4 w-4" />,
        run: () => onNavigate('projects'),
      },
      {
        key: 'act:brainstorm',
        section: '快捷功能',
        label: '头脑风暴 (Brainstorm Studio)',
        hint: '多维假说发散、多模型圆桌与审稿对抗 Elo',
        icon: <Lightbulb className="h-4 w-4" />,
        run: () => onNavigate('brainstorm'),
      },
      ...(supportsSchedule
        ? [
            {
              key: 'act:watch',
              section: '快捷功能' as const,
              label: '定时任务与后台文献监测',
              hint: '按计划持续监测公开文献与候选方向',
              icon: <Clock className="h-4 w-4" />,
              run: () => onOpenWatch(),
            },
          ]
        : []),
      {
        key: 'act:discovery',
        section: '快捷功能',
        label: '自主探索空间 (Auto-Discovery)',
        hint: '五智能体闭环与研究方向探索树',
        icon: <Compass className="h-4 w-4" />,
        run: () => onNavigate('auto_discovery'),
      },
      ...(supportsReplication
        ? [
            {
              key: 'act:replication',
              section: '快捷功能' as const,
              label: '全文阅读与实验复现实验室',
              hint: 'PDF/OCR 提取、PCA/相关系数复算与监督训练',
              icon: <FlaskConical className="h-4 w-4" />,
              run: () => onOpenReplication(),
            },
          ]
        : []),
      {
        key: 'act:paper',
        section: '快捷功能',
        label: '论文工坊 2.0 (Paper Studio)',
        hint: '数据图资产管理、视觉读图起草与审稿/BibTeX 核验',
        icon: <BookOpen className="h-4 w-4" />,
        run: () => onNavigate('paper'),
      },
      {
        key: 'act:images',
        section: '快捷功能',
        label: '科研绘图与离线 SVG 矢量化',
        hint: '学术机制图生成与免密钥本地光栅转矢量',
        icon: <ImageIcon className="h-4 w-4" />,
        run: () => onNavigate('images'),
      },
      {
        key: 'act:skills',
        section: '快捷功能',
        label: '技能中心 (Skills Lab)',
        hint: '管理与挂载本地 SKILL.md 科研技能包',
        icon: <Blocks className="h-4 w-4" />,
        run: () => onNavigate('skills'),
      },
    ];

    const quickToggles: PaletteEntry[] = [
      ...(onToggleTheme
        ? [
            {
              key: 'quick:theme',
              section: '瞬时操作' as const,
              label: isDark ? '切换为浅色外观模式' : '切换为深色外观模式',
              hint: '立即切换全局明暗配色',
              icon: isDark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />,
              run: () => onToggleTheme(),
            },
          ]
        : []),
      ...(onToggleSidebarMode
        ? [
            {
              key: 'quick:sidebar',
              section: '瞬时操作' as const,
              label: sidebarMode === 'dispatch' ? '侧边栏切回：科研目录' : '侧边栏切至：多 Agent 调度台',
              hint: '一键监控待审批 / 运行中 / 本机 CLI',
              shortcut: 'Ctrl+Shift+A',
              icon: <Radio className="h-4 w-4" />,
              run: () => onToggleSidebarMode(),
            },
          ]
        : []),
      ...(onToggleSideChat
        ? [
            {
              key: 'quick:sidechat',
              section: '瞬时操作' as const,
              label: '切换旁白研究抽屉 (Side Chat)',
              hint: '携带主线程上下文追问而不污染主对话',
              shortcut: 'Ctrl+Alt+S',
              icon: <MessageSquareDashed className="h-4 w-4" />,
              run: () => onToggleSideChat(),
            },
          ]
        : []),
      {
        key: 'quick:set-privacy',
        section: '瞬时操作',
        label: '设置 › 数据隐私护盾与脱敏演练',
        hint: '零训练头、纯本地隔离与敏感词脱敏',
        icon: <ShieldCheck className="h-4 w-4" />,
        run: () => onOpenSettings('privacy'),
      },
      {
        key: 'quick:set-cli',
        section: '瞬时操作',
        label: '设置 › 本机 CLI 智能体配置',
        hint: 'Claude Code / Codex / OpenCode / Pi 探测与密钥',
        icon: <Terminal className="h-4 w-4" />,
        run: () => onOpenSettings('cli'),
      },
      {
        key: 'quick:set-mcp',
        section: '瞬时操作',
        label: '设置 › MCP 工具服务管理器',
        hint: 'stdio / HTTP·SSE 工具发现与原生 Agent 注入',
        icon: <Server className="h-4 w-4" />,
        run: () => onOpenSettings('mcp'),
      },
      {
        key: 'quick:set-usage',
        section: '瞬时操作',
        label: '设置 › 轻量分流与 Token 用量仪表盘',
        hint: 'Tool Model 低成本分流与费用统计',
        icon: <Activity className="h-4 w-4" />,
        run: () => onOpenSettings('usage'),
      },
      {
        key: 'quick:set-secrets',
        section: '瞬时操作',
        label: '设置 › Secrets 只写凭据保险箱',
        hint: '本地加密凭据托管与防输出泄露',
        icon: <KeyRound className="h-4 w-4" />,
        run: () => onOpenSettings('secrets'),
      },
      {
        key: 'quick:set-hooks',
        section: '瞬时操作',
        label: '设置 › 生命周期 Hooks',
        hint: '任务与工具执行前后科研脚本及门控拦截',
        icon: <Webhook className="h-4 w-4" />,
        run: () => onOpenSettings('hooks'),
      },
      {
        key: 'quick:set-appearance',
        section: '瞬时操作',
        label: '设置 › 外观配色与主模型',
        hint: '自定义主题色、字号与双轨 API',
        shortcut: 'Ctrl+,',
        icon: <Settings className="h-4 w-4" />,
        run: () => onOpenSettings('appearance'),
      },
      {
        key: 'quick:set-shortcuts',
        section: '瞬时操作',
        label: '设置 › 快捷键总览',
        hint: '查看全部单手效率快捷键',
        icon: <Keyboard className="h-4 w-4" />,
        run: () => onOpenSettings('shortcuts'),
      },
    ];

    const match = (s: string) => !q || s.toLowerCase().includes(q);
    for (const a of navActions) {
      if (match(`${a.label} ${a.hint || ''}`)) list.push(a);
    }
    for (const t of quickToggles) {
      if (match(`${t.label} ${t.hint || ''}`)) list.push(t);
    }
    if (q) {
      for (const m of workflowModes) {
        if (match(`${m.name} ${m.label_zh} ${m.heading}`)) {
          list.push({
            key: `mode:${m.id}`,
            section: '科研工作流模式',
            label: `${m.label_zh} (${m.name})`,
            hint: m.heading,
            icon: <Sparkles className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />,
            run: () => onNewSession('focused', m.id),
          });
        }
      }
    }
    const convs = q
      ? conversations.filter((c) => `${c.title} ${c.workflow_mode}`.toLowerCase().includes(q)).slice(0, 14)
      : conversations.slice(0, 8);
    for (const c of convs) {
      list.push({
        key: `conv:${c.id}`,
        section: '会话记录',
        label: c.title,
        hint: c.metadata?.isolated ? '盲审隔离' : c.metadata?.is_lead ? '统帅线程' : c.workflow_mode,
        icon: <FileText className="h-4 w-4" />,
        run: () => onSelectConversation(c.id),
      });
    }
    return list;
  }, [
    query,
    workflowModes,
    conversations,
    isDark,
    sidebarMode,
    supportsSchedule,
    supportsReplication,
    onNewSession,
    onNavigate,
    onOpenWatch,
    onOpenReplication,
    onOpenSettings,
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

  const sections: PaletteEntry['section'][] = ['快捷功能', '瞬时操作', '科研工作流模式', '会话记录'];

  return (
    <div
      className={`fixed inset-0 z-50 flex items-start justify-center pt-[11vh] px-4 bg-black/32 backdrop-blur-[5px] ${
        closing ? 'dl-overlay-out' : 'dl-overlay-in'
      }`}
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="全局搜索与快捷跳转"
        onClick={(e) => e.stopPropagation()}
        className={`dl-popover w-full max-w-[600px] rounded-[22px] overflow-hidden ${
          closing ? 'dl-sheet-out' : 'dl-sheet-in'
        }`}
      >
        <div
          className="flex items-center gap-3 px-4 py-3.5 border-b"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <Search className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索会话、科研看板、切换主题、或直接跳到设置项…"
            className="flex-1 bg-transparent text-[15px] outline-none"
            style={{ color: 'var(--dl-text)' }}
          />
          {query ? (
            <button
              type="button"
              onClick={() => setQuery('')}
              className="p-1 rounded-md hover:opacity-80"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <X className="h-4 w-4" />
            </button>
          ) : (
            <kbd
              className="px-2 py-0.5 text-[11.5px] rounded-md border font-mono"
              style={{
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text-muted)',
                background: 'var(--dl-subtle)',
              }}
            >
              ESC
            </kbd>
          )}
        </div>

        <div className="max-h-[58vh] overflow-y-auto p-2 space-y-2.5">
          {entries.length === 0 ? (
            <div className="py-10 text-center text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              没有匹配到相关会话或命令
            </div>
          ) : (
            sections.map((sec) => {
              const group = entries
                .map((item, idx) => ({ item, idx }))
                .filter(({ item }) => item.section === sec);
              if (!group.length) return null;
              return (
                <div key={sec}>
                  <div className="px-3 py-1 text-[11.5px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                    {sec}
                  </div>
                  <div className="space-y-0.5">
                    {group.map(({ item, idx }) => {
                      const active = idx === activeIdx;
                      return (
                        <button
                          key={item.key}
                          type="button"
                          onMouseEnter={() => setActiveIdx(idx)}
                          onClick={() => {
                            onClose();
                            item.run();
                          }}
                          className="w-full flex items-center justify-between gap-3 px-3 py-2 rounded-xl text-left transition"
                          style={{
                            backgroundColor: active ? 'var(--dl-hover)' : 'transparent',
                          }}
                        >
                          <div className="flex items-center gap-2.5 min-w-0">
                            <span style={{ color: active ? 'var(--dl-accent)' : 'var(--dl-text-secondary)' }}>
                              {item.icon}
                            </span>
                            <span className="text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                              {item.label}
                            </span>
                          </div>
                          <div className="flex items-center gap-2 shrink-0 max-w-[46%]">
                            {item.hint && (
                              <span
                                className="text-[12px] truncate hidden sm:inline"
                                style={{ color: 'var(--dl-text-muted)' }}
                              >
                                {item.hint}
                              </span>
                            )}
                            {item.shortcut && (
                              <kbd
                                className="px-1.5 py-0.5 rounded border font-mono text-[10.5px] shrink-0"
                                style={{
                                  borderColor: 'var(--dl-border)',
                                  backgroundColor: 'var(--dl-subtle)',
                                  color: 'var(--dl-text-muted)',
                                }}
                              >
                                {item.shortcut}
                              </kbd>
                            )}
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
          className="px-4 py-2 border-t flex items-center justify-between text-[11.5px]"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)', color: 'var(--dl-text-muted)' }}
        >
          <span>↑↓ 选择 · Enter 执行 · Esc 关闭</span>
          <span>ProbeLab × Alma Harness</span>
        </div>
      </div>
    </div>
  );
};
