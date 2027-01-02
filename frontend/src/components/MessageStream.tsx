import { createPortal } from 'react-dom';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  BookmarkPlus,
  BookOpen,
  Brain,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  Copy,
  CornerDownRight,
  Download,
  ExternalLink,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  ListChecks,
  Loader2,
  MessageSquareDashed,
  Paperclip,
  Presentation,
  RotateCcw,
  Search,
  ShieldCheck,
  Terminal,
  X,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import type { AgentPlanTodo, MessageItem, MessagePart } from '../types';
import type { EvidencePeekTarget } from '../types/r8Platform';
import { CouncilView } from './CouncilView';
import { MarkdownRenderer, type CitationLookupItem } from './MarkdownRenderer';
import { LoopProgress, type Progress } from './ResearchLoop';
import { CommandDecision, Sources, type LiteraturePaper } from './ResearchResults';
import { EvidenceInspectorDrawer } from './replication/EvidenceInspectorDrawer';

interface Props {
  messages: MessageItem[];
  liveParts: MessagePart[];
  isRunning: boolean;
  onOpenArtifact: (path: string) => void;
  onUse: (text: string) => void;
  onRead?: (identifier: string) => void;
  projectId?: string;
  onOpenReplication?: (runId?: string) => void;
  onOpenSettings?: (tab?: 'chat' | 'appearance') => void;
  onSaveEvidence?: (text: string, title?: string) => Promise<boolean> | void;
  onSendToPaper?: (text: string) => void;
  onOpenSideChat?: () => void;
  onRegenerate?: () => void;
  onOpenEvidencePeek?: (target: EvidencePeekTarget) => void;
  steerLog?: { id: string; text: string; ts: number }[];
}

const TOOL_SEMANTIC_LABELS: Record<string, string> = {
  search_literature: '学术文献检索',
  search_openalex: '检索 OpenAlex 文献',
  search_arxiv: '检索 arXiv 预印本',
  search_europepmc: '检索欧洲生物医学文献库',
  search_semantic_scholar: '检索语义学术文献库',
  search_pubmed: '检索 PubMed 文献',
  search_project_library: '检索项目文献库',
  get_library_paper_pages: '读取论文原页',
  import_papers_to_library: '收录至项目文献库',
  fetch_paper_fulltext: '获取论文全文',
  resolve_doi: '解析 DOI 题录',
  expand_citations: '扩展引文网络',
  fetch_web_page: '抓取网页资料',
  list_project_hypotheses: '读取项目假说',
  record_hypothesis_evidence: '回写假说证据',
  run_python: '运行本地分析脚本',
  run_shell: '执行终端命令',
  profile_table: '分析数据表结构',
  edit_file: '修订工作区文件',
  write_file: '写入工作区文件',
  read_file: '读取工作区文件',
  list_files: '浏览工作区目录',
  glob_files: '查找匹配文件',
  grep_files: '检索文件内容',
  inspect_environment: '检测本地科研环境',
  update_plan: '更新研究计划',
  create_presentation: '生成学术演示文稿',
  vectorize_image: '图像矢量化',
  run_statistical_test: '执行专业统计检验',
  fit_scientific_model: '材料与动力学模型拟合',
  render_publication_figure: '生成 300 DPI 期刊矢量图',
  run_self_healing_analysis: '运行自修复双算法分析',
  audit_manuscript_citations: '核查论文句级引文证据',
  research_plan: '制定研究方案',
  independent_review: '独立证据复核',
  single_proposition_review: '单命题核验',
  worker_analysis: '子任务专项分析',
  final_synthesis: '综合交付汇总',
};

function getToolSemanticLabel(rawName?: string): string {
  if (!rawName) return '科研工具调用';
  if (TOOL_SEMANTIC_LABELS[rawName]) return TOOL_SEMANTIC_LABELS[rawName];
  // Gracefully format namespaced/MCP tools without raw snake_case noise
  const clean = rawName.replace(/^mcp__[^_]+__/, '').replace(/_/g, ' ').trim();
  return clean ? `工具操作 · ${clean}` : '科研工具调用';
}

function getToolTargetHint(part: MessagePart): string {
  const inp = part.input;
  if (!inp) return '';
  if (typeof inp.query === 'string' && inp.query.trim()) return inp.query.trim().slice(0, 68);
  if (typeof inp.script_path === 'string' && inp.script_path.trim()) return inp.script_path.trim();
  if (typeof inp.command === 'string' && inp.command.trim()) return inp.command.trim().slice(0, 68);
  if (typeof inp.path === 'string' && inp.path.trim()) return inp.path.trim();
  if (typeof inp.file_path === 'string' && inp.file_path.trim()) return inp.file_path.trim();
  if (typeof inp.doi === 'string' && inp.doi.trim()) return inp.doi.trim();
  if (typeof inp.paper_id === 'string' && inp.paper_id.trim()) {
    const pages = Array.isArray(inp.pages) ? ` (第 ${inp.pages.join(',')} 页)` : '';
    return `${inp.paper_id}${pages}`;
  }
  if (typeof inp.pattern === 'string' && inp.pattern.trim()) return inp.pattern.trim();
  if (typeof inp.url === 'string' && inp.url.trim()) return inp.url.trim().slice(0, 68);
  if (typeof inp.title === 'string' && inp.title.trim()) return inp.title.trim().slice(0, 68);
  return '';
}

function countDiffStats(diff?: string): { added: number; removed: number } | null {
  if (!diff) return null;
  let added = 0;
  let removed = 0;
  for (const line of diff.split('\n')) {
    if (line.startsWith('+') && !line.startsWith('+++')) added += 1;
    else if (line.startsWith('-') && !line.startsWith('---')) removed += 1;
  }
  if (added === 0 && removed === 0) return null;
  return { added, removed };
}

function isSteerPart(part: MessagePart): boolean {
  if (part.id?.startsWith('steer_')) return true;
  if (part.type === 'reasoning' && typeof part.text === 'string' && /^【用户实时纠偏/.test(part.text.trim())) {
    return true;
  }
  return false;
}

function extractSteerText(raw?: string): string {
  return (raw || '').replace(/^【用户实时纠偏(?:\s*Steer)?】\s*/i, '').trim();
}

const ArtifactIcon: React.FC<{ kind?: string }> = ({ kind }) => {
  const cls = 'h-4 w-4 shrink-0';
  const style = { color: 'var(--dl-text-secondary)' };
  if (kind === 'pptx') return <Presentation className={cls} style={style} />;
  if (kind === 'svg' || kind === 'image') return <ImageIcon className={cls} style={style} />;
  if (kind === 'table') return <FileSpreadsheet className={cls} style={style} />;
  if (kind === 'code' || kind === 'latex' || kind === 'json') return <FileCode2 className={cls} style={style} />;
  return <FileText className={cls} style={style} />;
};

