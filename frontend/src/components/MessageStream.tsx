import React, { useState } from 'react';
import {
  Brain,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  Copy,
  Download,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  ListChecks,
  Loader2,
  Paperclip,
  Presentation,
  ShieldCheck,
  Terminal,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import type { AgentPlanTodo, MessageItem, MessagePart } from '../types';
import { CouncilView } from './CouncilView';
import { MarkdownRenderer } from './MarkdownRenderer';
import { LoopProgress, type Progress } from './ResearchLoop';
import { CommandDecision, Sources } from './ResearchResults';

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
}

const ArtifactIcon: React.FC<{ kind?: string }> = ({ kind }) => {
  if (kind === 'pptx') return <Presentation className="h-4 w-4 text-amber-500" />;
  if (kind === 'svg' || kind === 'image') return <ImageIcon className="h-4 w-4 text-emerald-500" />;
  if (kind === 'table') return <FileSpreadsheet className="h-4 w-4 text-cyan-500" />;
  if (kind === 'code' || kind === 'latex' || kind === 'json') return <FileCode2 className="h-4 w-4 text-violet-500" />;
  return <FileText className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />;
};

const DiffBlock: React.FC<{ diff: string }> = ({ diff }) => {
  const lines = diff.split('\n');
  return (
    <div
      className="rounded-xl border overflow-x-auto font-mono text-[12px] leading-relaxed py-2"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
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
                ? 'rgba(16, 185, 129, 0.14)'
                : isDel
                  ? 'rgba(244, 63, 94, 0.14)'
                  : undefined,
              color: isAdd
                ? '#059669'
                : isDel
                  ? '#e11d48'
                  : isHunk
                    ? 'var(--dl-accent)'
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

const AgentPlanCard: React.FC<{ todos: AgentPlanTodo[] }> = ({ todos }) => {
  if (!todos.length) return null;
  const doneCount = todos.filter((t) => t.status === 'done').length;
  return (
    <div
      className="my-2 rounded-2xl border p-3.5 space-y-2"
      style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)' }}
    >
      <div className="flex items-center justify-between gap-2 text-[13px] font-semibold" style={{ color: 'var(--dl-text)' }}>
        <span className="inline-flex items-center gap-1.5">
          <ListChecks className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
          <span>执行计划</span>
        </span>
        <span className="font-mono text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
          {doneCount}/{todos.length}
        </span>
      </div>
      <div className="space-y-1.5">
        {todos.map((item) => (
          <div key={item.id} className="flex items-start gap-2 text-[13px]">
            {item.status === 'done' ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0 mt-0.5" />
            ) : item.status === 'in_progress' ? (
              <Loader2 className="h-4 w-4 animate-spin shrink-0 mt-0.5" style={{ color: 'var(--dl-accent)' }} />
            ) : item.status === 'blocked' ? (
              <XCircle className="h-4 w-4 text-rose-500 shrink-0 mt-0.5" />
            ) : (
              <Circle className="h-4 w-4 shrink-0 mt-0.5" style={{ color: 'var(--dl-text-muted)' }} />
            )}
            <span
              className={item.status === 'done' ? 'line-through opacity-70' : ''}
              style={{ color: item.status === 'in_progress' ? 'var(--dl-text)' : 'var(--dl-text-secondary)' }}
            >
              {item.task}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};

const ToolPartCard: React.FC<{ part: MessagePart }> = ({ part }) => {
  const isTerminalTool = part.name === 'run_shell' || part.name === 'run_python';
  const running = part.status === 'running';
  const [open, setOpen] = useState(Boolean((isTerminalTool && running) || part.diff));
  const failed = part.status !== 'done' || part.error;

  const summaryHint = (() => {
    if (!part.input) return '';
    if (part.name === 'run_shell' && typeof part.input.command === 'string') return `$ ${part.input.command}`;
    if (part.name === 'run_python' && typeof part.input.script_path === 'string') return `python ${part.input.script_path}`;
    if (typeof part.input.path === 'string') return part.input.path;
    if (typeof part.input.pattern === 'string') return part.input.pattern;
    if (typeof part.input.query === 'string') return part.input.query;
    return Object.values(part.input)
      .map((v) => (typeof v === 'string' ? v : JSON.stringify(v)))
      .join(' · ')
      .slice(0, 80);
  })();

  return (
    <div
      className="my-2 rounded-2xl border overflow-hidden"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-2.5 px-3.5 py-2.5 text-left text-[13.5px] transition hover:bg-[var(--dl-hover)]"
      >
        <div className="flex items-center gap-2 min-w-0">
          {running ? (
            <Loader2 className="h-4 w-4 animate-spin shrink-0" style={{ color: 'var(--dl-accent)' }} />
          ) : failed ? (
            <XCircle className="h-4 w-4 text-rose-500 shrink-0" />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0" />
          )}
          <Terminal className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          <span className="font-mono font-medium shrink-0" style={{ color: 'var(--dl-text)' }}>
            {part.evidence_id && `[${part.evidence_id}] `}
            {part.name}
          </span>
          {summaryHint && (
            <span className="font-mono truncate max-w-[340px] text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              {summaryHint}
            </span>
          )}
        </div>
        {open ? (
          <ChevronDown className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
        ) : (
          <ChevronRight className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
        )}
      </button>
      {(open || (isTerminalTool && running && Boolean(part.output))) && (
        <div
          className="border-t px-4 py-3 text-[13px] space-y-2.5"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
        >
          {part.diff && (
            <div>
              <div className="text-[12px] font-medium mb-1" style={{ color: 'var(--dl-text-muted)' }}>
                文件变更 Diff
              </div>
              <DiffBlock diff={part.diff} />
            </div>
          )}
          {part.input && !part.diff && (
            <div>
              <div className="text-[12px] font-medium mb-1" style={{ color: 'var(--dl-text-muted)' }}>
                输入参数
              </div>
              <pre
                className="font-mono text-[12.5px] whitespace-pre-wrap break-all max-h-44 overflow-auto"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                {JSON.stringify(part.input, null, 2)}
              </pre>
            </div>
          )}
          {part.output && (
            <div>
              <div className="text-[12px] font-medium mb-1 flex items-center justify-between" style={{ color: 'var(--dl-text-muted)' }}>
                <span>{isTerminalTool ? (running ? '实时终端输出…' : '终端输出') : '输出结果'}</span>
              </div>
              <pre
                className="font-mono text-[12.5px] whitespace-pre-wrap break-words max-h-64 overflow-auto rounded-xl p-2.5 border"
                style={{
                  borderColor: 'var(--dl-border)',
                  backgroundColor: 'var(--dl-subtle)',
                  color: 'var(--dl-text-secondary)',
                }}
              >
                {part.output}
              </pre>
            </div>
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
      className="my-2 rounded-2xl border overflow-hidden"
      style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)' }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-left text-[13.5px] transition hover:bg-[var(--dl-hover)]"
      >
        <div className="flex items-center gap-2 min-w-0">
          {running ? (
            <Loader2 className="h-4 w-4 animate-spin shrink-0" style={{ color: 'var(--dl-accent)' }} />
          ) : failed ? (
            <XCircle className="h-4 w-4 text-rose-500 shrink-0" />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0" />
          )}
          <Terminal className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />
          <span className="font-semibold" style={{ color: 'var(--dl-text)' }}>
            {part.agent || 'CLI Agent'}
          </span>
          {part.model && (
            <span
              className="font-mono text-[12px] px-2 py-0.5 rounded-md"
              style={{ backgroundColor: 'var(--dl-card)', color: 'var(--dl-text-secondary)' }}
            >
              {part.model}
            </span>
          )}
          {part.effort && (
            <span className="text-[12px] uppercase" style={{ color: 'var(--dl-text-muted)' }}>
              {part.effort}
            </span>
          )}
          {part.privacy?.total_masked ? (
            <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11.5px] bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
              <ShieldCheck className="h-3 w-3" /> 护盾脱敏 {part.privacy.total_masked} 处
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-2 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
          {part.elapsed_ms ? <span>{(part.elapsed_ms / 1000).toFixed(1)}s</span> : null}
          {part.exit_code !== null && part.exit_code !== undefined && <span>exit {part.exit_code}</span>}
          {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
        </div>
      </button>

      {open && (
        <div
          className="border-t px-4 py-3 text-[12.5px] space-y-2"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
        >
          {part.command && (
            <div className="font-mono text-[12px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
              $ {part.command}
            </div>
          )}
          {part.worktree_path && (
            <div className="font-mono text-[12px]" style={{ color: 'var(--dl-accent)' }}>
              Worktree 隔离目录：{part.worktree_path}
            </div>
          )}
          {part.output && (
            <pre
              className="font-mono text-[12px] whitespace-pre-wrap break-words max-h-72 overflow-y-auto rounded-xl p-3 border"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text-secondary)',
              }}
            >
              {part.output}
            </pre>
          )}
        </div>
      )}
    </div>
  );
};

const ReasoningAccordion: React.FC<{ text: string }> = ({ text }) => {
  const [open, setOpen] = useState(false);
  return (
    <div
      className="my-2 rounded-2xl border overflow-hidden"
      style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-2 px-3.5 py-2.5 text-[13.5px] transition hover:bg-[var(--dl-hover)]"
        style={{ color: 'var(--dl-text-secondary)' }}
      >
        <span className="flex items-center gap-2 font-medium">
          <Brain className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
          <span>深度思考与规划</span>
        </span>
        {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
      </button>
      {open && (
        <div
          className="border-t px-4 py-3 text-[13.5px] whitespace-pre-wrap leading-relaxed max-h-64 overflow-auto"
          style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)', background: 'var(--dl-card)' }}
        >
          {text}
        </div>
      )}
    </div>
  );
};

const AssistantPartsView: React.FC<{
  latest: boolean;
  parts: MessagePart[];
  cid: string;
  fallbackText: string;
  onOpenArtifact: (path: string) => void;
  onUse: (text: string) => void;
  onRead?: (identifier: string) => void;
  projectId?: string;
  onOpenReplication?: (runId?: string) => void;
  onOpenSettings?: (tab?: 'chat' | 'appearance') => void;
}> = ({ parts, fallbackText, onOpenArtifact, cid, onUse, onRead, projectId, onOpenReplication, onOpenSettings, latest }) => {
  const progress = parts.find((p) => p.type === 'research_progress') as Progress | undefined;
  const [copied, setCopied] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);

  const textBody =
    fallbackText ||
    parts
      .filter((p) => p.type === 'text' && p.text)
      .map((p) => p.text)
      .join('\n\n') ||
    fallbackText;
  const artifacts = parts.filter((p) => p.type === 'artifact' && p.path);
  const stepParts = parts.filter((p) => p.type !== 'artifact');

  const handleCopy = () => {
    navigator.clipboard.writeText(textBody).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="space-y-3">
      {stepParts.map((part) => {
        if (part.type === 'sources' && part.result) {
          return <Sources key={part.id} result={part.result} cid={cid} onUse={onUse} onRead={onRead} />;
        }
        if (part.type === 'council' && part.council) {
          return <CouncilView key={part.id} council={part.council} showSynthesis={false} />;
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
              className="flex items-center gap-2.5 rounded-xl border px-3.5 py-2 text-[13.5px]"
              style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}
            >
              {part.status === 'running' ? (
                <Loader2 className="h-4 w-4 animate-spin shrink-0" style={{ color: 'var(--dl-accent)' }} />
              ) : part.status === 'done' ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0" />
              ) : (
                <XCircle className="h-4 w-4 text-rose-500 shrink-0" />
              )}
              <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                {part.agent}
              </span>
              <span style={{ color: 'var(--dl-text-secondary)' }}>{part.label}</span>
              {part.seconds !== undefined && (
                <span className="ml-auto text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  {part.seconds} 秒
                </span>
              )}
            </div>
          );
        }
        if (part.type === 'reasoning' && part.text) {
          return <ReasoningAccordion key={part.id} text={part.text} />;
        }
        if (part.type === 'tool') {
          return <ToolPartCard key={part.id} part={part} />;
        }
        if (part.type === 'text' && part.text) {
          return (
            <div key={part.id} className={part.error ? 'text-rose-600 dark:text-rose-300' : ''}>
              <MarkdownRenderer content={part.text} />
            </div>
          );
        }
        return null;
      })}

      {!stepParts.some((p) => p.type === 'text') && fallbackText && <MarkdownRenderer content={fallbackText} />}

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

      {artifacts.length > 0 && (
        <div className="pt-2 flex flex-wrap gap-2.5">
          {artifacts.map((art) => (
            <button
              key={art.id}
              type="button"
              onClick={() => art.path && onOpenArtifact(art.path)}
              className="dl-card group flex items-center gap-2.5 rounded-2xl px-4 py-2.5 text-left transition hover:border-[var(--dl-border-strong)]"
            >
              <ArtifactIcon kind={art.preview_kind} />
              <div>
                <div className="text-[14px] font-medium" style={{ color: 'var(--dl-text)' }}>
                  {art.name || art.path}
                </div>
                <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                  {art.path} · 点击右侧分屏预览
                </div>
              </div>
            </button>
          ))}
        </div>
      )}

      {textBody && (
        <div className="pt-1 flex items-center gap-2 relative">
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1.5 text-[13px] px-2.5 py-1 rounded-lg transition hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-muted)' }}
          >
            {copied ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
            {copied ? '已复制' : '复制'}
          </button>
          <div className="relative">
            <button
              type="button"
              onClick={() => setExportOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 text-[13px] px-2.5 py-1 rounded-lg transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <Download className="h-3.5 w-3.5" />
              导出报告
            </button>
            {exportOpen && (
              <div className="dl-popover dl-pop-in absolute left-0 top-9 z-20 w-44 rounded-2xl py-1.5 text-[13.5px]">
                {(['docx', 'md', 'txt'] as const).map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => {
                      setExportOpen(false);
                      api.exportMarkdown(textBody, fmt, 'probelab_research_report').catch(() => {});
                    }}
                    className="w-full text-left px-3.5 py-2 hover:bg-[var(--dl-hover)] transition"
                    style={{ color: 'var(--dl-text)' }}
                  >
                    {fmt === 'docx' ? 'Word 文档 (.docx)' : fmt === 'md' ? 'Markdown (.md)' : '纯文本 (.txt)'}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export const MessageStream: React.FC<Props> = ({ messages, liveParts, isRunning, onOpenArtifact, onUse, onRead, projectId, onOpenReplication, onOpenSettings }) => {
  return (
    <div className="space-y-8 pb-6">
      {messages.map((msg, idx) => {
        const isLastAssistantRunning = isRunning && msg.role === 'assistant' && idx === messages.length - 1;
        const effectiveParts = isLastAssistantRunning ? liveParts : msg.parts || [];

        if (msg.role === 'user') {
          return (
            <div key={msg.id} className="flex justify-end dl-fade-up">
              <div
                className="max-w-[82%] rounded-3xl rounded-tr-md px-5 py-3.5 text-[15px] leading-relaxed whitespace-pre-wrap break-words"
                style={{
                  background: 'var(--dl-subtle)',
                  color: 'var(--dl-text)',
                }}
              >
                {msg.content}
                {Array.isArray(msg.metadata.attachments) && msg.metadata.attachments.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {msg.metadata.attachments.map((path: string) => (
                      <button
                        key={path}
                        type="button"
                        onClick={() => onOpenArtifact(path)}
                        className="inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[12.5px] font-mono hover:underline"
                        style={{
                          background: 'var(--dl-card)',
                          borderColor: 'var(--dl-border-strong)',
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
              <div className="flex items-center gap-2.5 py-2 text-[14px]" style={{ color: 'var(--dl-text-secondary)' }}>
                <Loader2 className="h-4 w-4 animate-spin" style={{ color: 'var(--dl-accent)' }} />
                <span>正在思考与规划研究路径…</span>
              </div>
            ) : (
              <AssistantPartsView
                latest={idx === messages.length - 1}
                parts={effectiveParts}
                cid={msg.conversation_id}
                onUse={onUse}
                onRead={onRead}
                projectId={projectId}
                onOpenReplication={onOpenReplication}
                onOpenSettings={onOpenSettings}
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
