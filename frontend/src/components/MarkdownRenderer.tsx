import DOMPurify from 'dompurify';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import 'katex/dist/katex.min.css';
import katex from 'katex';
import { marked } from 'marked';

import type { StructuredCitation } from '../types';

export interface CitationLookupItem {
  source?: StructuredCitation;
  key: string;
  kind: 'paper' | 'evidence' | 'author_year';
  label: string;
  title: string;
  meta?: string;
  snippet?: string;
  url?: string;
  doi?: string;
  evidenceId?: string;
  paperNumber?: number;
  sourceFolder?: string;
}

export interface MarkdownRendererProps {
  content: string;
  className?: string;
  isStreaming?: boolean;
  citations?: Record<string, CitationLookupItem>;
  onCitationClick?: (citation: CitationLookupItem | null, rawToken: string, anchorEl: HTMLElement) => void;
}

let lastMermaidTheme: 'default' | 'dark' | null = null;

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function renderMathInText(md: string): string {
  const blocks: string[] = [];
  const placeholder = (i: number) => `@@CODE_BLOCK_${i}@@`;
  let safe = md.replace(/```[\s\S]*?```/g, (m) => {
    const idx = blocks.length;
    blocks.push(m);
    return placeholder(idx);
  });

  safe = safe.replace(/\$\$([\s\S]+?)\$\$/g, (_, expr) => {
    try {
      return `<div class="my-3 overflow-x-auto">${katex.renderToString(expr.trim(), { displayMode: true, throwOnError: false })}</div>`;
    } catch {
      return `$$${expr}$$`;
    }
  });
  safe = safe.replace(/\\\[([\s\S]+?)\\\]/g, (_, expr) => {
    try {
      return `<div class="my-3 overflow-x-auto">${katex.renderToString(expr.trim(), { displayMode: true, throwOnError: false })}</div>`;
    } catch {
      return `\\[${expr}\\]`;
    }
  });

  safe = safe.replace(/(^|[^\\$])\$([^\n$]+?)\$/g, (full, prefix, expr) => {
    const trimmed = expr.trim();
    if (!trimmed || /^\d+(?:[.,]\d+)?$/.test(trimmed)) return full;
    try {
      return `${prefix}${katex.renderToString(trimmed, { displayMode: false, throwOnError: false })}`;
    } catch {
      return full;
    }
  });

  blocks.forEach((b, i) => {
    safe = safe.replace(placeholder(i), () => b);
  });
  return safe;
}

/**
 * Split top-level Markdown blocks safely while preserving fenced code blocks,
 * display math blocks ($$...$$ / \[...\]), GFM tables, and indented continuations.
 * Settled blocks stay referentially stable during streaming so memoized blocks avoid DOM flicker.
 */
function splitMarkdownBlocks(md: string): string[] {
  const source = (md || '').replace(/\r\n/g, '\n');
  if (!source.trim()) return [];
  // Keep reference-style link definitions together in one pass so references never break
  if (/^\s*\[[^\]]+\]:\s+\S+/m.test(source)) {
    return [source];
  }

  const lines = source.split('\n');
  const blocks: string[] = [];
  let buf: string[] = [];
  let fenceChar: '`' | '~' | null = null;
  let fenceLen = 0;
  let inMath: '$$' | '\\[' | null = null;

  const flush = () => {
    if (buf.length > 0) {
      const joined = buf.join('\n');
      if (joined.trim()) blocks.push(joined);
      buf = [];
    }
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();

    if (fenceChar) {
      buf.push(line);
      const closeRe = new RegExp(`^\\s*${fenceChar}{${fenceLen},}\\s*$`);
      if (closeRe.test(line)) {
        fenceChar = null;
        fenceLen = 0;
        flush();
      }
      continue;
    }

    if (inMath) {
      buf.push(line);
      if ((inMath === '$$' && trimmed.endsWith('$$')) || (inMath === '\\[' && trimmed.endsWith('\\]'))) {
        inMath = null;
        flush();
      }
      continue;
    }

    const fenceMatch = /^\s*(`{3,}|~{3,})/.exec(line);
    if (fenceMatch) {
      flush();
      fenceChar = fenceMatch[1][0] as '`' | '~';
      fenceLen = fenceMatch[1].length;
      buf.push(line);
      continue;
    }

    if (trimmed === '$$' || (trimmed.startsWith('$$') && !trimmed.endsWith('$$'))) {
      flush();
      inMath = '$$';
      buf.push(line);
      continue;
    }
    if (trimmed === '\\[' || (trimmed.startsWith('\\[') && !trimmed.endsWith('\\]'))) {
      flush();
      inMath = '\\[';
      buf.push(line);
      continue;
    }

    if (trimmed === '') {
      // Do not split if next non-empty line is an indented continuation (e.g. loose list body)
      let nextNonEmpty = '';
      for (let j = i + 1; j < lines.length; j++) {
        if (lines[j].trim() !== '') {
          nextNonEmpty = lines[j];
          break;
        }
      }
      if (/^(?: {2,}|\t)/.test(nextNonEmpty) && buf.length > 0) {
        buf.push(line);
      } else {
        flush();
      }
      continue;
    }

    if (/^\s{0,3}#{1,6}\s/.test(line)) {
      flush();
      buf.push(line);
      flush();
      continue;
    }

    if (/^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line) && buf.length === 0) {
      buf.push(line);
      flush();
      continue;
    }

    buf.push(line);
  }
  flush();
  return blocks;
}

type SynRule = { cls: string; re: RegExp };

const PY_KW =
  /\b(?:and|as|assert|async|await|break|class|continue|def|del|elif|else|except|False|finally|for|from|global|if|import|in|is|lambda|None|nonlocal|not|or|pass|raise|return|True|try|while|with|yield)\b/y;