const DiffBlock: React.FC<{ diff: string }> = ({ diff }) => {
  const lines = diff.split('\n');
  return (
    <div
      className="rounded-lg border overflow-x-auto font-mono text-[12px] leading-relaxed py-1.5"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-code-surface)' }}
    >
      {lines.map((line, i) => {
        const isAdd = line.startsWith('+') && !line.startsWith('+++');
        const isDel = line.startsWith('-') && !line.startsWith('---');
        const isHunk = line.startsWith('@@');
        return (
          <div
            key={i}
            className="px-3 whitespace-pre"
            style={{
              backgroundColor: isAdd
                ? 'var(--dl-status-ok-bg)'
                : isDel
                  ? 'var(--dl-status-err-bg)'
                  : undefined,
              color: isAdd
                ? 'var(--dl-status-ok)'
                : isDel
                  ? 'var(--dl-status-err)'
                  : isHunk
                    ? 'var(--dl-status-info)'
                    : 'var(--dl-text-secondary)',
            }}
          >
            {line || ' '}
          </div>
        );
      })}
    </div>
  );
};

const SteerGuidanceStrip: React.FC<{ text: string }> = ({ text }) => (
  <div
    data-testid="steer-guidance-strip"
    className="my-1.5 rounded-lg border-l-2 border px-3 py-1.5 flex items-start gap-2 text-[12.5px]"
    style={{
      borderColor: 'var(--dl-border)',
      borderLeftColor: 'var(--dl-accent)',
      backgroundColor: 'var(--dl-subtle)',
      color: 'var(--dl-text)',
    }}
  >
    <CornerDownRight className="h-3.5 w-3.5 shrink-0 mt-0.5" style={{ color: 'var(--dl-text-secondary)' }} />
    <div className="min-w-0 leading-relaxed">
      <span className="font-medium mr-1.5" style={{ color: 'var(--dl-text-secondary)' }}>
        已注入实时纠偏：
      </span>
      <span className="break-words">{text}</span>
    </div>
  </div>
);

const WaitingStageStrip: React.FC = () => {
  const startedAtRef = useRef<number>(Date.now());
  const [elapsedMs, setElapsedMs] = useState(0);

  useEffect(() => {
    const timer = window.setInterval(() => {
      setElapsedMs(Date.now() - startedAtRef.current);
    }, 100);
    return () => window.clearInterval(timer);
  }, []);

  const sec = (elapsedMs / 1000).toFixed(1);
  const stageIdx = elapsedMs < 750 ? 0 : elapsedMs < 3200 ? 1 : 2;

  return (
    <div data-testid="waiting-stage-strip" className="py-1.5 space-y-2.5">
      <div className="flex flex-wrap items-center gap-1.5 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
        <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
        <span style={{ color: stageIdx === 0 ? 'var(--dl-text)' : 'var(--dl-status-ok)' }}>
          {stageIdx === 0 ? '正在脱敏校验' : '脱敏校验完成'}
        </span>
        <span aria-hidden="true">→</span>
        <span
          className="dl-tabular"
          style={{
            color: stageIdx === 1 ? 'var(--dl-text)' : stageIdx > 1 ? 'var(--dl-text-secondary)' : 'var(--dl-text-muted)',
            fontWeight: stageIdx === 1 ? 500 : 400,
          }}
        >
          {stageIdx === 1 ? `等待模型响应 · ${sec}s` : stageIdx > 1 ? '模型已响应' : '等待模型响应'}
        </span>
        <span aria-hidden="true">→</span>
        <span
          className="dl-tabular"
          style={{
            color: stageIdx === 2 ? 'var(--dl-text)' : 'var(--dl-text-muted)',
            fontWeight: stageIdx === 2 ? 500 : 400,
          }}
        >
          {stageIdx === 2 ? `推演中 · ${sec}s` : '推演中'}
        </span>
      </div>
      <div className="space-y-1.5 max-w-[460px]" aria-hidden="true">
        <div className="dl-skeleton-line h-2.5 w-[82%]" />
        <div className="dl-skeleton-line h-2.5 w-[54%]" />
      </div>
    </div>
  );
};

