import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, FileUp, Loader2, X } from 'lucide-react';
import { importCitations } from '../../apiR8Platform';
import type { CitationImportRequest, CitationImportResponse } from '../../types/r8Platform';

export interface CitationImportModalProps {
  projectId: string;
  onClose: () => void;
  onImported: () => void;
  onShowToast?: (msg: string) => void;
}

function detectFormat(text: string, filename = ''): CitationImportRequest['format'] {
  const lower = filename.toLowerCase();
  if (lower.endsWith('.bib') || lower.endsWith('.bibtex')) return 'bibtex';
  if (lower.endsWith('.ris')) return 'ris';
  const trimmed = text.trim();
  if (/^@\w+\s*\{/m.test(trimmed)) return 'bibtex';
  if (/^TY\s{2}-\s+/m.test(trimmed)) return 'ris';
  if (/10\.\d{4,9}\/[-._;()/:A-Z0-9]+/i.test(trimmed)) return 'doi_list';
  return 'auto';
}

export const CitationImportModal: React.FC<CitationImportModalProps> = ({
  projectId,
  onClose,
  onImported,
  onShowToast,
}) => {
  const [format, setFormat] = useState<CitationImportRequest['format']>('auto');
  const [content, setContent] = useState('');
  const [filename, setFilename] = useState('');
  const [deduplicate, setDeduplicate] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<CitationImportResponse | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const handleFile = async (file: File) => {
    try {
      const text = await file.text();
      setFilename(file.name);
      setContent(text);
      setFormat(detectFormat(text, file.name));
      setResult(null);
    } catch {
      setResult({
        ok: false,
        available: true,
        imported: 0,
        duplicates: 0,
        failed: 1,
        degraded_fields: [],
        errors: [`无法读取文件 ${file.name}`],
      });
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const raw = content.trim();
    if (!raw || submitting) return;
    setSubmitting(true);
    setResult(null);
    try {
      const resolvedFormat = format === 'auto' ? detectFormat(raw, filename) : format;
      const res = await importCitations(projectId, {
        format: resolvedFormat,
        content: raw,
        filename: filename || undefined,
        deduplicate,
      });
      setResult(res);
      if (res.ok && res.imported > 0) {
        onShowToast?.(`已导入 ${res.imported} 篇题录${res.duplicates ? `（去重跳过 ${res.duplicates} 篇）` : ''}`);
        onImported();
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-3"
      style={{ backgroundColor: 'var(--dl-proof-overlay)' }}
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="导入题录"
        data-testid="citation-import-modal"
        onClick={(e) => e.stopPropagation()}
        className="dl-popover dl-pop-in w-full max-w-xl max-h-[86vh] flex flex-col overflow-hidden rounded-2xl"
        style={{ backgroundColor: 'var(--dl-elevated)', borderColor: 'var(--dl-border)' }}
      >
        <div
          className="px-4 py-3 border-b flex items-center justify-between gap-2 shrink-0"
          style={{ borderColor: 'var(--dl-border-soft)' }}
        >
          <div className="min-w-0">
            <div className="text-[14px] font-semibold" style={{ color: 'var(--dl-text)' }}>
              导入文献题录
            </div>
            <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              支持 BibTeX (.bib)、RIS (.ris) 或批量 DOI 列表，自动去重并保留字段降级提示。
            </div>
          </div>
          <button
            type="button"
            aria-label="关闭导入题录弹窗"
            onClick={onClose}
            className="h-7 w-7 rounded-md inline-flex items-center justify-center hover:bg-[var(--dl-hover)] shrink-0"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="flex-1 min-h-0 overflow-y-auto p-4 space-y-3 text-[12.5px]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <label htmlFor="citation-format-select" style={{ color: 'var(--dl-text-secondary)' }}>
                格式
              </label>
              <select
                id="citation-format-select"
                value={format}
                onChange={(e) => setFormat(e.target.value as CitationImportRequest['format'])}
                className="h-[30px] rounded-lg border px-2 text-[12.5px] outline-none"
                style={{
                  backgroundColor: 'var(--dl-card)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              >
                <option value="auto">自动识别</option>
                <option value="bibtex">BibTeX (.bib)</option>
                <option value="ris">RIS (.ris)</option>
                <option value="doi_list">批量 DOI（每行一条）</option>
              </select>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="dl-btn dl-btn-outline dl-btn-sm"
              >
                <FileUp className="h-3.5 w-3.5" />
                <span>选择 .bib / .ris 文件</span>
              </button>
              <input
                ref={fileRef}
                type="file"
                accept=".bib,.bibtex,.ris,.txt"
                hidden
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void handleFile(f);
                  e.target.value = '';
                }}
              />
            </div>
          </div>

          {filename && (
            <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              已载入文件：<span className="font-mono">{filename}</span>
            </div>
          )}

          <textarea
            value={content}
            onChange={(e) => {
              setContent(e.target.value);
              setResult(null);
            }}
            rows={8}
            placeholder={'粘贴 BibTeX / RIS 内容，或每行一个 DOI，例如：\n10.1038/s41586-023-06221-2'}
            className="w-full rounded-xl border p-3 font-mono text-[12px] leading-relaxed outline-none resize-y focus:border-[var(--dl-border-strong)]"
            style={{
              backgroundColor: 'var(--dl-subtle)',
              borderColor: 'var(--dl-border)',
              color: 'var(--dl-text)',
            }}
          />

          <label className="inline-flex items-center gap-2 cursor-pointer select-none" style={{ color: 'var(--dl-text-secondary)' }}>
            <input
              type="checkbox"
              checked={deduplicate}
              onChange={(e) => setDeduplicate(e.target.checked)}
              style={{ accentColor: 'var(--dl-accent)' }}
            />
            <span>按 DOI / 规范化标题自动跳过重复记录</span>
          </label>

          {result && (
            <div
              data-testid="citation-import-summary"
              role="status"
              className={`rounded-xl border p-3 space-y-2 text-[12px] ${
                result.ok ? 'dl-status-ok' : 'dl-status-warn'
              }`}
            >
              <div className="flex items-start gap-2 font-medium">
                {result.ok ? (
                  <CheckCircle2 className="h-4 w-4 mt-0.5 shrink-0" />
                ) : (
                  <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" />
                )}
                <span>
                  {result.message ||
                    `导入 ${result.imported} 篇 · 重复跳过 ${result.duplicates} 篇 · 失败 ${result.failed} 篇`}
                </span>
              </div>
              {result.degraded_fields.length > 0 && (
                <div className="space-y-0.5 pl-6">
                  <div className="font-medium">字段降级说明（{result.degraded_fields.length}）：</div>
                  {result.degraded_fields.slice(0, 6).map((item, idx) => (
                    <div key={idx} className="text-[11.5px]">
                      {item.entry ? `${item.entry} · ` : ''}
                      {item.field ? `[${item.field}] ` : ''}
                      {item.reason}
                    </div>
                  ))}
                </div>
              )}
              {result.errors.length > 0 && (
                <div className="space-y-0.5 pl-6">
                  {result.errors.slice(0, 4).map((err, idx) => (
                    <div key={idx} className="text-[11.5px]">
                      {err}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-1">
            <button type="button" onClick={onClose} className="dl-btn dl-btn-ghost dl-btn-sm">
              关闭
            </button>
            <button
              type="submit"
              disabled={submitting || !content.trim()}
              className="dl-btn dl-btn-primary dl-btn-sm"
            >
              {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              <span>开始导入</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
