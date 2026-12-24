import React, { useEffect, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { Play, Square, Terminal as TerminalIcon, Trash2 } from 'lucide-react';
import { api } from '../../api';
import type { TerminalClientMessage, TerminalServerMessage } from '../../types';

interface Props {
  conversationId: string;
  onCommandComplete?: () => void;
}

export const WorkspaceTerminal: React.FC<Props> = ({ conversationId, onCommandComplete }) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const termRef = useRef<Terminal | null>(null);
  const lineBufRef = useRef('');
  const historyRef = useRef<string[]>([]);
  const histIdxRef = useRef(-1);
  const cwdRef = useRef('workspace');
  const [connected, setConnected] = useState(false);
  const [running, setRunning] = useState(false);

  const sendExec = (cmd: string) => {
    const ws = wsRef.current;
    const term = termRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    if (cmd.trim()) {
      historyRef.current.push(cmd);
      histIdxRef.current = historyRef.current.length;
    }
    setRunning(true);
    if (term) term.write('\r\n');
    ws.send(JSON.stringify({ type: 'exec', command: cmd }));
  };

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const term = new Terminal({
      cursorBlink: true,
      fontSize: 12.5,
      fontFamily: 'Consolas, "JetBrains Mono", "Cascadia Code", monospace',
      theme: {
        background: '#060a13',
        foreground: '#e2e8f0',
        cursor: '#38bdf8',
        selectionBackground: 'rgba(56, 189, 248, 0.28)',
        cyan: '#38bdf8',
        green: '#34d399',
        yellow: '#fbbf24',
        red: '#fb7185',
      },
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(el);
    fitAddon.fit();
    termRef.current = term;

    const writePrompt = (cwdLabel: string) => {
      cwdRef.current = cwdLabel;
      term.write(`\x1b[1;34m${cwdLabel}\x1b[0m \x1b[36m❯\x1b[0m `);
    };

    const sendPayload = (payload: TerminalClientMessage) => {
      if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(payload));
    };

    const wsUrl = api.terminalWsUrl(conversationId);
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => setConnected(true);
    ws.onclose = () => {
      setConnected(false);
      setRunning(false);
      term.write('\r\n\x1b[90m[terminal disconnected]\x1b[0m\r\n');
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data) as TerminalServerMessage;
        if (msg.type === 'output' && typeof msg.data === 'string') {
          term.write(msg.data);
        } else if (msg.type === 'clear') {
          term.clear();
        } else if (msg.type === 'prompt') {
          setRunning(false);
          lineBufRef.current = '';
          writePrompt(msg.cwd || 'workspace');
        } else if (msg.type === 'done') {
          setRunning(false);
          lineBufRef.current = '';
          writePrompt(msg.cwd || cwdRef.current);
          onCommandComplete?.();
        }
      } catch {
        // ignore
      }
    };

    const replaceInput = (next: string) => {
      const prevLen = lineBufRef.current.length;
      if (prevLen > 0) {
        term.write('\b'.repeat(prevLen) + ' '.repeat(prevLen) + '\b'.repeat(prevLen));
      }
      lineBufRef.current = next;
      if (next) term.write(next);
    };

    const disposable = term.onData((data) => {
      if (ws.readyState !== WebSocket.OPEN) return;
      if (data === '\x03') {
        // Ctrl+C
        sendPayload({ type: 'interrupt' });
        lineBufRef.current = '';
        return;
      }
      if (data === '\x0c') {
        // Ctrl+L
        term.clear();
        writePrompt(cwdRef.current);
        term.write(lineBufRef.current);
        return;
      }
      if (data === '\r') {
        const cmd = lineBufRef.current;
        lineBufRef.current = '';
        sendExec(cmd);
        return;
      }
      if (data === '\x7f' || data === '\b') {
        if (lineBufRef.current.length > 0) {
          lineBufRef.current = lineBufRef.current.slice(0, -1);
          term.write('\b \b');
        }
        return;
      }
      if (data === '\x1b[A') {
        // Up arrow
        if (historyRef.current.length > 0 && histIdxRef.current > 0) {
          histIdxRef.current -= 1;
          replaceInput(historyRef.current[histIdxRef.current]);
        }
        return;
      }
      if (data === '\x1b[B') {
        // Down arrow
        if (histIdxRef.current < historyRef.current.length - 1) {
          histIdxRef.current += 1;
          replaceInput(historyRef.current[histIdxRef.current]);
        } else {
          histIdxRef.current = historyRef.current.length;
          replaceInput('');
        }
        return;
      }
      // Printable / pasted text
      if (data >= ' ' || data.length > 1) {
        const cleaned = data.replace(/[\r\n]+/g, ' ');
        lineBufRef.current += cleaned;
        term.write(cleaned);
      }
    });

    const ro = new ResizeObserver(() => {
      try {
        fitAddon.fit();
      } catch {
        // ignore
      }
    });
    ro.observe(el);

    return () => {
      disposable.dispose();
      ro.disconnect();
      ws.close();
      term.dispose();
    };
  }, [conversationId]);

  const runQuick = (cmd: string) => {
    const term = termRef.current;
    if (!term || !connected) return;
    lineBufRef.current = '';
    term.write(cmd);
    sendExec(cmd);
  };

  return (
    <div
      className="flex flex-col h-full min-h-[420px] rounded-2xl border overflow-hidden"
      style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: '#090c14' }}
    >
      <div
        className="px-3.5 py-2.5 border-b flex flex-wrap items-center justify-between gap-2 text-[13px]"
        style={{
          backgroundColor: 'var(--dl-card)',
          borderColor: 'var(--dl-border)',
          color: 'var(--dl-text)',
        }}
      >
        <div className="flex items-center gap-2">
          <TerminalIcon className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
          <span className="font-medium">工作区终端</span>
          <span
            className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[12px] whitespace-nowrap shrink-0"
            style={{
              backgroundColor: connected ? 'rgba(16, 185, 129, 0.14)' : 'var(--dl-subtle)',
              color: connected ? '#10b981' : 'var(--dl-text-muted)',
            }}
          >
            <span className={`h-1.5 w-1.5 rounded-full shrink-0 ${connected ? 'bg-emerald-500' : 'bg-zinc-400'}`} />
            {connected ? '已连接' : '连接中'}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {[
            { label: 'python --version', cmd: 'python --version' },
            { label: 'ls', cmd: 'ls' },
            { label: 'GPU', cmd: 'nvidia-smi --query-gpu=name,memory.total --format=csv,noheader' },
          ].map((btn) => (
            <button
              key={btn.label}
              type="button"
              disabled={!connected || running}
              onClick={() => runQuick(btn.cmd)}
              className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12.5px] font-mono hover:bg-[var(--dl-hover)] disabled:opacity-40"
              style={{
                borderColor: 'var(--dl-border-strong)',
                backgroundColor: 'var(--dl-subtle)',
                color: 'var(--dl-text)',
              }}
            >
              <Play className="h-3 w-3" style={{ color: 'var(--dl-accent)' }} /> {btn.label}
            </button>
          ))}
          {running && (
            <button
              type="button"
              onClick={() => wsRef.current?.send(JSON.stringify({ type: 'interrupt' }))}
              className="inline-flex items-center gap-1 rounded-lg bg-rose-600 text-white px-2.5 py-1 text-[12.5px]"
            >
              <Square className="h-3 w-3 fill-current" /> Ctrl+C
            </button>
          )}
          <button
            type="button"
            onClick={() => runQuick('clear')}
            className="p-1.5 rounded-lg border hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
            title="清屏"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
      <div ref={containerRef} className="flex-1 min-h-[360px] p-2.5 overflow-hidden bg-[#060a13]" />
    </div>
  );
};