const AgentPlanCard: React.FC<{ todos: AgentPlanTodo[] }> = ({ todos }) => {
  const doneCount = todos.filter((t) => t.status === 'done').length;
  const allDone = todos.length > 0 && doneCount === todos.length;
  const userToggledRef = useRef(false);
  const [open, setOpen] = useState(!allDone);

  useEffect(() => {
    if (allDone && !userToggledRef.current) {
      setOpen(false);
    }
  }, [allDone]);

  if (!todos.length) return null;

  if (allDone && !open) {
    return (
      <div className="my-1">
        <button
          type="button"
          data-testid="agent-plan-collapsed"
          aria-expanded={false}
          onClick={() => {
            userToggledRef.current = true;
            setOpen(true);
          }}
          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[12px] transition hover:bg-[var(--dl-hover)]"
          style={{
            borderColor: 'var(--dl-border-soft)',
            backgroundColor: 'var(--dl-card)',
            color: 'var(--dl-text-secondary)',
          }}
        >
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />
          <span className="dl-tabular">
            研究计划已完成 ({doneCount}/{todos.length})
          </span>
          <span style={{ color: 'var(--dl-text-muted)' }}>· 展开</span>
          <ChevronRight className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
        </button>
      </div>
    );
  }

  return (
    <div
      className="my-1.5 rounded-lg border px-3 py-2 space-y-1.5"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-code-surface)' }}
    >
      <button
        type="button"
        aria-expanded={open}
        onClick={() => {
          userToggledRef.current = true;
          setOpen((v) => !v);
        }}
        className="w-full flex items-center justify-between gap-2 text-[12.5px] font-medium"
        style={{ color: 'var(--dl-text)' }}
      >
        <span className="inline-flex items-center gap-1.5">
          {allDone ? (
            <CheckCircle2 className="h-3.5 w-3.5" style={{ color: 'var(--dl-status-ok)' }} />
          ) : (
            <ListChecks className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-secondary)' }} />
          )}
          <span>{allDone ? '研究计划已完成' : '研究执行计划'}</span>
        </span>
        <span className="inline-flex items-center gap-1.5 font-mono text-[11.5px] tabular-nums" style={{ color: 'var(--dl-text-muted)' }}>
          <span>
            {doneCount}/{todos.length}
          </span>
          {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        </span>
      </button>
      {open && (
        <div className="space-y-1 pt-0.5">
          {todos.map((item) => (
            <div key={item.id} className="flex items-start gap-2 text-[12.5px]">
              {item.status === 'done' ? (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 mt-0.5" style={{ color: 'var(--dl-status-ok)' }} />
              ) : item.status === 'in_progress' ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0 mt-0.5" style={{ color: 'var(--dl-text-secondary)' }} />
              ) : item.status === 'blocked' ? (
                <XCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" style={{ color: 'var(--dl-status-err)' }} />
              ) : (
                <Circle className="h-3.5 w-3.5 shrink-0 mt-0.5" style={{ color: 'var(--dl-text-muted)' }} />
              )}
              <span
                className={item.status === 'done' ? 'line-through opacity-65' : ''}
                style={{ color: item.status === 'in_progress' ? 'var(--dl-text)' : 'var(--dl-text-secondary)' }}
              >
                {item.task}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

const ToolPartCard: React.FC<{ part: MessagePart }> = ({ part }) => {
  const running = part.status === 'running';
  // Default collapsed even when part.diff exists so process blocks never obscure conclusions
  const [open, setOpen] = useState(false);
  const failed = part.status === 'error' || Boolean(part.error);
  const semanticLabel = getToolSemanticLabel(part.name);
  const targetHint = part.summary || getToolTargetHint(part);
  const diffStats = useMemo(() => countDiffStats(part.diff), [part.diff]);

  return (
    <div
      data-testid="tool-part-card"
      className="my-0.5 rounded-lg border overflow-hidden"
      style={{
        borderColor: open ? 'var(--dl-border)' : 'transparent',
        backgroundColor: open ? 'var(--dl-card)' : 'transparent',
      }}
    >
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-2 px-2 py-1 rounded-lg text-left text-[12.5px] transition hover:bg-[var(--dl-hover)]"
      >
        <div className="flex items-center gap-1.5 min-w-0">
          {running ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
          ) : failed ? (
            <XCircle className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-err)' }} />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 opacity-80" style={{ color: 'var(--dl-status-ok)' }} />
          )}
          {part.evidence_id && (
            <span
              className="rounded-[4px] px-1 py-0.5 font-mono text-[11.5px] leading-none shrink-0 border dl-status-info"
            >
              {part.evidence_id}
            </span>
          )}
          <span className="font-medium shrink-0" style={{ color: 'var(--dl-text-secondary)' }}>
            {semanticLabel}
          </span>
          {targetHint && (
            <span className="truncate max-w-[360px] text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              · {targetHint}
            </span>
          )}
          {diffStats && (
            <span className="inline-flex items-center gap-1 font-mono text-[11.5px] dl-tabular shrink-0 ml-1">
              {diffStats.added > 0 && <span style={{ color: 'var(--dl-status-ok)' }}>+{diffStats.added}</span>}
              {diffStats.removed > 0 && <span style={{ color: 'var(--dl-status-err)' }}>-{diffStats.removed}</span>}
            </span>
          )}
        </div>
        {open ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0 opacity-60" style={{ color: 'var(--dl-text-muted)' }} />
        )}
      </button>

      {open && (
        <div
          className="border-t px-3 py-2.5 text-[12px] space-y-2"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-code-surface)' }}
        >
          {part.name && (
            <div className="flex items-center justify-between text-[11.5px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
              <span>调用标识：{part.name}</span>
              {part.seconds !== undefined && <span className="dl-tabular">{part.seconds}s</span>}
            </div>
          )}
          {part.diff && <DiffBlock diff={part.diff} />}
          {part.input && !part.diff && (
            <pre
              className="font-mono text-[11.5px] whitespace-pre-wrap break-all max-h-40 overflow-auto"
              style={{ color: 'var(--dl-text-secondary)' }}
            >
              {JSON.stringify(part.input, null, 2)}
            </pre>
          )}
          {part.output && (
            <details open={!part.summary}
              className={part.input && !part.diff ? 'border-t pt-2' : ''}
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <summary className="cursor-pointer text-[12px]">原始输出</summary>
              <pre
                className="font-mono text-[11.5px] whitespace-pre-wrap break-words max-h-[234px] overflow-auto"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                {part.output}
              </pre>
            </details>
          )}
        </div>
      )}
    </div>
  );
};

const CliRunCard: React.FC<{ part: MessagePart }> = ({ part }) => {
  const [open, setOpen] = useState(part.status === 'running');
  const running = part.status === 'running';
  const failed = part.status === 'error' || part.error;

  return (
    <div
      className="my-1 rounded-lg border overflow-hidden"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 text-left text-[12.5px] transition hover:bg-[var(--dl-hover)]"
      >
        <div className="flex items-center gap-2 min-w-0">
          {running ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
          ) : failed ? (
            <XCircle className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-err)' }} />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />
          )}
          <Terminal className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
            {part.agent || 'CLI 智能体'}
          </span>
          {part.model && (
            <span className="dl-pill-quiet font-mono text-[11.5px] px-1.5 py-0.5 rounded-[5px]">
              {part.model}
            </span>
          )}
          {part.effort && (
            <span className="text-[11.5px] uppercase" style={{ color: 'var(--dl-text-muted)' }}>
              {part.effort}
            </span>
          )}
          {part.privacy?.total_masked ? (
            <span className="inline-flex items-center gap-1 rounded-[5px] px-1.5 py-0.5 text-[11.5px] border dl-status-ok">
              <ShieldCheck className="h-3 w-3" /> 脱敏 {part.privacy.total_masked}
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-2 text-[11.5px] tabular-nums" style={{ color: 'var(--dl-text-muted)' }}>
          {part.elapsed_ms ? <span>{(part.elapsed_ms / 1000).toFixed(1)}s</span> : null}
          {part.exit_code !== null && part.exit_code !== undefined && <span>exit {part.exit_code}</span>}
          {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        </div>
      </button>

      {open && (
        <div
          className="border-t px-3 py-2.5 text-[12px] space-y-2"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-code-surface)' }}
        >
          {part.command && (
            <div className="font-mono text-[11.5px] truncate" style={{ color: 'var(--dl-text-secondary)' }}>
              $ {part.command}
            </div>
          )}
          {part.worktree_path && (
            <div className="font-mono text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              Worktree：{part.worktree_path}
            </div>
          )}
          {part.output && (
            <pre
              className="font-mono text-[11.5px] whitespace-pre-wrap break-words max-h-[234px] overflow-y-auto pt-2 border-t"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
            >
              {part.output}
            </pre>
          )}
        </div>
      )}
    </div>
  );
};

const ReasoningAccordion: React.FC<{ text: string; isStreaming?: boolean }> = ({
  text,
  isStreaming = false,
}) => {
  const userToggledRef = useRef(false);
  const startedAtRef = useRef<number | null>(isStreaming ? Date.now() : null);
  const wasStreamingRef = useRef(isStreaming);
  const [elapsedSec, setElapsedSec] = useState<number>(0);
  const [open, setOpen] = useState<boolean>(isStreaming);

  useEffect(() => {
    let closeTimer: number | null = null;
    if (isStreaming) {
      if (startedAtRef.current === null) startedAtRef.current = Date.now();
      if (!userToggledRef.current) setOpen(true);
    } else if (wasStreamingRef.current) {
      if (startedAtRef.current !== null) {
        const secs = Math.max(1, Math.round((Date.now() - startedAtRef.current) / 1000));
        setElapsedSec(secs);
        startedAtRef.current = null;
      }
      if (!userToggledRef.current) {
        closeTimer = window.setTimeout(() => {
          if (!userToggledRef.current) setOpen(false);
        }, 700);
      }
    }
    wasStreamingRef.current = isStreaming;
    return () => {
      if (closeTimer) window.clearTimeout(closeTimer);
    };
  }, [isStreaming]);

  const handleToggle = () => {
    userToggledRef.current = true;
    setOpen((v) => !v);
  };

  return (
    <div className="my-0.5">
      <button
        type="button"
        onClick={handleToggle}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 px-2 py-1 rounded-md text-[12.5px] transition hover:bg-[var(--dl-hover)]"
        style={{ color: 'var(--dl-text-muted)' }}
      >
        {isStreaming ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
        ) : (
          <Brain className="h-3.5 w-3.5 shrink-0" />
        )}
        <span className="dl-tabular">
          {isStreaming ? '正在思考推演…' : elapsedSec > 0 ? `思考过程 · ${elapsedSec}s` : '思考过程'}
        </span>
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
      </button>
      {open && (
        <div
          className="mt-1 ml-2 border-l-2 pl-3.5 py-1 text-[13px] whitespace-pre-wrap leading-relaxed max-h-60 overflow-auto"
          style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
        >
          {text}
        </div>
      )}
    </div>
  );
};

