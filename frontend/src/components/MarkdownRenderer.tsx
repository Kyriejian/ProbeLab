import DOMPurify from 'dompurify';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import 'katex/dist/katex.min.css';
import katex from 'katex';
import { marked } from 'marked';

let lastMermaidTheme: 'default' | 'dark' | null = null;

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

export const MarkdownRenderer: React.FC<{ content: string; className?: string }> = ({ content, className = '' }) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const [mermaidTheme, setMermaidTheme] = useState<'default' | 'dark'>(() =>
    document.documentElement.classList.contains('dark') ? 'dark' : 'default',
  );

  useEffect(() => {
    const observer = new MutationObserver(() => {
      const next = document.documentElement.classList.contains('dark') ? 'dark' : 'default';
      setMermaidTheme((cur) => (cur === next ? cur : next));
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
    return () => observer.disconnect();
  }, []);

  const html = useMemo(() => {
    const withMath = renderMathInText(content || '');
    return DOMPurify.sanitize(marked.parse(withMath, { gfm: true, breaks: true }) as string, {
      FORBID_TAGS: ['style', 'form', 'input', 'button', 'iframe', 'object', 'embed'],
    });
  }, [content]);

  // Enhance fenced code blocks (soft surface, quiet 29px lang row, ghost copy + wrap toggle) and tables
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    for (const table of Array.from(el.querySelectorAll<HTMLTableElement>('table'))) {
      if (!table.classList.contains('dl-table')) {
        table.classList.add('dl-table');
      }
    }

    const wrapObservers: ResizeObserver[] = [];
    const scrollCleanups: Array<() => void> = [];
    const pres = Array.from(el.querySelectorAll<HTMLPreElement>('pre'));
    for (const pre of pres) {
      if (pre.parentElement?.dataset.dlCodeWrap) continue;
      const code = pre.querySelector('code');
      if (code?.classList.contains('language-mermaid')) continue;

      const langMatch = code ? /language-([a-zA-Z0-9_+-]+)/.exec(code.className) : null;
      const lang = langMatch ? langMatch[1] : '';
      const lowerLang = lang.toLowerCase();
      let wrapped = ['text', 'txt', 'plaintext', 'plain', 'markdown', 'md', 'mdx'].includes(lowerLang);

      const wrap = document.createElement('div');
      wrap.dataset.dlCodeWrap = '1';
      wrap.className = 'group relative my-3 rounded-[10px] overflow-hidden';
      wrap.style.backgroundColor = 'var(--dl-code-bg)';

      if (lang) {
        const header = document.createElement('div');
        header.className = 'flex items-center h-[29px] px-4 text-[11.5px] font-mono select-none';
        header.style.color = 'var(--dl-text-muted)';
        const label = document.createElement('span');
        label.textContent = lang;
        header.appendChild(label);
        wrap.appendChild(header);
      }

      const controls = document.createElement('div');
      controls.className =
        'absolute right-1.5 top-[3.5px] flex items-center gap-0.5 rounded-md px-0.5 py-0.5 transition-opacity duration-150 opacity-0 group-hover:opacity-100 focus-within:opacity-100';
      controls.style.backgroundColor = 'color-mix(in srgb, var(--dl-text) 4%, var(--dl-bg))';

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
      rightFade.className = 'pointer-events-none absolute right-0 bottom-0 w-8 transition-opacity duration-150';
      rightFade.style.top = lang ? '29px' : '0';
      rightFade.style.background = 'linear-gradient(to left, var(--dl-code-bg), transparent)';
      rightFade.style.opacity = '0';

      const syncOverflowHint = () => {
        const overflows = !wrapped && pre.scrollWidth > pre.clientWidth + 2;
        const canScrollRight = overflows && pre.scrollLeft + pre.clientWidth < pre.scrollWidth - 2;
        rightFade.style.opacity = canScrollRight ? '1' : '0';
        if (overflows || wrapped) {
          controls.classList.remove('opacity-0');
          controls.classList.add('opacity-100');
          wrapBtn.classList.remove('opacity-0', 'group-hover:opacity-100', 'focus-visible:opacity-100');
          wrapBtn.classList.add('opacity-80', 'group-hover:opacity-100');
        } else {
          controls.classList.add('opacity-0');
          controls.classList.remove('opacity-100');
          wrapBtn.classList.remove('opacity-80');
          wrapBtn.classList.add('opacity-0', 'group-hover:opacity-100', 'focus-visible:opacity-100');
        }
      };

      let copyTimer: number | null = null;
      copyBtn.addEventListener('click', () => {
        const raw = code?.textContent ?? pre.textContent ?? '';
        navigator.clipboard?.writeText(raw).catch(() => {});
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
        pre.style.paddingTop = '2px';
        pre.style.paddingBottom = '14px';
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
          wrapper.style.backgroundColor = 'var(--dl-code-bg)';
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

  return (
    <div
      ref={containerRef}
      className={`research-prose break-words ${className}`}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
};
