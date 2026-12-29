import DOMPurify from 'dompurify';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import 'katex/dist/katex.min.css';
import katex from 'katex';
import { marked } from 'marked';

let lastMermaidTheme: 'default' | 'dark' | null = null;

function renderMathInText(md: string): string {
  // Preserve fenced code blocks from math parsing
  const blocks: string[] = [];
  const placeholder = (i: number) => `@@CODE_BLOCK_${i}@@`;
  let safe = md.replace(/```[\s\S]*?```/g, (m) => {
    const idx = blocks.length;
    blocks.push(m);
    return placeholder(idx);
  });

  // Display math $$...$$ and \[...\]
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

  // Inline math $...$ (single line, non-empty, avoid currency like $100)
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

  // Track theme switches so Mermaid diagrams re-render cleanly in Light & Dark modes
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

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    // Restore rendered wrappers or pick fresh mermaid code blocks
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
          wrapper.className = 'my-3 overflow-x-auto rounded-2xl border p-3.5';
          wrapper.style.borderColor = 'var(--dl-border)';
          wrapper.style.backgroundColor = 'var(--dl-subtle)';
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