const isActivityPart = (part: MessagePart): boolean => {
  if (isSteerPart(part)) return false;
  if (part.type === 'reasoning') return Boolean(part.text);
  if (part.type === 'cli_run') return true;
  if (part.type === 'agent_stage') return true;
  if (part.type === 'tool' && part.status !== 'pending') return true;
  return false;
};

type StepGroup =
  | { kind: 'single'; key: string; part: MessagePart; partIndex: number }
  | { kind: 'activity'; key: string; items: { part: MessagePart; partIndex: number }[] };

const groupStepParts = (parts: MessagePart[]): StepGroup[] => {
  const groups: StepGroup[] = [];
  let bucket: { part: MessagePart; partIndex: number }[] = [];

  const flushBucket = () => {
    if (bucket.length === 0) return;
    if (bucket.length === 1) {
      groups.push({ kind: 'single', key: bucket[0].part.id, part: bucket[0].part, partIndex: bucket[0].partIndex });
    } else {
      groups.push({
        kind: 'activity',
        key: `act:${bucket[0].part.id}`,
        items: bucket,
      });
    }
    bucket = [];
  };

  parts.forEach((part, partIndex) => {
    if (isActivityPart(part)) {
      bucket.push({ part, partIndex });
    } else {
      flushBucket();
      groups.push({ kind: 'single', key: part.id, part, partIndex });
    }
  });
  flushBucket();
  return groups;
};

const ActivitySegment: React.FC<{
  items: { part: MessagePart; partIndex: number }[];
  totalParts: number;
  isMessageRunning: boolean;
}> = ({ items, totalParts, isMessageRunning }) => {
  const hasLiveItem = isMessageRunning && items.some(({ part }) => part.status === 'running');
  const hasLiveTrailingReasoning =
    isMessageRunning &&
    items.some(({ part, partIndex }) => part.type === 'reasoning' && part.status !== 'done' && partIndex === totalParts - 1);
  const live = hasLiveItem || hasLiveTrailingReasoning;

  const userToggledRef = useRef(false);
  const [open, setOpen] = useState<boolean>(live);

  useEffect(() => {
    if (userToggledRef.current) return;
    if (live) {
      setOpen(true);
    } else {
      const t = window.setTimeout(() => {
        if (!userToggledRef.current) setOpen(false);
      }, 450);
      return () => window.clearTimeout(t);
    }
  }, [live]);

  const stats = useMemo(() => {
    let think = 0;
    let calls = 0;
    let errs = 0;
    const labels: string[] = [];
    for (const { part } of items) {
      if (part.type === 'reasoning') think += 1;
      else if (part.type === 'tool') {
        calls += 1;
        const lbl = getToolSemanticLabel(part.name);
        if (!labels.includes(lbl)) labels.push(lbl);
        if (part.error || part.status === 'error') errs += 1;
      } else if (part.type === 'cli_run') {
        calls += 1;
        if (part.error || part.status === 'error') errs += 1;
      } else if (part.type === 'agent_stage' && part.status === 'error') {
        errs += 1;
      }
    }
    return { think, calls, errs, labels };
  }, [items]);

  const detailHint = useMemo(() => {
    const bits: string[] = [];
    if (stats.labels.length > 0) {
      const shown = stats.labels.slice(0, 2).join('、');
      bits.push(stats.labels.length > 2 ? `${shown} 等` : shown);
    }
    if (stats.think > 0) bits.push('含思考');
    if (stats.calls > 0 && stats.labels.length === 0) bits.push(`${stats.calls} 次调用`);
    return bits.join(' · ');
  }, [stats]);

  return (
    <div data-testid="research-run-strip" className="my-1">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => {
          userToggledRef.current = true;
          setOpen((v) => !v);
        }}
        className="inline-flex flex-wrap items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[12px] transition hover:bg-[var(--dl-hover)] max-w-full"
        style={{
          borderColor: 'var(--dl-border-soft)',
          backgroundColor: 'var(--dl-card)',
          color: 'var(--dl-text-muted)',
        }}
      >
        {live ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
        ) : stats.errs > 0 ? (
          <XCircle className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-err)' }} />
        ) : (
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />
        )}
        <span className="dl-tabular font-medium" style={{ color: live ? 'var(--dl-text)' : 'var(--dl-text-secondary)' }}>
          {live ? `正在执行研究步骤 (${items.length})…` : `已完成 ${items.length} 步研究过程`}
        </span>
        {detailHint && (
          <span className="truncate max-w-[340px]" style={{ color: 'var(--dl-text-muted)' }}>
            · {detailHint}
          </span>
        )}
        {stats.errs > 0 && (
          <span className="dl-tabular" style={{ color: 'var(--dl-status-err)' }}>
            · {stats.errs} 项异常
          </span>
        )}
        <span className="opacity-80">· {open ? '收起' : '展开'}</span>
        {open ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0" />
        )}
      </button>

      {open && (
        <div
          className="mt-1.5 ml-2 border-l-2 pl-3 space-y-0.5 py-0.5"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          {items.map(({ part, partIndex }) => {
            if (part.type === 'reasoning' && part.text) {
              return (
                <ReasoningAccordion
                  key={part.id}
                  text={part.text}
                  isStreaming={isMessageRunning && part.status !== 'done' && (part.status === 'running' || partIndex === totalParts - 1)}
                />
              );
            }
            if (part.type === 'cli_run') {
              return <CliRunCard key={part.id} part={part} />;
            }
            if (part.type === 'agent_stage') {
              return (
                <div
                  key={part.id}
                  className="flex items-center gap-2 rounded-md px-2 py-1 text-[12.5px]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  {part.status === 'running' ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                  ) : part.status === 'done' ? (
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />
                  ) : (
                    <XCircle className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-err)' }} />
                  )}
                  <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                    {part.agent}
                  </span>
                  <span className="truncate" style={{ color: 'var(--dl-text-muted)' }}>
                    {part.label}
                  </span>
                  {part.seconds !== undefined && (
                    <span className="ml-auto text-[11.5px] dl-tabular shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                      {part.seconds}s
                    </span>
                  )}
                </div>
              );
            }
            return <ToolPartCard key={part.id} part={part} />;
          })}
        </div>
      )}
    </div>
  );
};