const PY_TYPE =
  /\b(?:int|float|str|bool|list|dict|set|tuple|bytes|len|range|print|enumerate|zip|map|filter|sum|min|max|abs|round|open|type|isinstance|super|self|cls|np|pd|plt|torch|scipy)\b/y;
const JS_KW =
  /\b(?:async|await|break|case|catch|class|const|continue|default|delete|do|else|enum|export|extends|false|finally|for|from|function|if|implements|import|in|instanceof|interface|let|new|null|of|private|protected|public|readonly|return|static|super|switch|this|throw|true|try|type|typeof|undefined|var|void|while|yield)\b/y;
const JS_TYPE =
  /\b(?:Array|Boolean|Date|Error|Map|Math|Number|Object|Promise|Record|RegExp|Set|String|Symbol|console|window|document)\b/y;
const SH_KW =
  /\b(?:if|then|else|elif|fi|for|in|do|done|while|until|case|esac|function|return|exit|export|local|readonly|set|unset|shift|source|cd|echo|printf|cat|ls|mkdir|rm|cp|mv|grep|awk|sed|find|xargs|curl|git|python|python3|pip|uv|pytest|npm|bun|conda)\b/y;
const SQL_KW =
  /\b(?:SELECT|FROM|WHERE|JOIN|LEFT|RIGHT|INNER|OUTER|FULL|CROSS|ON|AS|AND|OR|NOT|IN|IS|NULL|TRUE|FALSE|GROUP|BY|ORDER|ASC|DESC|HAVING|LIMIT|OFFSET|DISTINCT|INSERT|INTO|VALUES|UPDATE|SET|DELETE|CREATE|ALTER|DROP|TABLE|VIEW|INDEX|WITH|UNION|ALL|CASE|WHEN|THEN|ELSE|END|COUNT|SUM|AVG|MIN|MAX|COALESCE|CAST)\b/iy;
const R_KW =
  /\b(?:function|if|else|repeat|while|for|in|next|break|return|TRUE|FALSE|NULL|Inf|NaN|NA|library|require|data\.frame|tibble|ggplot|aes|mutate|filter|select|summarise|summarize|group_by)\b/y;

