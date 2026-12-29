import React, { useRef, useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Loader2,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import { api } from '../../api';
import type { ReplicationCacheStatus } from '../../types';
import { StatusBanner } from '../ui';

interface Props {
  cacheStatus: ReplicationCacheStatus | null;
  onImported: (next: ReplicationCacheStatus) => void;
  onOpenCustomLab?: () => void;
  onShowToast: (msg: string) => void;
  compact?: boolean;
}

export const SampleCacheImportPanel: React.FC<Props> = ({
  cacheStatus,
  onImported,
  onOpenCustomLab,
  onShowToast,
  compact = false,
}) => {
  const submitLockRef = useRef(false);
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(true);

  const paperUrl = cacheStatus?.paper_official_url || 'https://journal.r-project.org/articles/RJ-2022-020/';
  const dataUrl = cacheStatus?.data_official_url || 'https://allisonhorst.github.io/palmerpenguins/';
  const canSubmit = Boolean(pdfFile && csvFile && !submitting);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pdfFile || !csvFile || submitLockRef.current) return;
    submitLockRef.current = true;
    setSubmitting(true);
    setError('');
    try {
      const next = await api.importReplicationCache(pdfFile, csvFile);
      setPdfFile(null);
      setCsvFile(null);
      onImported(next);
      onShowToast('两项固定指纹校验通过，已存入独立数据目录的离线样例缓存');
    } catch (err: any) {
      const msg = err?.message || '导入校验失败';
      setError(msg);
      onShowToast(msg);
    } finally {
      submitLockRef.current = false;
      setSubmitting(false);
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      data-testid="sample-cache-import-panel"
      className={`rounded-lg ${compact ? 'px-3.5 py-2.5' : 'p-4'}`}
      style={{ backgroundColor: 'var(--dl-wash-bg)' }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((v) => !v)}
          className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-left hover:opacity-85"
          style={{ color: 'var(--dl-text)' }}
        >
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
          )}
          <ShieldCheck className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
          <span>手动导入经校验的公开样例（默认不联网）</span>
        </button>
        <div className="flex flex-wrap items-center gap-3 text-[12px]">
          <a
            href={paperUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 hover:underline"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            <span>Horst 等论文</span>
            <ExternalLink className="h-3 w-3" />
          </a>
          <a
            href={dataUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 hover:underline"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            <span>palmerpenguins 数据</span>
            <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      </div>

      {expanded && (
        <div className="mt-2.5 space-y-2.5">
          <p className="text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
            选取本地已下载的公开论文 PDF 与配套 CSV。两项 SHA-256 均通过后才会存入独立数据目录，不写入安装目录，不覆盖已有有效缓存。
          </p>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <label
              className="dl-interactive rounded-md border px-3 py-2 flex items-center gap-2.5 cursor-pointer hover:border-[var(--dl-border-strong)]"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <FileText className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text)' }}>
                  选择公开论文 PDF（paper.pdf）
                </div>
                <div className="text-[11.5px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                  {pdfFile ? pdfFile.name : '点击选择本地 PDF 文件'}
                </div>
              </div>
              {pdfFile && <CheckCircle2 className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />}
              <input
                type="file"
                accept=".pdf,application/pdf"
                aria-label="选择公开论文 PDF"
                className="sr-only"
                onChange={(e) => {
                  setPdfFile(e.target.files?.[0] || null);
                  setError('');
                }}
              />
            </label>

            <label
              className="dl-interactive rounded-md border px-3 py-2 flex items-center gap-2.5 cursor-pointer hover:border-[var(--dl-border-strong)]"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <FileSpreadsheet className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text)' }}>
                  选择配套数据 CSV（penguins.csv）
                </div>
                <div className="text-[11.5px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                  {csvFile ? csvFile.name : '点击选择本地 CSV 文件'}
                </div>
              </div>
              {csvFile && <CheckCircle2 className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />}
              <input
                type="file"
                accept=".csv,text/csv"
                aria-label="选择配套数据 CSV"
                className="sr-only"
                onChange={(e) => {
                  setCsvFile(e.target.files?.[0] || null);
                  setError('');
                }}
              />
            </label>
          </div>

          {error && (
            <div data-testid="sample-import-error">
              <StatusBanner variant="error" appearance="inline">
                {error}
              </StatusBanner>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
            <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              {onOpenCustomLab ? '若无该公开样例，也可直接使用自有 PDF 与 CSV 进行 PCA / Pearson 复算。' : '导入后刷新页面仍然保留。'}
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              {onOpenCustomLab && (
                <button
                  type="button"
                  onClick={onOpenCustomLab}
                  className="dl-btn dl-btn-sm dl-btn-outline"
                >
                  使用自有 PDF / CSV
                </button>
              )}
              <button
                type="submit"
                data-testid="submit-sample-import-btn"
                disabled={!canSubmit}
                className="dl-btn dl-btn-sm dl-btn-primary"
              >
                {submitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                <span>{submitting ? '校验并写入中…' : '校验并导入缓存'}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </form>
  );
};