interface ProofModalState {
  rawToken: string;
  citation: CitationLookupItem | null;
  paper?: LiteraturePaper;
  toolPart?: MessagePart;
}

const CitationProofDrawer: React.FC<{
  state: ProofModalState;
  onClose: () => void;
  onUse: (text: string) => void;
  onRead?: (identifier: string) => void;
}> = ({ state, onClose, onUse, onRead }) => {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const { paper, toolPart, citation, rawToken } = state;

  return (
    <div
      data-testid="citation-proof-drawer"
      className="fixed inset-0 z-50 flex justify-end dl-overlay-in"
      style={{ backgroundColor: 'var(--dl-proof-overlay)' }}
      onClick={onClose}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="引文与证据溯源"
        onClick={(e) => e.stopPropagation()}
        className="dl-floating-pane dl-slide-right w-full max-w-[min(460px,94vw)] h-full border-l flex flex-col overflow-hidden"
        style={{ borderColor: 'var(--dl-border)' }}
      >
        <div
          className="px-4 py-3 border-b flex items-center justify-between gap-2 shrink-0"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <div className="flex items-center gap-2 min-w-0">
            <BookOpen className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
            <div className="text-[14px] font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
              {toolPart
                ? `工具证据溯源 · ${rawToken}`
                : paper
                  ? `文献来源溯源 · [${paper.number}]`
                  : `引文溯源 · ${rawToken}`}
            </div>
          </div>
          <button
            type="button"
            aria-label="关闭溯源抽屉"
            onClick={onClose}
            className="h-7 w-7 rounded-md inline-flex items-center justify-center hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-3 text-[13px]">
          {citation?.source ? (
            <section className="space-y-3 break-words" data-testid="structured-citation">
              <h4 className="font-semibold text-[14.5px]">{citation.title}</h4>
              <p style={{ color: 'var(--dl-text-secondary)' }}>{citation.meta}</p>
              {citation.snippet && (
                <blockquote className="border-l-2 pl-3 leading-6 whitespace-pre-wrap" style={{ borderColor: 'var(--dl-accent)' }}>
                  {citation.snippet}
                </blockquote>
              )}
              {citation.doi && (
                <a href={'https://doi.org/' + encodeURI(citation.doi)} target="_blank" rel="noopener noreferrer" className="dl-btn dl-btn-sm">
                  打开原文 <ExternalLink className="h-3.5 w-3.5" />
                </a>
              )}
            </section>
          ) : paper ? (
            <>
              <div className="font-semibold text-[14.5px] leading-snug" style={{ color: 'var(--dl-text)' }}>
                {paper.title}
              </div>
              <div className="text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
                {[paper.year, paper.venue, paper.authors.join(', '), paper.sources.join(' / ')]
                  .filter(Boolean)
                  .join(' · ')}
              </div>
              {paper.doi && (
                <div className="font-mono text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                  DOI: {paper.doi}
                </div>
              )}
              {paper.abstract && (
                <div
                  className="rounded-lg p-3 text-[12.5px] leading-relaxed"
                  style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' }}
                >
                  {paper.abstract}
                </div>
              )}
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {paper.url && /^https?:\/\//i.test(paper.url) && (
                  <a
                    href={paper.url}
                    target="_blank"
                    rel="noreferrer"
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    <span>打开原文链接</span>
                  </a>
                )}
                {onRead && (paper.doi || /^https:\/\/arxiv\.org\/(abs|pdf)\//i.test(paper.url || '')) && (
                  <button
                    type="button"
                    onClick={() => {
                      onRead(/^https:\/\/arxiv\.org\/(abs|pdf)\//i.test(paper.url || '') ? paper.url! : paper.doi!);
                      onClose();
                    }}
                    className="dl-btn dl-btn-sm dl-btn-primary"
                  >
                    <span>读取全文或复现实验</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    onUse(`请围绕文献 [${paper.number}] ${paper.title} (${paper.year || ''}) 进一步核查其核心方法、指标和局限。`);
                    onClose();
                  }}
                  className="dl-btn dl-btn-sm dl-btn-outline"
                >
                  <span>加入追问</span>
                </button>
              </div>
            </>
          ) : toolPart ? (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold" style={{ color: 'var(--dl-text)' }}>
                  {getToolSemanticLabel(toolPart.name)}
                </span>
                {toolPart.name && (
                  <span className="font-mono text-[11.5px] dl-pill-quiet px-1.5 py-0.5 rounded-[5px]">
                    {toolPart.name}
                  </span>
                )}
              </div>
              {toolPart.diff && <DiffBlock diff={toolPart.diff} />}
              {toolPart.input && (
                <div className="space-y-1">
                  <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>调用参数</div>
                  <pre
                    className="rounded-lg p-2.5 font-mono text-[11.5px] whitespace-pre-wrap break-all max-h-36 overflow-auto"
                    style={{ backgroundColor: 'var(--dl-code-surface)', color: 'var(--dl-text-secondary)' }}
                  >
                    {JSON.stringify(toolPart.input, null, 2)}
                  </pre>
                </div>
              )}
              {toolPart.output && (
                <div className="space-y-1">
                  <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>工具返回摘录</div>
                  <pre
                    className="rounded-lg p-2.5 font-mono text-[11.5px] whitespace-pre-wrap break-words max-h-64 overflow-auto"
                    style={{ backgroundColor: 'var(--dl-code-surface)', color: 'var(--dl-text-secondary)' }}
                  >
                    {toolPart.output}
                  </pre>
                </div>
              )}
              <div className="flex items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(`${rawToken} ${getToolSemanticLabel(toolPart.name)}`).catch(() => {});
                    setCopied(true);
                    window.setTimeout(() => setCopied(false), 1500);
                  }}
                  className="dl-btn dl-btn-sm dl-btn-outline"
                >
                  {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                  <span>{copied ? '已复制引用' : '复制证据标识'}</span>
                </button>
              </div>
            </>
          ) : (
            <>
              <div className="font-medium" style={{ color: 'var(--dl-text)' }}>
                {citation?.title || `文内引注 ${rawToken}`}
              </div>
              <p className="text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                {citation?.snippet || '当前消息未附带该引文的结构化题录记录，可直接发起公开文献检索核验原始出处。'}
              </p>
              <div className="flex items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    const query = rawToken.replace(/^\[|\]$/g, '').trim();
                    onUse(`/search ${query}`);
                    onClose();
                  }}
                  className="dl-btn dl-btn-sm dl-btn-primary"
                >
                  <Search className="h-3.5 w-3.5" />
                  <span>检索核验该文献</span>
                </button>
              </div>
            </>
          )}
        </div>
      </aside>
    </div>
  );
};

