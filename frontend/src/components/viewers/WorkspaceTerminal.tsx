import React, { useEffect, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import type { ITheme } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { ChevronDown, Square, Trash2 } from 'lucide-react';
import { api } from '../../api';
import { IconButton } from '../ui';
import type { TerminalClientMessage, TerminalServerMessage } from '../../types';

interface Props {
  conversationId: string;
  onCommandComplete?: () => void;
}

const QUICK_COMMANDS = [
  { label: 'python --version', cmd: 'python --version' },
  { label: 'ls', cmd: 'ls' },
  { label: 'GPU 信息', cmd: 'nvidia-smi --query-gpu=name,memory.total --format=csv,noheader' },
];

const getIsDark = () =>
  typeof document !== 'undefined' && document.documentElement.classList.contains('dark');

const getTerminalTheme = (isDark: boolean): ITheme =>
  isDark
    ? {
        background: '#1c1c20',
        foreground: '#ededf1',
        cursor: '#ededf1',
        cursorAccent: '#1c1c20',
        selectionBackground: 'rgba(237, 237, 241, 0.2)',
        black: '#2c2c32',
        red: '#f28b82',
        green: '#6ee7b7',
        yellow: '#fcd34d',
        blue: '#93c5fd',
        magenta: '#c4b5fd',
        cyan: '#7dd3fc',
        white: '#d4d4d8',
        brightBlack: '#8b8b94',
        brightRed: '#fca5a5',
        brightGreen: '#86efac',
        brightYellow: '#fde68a',
        brightBlue: '#bfdbfe',
        brightMagenta: '#ddd6fe',
        brightCyan: '#bae6fd',
        brightWhite: '#f4f4f6',
      }
    : {
        background: '#f7f7f9',
        foreground: '#1c1c21',
        cursor: '#18181b',
        cursorAccent: '#f7f7f9',
        selectionBackground: 'rgba(24, 24, 27, 0.14)',
        black: '#1c1c21',
        red: '#b91c1c',
        green: '#047857',
        yellow: '#a16207',
        blue: '#1d4ed8',
        magenta: '#6d28d9',
        cyan: '#0e7490',
        white: '#52525b',
        brightBlack: '#767680',
        brightRed: '#dc2626',
        brightGreen: '#059669',
        brightYellow: '#b45309',
        brightBlue: '#2563eb',
        brightMagenta: '#be185d',
        brightCyan: '#0284c7',
        brightWhite: '#3f3f46',
      };

export const WorkspaceTerminal: React.FC<Props> = ({ conversationId, onCommandComplete }) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const termRef = useRef<Terminal | null>(null);
  const lineBufRef = useRef('');
  const historyRef = useRef<string[]>([]);
  const histIdxRef = useRef(-1);
  const cwdRef = useRef('workspace');
  const menuRef = useRef<HTMLDivElement>(null);

  const [isDark, setIsDark] = useState<boolean>(getIsDark);
  const [cwdLabel, setCwdLabel] = useState('workspace');
  const [connected, setConnected] = useState(false);
  const [running, setRunning] = useState(false);
  const [quickOpen, setQuickOpen] = useState(false);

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

  // Keep xterm theme synced with light/dark mode live
  useEffect(() => {
    const syncTheme = () => {
      const dark = getIsDark();
      setIsDark(dark);
      if (termRef.current) {
        termRef.current.options.theme = getTerminalTheme(dark);
      }
    };
    syncTheme();
    const observer = new MutationObserver(syncTheme);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!quickOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setQuickOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setQuickOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [quickOpen]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const term = new Terminal({
      cursorBlink: true,
      fontSize: 12.5,
      lineHeight: 1.38,
      fontFamily: '"JetBrains Mono", Consolas, "Cascadia Code", ui-monospace, monospace',
      theme: getTerminalTheme(getIsDark()),
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(el);
    fitAddon.fit();
    termRef.current = term;

    const writePrompt = (nextCwd: string) => {
      cwdRef.current = nextCwd;
      setCwdLabel(nextCwd);
      term.write(`\x1b[1;34m${nextCwd}\x1b[0m \x1b[36m❯\x1b[0m `);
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
        sendPayload({ type: 'interrupt' });
        lineBufRef.current = '';
        return;
      }
      if (data === '\x0c') {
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
        if (historyRef.current.length > 0 && histIdxRef.current > 0) {
          histIdxRef.current -= 1;
          replaceInput(historyRef.current[histIdxRef.current]);
        }
        return;
      }
      if (data === '\x1b[B') {
        if (histIdxRef.current < historyRef.current.length - 1) {
          histIdxRef.current += 1;
          replaceInput(historyRef.current[histIdxRef.current]);
        } else {
          histIdxRef.current = historyRef.current.length;
          replaceInput('');
        }
        return;
      }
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
    setQuickOpen(false);
    lineBufRef.current = '';
    term.write(cmd);
    sendExec(cmd);
  };

  const termBg = isDark ? '#1c1c20' : '#f7f7f9';

  return (
    <div
      className="flex flex-col h-full min-h-[380px] overflow-hidden"
      style={{ backgroundColor: termBg }}
    >
      <div
        className="h-[38px] px-3 border-b flex items-center justify-between gap-2 shrink-0"
        style={{
          backgroundColor: 'var(--dl-card)',
          borderColor: 'var(--dl-border)',
        }}
      >
        <div className="flex items-center gap-2 min-w-0">
          <span
            aria-hidden="true"
            title={connected ? '已连接' : '连接中'}
            className="h-[7px] w-[7px] rounded-full shrink-0"
            style={{ backgroundColor: connected ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)' }}
          />
          <span
            className="font-mono text-[12px] truncate"
            style={{ color: 'var(--dl-text-secondary)' }}
            title={cwdLabel}
          >
            {cwdLabel}
          </span>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <div ref={menuRef} className="relative">
            <button
              type="button"
              disabled={!connected || running}
              onClick={() => setQuickOpen((v) => !v)}
              className="dl-btn dl-btn-sm dl-btn-ghost disabled:opacity-45"
            >
              <span>快捷命令</span>
              <ChevronDown className="h-3 w-3" />
            </button>
            {quickOpen && (
              <div
                role="menu"
                className="dl-popover absolute right-0 top-full mt-1 w-44 p-1 z-30 dl-hairline-list"
              >
                {QUICK_COMMANDS.map((item) => (
                  <button
                    key={item.label}
                    type="button"
                    role="menuitem"
                    onClick={() => runQuick(item.cmd)}
                    className="w-full h-[30px] px-2.5 rounded-md flex items-center text-[12px] font-mono text-left"
                    style={{ color: 'var(--dl-text)' }}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            )}
          </div>
          {running && (
            <button
              type="button"
              onClick={() => wsRef.current?.send(JSON.stringify({ type: 'interrupt' }))}
              className="dl-btn dl-btn-sm dl-btn-danger-ghost"
              title="中断命令 (Ctrl+C)"
            >
              <Square className="h-3 w-3 fill-current" />
              <span>中断</span>
            </button>
          )}
          <IconButton
            size="sm"
            label="清屏"
            icon={<Trash2 className="h-3.5 w-3.5" />}
            onClick={() => runQuick('clear')}
          />
        </div>
      </div>
      <div
        ref={containerRef}
        className="flex-1 min-h-[340px] px-3 py-2 overflow-hidden"
        style={{ backgroundColor: termBg }}
      />
    </div>
  );
};
