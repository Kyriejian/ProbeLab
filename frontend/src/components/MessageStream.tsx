import React, { useEffect, useMemo, useRef, useState } from 'react';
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
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-code-bg)' }}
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

const AgentPlanCard: React.FC<{ todos: AgentPlanTodo[] }> = ({ todos }) => {
  if (!todos.length) return null;
  const doneCount = todos.filter((t) => t.status === 'done').length;
  return (
    <div
      className="my-1.5 rounded-lg border px-3 py-2.5 space-y-2"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-code-bg)' }}
    >
      <div className="flex items-center justify-between gap-2 text-[12.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
        <span className="inline-flex items-center gap-1.5">
          <ListChecks className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-secondary)' }} />
          <span>执行计划</span>
        </span>
        <span className="font-mono text-[11.5px] tabular-nums" style={{ color: 'var(--dl-text-muted)' }}>
          {doneCount}/{todos.length}
        </span>
      </div>
      <div className="space-y-1">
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
      .slice(0, 88);
  })();

  const expanded = open || (isTerminalTool && running && Boolean(part.output));

  return (
    <div
      className="my-1 rounded-lg border overflow-hidden"
      style={{
        borderColor: expanded ? 'var(--dl-border)' : 'transparent',
        backgroundColor: expanded ? 'var(--dl-card)' : 'transparent',
      }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg text-left text-[12.5px] transition hover:bg-[var(--dl-hover)]"
      >
        <div className="flex items-center gap-1.5 min-w-0">
          {running ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
          ) : failed ? (
            <XCircle className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-err)' }} />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 opacity-75" style={{ color: 'var(--dl-status-ok)' }} />
          )}
          <span className="font-mono font-medium shrink-0" style={{ color: 'var(--dl-text-secondary)' }}>
            {part.evidence_id && `[${part.evidence_id}] `}
            {part.name}
          </span>
          {summaryHint && (
            <span className="font-mono truncate max-w-[420px] text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              {summaryHint}
            </span>
          )}
        </div>
        {expanded ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0 opacity-60" style={{ color: 'var(--dl-text-muted)' }} />
        )}
      </button>

      {expanded && (
        <div
          className="border-t px-3 py-2.5 text-[12px] space-y-2"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-code-bg)' }}
        >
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
            <div
              className={part.input && !part.diff ? 'border-t pt-2' : ''}
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <pre
                className="font-mono text-[11.5px] whitespace-pre-wrap break-words max-h-[234px] overflow-auto"
                style={{ color: 'var(--dl-text-secondary)' }}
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
      className="my-1.5 rounded-lg border overflow-hidden"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-left text-[12.5px] transition hover:bg-[var(--dl-hover)]"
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
            {part.agent || 'CLI Agent'}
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
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-code-bg)' }}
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
        }, 1000);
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
          {isStreaming
            ? '正在思考…'
            : elapsedSec > 0
              ? `思考过程 · ${elapsedSec}s`
              : '思考过程'}
        </span>
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
      </button>
      {open && (
        <div
          className="mt-1 ml-2 border-l-2 pl-3.5 py-1 text-[13px] whitespace-pre-wrap leading-relaxed max-h-64 overflow-auto"
          style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
        >
          {text}
        </div>
      )}
    </div>
  );
};