const AssistantPartsView: React.FC<{
  latest: boolean;
  isMessageRunning: boolean;
  parts: MessagePart[];
  allMessages: MessageItem[];
  messageIndex: number;
  cid: string;
  fallbackText: string;
  onOpenArtifact: (path: string) => void;
  onUse: (text: string) => void;
  onRead?: (identifier: string) => void;
  projectId?: string;
  onOpenReplication?: (runId?: string) => void;
  onOpenSettings?: (tab?: 'chat' | 'appearance') => void;
  onSaveEvidence?: (text: string, title?: string) => Promise<boolean> | void;
  onSendToPaper?: (text: string) => void;
  onOpenSideChat?: () => void;
  onRegenerate?: () => void;
  onOpenEvidencePeek?: (target: EvidencePeekTarget) => void;
  steerLog?: { id: string; text: string; ts: number }[];
}> = ({
  parts,
  allMessages,
  messageIndex,
  fallbackText,
  onOpenArtifact,
  cid,
  onUse,
  onRead,
  projectId,
  onOpenReplication,
  onOpenSettings,
  onSaveEvidence,
  onSendToPaper,
  onOpenSideChat,
  onRegenerate,
  onOpenEvidencePeek,
  steerLog,
  latest,
  isMessageRunning,
}) => {
  const progress = parts.find((p) => p.type === 'research_progress') as Progress | undefined;
  const [copied, setCopied] = useState(false);
  const [savedEvidence, setSavedEvidence] = useState(false);
  const [savingEvidence, setSavingEvidence] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [highlightedPaperNum, setHighlightedPaperNum] = useState<number | null>(null);
  const [proofModal, setProofModal] = useState<ProofModalState | null>(null);
  const [inspectEvidence, setInspectEvidence] = useState<{ eid: string; el: HTMLElement | null } | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const exportMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  useEffect(() => {
    if (!exportOpen) return;
    const onDown = (e: MouseEvent) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target as Node)) {
        setExportOpen(false);
      }
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [exportOpen]);

  const textParts = useMemo(() => parts.filter((p) => p.type === 'text' && p.text), [parts]);
  const textBody = useMemo(
    () =>
      textParts.length > 0
        ? textParts.map((p) => p.text).join('\n\n')
        : fallbackText || '',
    [textParts, fallbackText],
  );
  const artifacts = useMemo(() => parts.filter((p) => p.type === 'artifact' && p.path), [parts]);
  // Move sources out of inline pre-answer position so conclusions always lead cleanly
  const sourceParts = useMemo(() => parts.filter((p) => p.type === 'sources' && p.result), [parts]);
  const stepParts = useMemo(
    () => parts.filter((p) => p.type !== 'artifact' && p.type !== 'sources' && p.type !== 'research_progress'),
    [parts],
  );
  const groupedSteps = useMemo(() => groupStepParts(stepParts), [stepParts]);
  const lastTextPartId = textParts.length > 0 ? textParts[textParts.length - 1].id : null;

  // Index literature papers & tool evidence across current message (and prior sources as fallback) for inline citation proof
  const { citationMap, paperByNumber, toolByEvidenceId } = useMemo(() => {
    const map: Record<string, CitationLookupItem> = Object.create(null);
    const papersMap = new Map<number, LiteraturePaper>();
    const toolsMap = new Map<string, MessagePart>();

    const indexSourcesFrom = (srcList: MessagePart[]) => {
      for (const sp of srcList) {
        if (sp.type !== 'sources' || !sp.result) continue;
        for (const paper of sp.result.papers) {
          const numKey = String(paper.number);
          if (!papersMap.has(paper.number)) {
            papersMap.set(paper.number, paper);
          }
          if (!map[numKey]) {
            const meta = [paper.year, paper.venue, paper.authors.slice(0, 3).join(', ')].filter(Boolean).join(' · ');
            map[numKey] = {
              key: numKey,
              kind: 'paper',
              label: numKey,
              title: paper.title,
              meta,
              snippet: paper.abstract ? paper.abstract.slice(0, 220) : paper.doi ? `DOI: ${paper.doi}` : undefined,
              url: paper.url,
              doi: paper.doi,
              paperNumber: paper.number,
              sourceFolder: sp.result.folder,
            };
          }
        }
      }
    };

    // The final answer is authoritative, including when older tool frames reused an index.
    const structured = [...parts].reverse().flatMap((p) => p.type === 'text' ? p.citations || [] : [])
      .concat(parts.flatMap((p) => p.type === 'tool' ? p.citations || [] : []));
    for (const source of structured) {
      const key = String(source.index);
      const item: CitationLookupItem = {
        kind: 'paper', key, source, label: source.label, title: source.title,
        snippet: source.exact_quote, doi: source.doi,
        meta: [source.year, source.page_number ? '第 ' + source.page_number + ' 页' : '摘要', source.doi].filter(Boolean).join(' · '),
      };
      map[key] ??= item;
      if (source.label) {
        map[source.label] ??= item;
        map[source.label.replace(/^\[|\]$/g, '')] ??= item;
      }
    }
    indexSourcesFrom(parts);
    // Fallback to earlier sources in conversation if current turn references prior numbered papers
    if (!structured.length && papersMap.size === 0) {
      for (let i = messageIndex - 1; i >= 0; i--) {
        const mParts = allMessages[i].parts || [];
        if (mParts.some((p) => p.type === 'sources' && p.result)) {
          indexSourcesFrom(mParts);
          break;
        }
      }
    }

    for (const p of parts) {
      if (p.type === 'tool' && p.evidence_id) {
        const eid = p.evidence_id.toUpperCase();
        toolsMap.set(eid, p);
        const hint = getToolTargetHint(p);
        map[eid] = {
          key: eid,
          kind: 'evidence',
          label: eid,
          title: `${getToolSemanticLabel(p.name)}${hint ? ` · ${hint}` : ''}`,
          meta: p.status === 'error' || p.error ? '执行异常' : '工具证据已记录',
          snippet: p.summary || p.output?.slice(0, 220),
          evidenceId: eid,
        };
      }
    }

    return { citationMap: map, paperByNumber: papersMap, toolByEvidenceId: toolsMap };
  }, [parts, allMessages, messageIndex]);

  // Extra optimistic steers that haven't been echoed as steer_ parts yet
  const unrenderedSteers = useMemo(() => {
    if (!latest || !steerLog?.length) return [];
    const echoed = new Set(
      parts.filter(isSteerPart).map((p) => extractSteerText(p.text)),
    );
    return steerLog.filter((item) => !echoed.has(item.text.trim()));
  }, [latest, steerLog, parts]);

  const handleCitationClick = (
    citation: CitationLookupItem | null,
    rawToken: string,
    anchorEl: HTMLElement,
  ) => {
    if (citation?.kind === 'evidence' && citation.evidenceId) {
      if (projectId && progress?.run_id) {
        setInspectEvidence({ eid: citation.evidenceId, el: anchorEl });
        return;
      }
      const toolPart = toolByEvidenceId.get(citation.evidenceId);
      setProofModal({ rawToken, citation, toolPart });
      return;
    }
    if (citation?.kind === 'paper' && citation.paperNumber != null) {
      const paper = paperByNumber.get(citation.paperNumber);
      setHighlightedPaperNum(citation.paperNumber);
      if (paper && onOpenEvidencePeek) {
        onOpenEvidencePeek({
          title: paper.title,
          year: paper.year,
          doi: paper.doi,
          abstract: paper.abstract,
          url: paper.url,
          authors: paper.authors,
          venue: paper.venue,
          sourceScope: 'abstract',
          status: 'abstract',
        });
        return;
      }
      setProofModal({ rawToken, citation, paper });
      return;
    }
    if (citation?.source && onOpenEvidencePeek) {
      const src = citation.source;
      onOpenEvidencePeek({
        paperId: src.paper_id || undefined,
        title: src.title || citation.title || rawToken,
        year: src.year ?? undefined,
        doi: src.doi || citation.doi,
        pageNumber: src.page_number ?? undefined,
        exactQuote: src.exact_quote || citation.snippet,
        sourceScope: src.page_number ? 'fulltext' : 'abstract',
        status: src.page_number ? 'fulltext' : 'abstract',
      });
      return;
    }
    setProofModal({ rawToken, citation });
  };

  const handleCopy = () => {
    navigator.clipboard.writeText(textBody).catch(() => {});
    setCopied(true);
    if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => setCopied(false), 1500);
  };

  const handleSaveEvidenceClick = async () => {
    if (!onSaveEvidence || !textBody || savingEvidence) return;
    setSavingEvidence(true);
    try {
      const firstHeading = /^#{1,3}\s+(.+)$/m.exec(textBody)?.[1]?.trim();
      const ok = await onSaveEvidence(textBody, firstHeading);
      if (ok !== false) {
        setSavedEvidence(true);
        window.setTimeout(() => setSavedEvidence(false), 2600);
      }
    } finally {
      setSavingEvidence(false);
    }
  };

  return (
    <div className="space-y-2.5 group">
      {progress && (
        <LoopProgress
          progress={progress}
          cid={cid}
          latest={latest}
          parts={parts}
          projectId={projectId}
          onOpenReplication={onOpenReplication}
          onOpenSettings={onOpenSettings}
        />
      )}

      {groupedSteps.map((grp) => {
        if (grp.kind === 'activity') {
          return (
            <ActivitySegment
              key={grp.key}
              items={grp.items}
              totalParts={stepParts.length}
              isMessageRunning={isMessageRunning}
            />
          );
        }
        const { part, partIndex } = grp;
        if (isSteerPart(part)) {
          return <SteerGuidanceStrip key={part.id} text={extractSteerText(part.text)} />;
        }
        if (part.type === 'council' && part.council) {
          return (
            <CouncilView
              key={part.id}
              council={part.council}
              showSynthesis={false}
              onOpenSettings={onOpenSettings ? () => onOpenSettings('chat') : undefined}
            />
          );
        }
        if (part.type === 'cli_run') {
          return <CliRunCard key={part.id} part={part} />;
        }
        if (part.type === 'agent_plan' && part.todos) {
          return <AgentPlanCard key={part.id} todos={part.todos} />;
        }
        if (part.type === 'tool' && part.status === 'pending') {
          return <CommandDecision key={part.id} cid={cid} part={part} />;
        }
        if (part.type === 'agent_stage') {
          return (
            <div
              key={part.id}
              className="flex items-center gap-2 rounded-lg px-2 py-1 text-[12.5px]"
              style={{ color: 'var(--dl-text-secondary)' }}
            >
              {part.status === 'running' ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
              ) : part.status === 'done' ? (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />
              ) : (
                <XCircle className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-err)' }} />
              )}
              <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                {part.agent}
              </span>
              <span style={{ color: 'var(--dl-text-muted)' }}>{part.label}</span>
              {part.seconds !== undefined && (
                <span className="ml-auto text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                  {part.seconds}s
                </span>
              )}
            </div>
          );
        }
        if (part.type === 'reasoning' && part.text) {
          return (
            <ReasoningAccordion
              key={part.id}
              text={part.text}
              isStreaming={isMessageRunning && part.status !== 'done' && (part.status === 'running' || partIndex === stepParts.length - 1)}
            />
          );
        }
        if (part.type === 'tool') {
          return <ToolPartCard key={part.id} part={part} />;
        }
        if (part.type === 'text' && part.text) {
          return (
            <div key={part.id} style={part.error ? { color: 'var(--dl-status-err)' } : undefined}>
              <MarkdownRenderer
                content={part.text}
                isStreaming={isMessageRunning && part.id === lastTextPartId}
                citations={citationMap}
                onCitationClick={handleCitationClick}
              />
            </div>
          );
        }
        return null;
      })}

      {unrenderedSteers.map((st) => (
        <SteerGuidanceStrip key={st.id} text={st.text} />
      ))}

      {!stepParts.some((p) => p.type === 'text') && fallbackText && (
        <MarkdownRenderer
          content={fallbackText}
          isStreaming={isMessageRunning}
          citations={citationMap}
          onCitationClick={handleCitationClick}
        />
      )}

      {artifacts.length > 0 && (
        <div className="pt-1 flex flex-wrap gap-2">
          {artifacts.map((art) => (
            <button
              key={art.id}
              type="button"
              onClick={() => art.path && onOpenArtifact(art.path)}
              className="dl-card flex items-center gap-2.5 rounded-xl px-3.5 py-2 text-left transition hover:border-[var(--dl-border-strong)] hover:bg-[var(--dl-subtle)]"
            >
              <ArtifactIcon kind={art.preview_kind} />
              <div className="min-w-0">
                <div className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                  {art.name || art.path}
                </div>
                <div className="text-[11.5px] font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                  {art.path}
                </div>
              </div>
            </button>
          ))}
        </div>
      )}

      {/* Compact Sources Strip Placed Below Conclusions */}
      {sourceParts.length > 0 && (
        <div className="pt-1 space-y-2">
          {sourceParts.map((sp) => (
            <Sources
              key={sp.id}
              result={sp.result!}
              cid={cid}
              onUse={onUse}
              onRead={onRead}
              highlightedNumber={highlightedPaperNum}
              onInspectPaper={(paper) => {
                if (onOpenEvidencePeek) {
                  onOpenEvidencePeek({
                    title: paper.title,
                    year: paper.year,
                    doi: paper.doi,
                    abstract: paper.abstract,
                    url: paper.url,
                    authors: paper.authors,
                    venue: paper.venue,
                    sourceScope: 'abstract',
                    status: 'abstract',
                  });
                  return;
                }
                setProofModal({
                  rawToken: `[${paper.number}]`,
                  citation: citationMap[String(paper.number)] || null,
                  paper,
                });
              }}
            />
          ))}
        </div>
      )}

      {/* Persistent Quiet Research Action Bar on Latest Reply */}
      {textBody && !isMessageRunning && (
        <div
          data-testid={latest ? 'latest-assistant-actions' : 'assistant-actions'}
          className={`pt-1 flex flex-wrap items-center gap-1 relative transition-opacity duration-150 ${
            latest || exportOpen || copied || savedEvidence
              ? 'opacity-100'
              : 'opacity-70 group-hover:opacity-100 group-focus-within:opacity-100'
          }`}
        >
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 text-[12px] px-2 py-1 rounded-md transition hover:bg-[var(--dl-hover)]"
            style={{ color: copied ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)' }}
          >
            {copied ? <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-status-ok)' }} /> : <Copy className="h-3.5 w-3.5" />}
            <span>{copied ? '已复制' : '复制'}</span>
          </button>

          <div ref={exportMenuRef} className="relative">
            <button
              type="button"
              onClick={() => setExportOpen((v) => !v)}
              className="inline-flex items-center gap-1 text-[12px] px-2 py-1 rounded-md transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <Download className="h-3.5 w-3.5" />
              <span>导出 MD/Word</span>
            </button>
            {exportOpen && (
              <div className="dl-popover dl-pop-in absolute left-0 bottom-8 z-20 w-40 rounded-lg py-1 text-[12.5px]">
                {(['md', 'docx', 'txt'] as const).map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => {
                      setExportOpen(false);
                      api.exportMarkdown(textBody, fmt, 'probelab_research_report').catch(() => {});
                    }}
                    className="w-full text-left px-3 py-1.5 hover:bg-[var(--dl-sel)] transition"
                    style={{ color: 'var(--dl-text)' }}
                  >
                    {fmt === 'docx' ? 'Word 文档 (.docx)' : fmt === 'md' ? 'Markdown (.md)' : '纯文本 (.txt)'}
                  </button>
                ))}
              </div>
            )}
          </div>

          {onSaveEvidence && (
            <button
              type="button"
              disabled={savingEvidence}
              onClick={() => void handleSaveEvidenceClick()}
              className="inline-flex items-center gap-1 text-[12px] px-2 py-1 rounded-md transition hover:bg-[var(--dl-hover)] disabled:opacity-50"
              style={{ color: savedEvidence ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)' }}
            >
              {savingEvidence ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : savedEvidence ? (
                <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-status-ok)' }} />
              ) : (
                <BookmarkPlus className="h-3.5 w-3.5" />
              )}
              <span>{savedEvidence ? '已沉淀证据' : '沉淀为项目证据'}</span>
            </button>
          )}

          {onSendToPaper && (
            <button
              type="button"
              onClick={() => onSendToPaper(textBody)}
              className="inline-flex items-center gap-1 text-[12px] px-2 py-1 rounded-md transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <BookOpen className="h-3.5 w-3.5" />
              <span>带入论文工坊</span>
            </button>
          )}

          {onOpenSideChat && (
            <button
              type="button"
              onClick={onOpenSideChat}
              className="inline-flex items-center gap-1 text-[12px] px-2 py-1 rounded-md transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <MessageSquareDashed className="h-3.5 w-3.5" />
              <span>旁白深问</span>
            </button>
          )}

          {latest && onRegenerate && (
            <button
              type="button"
              onClick={onRegenerate}
              className="inline-flex items-center gap-1 text-[12px] px-2 py-1 rounded-md transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>重新生成</span>
            </button>
          )}
        </div>
      )}

      {inspectEvidence && projectId && (
        <EvidenceInspectorDrawer
          projectId={projectId}
          conversationId={cid}
          evidenceId={inspectEvidence.eid}
          runId={progress?.run_id || ''}
          returnFocusTo={inspectEvidence.el}
          onClose={() => setInspectEvidence(null)}
        />
      )}

      {proofModal && createPortal(
        <CitationProofDrawer
          state={proofModal}
          onClose={() => setProofModal(null)}
          onUse={onUse}
          onRead={onRead}
        />,
        document.body,
      )}
    </div>
  );
};