function rulesForLanguage(rawLang: string): SynRule[] | null {
  const lang = rawLang.toLowerCase();
  if (lang === 'python' || lang === 'py') {
    return [
      { cls: 'comment', re: /#[^\n]*/y },
      { cls: 'str', re: /(?:[rRbBfFuU]{0,2})(?:"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')/y },
      { cls: 'type', re: /@[A-Za-z_][A-Za-z0-9_.]*/y },
      { cls: 'kw', re: PY_KW },
      { cls: 'type', re: PY_TYPE },
      { cls: 'num', re: /\b(?:0x[0-9a-fA-F_]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?j?)\b/y },
      { cls: 'fn', re: /\b[A-Za-z_][A-Za-z0-9_]*(?=\s*\()/y },
    ];
  }
  if (lang === 'json' || lang === 'jsonc') {
    return [
      { cls: 'comment', re: /\/\/[^\n]*|\/\*[\s\S]*?\*\//y },
      { cls: 'kw', re: /"(?:\\.|[^"\\\n])*"(?=\s*:)/y },
      { cls: 'str', re: /"(?:\\.|[^"\\\n])*"/y },
      { cls: 'type', re: /\b(?:true|false|null)\b/y },
      { cls: 'num', re: /-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b/y },
    ];
  }
  if (lang === 'latex' || lang === 'tex' || lang === 'bibtex' || lang === 'bib') {
    return [
      { cls: 'comment', re: /%[^\n]*/y },
      { cls: 'type', re: /@[A-Za-z]+(?=\s*\{)/y },
      { cls: 'kw', re: /\\(?:begin|end|section|subsection|subsubsection|usepackage|documentclass|cite|citet|citep|ref|label|caption|includegraphics|textbf|textit|emph|frac|sum|int|sqrt|alpha|beta|gamma|delta|theta|lambda|sigma|omega|mathrm|mathbf|mathbb|text)\b/y },
      { cls: 'fn', re: /\\[A-Za-z@]+/y },
      { cls: 'num', re: /\b\d+(?:\.\d+)?\b/y },
      { cls: 'op', re: /[{}[\]$&_]/y },
    ];
  }
  if (lang === 'bash' || lang === 'sh' || lang === 'shell' || lang === 'zsh' || lang === 'powershell' || lang === 'ps1') {
    return [
      { cls: 'comment', re: /#[^\n]*/y },
      { cls: 'str', re: /"(?:\\.|[^"\\])*"|'[^']*'/y },
      { cls: 'type', re: /\$(?:\{[^}]+\}|[A-Za-z_][A-Za-z0-9_]*|\d)/y },
      { cls: 'fn', re: /(?:^|(?<=\s))--?[A-Za-z0-9][A-Za-z0-9_-]*/y },
      { cls: 'kw', re: SH_KW },
      { cls: 'num', re: /\b\d+(?:\.\d+)?\b/y },
    ];
  }
  if (lang === 'sql') {
    return [
      { cls: 'comment', re: /--[^\n]*|\/\*[\s\S]*?\*\//y },
      { cls: 'str', re: /'(?:''|[^'])*'|"(?:\\.|[^"\\])*"/y },
      { cls: 'kw', re: SQL_KW },
      { cls: 'num', re: /\b\d+(?:\.\d+)?\b/y },
      { cls: 'fn', re: /\b[A-Za-z_][A-Za-z0-9_]*(?=\s*\()/y },
    ];
  }
  if (lang === 'r') {
    return [
      { cls: 'comment', re: /#[^\n]*/y },
      { cls: 'str', re: /"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'/y },
      { cls: 'kw', re: R_KW },
      { cls: 'op', re: /<-|->|%>%|\|>/y },
      { cls: 'num', re: /\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?L?\b/y },
      { cls: 'fn', re: /\b[A-Za-z_.][A-Za-z0-9_.]*(?=\s*\()/y },
    ];
  }
  if (lang === 'js' || lang === 'ts' || lang === 'jsx' || lang === 'tsx' || lang === 'javascript' || lang === 'typescript') {
    return [
      { cls: 'comment', re: /\/\/[^\n]*|\/\*[\s\S]*?\*\//y },
      { cls: 'str', re: /`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'/y },
      { cls: 'kw', re: JS_KW },
      { cls: 'type', re: JS_TYPE },
      { cls: 'num', re: /\b(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b/y },
      { cls: 'fn', re: /\b[A-Za-z_$][A-Za-z0-9_$]*(?=\s*\()/y },
    ];
  }
  if (lang === 'yaml' || lang === 'yml') {
    return [
      { cls: 'comment', re: /#[^\n]*/y },
      { cls: 'kw', re: /(?:^|(?<=\n))[ \t-]*[A-Za-z0-9_.-]+(?=\s*:)/y },
      { cls: 'str', re: /"(?:\\.|[^"\\\n])*"|'[^'\n]*'/y },
      { cls: 'type', re: /\b(?:true|false|null|yes|no)\b/iy },
      { cls: 'num', re: /\b\d+(?:\.\d+)?\b/y },
    ];
  }
  return null;
}

function highlightCodeToHtml(rawCode: string, lang: string): string | null {
  const rules = rulesForLanguage(lang);
  if (!rules || !rawCode || rawCode.length > 60000) return null;

  let out = '';
  let pos = 0;
  let plainStart = 0;

  while (pos < rawCode.length) {
    let matched: { cls: string; end: number } | null = null;
    for (const rule of rules) {
      rule.re.lastIndex = pos;
      const m = rule.re.exec(rawCode);
      if (m && m[0].length > 0) {
        matched = { cls: rule.cls, end: pos + m[0].length };
        break;
      }
    }
    if (matched) {
      if (pos > plainStart) {
        out += escapeHtml(rawCode.slice(plainStart, pos));
      }
      out += `<span class="dl-tok-${matched.cls}">${escapeHtml(rawCode.slice(pos, matched.end))}</span>`;
      pos = matched.end;
      plainStart = pos;
    } else {
      pos += 1;
    }
  }
  if (plainStart < rawCode.length) {
    out += escapeHtml(rawCode.slice(plainStart));
  }
  return out;
}

function extractTableMatrix(table: HTMLTableElement): string[][] {
  const rows: string[][] = [];
  for (const tr of Array.from(table.querySelectorAll('tr'))) {
    const cells = Array.from(tr.children)
      .filter((c) => c.tagName === 'TH' || c.tagName === 'TD')
      .map((c) => (c.textContent || '').replace(/\s+/g, ' ').trim());
    if (cells.length > 0) rows.push(cells);
  }
  return rows;
}

function matrixToCsv(rows: string[][]): string {
  const esc = (v: string) => {
    if (/[",\n\r]/.test(v)) return `"${v.replace(/"/g, '""')}"`;
    return v;
  };
  return '\uFEFF' + rows.map((r) => r.map(esc).join(',')).join('\r\n');
}

function matrixToTsv(rows: string[][]): string {
  return rows.map((r) => r.map((v) => v.replace(/\t|\r|\n/g, ' ')).join('\t')).join('\n');
}

function isNumericOrCompactCell(txt: string): boolean {
  const s = txt.trim();
  if (!s) return true;
  if (/^[\s~≈±<>≤≥+\-–]*\d[\d,.\-%×x^()eE/\s±–]*$/.test(s)) return true;
  if (/^\[E?\d+\]$/.test(s)) return true;
  if (s.length <= 10 && !/[\u4e00-\u9fa5]{4,}/.test(s) && !s.includes(' ')) return true;
  return false;
}

function resolveCitationItem(
  citations: Record<string, CitationLookupItem> | undefined,
  key: string,
  raw: string,
): CitationLookupItem | null {
  if (!citations) return null;
  const direct = citations[raw] || citations[key] || citations[key.toUpperCase()];
  if (direct) return direct;
  // Fuzzy match author-year token against indexed literature records
  const yearMatch = /\b((?:19|20)\d{2})[a-z]?\b/.exec(key);
  const surnameMatch = /^([A-Za-z\u4e00-\u9fa5][A-Za-z\u4e00-\u9fa5'-]{1,24})/.exec(key.trim());
  if (yearMatch && surnameMatch) {
    const yr = yearMatch[1];
    const surname = surnameMatch[1].toLowerCase();
    for (const item of Object.values(citations)) {
      const hay = `${item.meta || ''} ${item.title || ''}`.toLowerCase();
      if (hay.includes(yr) && hay.includes(surname)) {
        return item;
      }
    }
  }
  return null;
}

const CITATION_TOKEN_RE =
  /\[(?:(E?\d+(?:\s*[,，\-–]\s*E?\d+)*)|([A-Z\u4e00-\u9fa5][A-Za-z\u4e00-\u9fa5\s.&'-]{1,42},\s*(?:19|20)\d{2}[a-z]?(?:,\s*(?:pp?\.?|第)\s*\d+(?:[-–]\d+)?页?)?))\]/g;

// Metadata is resolved by delegated hover/click handlers, so token updates do not invalidate settled blocks.
function enhanceInlineCitations(root: HTMLElement, labels: string): void {
  const tokens = labels ? new RegExp('(' + labels + ')|' + CITATION_TOKEN_RE.source, 'g') : CITATION_TOKEN_RE;
  const skipTags = new Set(['PRE', 'CODE', 'A', 'SCRIPT', 'STYLE', 'BUTTON', 'TEXTAREA', 'SVG']);
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const text = node.nodeValue || '';
      if (!text.includes('[')) return NodeFilter.FILTER_REJECT;
      let parent = node.parentElement;
      while (parent && parent !== root) {
        if (
          skipTags.has(parent.tagName) ||
          parent.classList.contains('katex') ||
          parent.classList.contains('dl-cite-badge') ||
          parent.classList.contains('dl-md-table-toolbar')
        ) {
          return NodeFilter.FILTER_REJECT;
        }
        parent = parent.parentElement;
      }
      return NodeFilter.FILTER_ACCEPT;
    },
  });

  const targets: Text[] = [];
  let cur = walker.nextNode();
  while (cur) {
    targets.push(cur as Text);
    cur = walker.nextNode();
  }

  for (const textNode of targets) {
    const raw = textNode.nodeValue || '';
    tokens.lastIndex = 0;
    let lastIndex = 0;
    let match: RegExpExecArray | null;
    let frag: DocumentFragment | null = null;

    while ((match = tokens.exec(raw)) !== null) {
      const fullToken = match[0];
      const exact = labels && match[1];
      const numOrEvGroup = match[labels ? 2 : 1];
      const authorYearGroup = exact ? fullToken.slice(1, -1) : match[labels ? 3 : 2];

      if (!frag) frag = document.createDocumentFragment();
      if (match.index > lastIndex) {
        frag.appendChild(document.createTextNode(raw.slice(lastIndex, match.index)));
      }

      if (numOrEvGroup) {
        const subTokens = numOrEvGroup
          .split(/[,，]/)
          .map((t) => t.trim())
          .filter(Boolean);
        for (const sub of subTokens) {
          // Handle simple range like 1-3 -> keep compact badge or expand single key
          const key = sub.replace(/\s+/g, '');
          const isEv = /^E\d+/i.test(key);
          const lookupKey = isEv ? key.toUpperCase() : key.split(/[-–]/)[0];
          const span = document.createElement('span');
          span.setAttribute('role', 'button');
          span.tabIndex = 0;
          span.className = `dl-cite-badge${isEv ? ' dl-cite-badge-ev' : ''}`;
          span.dataset.dlCiteKey = lookupKey;
          span.dataset.dlCiteRaw = `[${sub}]`;
          span.textContent = isEv ? lookupKey : sub;
          span.setAttribute('aria-label', `查看引文标注 ${sub}`);
          frag.appendChild(span);
        }
      } else if (authorYearGroup) {
        const key = authorYearGroup.trim();
        const span = document.createElement('span');
        span.setAttribute('role', 'button');
        span.tabIndex = 0;
        span.className = 'dl-cite-badge';
        span.dataset.dlCiteKey = key;
        span.dataset.dlCiteRaw = fullToken;
        span.textContent = key;
        span.setAttribute('aria-label', `查看引文标注 ${key}`);
        frag.appendChild(span);
      }

      lastIndex = match.index + fullToken.length;
    }

    if (frag) {
      if (lastIndex < raw.length) {
        frag.appendChild(document.createTextNode(raw.slice(lastIndex)));
      }
      textNode.parentNode?.replaceChild(frag, textNode);
    }
  }
}

interface BlockProps {
  labels: string;
  raw: string;
  mermaidTheme: 'default' | 'dark';
  isLastStreaming: boolean;
}

const MemoMarkdownBlock = React.memo<BlockProps>(
  ({ raw, mermaidTheme, isLastStreaming, labels }) => {
    const containerRef = useRef<HTMLDivElement>(null);

    const html = useMemo(() => {
      const withMath = renderMathInText(raw || '');
      return DOMPurify.sanitize(marked.parse(withMath, { gfm: true, breaks: true }) as string, {
        FORBID_TAGS: ['style', 'form', 'input', 'button', 'iframe', 'object', 'embed'],
      });
    }, [raw]);

    // Enhance code blocks (syntax highlight, opaque rightFade, copy, wrap), wide tables, citations & streaming cursor
    useEffect(() => {
      const el = containerRef.current;
      if (!el) return;

      const wrapObservers: ResizeObserver[] = [];
      const scrollCleanups: Array<() => void> = [];

      // 1. Enhance Markdown tables: natural prose wrapping, numeric nowrap, right-edge fade, hover copy/CSV toolbar
      for (const table of Array.from(el.querySelectorAll<HTMLTableElement>('table'))) {
        if (!table.classList.contains('dl-table')) {
          table.classList.add('dl-table');
        }
        if (table.closest('.dl-md-table-wrap')) continue;

        const headerCells = Array.from(table.querySelectorAll<HTMLTableCellElement>('thead th'));
        const bodyRows = Array.from(table.querySelectorAll<HTMLTableRowElement>('tbody tr'));
        const colCount = Math.max(
          headerCells.length,
          bodyRows.reduce((m, r) => Math.max(m, r.children.length), 0),
        );
        if (colCount >= 6) {
          table.classList.add('dl-table-dense');
        }

        headerCells.forEach((th) => {
          const len = (th.textContent || '').trim().length;
          if (len <= 12) th.classList.add('dl-cell-nowrap');
        });

        for (let ci = 0; ci < colCount; ci++) {
          const cells: HTMLTableCellElement[] = [];
          for (const tr of bodyRows) {
            const cell = tr.children[ci] as HTMLTableCellElement | undefined;
            if (cell) cells.push(cell);
          }
          const nonEmpty = cells.filter((c) => (c.textContent || '').trim().length > 0);
          const numericHits = nonEmpty.filter((c) => isNumericOrCompactCell(c.textContent || '')).length;
          const isNumericCol = nonEmpty.length > 0 && numericHits / nonEmpty.length >= 0.7;
          for (const cell of cells) {
            cell.classList.add(isNumericCol ? 'dl-cell-numeric' : 'dl-cell-prose');
          }
        }

        const wrap = document.createElement('div');
        wrap.className = 'dl-md-table-wrap';

        const scroller = document.createElement('div');
        scroller.className = 'dl-md-table-scroll';

        const rightFade = document.createElement('div');
        rightFade.className = 'dl-md-table-fade';
        rightFade.setAttribute('aria-hidden', 'true');

        const toolbar = document.createElement('div');
        toolbar.className = 'dl-md-table-toolbar';

        const copyBtn = document.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className =
          'h-[22px] px-2 rounded-[5px] inline-flex items-center gap-1 text-[11.5px] font-medium cursor-pointer transition hover:bg-[var(--dl-hover)]';
        copyBtn.style.color = 'var(--dl-text-secondary)';
        copyBtn.textContent = '复制表格';

        let tblTimer: number | null = null;
        copyBtn.addEventListener('click', () => {
          const tsv = matrixToTsv(extractTableMatrix(table));
          navigator.clipboard?.writeText(tsv).catch(() => {});
          copyBtn.textContent = '已复制';
          copyBtn.style.color = 'var(--dl-status-ok)';
          if (tblTimer) window.clearTimeout(tblTimer);
          tblTimer = window.setTimeout(() => {
            copyBtn.textContent = '复制表格';
            copyBtn.style.color = 'var(--dl-text-secondary)';
          }, 1500);
        });

        const csvBtn = document.createElement('button');
        csvBtn.type = 'button';
        csvBtn.className =
          'h-[22px] px-2 rounded-[5px] inline-flex items-center gap-1 text-[11.5px] font-medium cursor-pointer transition hover:bg-[var(--dl-hover)]';
        csvBtn.style.color = 'var(--dl-text-secondary)';
        csvBtn.textContent = '导出 CSV';
        csvBtn.addEventListener('click', () => {
          const csv = matrixToCsv(extractTableMatrix(table));
          const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = 'probelab_table.csv';
          document.body.appendChild(a);
          a.click();
          a.remove();
          window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        });

        toolbar.appendChild(copyBtn);
        toolbar.appendChild(csvBtn);

        table.parentNode?.insertBefore(wrap, table);
        scroller.appendChild(table);
        wrap.appendChild(scroller);
        wrap.appendChild(rightFade);
        wrap.appendChild(toolbar);

        const syncTableFade = () => {
          const canScrollRight =
            scroller.scrollWidth > scroller.clientWidth + 2 &&
            scroller.scrollLeft + scroller.clientWidth < scroller.scrollWidth - 2;
          rightFade.style.opacity = canScrollRight ? '1' : '0';
        };
        scroller.addEventListener('scroll', syncTableFade, { passive: true });
        scrollCleanups.push(() => scroller.removeEventListener('scroll', syncTableFade));
        window.requestAnimationFrame(syncTableFade);
        if (typeof ResizeObserver !== 'undefined') {
          const ro = new ResizeObserver(syncTableFade);
          ro.observe(scroller);
          wrapObservers.push(ro);
        }
      }

      // 2. Enhance fenced code blocks with lightweight syntax highlighting & opaque dark-safe rightFade
      const pres = Array.from(el.querySelectorAll<HTMLPreElement>('pre'));
      for (const pre of pres) {
        if (pre.parentElement?.dataset.dlCodeWrap) continue;
        const code = pre.querySelector('code');
        if (code?.classList.contains('language-mermaid')) continue;

        const langMatch = code ? /language-([a-zA-Z0-9_+-]+)/.exec(code.className) : null;
        const lang = langMatch ? langMatch[1] : '';
        const lowerLang = lang.toLowerCase();
        const rawCode = code?.textContent ?? pre.textContent ?? '';
        pre.dataset.dlRawCode = rawCode;

        if (code && lang && !code.dataset.dlHighlighted) {
          const highlighted = highlightCodeToHtml(rawCode, lowerLang);
          if (highlighted !== null) {
            code.innerHTML = highlighted;
            code.dataset.dlHighlighted = '1';
          }
        }

        let wrapped = ['text', 'txt', 'plaintext', 'plain', 'markdown', 'md', 'mdx'].includes(lowerLang);

        const wrap = document.createElement('div');
        wrap.dataset.dlCodeWrap = '1';
        wrap.className = 'group relative my-3 rounded-[10px] overflow-hidden border';
        wrap.style.backgroundColor = 'var(--dl-code-surface)';
        wrap.style.borderColor = 'var(--dl-border-soft)';

        if (lang) {
          const header = document.createElement('div');
          header.className = 'flex items-center h-[29px] px-3.5 text-[11.5px] font-mono select-none border-b';
          header.style.color = 'var(--dl-text-muted)';
          header.style.borderColor = 'var(--dl-border-soft)';
          const label = document.createElement('span');
          label.textContent = lang;
          header.appendChild(label);
          wrap.appendChild(header);
        }

        const controls = document.createElement('div');
        controls.className =
          'absolute right-1.5 top-[3.5px] flex items-center gap-0.5 rounded-md px-0.5 py-0.5 transition-opacity duration-150 opacity-0 group-hover:opacity-100 focus-within:opacity-100';
        controls.style.backgroundColor = 'var(--dl-code-surface)';

        const wrapBtn = document.createElement('button');
        wrapBtn.type = 'button';
        wrapBtn.setAttribute('aria-label', wrapped ? '取消自动换行' : '自动换行');
        wrapBtn.title = wrapped ? '取消自动换行' : '自动换行';
        wrapBtn.className =
          'h-[22px] w-[22px] rounded-[5px] inline-flex items-center justify-center transition-colors cursor-pointer hover:bg-[var(--dl-hover)]';
        wrapBtn.innerHTML =
          '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M3 12h15a3 3 0 1 1 0 6h-4"/><polyline points="16 16 14 18 16 20"/><path d="M3 18h7"/></svg>';

        const copyBtn = document.createElement('button');
        copyBtn.type = 'button';
        copyBtn.setAttribute('aria-label', '复制代码');
        copyBtn.title = '复制代码';
        copyBtn.className =
          'h-[22px] px-1.5 rounded-[5px] inline-flex items-center gap-1 text-[11.5px] font-medium transition-opacity duration-150 opacity-0 group-hover:opacity-100 focus-visible:opacity-100 cursor-pointer hover:bg-[var(--dl-hover)]';
        copyBtn.style.color = 'var(--dl-text-secondary)';
        const copyIconSvg =
          '<svg viewBox="0 0 24 24" width="12.5" height="12.5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
        const checkIconSvg =
          '<svg viewBox="0 0 24 24" width="12.5" height="12.5" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>';
        copyBtn.innerHTML = copyIconSvg;

        const applyWrap = () => {
          if (wrapped) {
            pre.style.whiteSpace = 'pre-wrap';
            pre.style.wordBreak = 'break-word';
            if (code) {
              code.style.whiteSpace = 'pre-wrap';
              code.style.wordBreak = 'break-word';
            }
            wrapBtn.style.color = 'var(--dl-text)';
            wrapBtn.setAttribute('aria-pressed', 'true');
            wrapBtn.setAttribute('aria-label', '取消自动换行');
            wrapBtn.title = '取消自动换行';
          } else {
            pre.style.whiteSpace = 'pre';
            pre.style.wordBreak = 'normal';
            if (code) {
              code.style.whiteSpace = 'pre';
              code.style.wordBreak = 'normal';
            }
            wrapBtn.style.color = 'var(--dl-text-muted)';
            wrapBtn.setAttribute('aria-pressed', 'false');
            wrapBtn.setAttribute('aria-label', '自动换行');
            wrapBtn.title = '自动换行';
          }
        };

        const rightFade = document.createElement('div');
        rightFade.dataset.dlCodeFade = '1';
        rightFade.setAttribute('aria-hidden', 'true');
        rightFade.className = 'pointer-events-none absolute right-0 bottom-0 w-9 transition-opacity duration-150';
        rightFade.style.top = lang ? '29px' : '0';
        rightFade.style.background = 'linear-gradient(to left, var(--dl-code-surface) 24%, transparent)';
        rightFade.style.opacity = '0';

        const syncOverflowHint = () => {
          const overflows = !wrapped && pre.scrollWidth > pre.clientWidth + 2;
          const narrowSplit = wrap.clientWidth > 0 && wrap.clientWidth < 520;
          const canScrollRight = overflows && pre.scrollLeft + pre.clientWidth < pre.scrollWidth - 2;
          rightFade.style.opacity = canScrollRight ? '1' : '0';
          if (overflows || wrapped || narrowSplit) {
            controls.classList.remove('opacity-0');
            controls.classList.add('opacity-100');
            wrapBtn.classList.remove('opacity-0', 'group-hover:opacity-100', 'focus-visible:opacity-100');
            wrapBtn.classList.add('opacity-85', 'group-hover:opacity-100');
          } else {
            controls.classList.add('opacity-0');
            controls.classList.remove('opacity-100');
            wrapBtn.classList.remove('opacity-85');
            wrapBtn.classList.add('opacity-0', 'group-hover:opacity-100', 'focus-visible:opacity-100');
          }
        };

        let copyTimer: number | null = null;
        copyBtn.addEventListener('click', () => {
          const toCopy = pre.dataset.dlRawCode ?? code?.textContent ?? pre.textContent ?? '';
          navigator.clipboard?.writeText(toCopy).catch(() => {});
          copyBtn.innerHTML = `${checkIconSvg}<span>已复制</span>`;
          copyBtn.style.color = 'var(--dl-status-ok)';
          copyBtn.classList.remove('opacity-0');
          copyBtn.classList.add('opacity-100');
          if (copyTimer) window.clearTimeout(copyTimer);
          copyTimer = window.setTimeout(() => {
            copyBtn.innerHTML = copyIconSvg;
            copyBtn.style.color = 'var(--dl-text-secondary)';
            copyBtn.classList.add('opacity-0');
            copyBtn.classList.remove('opacity-100');
          }, 1600);
        });

        wrapBtn.addEventListener('click', () => {
          wrapped = !wrapped;
          applyWrap();
          syncOverflowHint();
        });

        pre.parentNode?.insertBefore(wrap, pre);
        pre.style.margin = '0';
        pre.style.background = 'transparent';
        pre.style.border = 'none';
        if (lang) {
          pre.style.paddingTop = '10px';
          pre.style.paddingBottom = '12px';
        } else {
          pre.style.paddingRight = '64px';
        }
        wrap.appendChild(pre);
        wrap.appendChild(rightFade);
        controls.appendChild(wrapBtn);
        controls.appendChild(copyBtn);
        wrap.appendChild(controls);

        const onPreScroll = () => syncOverflowHint();
        pre.addEventListener('scroll', onPreScroll, { passive: true });
        scrollCleanups.push(() => pre.removeEventListener('scroll', onPreScroll));

        applyWrap();
        window.requestAnimationFrame(syncOverflowHint);
        if (typeof ResizeObserver !== 'undefined') {
          const ro = new ResizeObserver(syncOverflowHint);
          ro.observe(pre);
          wrapObservers.push(ro);
        }
      }

      return () => {
        for (const ro of wrapObservers) ro.disconnect();
        for (const fn of scrollCleanups) fn();
      };
    }, [html]);

    useEffect(() => {
      if (containerRef.current) enhanceInlineCitations(containerRef.current, labels);
    }, [html, labels]);

    useEffect(() => {
      const el = containerRef.current;
      if (!el) return;

      // 4. Restrained streaming breathing cursor at the tail of the active block
      for (const oldCursor of Array.from(el.querySelectorAll('.dl-stream-cursor'))) {
        oldCursor.remove();
      }
      if (isLastStreaming) {
        const cursor = document.createElement('span');
        cursor.className = 'dl-stream-cursor';
        cursor.setAttribute('aria-hidden', 'true');
        const inlineTargets = el.querySelectorAll<HTMLElement>('p, li, h1, h2, h3, h4, td, pre > code');
        const lastTarget = inlineTargets.length > 0 ? inlineTargets[inlineTargets.length - 1] : el;
        lastTarget.appendChild(cursor);
      }
    }, [html, isLastStreaming]);

    // Render Mermaid diagrams lazily
    useEffect(() => {
      const el = containerRef.current;
      if (!el) return;
      const existingDiagrams = el.querySelectorAll<HTMLElement>('[data-mermaid-src]');
      const freshBlocks = el.querySelectorAll<HTMLElement>('pre > code.language-mermaid');
      if (!existingDiagrams.length && !freshBlocks.length) return;

      let cancelled = false;
      void import('mermaid').then(async ({ default: mermaid }) => {
        if (cancelled) return;
        if (lastMermaidTheme !== mermaidTheme) {
          mermaid.initialize({
            startOnLoad: false,
            theme: mermaidTheme,
            securityLevel: 'strict',
          });
          lastMermaidTheme = mermaidTheme;
        }

        let seq = 0;
        for (const codeEl of Array.from(freshBlocks)) {
          if (cancelled) return;
          const pre = codeEl.parentElement;
          if (!pre) continue;
          const src = codeEl.textContent || '';
          try {
            const id = `mmd_${Date.now()}_${seq++}_${Math.random().toString(36).slice(2, 7)}`;
            const { svg } = await mermaid.render(id, src);
            const wrapper = document.createElement('div');
            wrapper.dataset.mermaidSrc = src;
            wrapper.className = 'my-3 overflow-x-auto rounded-[10px] p-4 flex justify-center';
            wrapper.style.backgroundColor = 'var(--dl-code-surface)';
            wrapper.innerHTML = svg;
            pre.replaceWith(wrapper);
          } catch {
            // Keep raw code block on syntax error
          }
        }

        for (const wrapper of Array.from(existingDiagrams)) {
          if (cancelled) return;
          const src = wrapper.dataset.mermaidSrc || '';
          if (!src) continue;
          try {
            const id = `mmd_${Date.now()}_${seq++}_${Math.random().toString(36).slice(2, 7)}`;
            const { svg } = await mermaid.render(id, src);
            wrapper.innerHTML = svg;
          } catch {
            // Keep existing diagram on error
          }
        }
      });

      return () => {
        cancelled = true;
      };
    }, [html, mermaidTheme]);

    return <div ref={containerRef} dangerouslySetInnerHTML={{ __html: html }} />;
  },
);
MemoMarkdownBlock.displayName = 'MemoMarkdownBlock';

export const MarkdownRenderer: React.FC<MarkdownRendererProps> = ({
  content,
  className = '',
  isStreaming = false,
  citations,
  onCitationClick,
}) => {
  const rootRef = useRef<HTMLDivElement>(null);
  const [mermaidTheme, setMermaidTheme] = useState<'default' | 'dark'>(() =>
    document.documentElement.classList.contains('dark') ? 'dark' : 'default',
  );
  const [hoveredCite, setHoveredCite] = useState<{
    key: string;
    raw: string;
    item: CitationLookupItem | null;
    left: number;
    top: number;
    placeAbove: boolean;
  } | null>(null);
  const hideTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const observer = new MutationObserver(() => {
      const next = document.documentElement.classList.contains('dark') ? 'dark' : 'default';
      setMermaidTheme((cur) => (cur === next ? cur : next));
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    return () => {
      if (hideTimerRef.current) window.clearTimeout(hideTimerRef.current);
    };
  }, []);

  const blocks = useMemo(() => splitMarkdownBlocks(content || ''), [content]);

  const cancelHide = useCallback(() => {
    if (hideTimerRef.current) {
      window.clearTimeout(hideTimerRef.current);
      hideTimerRef.current = null;
    }
  }, []);

  const scheduleHide = useCallback(() => {
    cancelHide();
    hideTimerRef.current = window.setTimeout(() => setHoveredCite(null), 150);
  }, [cancelHide]);

  const openPopoverForBadge = useCallback(
    (badge: HTMLElement) => {
      cancelHide();
      const key = badge.dataset.dlCiteKey || '';
      const raw = badge.dataset.dlCiteRaw || badge.textContent || '';
      if (!key && !raw) return;
      const item = resolveCitationItem(citations, key, raw);
      const rect = badge.getBoundingClientRect();
      const popWidth = 310;
      const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
      const left = Math.max(12, Math.min(vw - popWidth - 12, rect.left + rect.width / 2 - popWidth / 2));
      const placeAbove = rect.top > 180;
      const top = placeAbove ? rect.top - 8 : rect.bottom + 8;
      setHoveredCite({ key, raw, item, left, top, placeAbove });
    },
    [cancelHide, citations],
  );

  const handleMouseOver = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      const badge = (e.target as HTMLElement | null)?.closest?.<HTMLElement>('.dl-cite-badge');
      if (badge) openPopoverForBadge(badge);
    },
    [openPopoverForBadge],
  );

  const handleMouseOut = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      const badge = (e.target as HTMLElement | null)?.closest?.<HTMLElement>('.dl-cite-badge');
      if (badge) scheduleHide();
    },
    [scheduleHide],
  );

  const handleFocus = useCallback(
    (e: React.FocusEvent<HTMLDivElement>) => {
      const badge = (e.target as HTMLElement | null)?.closest?.<HTMLElement>('.dl-cite-badge');
      if (badge) openPopoverForBadge(badge);
    },
    [openPopoverForBadge],
  );

  const handleBlur = useCallback(
    (e: React.FocusEvent<HTMLDivElement>) => {
      const badge = (e.target as HTMLElement | null)?.closest?.<HTMLElement>('.dl-cite-badge');
      if (badge) scheduleHide();
    },
    [scheduleHide],
  );

  const triggerBadgeClick = useCallback(
    (badge: HTMLElement) => {
      const key = badge.dataset.dlCiteKey || '';
      const raw = badge.dataset.dlCiteRaw || badge.textContent || '';
      const item = resolveCitationItem(citations, key, raw);
      setHoveredCite(null);
      if (onCitationClick) {
        onCitationClick(item, raw, badge);
      } else if (item?.url && /^https?:\/\//i.test(item.url)) {
        window.open(item.url, '_blank', 'noopener,noreferrer');
      }
    },
    [citations, onCitationClick],
  );

  const handleClick = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      const badge = (e.target as HTMLElement | null)?.closest?.<HTMLElement>('.dl-cite-badge');
      if (badge) {
        e.preventDefault();
        triggerBadgeClick(badge);
      }
    },
    [triggerBadgeClick],
  );

  const labels = useMemo(() => Object.keys(citations || {})
    .filter((key) => key.startsWith('[') && key.endsWith(']') && citations?.[key].source)
    .sort((a, b) => b.length - a.length)
    .map((key) => key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    .join('|'), [citations]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      const badge = (e.target as HTMLElement | null)?.closest?.<HTMLElement>('.dl-cite-badge');
      if (badge) {
        e.preventDefault();
        triggerBadgeClick(badge);
      }
    },
    [triggerBadgeClick],
  );

  return (
    <div
      ref={rootRef}
      className={`research-prose break-words ${className}`}
      onMouseOver={handleMouseOver}
      onMouseOut={handleMouseOut}
      onFocus={handleFocus}
      onBlur={handleBlur}
      onClick={handleClick}
      onKeyDown={handleKeyDown}
    >
      {blocks.map((block, idx) => (
        <MemoMarkdownBlock
          key={idx}
          raw={block}
          labels={labels}
          mermaidTheme={mermaidTheme}
          isLastStreaming={isStreaming && idx === blocks.length - 1}
        />
      ))}
      {blocks.length === 0 && isStreaming && <span className="dl-stream-cursor" aria-hidden="true" />}

      {hoveredCite && (
        <div
          role="tooltip"
          data-testid="citation-hover-popover"
          onMouseEnter={cancelHide}
          onMouseLeave={scheduleHide}
          className="dl-popover fixed z-50 w-[310px] max-w-[calc(100vw-24px)] p-3 text-[12px] space-y-1.5"
          style={{
            left: hoveredCite.left,
            top: hoveredCite.top,
            transform: hoveredCite.placeAbove ? 'translateY(-100%)' : undefined,
          }}
        >
          <div className="flex items-center justify-between gap-2">
            <span
              className={`inline-flex items-center rounded-[5px] px-1.5 py-0.5 text-[11.5px] font-medium border ${
                hoveredCite.item?.kind === 'evidence' ? 'dl-status-info' : ''
              }`}
              style={
                hoveredCite.item?.kind === 'evidence'
                  ? undefined
                  : {
                      backgroundColor: 'var(--dl-subtle)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text-secondary)',
                    }
              }
            >
              {hoveredCite.item?.kind === 'evidence'
                ? '工具证据'
                : hoveredCite.item?.kind === 'paper'
                  ? '文献来源'
                  : '文内引注'}
            </span>
            <span className="font-mono text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              {hoveredCite.raw}
            </span>
          </div>

          {hoveredCite.item ? (
            <>
              <div className="font-medium leading-snug line-clamp-2" style={{ color: 'var(--dl-text)' }}>
                {hoveredCite.item.title}
              </div>
              {hoveredCite.item.meta && (
                <div className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                  {hoveredCite.item.meta}
                </div>
              )}
              {hoveredCite.item.snippet && (
                <div className="text-[11.5px] leading-relaxed line-clamp-3" style={{ color: 'var(--dl-text-secondary)' }}>
                  {hoveredCite.item.snippet}
                </div>
              )}
              <div className="pt-0.5 text-[11.5px] font-medium" style={{ color: 'var(--dl-status-info)' }}>
                点击打开完整溯源抽屉
              </div>
            </>
          ) : (
            <>
              <div className="font-medium leading-snug" style={{ color: 'var(--dl-text)' }}>
                引文标注 {hoveredCite.raw}
              </div>
              <div className="text-[11.5px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
                当前回复未附带该条目的结构化题录，点击可在溯源面板中发起检索核验。
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
};
