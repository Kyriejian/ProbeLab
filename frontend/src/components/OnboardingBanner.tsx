import React, { useCallback, useEffect, useState } from 'react';
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  FlaskConical,
  KeyRound,
  Loader2,
  X,
} from 'lucide-react';
import {
  getOnboardingStatus,
  seedDemoProject,
  type DemoProjectCounts,
  type OnboardingStatus,
} from '../apiCommercial';
import { Badge, StatusBanner } from './ui';

const DISMISS_STORAGE_KEY = 'probelab.onboarding.dismissed';

const OFFLINE_CAPABILITY_CHIPS = [
  '全文检索',
  '统计拟合与 300 DPI 出图',
  '复现核验',
  '句级审稿与 Word 导出',
];

export interface OnboardingBannerProps {
  onOpenDemoProject: (projectId: string) => void;
  onOpenLibrary: () => void;
  onOpenSettings: () => void;
  onNavigateData?: () => void;
  compact?: boolean;
  className?: string;
}

function readDismissed(): boolean {
  try {
    return window.localStorage.getItem(DISMISS_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

function writeDismissed(value: boolean): void {
  try {
    if (value) {
      window.localStorage.setItem(DISMISS_STORAGE_KEY, '1');
    } else {
      window.localStorage.removeItem(DISMISS_STORAGE_KEY);
    }
  } catch {
    // ignore storage errors in restricted environments
  }
}

export const OnboardingBanner: React.FC<OnboardingBannerProps> = ({
  onOpenDemoProject,
  onOpenLibrary,
  onOpenSettings,
  onNavigateData,
  compact = false,
  className = '',
}) => {
  const [dismissed, setDismissed] = useState<boolean>(() => readDismissed());
  const [status, setStatus] = useState<OnboardingStatus | null>(null);
  const [seeding, setSeeding] = useState(false);
  const [seedSummary, setSeedSummary] = useState<{
    projectId: string;
    projectName: string;
    created: boolean;
    counts: DemoProjectCounts;
  } | null>(null);
  const [seedError, setSeedError] = useState('');

  useEffect(() => {
    let active = true;
    getOnboardingStatus()
      .then((res) => {
        if (active) setStatus(res);
      })
      .catch(() => {
        // Silent graceful degradation when backend endpoint is unavailable
      });
    return () => {
      active = false;
    };
  }, []);

  const handleToggleDismiss = useCallback((next: boolean) => {
    setDismissed(next);
    writeDismissed(next);
  }, []);

  const handleDemoAction = useCallback(async () => {
    setSeedError('');
    if (status?.has_demo_project && status.demo_project_id) {
      onOpenDemoProject(status.demo_project_id);
      return;
    }
    setSeeding(true);
    try {
      const res = await seedDemoProject();
      setSeedSummary({
        projectId: res.project_id,
        projectName: res.project_name,
        created: res.created,
        counts: res.counts,
      });
      setStatus((prev) => ({
        is_empty_workspace: false,
        has_configured_model: prev?.has_configured_model ?? false,
        has_demo_project: true,
        demo_project_id: res.project_id,
        demo_key: res.demo_key,
        offline_ready_features: prev?.offline_ready_features ?? [],
      }));
      onOpenDemoProject(res.project_id);
    } catch (err) {
      const msg = err instanceof Error ? err.message : '示例项目初始化失败，请稍后重试。';
      setSeedError(msg);
    } finally {
      setSeeding(false);
    }
  }, [onOpenDemoProject, status]);

  if (dismissed) {
    return (
      <div className={`flex items-center justify-end ${className}`}>
        <button
          type="button"
          onClick={() => handleToggleDismiss(false)}
          className="dl-btn dl-btn-ghost dl-btn-sm border border-[var(--dl-border)] text-[var(--dl-text-secondary)]"
        >
          <ChevronDown className="h-3.5 w-3.5" />
          <span>展开快速开始引导</span>
        </button>
      </div>
    );
  }

  const hasDemo = Boolean(status?.has_demo_project && status.demo_project_id);
  const hasModel = Boolean(status?.has_configured_model);

  return (
    <section
      aria-label="快速开始科研工作台"
      className={`rounded-xl border overflow-hidden ${className}`}
      style={{
        backgroundColor: 'var(--dl-card)',
        borderColor: 'var(--dl-border)',
      }}
    >
      {/* Header strip */}
      <div
        className={`flex flex-wrap items-center justify-between gap-2 border-b ${
          compact ? 'px-3.5 py-2.5' : 'px-4 py-3'
        }`}
        style={{
          borderColor: 'var(--dl-border-soft)',
          backgroundColor: 'var(--dl-wash-bg)',
        }}
      >
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <h2
            className="text-[13.5px] font-semibold tracking-tight shrink-0"
            style={{ color: 'var(--dl-text)' }}
          >
            快速开始科研工作台
          </h2>
          <Badge variant="ok" dot>
            免 API Key 立即可用
          </Badge>
          {!compact && (
            <div className="flex flex-wrap items-center gap-1.5">
              {OFFLINE_CAPABILITY_CHIPS.map((chip) => (
                <span
                  key={chip}
                  className="inline-flex items-center rounded-[5px] border px-1.5 h-[20px] text-[11.5px] leading-none whitespace-nowrap"
                  style={{
                    borderColor: 'var(--dl-border)',
                    backgroundColor: 'var(--dl-bg)',
                    color: 'var(--dl-text-secondary)',
                  }}
                >
                  {chip}
                </span>
              ))}
            </div>
          )}
        </div>
        <button
          type="button"
          onClick={() => handleToggleDismiss(true)}
          aria-label="收起快速开始引导"
          title="收起引导"
          className="dl-interactive inline-flex h-6 w-6 items-center justify-center rounded-md hover:bg-[var(--dl-hover)] shrink-0"
          style={{ color: 'var(--dl-text-muted)' }}
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Inline status feedback */}
      {(seedError || seedSummary) && (
        <div className={compact ? 'px-3.5 pt-2.5' : 'px-4 pt-3'}>
          {seedError && (
            <StatusBanner
              variant="error"
              appearance="inline"
              onDismiss={() => setSeedError('')}
            >
              {seedError}
            </StatusBanner>
          )}
          {!seedError && seedSummary && (
            <StatusBanner
              variant="success"
              appearance="inline"
              onDismiss={() => setSeedSummary(null)}
            >
              <span className="dl-tabular">
                {seedSummary.created ? '已创建示例项目：' : '已定位现有示例项目：'}
                <strong className="font-medium">{seedSummary.projectName}</strong>（
                {seedSummary.counts.papers} 篇文献 · {seedSummary.counts.hypotheses} 条假说 ·{' '}
                {seedSummary.counts.cards} 张证据卡 · {seedSummary.counts.papers_draft} 篇手稿 ·{' '}
                {seedSummary.counts.data_files} 份数据文件）
              </span>
            </StatusBanner>
          )}
        </div>
      )}

      {/* Three equal-height action cards */}
      <div
        className={`grid grid-cols-1 md:grid-cols-3 ${
          compact ? 'gap-2.5 p-3.5' : 'gap-3 p-4'
        }`}
      >
        {/* Card 1: Demo project */}
        <article
          className="flex flex-col justify-between gap-3 rounded-lg border p-3.5"
          style={{
            borderColor: 'var(--dl-border)',
            backgroundColor: 'var(--dl-bg)',
          }}
        >
          <div className="space-y-1.5 min-w-0">
            <div className="flex items-center justify-between gap-2">
              <span
                className="inline-flex h-7 w-7 items-center justify-center rounded-md border shrink-0"
                style={{
                  borderColor: 'var(--dl-border)',
                  backgroundColor: 'var(--dl-subtle)',
                  color: 'var(--dl-text)',
                }}
              >
                <FlaskConical className="h-3.5 w-3.5" />
              </span>
              {hasDemo ? (
                <Badge variant="ok" dot>
                  已就绪
                </Badge>
              ) : (
                <Badge variant="neutral">推荐起步</Badge>
              )}
            </div>
            <h3
              className="text-[13px] font-semibold leading-snug pt-0.5"
              style={{ color: 'var(--dl-text)' }}
            >
              一键体验示例科研项目
            </h3>
            <p
              className="text-[12px] leading-relaxed"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              单原子 Fe-N4/C 催化动力学完整闭环，内置双语文献、实测规律 CSV、假说卡与 LaTeX 草稿。
            </p>
          </div>
          <div className="flex items-center gap-2 pt-0.5">
            <button
              type="button"
              disabled={seeding}
              onClick={handleDemoAction}
              className="dl-btn w-full justify-center"
              style={{
                backgroundColor: 'var(--dl-accent)',
                color: 'var(--dl-accent-fg)',
              }}
            >
              {seeding ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>正在初始化示例...</span>
                </>
              ) : (
                <>
                  <span>{hasDemo ? '打开示例项目' : '创建并体验示例'}</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </>
              )}
            </button>
          </div>
        </article>

        {/* Card 2: Import literature or experimental data */}
        <article
          className="flex flex-col justify-between gap-3 rounded-lg border p-3.5"
          style={{
            borderColor: 'var(--dl-border)',
            backgroundColor: 'var(--dl-bg)',
          }}
        >
          <div className="space-y-1.5 min-w-0">
            <div className="flex items-center justify-between gap-2">
              <span
                className="inline-flex h-7 w-7 items-center justify-center rounded-md border shrink-0"
                style={{
                  borderColor: 'var(--dl-border)',
                  backgroundColor: 'var(--dl-subtle)',
                  color: 'var(--dl-text)',
                }}
              >
                <BookOpen className="h-3.5 w-3.5" />
              </span>
              <Badge variant="neutral">本地优先</Badge>
            </div>
            <h3
              className="text-[13px] font-semibold leading-snug pt-0.5"
              style={{ color: 'var(--dl-text)' }}
            >
              导入自有文献或实验数据
            </h3>
            <p
              className="text-[12px] leading-relaxed"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              支持 PDF / Zotero 文献入库、CSV/XLSX 实验表拟合与可追溯证据矩阵构建。
            </p>
          </div>
          <div className="flex items-center gap-2 pt-0.5">
            <button
              type="button"
              onClick={onOpenLibrary}
              className="dl-btn dl-btn-outline flex-1 justify-center"
            >
              <span>打开文献库</span>
            </button>
            {onNavigateData && (
              <button
                type="button"
                onClick={onNavigateData}
                className="dl-btn dl-btn-secondary shrink-0"
              >
                <span>数据复现</span>
              </button>
            )}
          </div>
        </article>

        {/* Card 3: Configure LLM or local Ollama */}
        <article
          className="flex flex-col justify-between gap-3 rounded-lg border p-3.5"
          style={{
            borderColor: 'var(--dl-border)',
            backgroundColor: 'var(--dl-bg)',
          }}
        >
          <div className="space-y-1.5 min-w-0">
            <div className="flex items-center justify-between gap-2">
              <span
                className="inline-flex h-7 w-7 items-center justify-center rounded-md border shrink-0"
                style={{
                  borderColor: 'var(--dl-border)',
                  backgroundColor: 'var(--dl-subtle)',
                  color: 'var(--dl-text)',
                }}
              >
                <KeyRound className="h-3.5 w-3.5" />
              </span>
              {hasModel ? (
                <Badge variant="ok" dot>
                  已就绪
                </Badge>
              ) : (
                <Badge variant="neutral">按需启用</Badge>
              )}
            </div>
            <h3
              className="text-[13px] font-semibold leading-snug pt-0.5"
              style={{ color: 'var(--dl-text)' }}
            >
              配置大模型或本地 Ollama
            </h3>
            <p
              className="text-[12px] leading-relaxed"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              {hasModel
                ? '已检测到可用的模型连接，可直接启用深度推理、假说生成与润色工作流。'
                : '接入云端 API 或本机 Ollama / vLLM，全程受隐私护盾与脱敏规则保护。'}
            </p>
          </div>
          <div className="flex items-center gap-2 pt-0.5">
            <button
              type="button"
              onClick={onOpenSettings}
              className="dl-btn dl-btn-outline w-full justify-center"
            >
              {hasModel ? (
                <>
                  <CheckCircle2 className="h-3.5 w-3.5" style={{ color: 'var(--dl-status-ok)' }} />
                  <span>管理模型配置</span>
                </>
              ) : (
                <>
                  <span>前往模型设置</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </>
              )}
            </button>
          </div>
        </article>
      </div>
    </section>
  );
};