export const MessageStream: React.FC<Props> = ({
  messages,
  liveParts,
  isRunning,
  onOpenArtifact,
  onUse,
  onRead,
  projectId,
  onOpenReplication,
  onOpenSettings,
  onSaveEvidence,
  onSendToPaper,
  onOpenSideChat,
  onRegenerate,
  onOpenEvidencePeek,
  steerLog,
}) => {
  return (
    <div className="space-y-5 pb-2">
      {messages.map((msg, idx) => {
        const isLastAssistantRunning = isRunning && msg.role === 'assistant' && idx === messages.length - 1;
        const effectiveParts = isLastAssistantRunning ? liveParts : msg.parts || [];

        if (msg.role === 'user') {
          return (
            <div key={msg.id} className="flex justify-end dl-fade-up">
              <div
                className="max-w-[78%] rounded-2xl rounded-tr-sm border px-4 py-2.5 text-[14.5px] leading-relaxed whitespace-pre-wrap break-words"
                style={{
                  background: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              >
                {msg.content}
                {Array.isArray(msg.metadata.attachments) && msg.metadata.attachments.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {msg.metadata.attachments.map((path: string) => (
                      <button
                        key={path}
                        type="button"
                        onClick={() => onOpenArtifact(path)}
                        className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[12px] font-mono hover:underline"
                        style={{
                          background: 'var(--dl-card)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text-secondary)',
                        }}
                      >
                        <Paperclip className="h-3 w-3" />
                        {path}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          );
        }

        return (
          <div key={msg.id} className="min-w-0 dl-fade-up">
            {isLastAssistantRunning && effectiveParts.length === 0 ? (
              <WaitingStageStrip />
            ) : (
              <AssistantPartsView
                latest={idx === messages.length - 1}
                isMessageRunning={isLastAssistantRunning}
                parts={effectiveParts}
                allMessages={messages}
                messageIndex={idx}
                cid={msg.conversation_id}
                onUse={onUse}
                onRead={onRead}
                projectId={projectId}
                onOpenReplication={onOpenReplication}
                onOpenSettings={onOpenSettings}
                onSaveEvidence={onSaveEvidence}
                onSendToPaper={onSendToPaper}
                onOpenSideChat={onOpenSideChat}
                onRegenerate={onRegenerate}
                onOpenEvidencePeek={onOpenEvidencePeek}
                steerLog={steerLog}
                fallbackText={msg.content}
                onOpenArtifact={onOpenArtifact}
              />
            )}
          </div>
        );
      })}
    </div>
  );
};