const isActivityPart = (part: MessagePart): boolean => {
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
    items.some(({ part, partIndex }) => part.type === 'reasoning' && partIndex === totalParts - 1);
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
      }, 600);
      return () => window.clearTimeout(t);
    }
  }, [live]);

  const stats = useMemo(() => {
    let think = 0;
    let calls = 0;
    let errs = 0;
    for (const { part } of items) {
      if (part.type === 'reasoning') think += 1;
      else if (part.type === 'tool' || part.type === 'cli_run') {
        calls += 1;
        if (part.error || part.status === 'error') errs += 1;
      } else if (part.type === 'agent_stage' && part.status === 'error') {
        errs += 1;
      }
    }
    return { think, calls, errs };
  }, [items]);

  const detailHint = useMemo(() => {
    const bits: string[] = [];
    if (stats.think > 0) bits.push('含思考');
    if (stats.calls > 0) bits.push(`${stats.calls} 次调用`);
    return bits.join(' · ');
  }, [stats]);

  return (
    <div className="my-1">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => {
          userToggledRef.current = true;
          setOpen((v) => !v);
        }}
        className="inline-flex flex-wrap items-center gap-1.5 px-2 py-1 rounded-md text-[12.5px] transition hover:bg-[var(--dl-hover)] max-w-full"
        style={{ color: 'var(--dl-text-muted)' }}
      >
        {live ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
        ) : stats.errs > 0 ? (
          <XCircle className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-err)' }} />
        ) : (
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 opacity-70" style={{ color: 'var(--dl-status-ok)' }} />
        )}
        <span className="dl-tabular" style={{ color: live ? 'var(--dl-text-secondary)' : 'var(--dl-text-muted)' }}>
          {live ? `正在执行 ${items.length} 步操作…` : `已执行 ${items.length} 步操作`}
        </span>
        {detailHint && (
          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
            · {detailHint}
          </span>
        )}
        {stats.errs > 0 && (
          <span className="text-[12px] dl-tabular" style={{ color: 'var(--dl-status-err)' }}>
            · {stats.errs} 项异常
          </span>
        )}
        <span className="text-[12px] opacity-80">
          · {open ? '收起详情' : '展开详情'}
        </span>
        {open ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0" />
        )}
      </button>

      {open && (
        <div
          className="mt-1 ml-2 border-l-2 pl-3 space-y-0.5 py-0.5"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          {items.map(({ part, partIndex }) => {
            if (part.type === 'reasoning' && part.text) {
              return (
                <ReasoningAccordion
                  key={part.id}
                  text={part.text}
                  isStreaming={isMessageRunning && (part.status === 'running' || partIndex === totalParts - 1)}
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

const AssistantPartsView: React.FC<{
  latest: boolean;
  isMessageRunning: boolean;
  parts: MessagePart[];
  cid: string;
  fallbackText: string;
  onOpenArtifact: (path: string) => void;
  onUse: (text: string) => void;
  onRead?: (identifier: string) => void;
  projectId?: string;
  onOpenReplication?: (runId?: string) => void;
  onOpenSettings?: (tab?: 'chat' | 'appearance') => void;
}> = ({
  parts,
  fallbackText,
  onOpenArtifact,
  cid,
  onUse,
  onRead,
  projectId,
  onOpenReplication,
  onOpenSettings,
  latest,
  isMessageRunning,
}) => {
  const progress = parts.find((p) => p.type === 'research_progress') as Progress | undefined;
  const [copied, setCopied] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  const textBody =
    fallbackText ||
    parts
      .filter((p) => p.type === 'text' && p.text)
      .map((p) => p.text)
      .join('\n\n') ||
    fallbackText;
  const artifacts = parts.filter((p) => p.type === 'artifact' && p.path);
  const stepParts = useMemo(() => parts.filter((p) => p.type !== 'artifact'), [parts]);
  const groupedSteps = useMemo(() => groupStepParts(stepParts), [stepParts]);

  const handleCopy = () => {
    navigator.clipboard.writeText(textBody).catch(() => {});
    setCopied(true);
    if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="space-y-2.5 group">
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
        if (part.type === 'sources' && part.result) {
          return <Sources key={part.id} result={part.result} cid={cid} onUse={onUse} onRead={onRead} />;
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
              isStreaming={isMessageRunning && (part.status === 'running' || partIndex === stepParts.length - 1)}
            />
          );
        }
        if (part.type === 'tool') {
          return <ToolPartCard key={part.id} part={part} />;
        }
        if (part.type === 'text' && part.text) {
          return (
            <div key={part.id} style={part.error ? { color: 'var(--dl-status-err)' } : undefined}>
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
        <div className="pt-1.5 flex flex-wrap gap-2">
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

      {textBody && (
        <div
          className={`pt-0.5 flex items-center gap-1 relative transition-opacity duration-150 ${
            exportOpen || copied ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100'
          }`}
        >
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 text-[12px] px-2 py-1 rounded-md transition hover:bg-[var(--dl-hover)]"
            style={{ color: copied ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)' }}
          >
            {copied ? <Check className="h-3.5 w-3.5" style={{ color: 'var(--dl-status-ok)' }} /> : <Copy className="h-3.5 w-3.5" />}
            {copied ? '已复制' : '复制'}
          </button>
          <div className="relative">
            <button
              type="button"
              onClick={() => setExportOpen((v) => !v)}
              className="inline-flex items-center gap-1 text-[12px] px-2 py-1 rounded-md transition hover:bg-[var(--dl-hover)]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <Download className="h-3.5 w-3.5" />
              导出
            </button>
            {exportOpen && (
              <div className="dl-popover dl-pop-in absolute left-0 top-8 z-20 w-40 rounded-lg py-1 text-[12.5px]">
                {(['docx', 'md', 'txt'] as const).map((fmt) => (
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
        </div>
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
              <div className="flex items-center gap-2 py-1.5 text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>正在思考与规划…</span>
              </div>
            ) : (
              <AssistantPartsView
                latest={idx === messages.length - 1}
                isMessageRunning={isLastAssistantRunning}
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
