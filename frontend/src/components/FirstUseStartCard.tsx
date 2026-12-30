import React, { useEffect, useState } from 'react';
import { ArrowRight, ExternalLink, HelpCircle, Upload, X } from 'lucide-react';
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
  const [sourceOpen, setSourceOpen] = useState(false);
  const [dismissed, setDismissed] = useState(false);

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

  if (dismissed) return null;

  if (!cacheStatus) {
    if (!loadFailed) return null;
    return (
      <div
        className="w-full max-w-[660px] mt-3 px-2 py-1.5 flex items-center justify-between gap-2 text-[12px] rounded-md dl-status-warn"
        role="status"
      >
        <span>离线复算样例状态读取受阻，请确认本机服务运行正常。</span>
        <button
          type="button"
          onClick={loadCacheStatus}
          className="dl-btn dl-btn-sm dl-btn-ghost shrink-0"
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
      className="w-full max-w-[660px] mt-3.5 space-y-2"
    >
      <div className="flex flex-wrap items-center justify-center sm:justify-between gap-x-2.5 gap-y-1.5 px-1 text-[12px]">
        <div
          data-testid="first-use-cache-pill"
          className="inline-flex items-center gap-1.5 shrink-0"
          style={{ color: 'var(--dl-text-muted)' }}
          title={
            ready
              ? '可直接运行 Horst (2022) 企鹅数据双路复算并导出核查包'
              : hasModelKey
                ? '默认不联网；可导入公开论文与 CSV，或直接选择自有文件'
                : '无需对话模型密钥；导入公开样例或选择自有文件即可离线复算'
          }
        >
          <span
            aria-hidden="true"
            className="h-1.5 w-1.5 rounded-full shrink-0"
            style={{ backgroundColor: ready ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)' }}
          />
          <span>{ready ? '离线样例已就绪' : '免模型离线复算'}</span>
        </div>

        <div className="flex flex-wrap items-center justify-center gap-1">
          {ready ? (
            <>
              <button
                type="button"
                data-testid="first-use-open-replication-btn"
                onClick={onOpenReplication}
                className="dl-interactive inline-flex items-center gap-1 h-[24px] px-2 rounded-full text-[12px] font-medium hover:bg-[var(--dl-hover)] whitespace-nowrap"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <span>文献复算</span>
                <ArrowRight className="h-3 w-3" />
              </button>
              <span aria-hidden="true" style={{ color: 'var(--dl-border-strong)' }}>·</span>
              <button
                type="button"
                onClick={onOpenCustomLab}
                className="dl-interactive inline-flex items-center gap-1 h-[24px] px-2 rounded-full text-[12px] hover:bg-[var(--dl-hover)] whitespace-nowrap"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                <span>选择自有文件</span>
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                data-testid="first-use-toggle-import-btn"
                aria-expanded={importOpen}
                onClick={() => setImportOpen((v) => !v)}
                className="dl-interactive inline-flex items-center gap-1 h-[24px] px-2 rounded-full text-[12px] hover:bg-[var(--dl-hover)] whitespace-nowrap"
                style={{
                  backgroundColor: importOpen ? 'var(--dl-sel)' : 'transparent',
                  color: importOpen ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                }}
              >
                <Upload className="h-3 w-3" />
                <span>{importOpen ? '收起导入' : '导入公开样例'}</span>
              </button>
              <span aria-hidden="true" style={{ color: 'var(--dl-border-strong)' }}>·</span>
              <button
                type="button"
                data-testid="first-use-custom-lab-btn"
                onClick={onOpenCustomLab}
                className="dl-interactive inline-flex items-center gap-1 h-[24px] px-2 rounded-full text-[12px] hover:bg-[var(--dl-hover)] whitespace-nowrap"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <span>选择自有文件</span>
              </button>
              <span aria-hidden="true" style={{ color: 'var(--dl-border-strong)' }}>·</span>
              <button
                type="button"
                data-testid="first-use-open-replication-btn"
                onClick={onOpenReplication}
                className="dl-interactive inline-flex items-center gap-1 h-[24px] px-2 rounded-full text-[12px] hover:bg-[var(--dl-hover)] whitespace-nowrap"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <span>文献复算</span>
                <ArrowRight className="h-3 w-3" />
              </button>
            </>
          )}

          {!ready && (
            <button
              type="button"
              aria-label="查看公开样例来源"
              aria-expanded={sourceOpen}
              title="查看公开样例来源"
              onClick={() => setSourceOpen((v) => !v)}
              className="dl-interactive h-[22px] w-[22px] rounded-md inline-flex items-center justify-center hover:bg-[var(--dl-hover)]"
              style={{ color: sourceOpen ? 'var(--dl-text)' : 'var(--dl-text-muted)' }}
            >
              <HelpCircle className="h-3.5 w-3.5" />
            </button>
          )}
          <button
            type="button"
            aria-label="暂时收起离线复算提示"
            title="暂时收起"
            onClick={() => setDismissed(true)}
            className="dl-interactive h-[22px] w-[22px] rounded-md inline-flex items-center justify-center opacity-60 hover:opacity-100 hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-muted)' }}
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      </div>

      {!ready && sourceOpen && !importOpen && (
        <div
          className="px-2.5 py-1.5 flex flex-wrap items-center justify-center sm:justify-start gap-x-3 gap-y-1 text-[11.5px] rounded-lg dl-fade-up"
          style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-muted)' }}
        >
          <span>无需模型密钥，默认不联网。公开样例来源：</span>
          <a
            href={paperUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 hover:underline"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            <span>Horst 等论文 (RJ-2022-020)</span>
            <ExternalLink className="h-2.5 w-2.5" />
          </a>
          <a
            href={dataUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 hover:underline"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            <span>palmerpenguins 数据</span>
            <ExternalLink className="h-2.5 w-2.5" />
          </a>
        </div>
      )}

      {!ready && importOpen && (
        <div className="rounded-xl border p-3 dl-fade-up" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
          <SampleCacheImportPanel
            compact
            cacheStatus={cacheStatus}
            onImported={(next) => {
              setCacheStatus(next);
              setImportOpen(false);
            }}
            onShowToast={onShowToast}
          />
        </div>
      )}
    </section>
  );
};
