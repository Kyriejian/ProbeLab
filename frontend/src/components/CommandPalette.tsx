import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Blocks,
  BookOpen,
  Clock,
  Compass,
  FileText,
  FlaskConical,
  FolderKanban,
  Image as ImageIcon,
  Lightbulb,
  Plus,
  Search,
  Settings,
  Sparkles,
  X,
} from 'lucide-react';
import type { AppView, ConversationItem, WorkflowMode } from '../types';

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  conversations: ConversationItem[];
  workflowModes: WorkflowMode[];
  onSelectConversation: (id: string) => void;
  onNewSession: (view?: AppView, modeId?: string) => void;
  onNavigate: (view: AppView) => void;
  onOpenWatch: () => void;
  onOpenReplication: () => void;
  onOpenSettings: () => void;
  supportsSchedule: boolean;
  supportsReplication: boolean;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  open,
  onClose,
  conversations,
  workflowModes,
  onSelectConversation,
  onNewSession,
  onNavigate,
  onOpenWatch,
  onOpenReplication,
  onOpenSettings,
  supportsSchedule,
  supportsReplication,
}) => {
  const [query, setQuery] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setQuery('');
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const actions = useMemo(() => {
    const list = [
      {
        id: 'new',
        label: '新建科研会话',
        hint: '回到极简主场开始新对话',
        icon: <Plus className="h-4 w-4" />,
        run: () => onNewSession('focused', 'auto_pilot'),
      },
      {
        id: 'projects',
        label: '项目总控台 (Project Pipeline & 知识代谢)',
        hint: '6 阶段科研进度看板、投稿合规清单与跨会话持续知识代谢',
        icon: <FolderKanban className="h-4 w-4" />,
        run: () => onNavigate('projects'),
      },
      {
        id: 'brainstorm',
        label: '头脑风暴 (Brainstorm Studio)',
        hint: '多维假说发散、审稿对抗 Elo、实时 brainstorm.md 与一键立项',
        icon: <Lightbulb className="h-4 w-4" />,
        run: () => onNavigate('brainstorm'),
      },
      ...(supportsSchedule
        ? [
            {
              id: 'watch',
              label: '定时任务与后台文献监测',
              hint: '按计划持续监测公开文献与候选方向',
              icon: <Clock className="h-4 w-4" />,
              run: () => onOpenWatch(),
            },
          ]
        : []),
      {
        id: 'discovery',
        label: '自主探索空间 (Auto-Discovery)',
        hint: '五智能体闭环与研究方向探索树',
        icon: <Compass className="h-4 w-4" />,
        run: () => onNavigate('auto_discovery'),
      },
      ...(supportsReplication
        ? [
            {
              id: 'replication',
              label: '全文阅读与实验复现实验室',
              hint: 'PDF/OCR 提取、PCA/相关系数复算与监督训练',
              icon: <FlaskConical className="h-4 w-4" />,
              run: () => onOpenReplication(),
            },
          ]
        : []),
      {
        id: 'paper',
        label: '论文工坊 (Paper Studio)',
        hint: '顶会期刊 LaTeX 起草与跨会议模板改排',
        icon: <BookOpen className="h-4 w-4" />,
        run: () => onNavigate('paper'),
      },
      {
        id: 'images',
        label: '科研绘图与离线 SVG 矢量化',
        hint: '学术机制图生成与免密钥本地光栅转矢量',
        icon: <ImageIcon className="h-4 w-4" />,
        run: () => onNavigate('images'),
      },
      {
        id: 'skills',
        label: '技能中心 (Skills Lab)',
        hint: '管理与挂载本地 SKILL.md 科研技能包',
        icon: <Blocks className="h-4 w-4" />,
        run: () => onNavigate('skills'),
      },
      {
        id: 'settings',
        label: '设置 · 外观配色与模型配置',
        hint: '自定义主题颜色、字号、开屏动画与双轨 API',
        icon: <Settings className="h-4 w-4" />,
        run: () => onOpenSettings(),
      },
    ];
    if (!query.trim()) return list;
    const q = query.toLowerCase();
    return list.filter((a) => `${a.label} ${a.hint}`.toLowerCase().includes(q));
  }, [query, supportsSchedule, supportsReplication, onNewSession, onOpenWatch, onNavigate, onOpenReplication, onOpenSettings]);

  const matchedModes = useMemo(() => {
    if (!query.trim()) return [];
    const q = query.toLowerCase();
    return workflowModes.filter((m) => `${m.name} ${m.label_zh} ${m.heading}`.toLowerCase().includes(q));
  }, [query, workflowModes]);

  const matchedConvs = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = q
      ? conversations.filter((c) => `${c.title} ${c.workflow_mode}`.toLowerCase().includes(q))
      : conversations.slice(0, 12);
    return filtered.slice(0, 20);
  }, [query, conversations]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] px-4 bg-black/35 backdrop-blur-[2px]"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="全局搜索与快捷跳转"
        onClick={(e) => e.stopPropagation()}
        className="dl-popover dl-pop-in w-full max-w-xl rounded-2xl overflow-hidden"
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
            placeholder="搜索历史会话、科研模式或快捷功能…"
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
              className="px-2 py-0.5 text-[12px] rounded-md border font-mono"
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

        <div className="max-h-[58vh] overflow-y-auto p-2 space-y-3">
          {actions.length > 0 && (
            <div>
              <div
                className="px-3 py-1 text-[12px] font-medium"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                快捷功能
              </div>
              <div className="space-y-0.5">
                {actions.map((act) => (
                  <button
                    key={act.id}
                    type="button"
                    onClick={() => {
                      onClose();
                      act.run();
                    }}
                    className="w-full flex items-center justify-between gap-3 px-3 py-2.5 rounded-xl text-left transition hover:bg-[var(--dl-hover)]"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <span style={{ color: 'var(--dl-text-secondary)' }}>{act.icon}</span>
                      <span className="text-[14px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                        {act.label}
                      </span>
                    </div>
                    <span className="text-[12.5px] truncate hidden sm:inline" style={{ color: 'var(--dl-text-muted)' }}>
                      {act.hint}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {matchedModes.length > 0 && (
            <div>
              <div
                className="px-3 py-1 text-[12px] font-medium"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                科研工作流模式
              </div>
              <div className="space-y-0.5">
                {matchedModes.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => {
                      onClose();
                      onNewSession('focused', m.id);
                    }}
                    className="w-full flex items-center justify-between gap-3 px-3 py-2 rounded-xl text-left transition hover:bg-[var(--dl-hover)]"
                  >
                    <span className="flex items-center gap-2.5 text-[14px]" style={{ color: 'var(--dl-text)' }}>
                      <Sparkles className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                      {m.label_zh}
                      <span className="text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                        ({m.name})
                      </span>
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {matchedConvs.length > 0 && (
            <div>
              <div
                className="px-3 py-1 text-[12px] font-medium"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                会话记录
              </div>
              <div className="space-y-0.5">
                {matchedConvs.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => {
                      onClose();
                      onSelectConversation(c.id);
                    }}
                    className="w-full flex items-center justify-between gap-3 px-3 py-2 rounded-xl text-left transition hover:bg-[var(--dl-hover)]"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <FileText className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                      <span className="text-[14px] truncate" style={{ color: 'var(--dl-text)' }}>
                        {c.title}
                      </span>
                    </div>
                    <span className="text-[12.5px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                      {c.workspace_mode === 'paper' ? '论文工坊' : c.workspace_mode === 'auto_discovery' ? '自主探索' : '研究对话'}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {actions.length === 0 && matchedModes.length === 0 && matchedConvs.length === 0 && (
            <div className="py-10 text-center text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
              未找到匹配「{query}」的会话或功能
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
