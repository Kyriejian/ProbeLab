import React, { useEffect, useState } from 'react';
import { ArrowRight, ExternalLink, FlaskConical, ShieldCheck, Upload } from 'lucide-react';
import { api } from '../api';
import type { ReplicationCacheStatus } from '../types';
import { SampleCacheImportPanel } from './replication/SampleCacheImportPanel';

interface Props {
  hasModelKey: boolean;
  onOpenReplication: () => void;
  onOpenCustomLab: () => void;
  onShowToast: (msg: string) => void;
}

export const FirstUseStartCard: React.FC<Props> = ({
  hasModelKey,
  onOpenReplication,
  onOpenCustomLab,
  onShowToast,
}) => {
  const [cacheStatus, setCacheStatus] = useState<ReplicationCacheStatus | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

  const loadCacheStatus = () => {
    setLoadFailed(false);
    api
      .getReplicationCacheStatus()
      .then((res) => {
        setCacheStatus(res);
        setLoadFailed(false);
      })
      .catch(() => {
        setLoadFailed(true);
      });
  };

  useEffect(() => {
    let active = true;
    api
      .getReplicationCacheStatus()
      .then((res) => {
        if (active) {
          setCacheStatus(res);
          setLoadFailed(false);
        }
      })
      .catch(() => {
        if (active) setLoadFailed(true);
      });
    return () => {
      active = false;
    };
  }, []);

  if (!cacheStatus) {
    if (!loadFailed) return null;
    return (
      <div
        className="w-full max-w-[710px] mt-4 rounded-xl border px-3.5 py-2.5 flex items-center justify-between gap-2 text-[12.5px] dl-status-warn"
        role="status"
      >
        <span>离线复算样例状态读取受阻，请确认本机服务运行正常。</span>
        <button
          type="button"
          onClick={loadCacheStatus}
          className="rounded-md border border-current/30 px-2 py-0.5 text-[12px] font-medium hover:bg-black/5 dark:hover:bg-white/10 shrink-0"
        >
          重试
        </button>
      </div>
    );
  }

  const ready = cacheStatus.available;
  const paperUrl = cacheStatus.paper_official_url || 'https://journal.r-project.org/articles/RJ-2022-020/';
  const dataUrl = cacheStatus.data_official_url || 'https://allisonhorst.github.io/palmerpenguins/';

  return (
    <section
      data-testid="first-use-start-card"
      aria-label="免配置离线文献复算入口"
      className="w-full max-w-[820px] mt-4 rounded-xl border px-4 py-3 space-y-2.5"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className="inline-flex items-center gap-1.5 text-[13.5px] font-semibold"
              style={{ color: 'var(--dl-text)' }}
            >
              <FlaskConical className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
              <span>{ready ? '离线复算 · 公开样例已就绪' : '免模型离线复算 · 准备公开样例或自有文件'}</span>
            </span>
            <span
              data-testid="first-use-cache-pill"
              className={`inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full border shrink-0 ${
                ready ? 'dl-status-ok' : 'dl-status-warn'
              }`}
            >
              {ready && <ShieldCheck className="h-3 w-3 shrink-0" />}
              <span>{ready ? '已验 SHA-256' : '尚未导入样例'}</span>
            </span>
          </div>
          <p className="text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
            {ready
              ? '无需配置对话模型，可进入文献复算手动运行 Horst (2022) 企鹅数据双路复算、对比结果并导出离线核查包。'
              : hasModelKey
                ? '本机尚无已验证公开样例（默认不联网）。可手动导入公开论文与 CSV，或直接选择个人 PDF 与数据表。'
                : '无需配置对话模型即可离线复算。本机尚无样例缓存，请导入公开论文与 CSV，或直接选择个人 PDF 与数据表。'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {ready ? (
            <>
              <button
                type="button"
                data-testid="first-use-open-replication-btn"
                onClick={onOpenReplication}
                className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-[12.5px] font-medium"
              >
                <span>打开文献复算</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={onOpenCustomLab}
                className="dl-interactive inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-[12.5px] hover:bg-[var(--dl-hover)]"
                style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
              >
                <span>选择自有 PDF / CSV</span>
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                data-testid="first-use-toggle-import-btn"
                aria-expanded={importOpen}
                onClick={() => setImportOpen((v) => !v)}
                className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-[12.5px] font-medium"
              >
                <Upload className="h-3.5 w-3.5" />
                <span>{importOpen ? '收起样例导入' : '导入公开样例'}</span>
              </button>
              <button
                type="button"
                data-testid="first-use-custom-lab-btn"
                onClick={onOpenCustomLab}
                className="dl-interactive inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-[12.5px] hover:bg-[var(--dl-hover)]"
                style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
              >
                <span>选择自有 PDF / CSV</span>
              </button>
              <button
                type="button"
                data-testid="first-use-open-replication-btn"
                onClick={onOpenReplication}
                className="inline-flex items-center gap-1 px-2.5 py-2 rounded-xl text-[12.5px] hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <span>文献复算</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </>
          )}
        </div>
      </div>

      {!ready && !importOpen && (
        <div
          className="pt-2 border-t flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px]"
          style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
        >
          <span>官方公开来源：</span>
          <a
            href={paperUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 hover:underline"
            style={{ color: 'var(--dl-accent)' }}
          >
            <span>Horst 等论文 (RJ-2022-020)</span>
            <ExternalLink className="h-3 w-3" />
          </a>
          <a
            href={dataUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 hover:underline"
            style={{ color: 'var(--dl-accent)' }}
          >
            <span>palmerpenguins 数据</span>
            <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      )}

      {!ready && importOpen && (
        <SampleCacheImportPanel
          compact
          cacheStatus={cacheStatus}
          onImported={(next) => {
            setCacheStatus(next);
            setImportOpen(false);
          }}
          onShowToast={onShowToast}
        />
      )}
    </section>
  );
};
