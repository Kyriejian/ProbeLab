import React, { useCallback, useRef, useState } from 'react';
import {
  ArrowRight,
  Download,
  Loader2,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import {
  exportProjectArchive,
  formatBytes,
  importProjectArchive,
  type ImportArchiveResponse,
} from '../apiCommercial';
import { Badge, StatusBanner } from './ui';

export interface ProjectArchiveControlsProps {
  projectId: string;
  projectName?: string;
  onImported?: (projectId: string, projectName: string) => void;
  compact?: boolean;
}

export const ProjectArchiveControls: React.FC<ProjectArchiveControlsProps> = ({
  projectId,
  projectName,
  onImported,
  compact = false,
}) => {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [exporting, setExporting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [exportSuccess, setExportSuccess] = useState<{
    filename: string;
    sizeBytes: number;
  } | null>(null);
  const [importResult, setImportResult] = useState<ImportArchiveResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState('');

  const handleExport = useCallback(async () => {
    if (!projectId || exporting) return;
    setErrorMsg('');
    setExportSuccess(null);
    setExporting(true);
    try {
      const res = await exportProjectArchive(projectId, projectName);
      setExportSuccess({ filename: res.filename, sizeBytes: res.sizeBytes });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '项目归档导出失败，请稍后重试。');
    } finally {
      setExporting(false);
    }
  }, [exporting, projectId, projectName]);

  const handlePickImportFile = useCallback(() => {
    if (importing) return;
    fileInputRef.current?.click();
  }, [importing]);

  const handleFileChange = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;

    setErrorMsg('');
    setImportResult(null);
    setImporting(true);
    try {
      const res = await importProjectArchive(file);
      setImportResult(res);
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : '归档校验或导入失败，请确认文件为有效的 .probelab.zip。',
      );
    } finally {
      setImporting(false);
    }
  }, []);

  const papersCount = importResult?.imported_counts?.project_papers ?? 0;
  const hypothesesCount = importResult?.imported_counts?.research_hypotheses ?? 0;
  const cardsCount = importResult?.imported_counts?.knowledge_cards ?? 0;
  const verifiedFiles = importResult?.verified_files ?? 0;

  return (
    <div className={compact ? 'space-y-2' : 'space-y-2.5'}>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={handleExport}
          disabled={!projectId || exporting || importing}
          className={`dl-btn dl-btn-outline ${compact ? 'dl-btn-sm' : ''}`}
        >
          {exporting ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Download className="h-3.5 w-3.5" />
          )}
          <span>{exporting ? '正在打包...' : '导出 .probelab.zip'}</span>
        </button>

        <button
          type="button"
          onClick={handlePickImportFile}
          disabled={importing || exporting}
          className={`dl-btn dl-btn-secondary ${compact ? 'dl-btn-sm' : ''}`}
        >
          {importing ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Upload className="h-3.5 w-3.5" />
          )}
          <span>{importing ? '校验并导入中...' : '导入归档'}</span>
        </button>

        <input
          ref={fileInputRef}
          type="file"
          accept=".zip,.probelab.zip"
          onChange={handleFileChange}
          aria-label="选择 .probelab.zip 归档文件"
          className="hidden"
        />
      </div>

      {errorMsg && (
        <StatusBanner
          variant="error"
          appearance="inline"
          onDismiss={() => setErrorMsg('')}
        >
          {errorMsg}
        </StatusBanner>
      )}

      {exportSuccess && !errorMsg && (
        <StatusBanner
          variant="success"
          appearance="inline"
          onDismiss={() => setExportSuccess(null)}
        >
          <span className="dl-tabular">
            已生成并下载归档 <strong className="font-medium">{exportSuccess.filename}</strong>（
            {formatBytes(exportSuccess.sizeBytes)}）
          </span>
        </StatusBanner>
      )}

      {importResult && (
        <StatusBanner
          variant="success"
          appearance="card"
          title={`已导入项目：${importResult.project_name}`}
          onDismiss={() => setImportResult(null)}
          action={
            onImported ? (
              <button
                type="button"
                onClick={() => onImported(importResult.project_id, importResult.project_name)}
                className="dl-btn dl-btn-sm border border-current/25 hover:bg-black/5 dark:hover:bg-white/10 whitespace-nowrap"
              >
                <span>切换到导入项目</span>
                <ArrowRight className="h-3 w-3" />
              </button>
            ) : undefined
          }
        >
          <div className="flex flex-wrap items-center gap-2 text-[12px] dl-tabular">
            <Badge
              variant="ok"
              icon={<ShieldCheck className="h-3 w-3" />}
            >
              SHA-256 校验通过（{verifiedFiles} 个文件）
            </Badge>
            <span>
              已恢复 {papersCount} 篇文献 · {hypothesesCount} 条假说 · {cardsCount} 张证据卡
            </span>
          </div>
        </StatusBanner>
      )}
    </div>
  );
};
