import React, { useEffect, useState } from 'react';
import { ArrowRight, ExternalLink, FlaskConical, Upload } from 'lucide-react';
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
        className="w-full max-w-[710px] mt-4 rounded-lg border px-3 py-2 flex items-center justify-between gap-2 text-[12px] dl-status-warn"
        role="status"
      >
        <span>离线复算样例状态读取受阻，请确认本机服务运行正常。</span>
        <button
          type="button"
          onClick={loadCacheStatus}
          className="dl-btn dl-btn-sm dl-btn-outline shrink-0"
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
      className="w-full max-w-[820px] mt-4 rounded-xl border px-3.5 py-2.5 space-y-2"
      style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
    >
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2.5">
        <div className="min-w-0 space-y-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className="inline-flex items-center gap-1.5 text-[12.5px] font-medium"
              style={{ color: 'var(--dl-text)' }}
            >
              <FlaskConical className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
              <span>{ready ? '离线复算 · 公开样例已就绪' : '免模型离线复算'}</span>
            </span>
            <span
              data-testid="first-use-cache-pill"
              className="inline-flex items-center gap-1.5 text-[11.5px] shrink-0"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <span
                aria-hidden="true"
                className="h-1.5 w-1.5 rounded-full shrink-0"
                style={{ backgroundColor: ready ? 'var(--dl-status-ok)' : 'var(--dl-text-muted)' }}
              />
              <span>{ready ? '已验 SHA-256' : '尚未导入样例'}</span>
            </span>
          </div>
          <p className="text-[12px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
            {ready
              ? '可直接进入文献复算运行 Horst (2022) 企鹅数据双路复算并导出核查包。'
              : hasModelKey
                ? '默认不联网；可导入公开论文与 CSV，或直接选择自有文件。'
                : '无需对话模型密钥；导入公开样例或选择自有文件即可离线复算。'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          {ready ? (
            <>
              <button
                type="button"
                data-testid="first-use-open-replication-btn"
                onClick={onOpenReplication}
                className="dl-btn dl-btn-sm dl-btn-outline whitespace-nowrap"
              >
                <span>文献复算</span>
                <ArrowRight className="h-3 w-3" />
              </button>
              <button
                type="button"
                onClick={onOpenCustomLab}
                className="dl-btn dl-btn-sm dl-btn-ghost whitespace-nowrap"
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
                className="dl-btn dl-btn-sm dl-btn-outline whitespace-nowrap"
              >
                <Upload className="h-3 w-3" />
                <span>{importOpen ? '收起导入' : '导入公开样例'}</span>
              </button>
              <button
                type="button"
                data-testid="first-use-custom-lab-btn"
                onClick={onOpenCustomLab}
                className="dl-btn dl-btn-sm dl-btn-ghost whitespace-nowrap"
              >
                <span>选择自有文件</span>
              </button>
              <button
                type="button"
                data-testid="first-use-open-replication-btn"
                onClick={onOpenReplication}
                className="dl-btn dl-btn-sm dl-btn-ghost whitespace-nowrap"
              >
                <span>文献复算</span>
                <ArrowRight className="h-3 w-3" />
              </button>
            </>
          )}
        </div>
      </div>

      {!ready && !importOpen && (
        <div
          className="pt-1.5 border-t flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11.5px]"
          style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
        >
          <span>来源：</span>
          <a
            href={paperUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 hover:underline"
            style={{ color: 'var(--dl-text-muted)' }}
          >
            <span>Horst 等论文 (RJ-2022-020)</span>
            <ExternalLink className="h-2.5 w-2.5" />
          </a>
          <a
            href={dataUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 hover:underline"
            style={{ color: 'var(--dl-text-muted)' }}
          >
            <span>palmerpenguins 数据</span>
            <ExternalLink className="h-2.5 w-2.5" />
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
