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

  // Enhance fenced code blocks with quiet top-left language label & hover-revealed copy button
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const pres = Array.from(el.querySelectorAll<HTMLPreElement>('pre'));
    for (const pre of pres) {
      if (pre.parentElement?.dataset.dlCodeWrap) continue;
      const code = pre.querySelector('code');
      if (code?.classList.contains('language-mermaid')) continue;

      const langMatch = code ? /language-([a-zA-Z0-9_+-]+)/.exec(code.className) : null;
      const lang = langMatch ? langMatch[1] : '';

      const wrap = document.createElement('div');
      wrap.dataset.dlCodeWrap = '1';
      wrap.className = 'group relative my-3 rounded-[10px] overflow-hidden';
      wrap.style.backgroundColor = 'var(--dl-code-bg)';

      if (lang) {
        const header = document.createElement('div');
        header.className = 'flex items-center justify-between px-4 pt-2 pb-1 text-[11px] font-mono select-none';
        header.style.color = 'var(--dl-text-muted)';
        const label = document.createElement('span');
        label.textContent = lang;
        header.appendChild(label);
        wrap.appendChild(header);
      }

      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.textContent = '复制';
      copyBtn.className =
        'absolute right-2.5 top-2 rounded px-2 py-0.5 text-[11px] font-medium opacity-0 group-hover:opacity-100 focus-visible:opacity-100 transition-opacity cursor-pointer';
      copyBtn.style.backgroundColor = 'var(--dl-card)';
      copyBtn.style.color = 'var(--dl-text-secondary)';
      copyBtn.style.border = '1px solid var(--dl-border)';
      copyBtn.addEventListener('click', () => {
        const raw = code?.textContent ?? pre.textContent ?? '';
        navigator.clipboard?.writeText(raw).catch(() => {});
        copyBtn.textContent = '已复制';
        window.setTimeout(() => {
          copyBtn.textContent = '复制';
        }, 1600);
      });

      pre.parentNode?.insertBefore(wrap, pre);
      pre.style.margin = '0';
      pre.style.background = 'transparent';
      pre.style.border = 'none';
      if (lang) {
        pre.style.paddingTop = '4px';
      } else {
        pre.style.paddingRight = '58px';
      }
      wrap.appendChild(pre);
      wrap.appendChild(copyBtn);
    }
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
          wrapper.className = 'my-3 overflow-x-auto rounded-xl border p-3.5';
          wrapper.style.borderColor = 'var(--dl-border)';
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
