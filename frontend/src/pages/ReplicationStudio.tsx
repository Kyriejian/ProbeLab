import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  FlaskConical,
  GitCompare,
  Loader2,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from 'lucide-react';
import { api } from '../api';
import type {
  ReplicationCacheStatus,
  ReplicationCompareResponse,
  ReplicationRunItem,
  ResearchRunSummary,
  RunDiagnosisStep,
} from '../types';
import { EvidenceInspectorDrawer } from '../components/replication/EvidenceInspectorDrawer';
import { ReplicationCompareView } from '../components/replication/ReplicationCompareView';
import { ReplicationHistoryList } from '../components/replication/ReplicationHistoryList';
import { ReplicationRunDetail } from '../components/replication/ReplicationRunDetail';
import { SampleCacheImportPanel } from '../components/replication/SampleCacheImportPanel';

interface Props {
  projectId: string;
  hasModelKey?: boolean;
  initialRunId?: string;
  onConsumeInitialRunId?: () => void;
  onOpenConversation: (cid: string) => void;
  onOpenReplicationLab: () => void;
  onOpenSettings?: (tab?: 'chat' | 'appearance') => void;
  onShowToast: (msg: string) => void;
}

export const ReplicationStudio: React.FC<Props> = ({
  projectId,
  hasModelKey = false,
  initialRunId,
  onConsumeInitialRunId,
  onOpenConversation,
  onOpenReplicationLab,
  onOpenSettings,
  onShowToast,
}) => {
  const effectivePid = projectId === 'all' ? 'default' : projectId;
  const effectivePidRef = useRef(effectivePid);
  effectivePidRef.current = effectivePid;

  const listSeqRef = useRef(0);
  const cmpSeqRef = useRef(0);
  const runLockRef = useRef(false);

  const [cacheStatus, setCacheStatus] = useState<ReplicationCacheStatus | null>(null);
  const [runs, setRuns] = useState<ReplicationRunItem[]>([]);
  const [researchRuns, setResearchRuns] = useState<ResearchRunSummary[]>([]);
  const [researchLoading, setResearchLoading] = useState(false);
  const [researchError, setResearchError] = useState('');
  const [selectedRunId, setSelectedRunId] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [runningOffline, setRunningOffline] = useState(false);

  const [tab, setTab] = useState<'detail' | 'compare'>('detail');
  const [compareIds, setCompareIds] = useState<[string, string]>(['', '']);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState('');
  const [compareResult, setCompareResult] = useState<ReplicationCompareResponse | null>(null);
  const [evidenceTarget, setEvidenceTarget] = useState<{
    conversationId: string;
    evidenceId: string;
    runId: string;
    triggerEl: HTMLElement | null;
  } | null>(null);

  // Immediately wipe project-scoped state on project switch so old project data never leaks
  useEffect(() => {
    listSeqRef.current += 1;
    cmpSeqRef.current += 1;
    setRuns([]);
    setResearchRuns([]);
    setResearchError('');
    setSelectedRunId('');
    setLoadError('');
    setLoading(true);
    setCompareIds(['', '']);
    setCompareResult(null);
    setCompareError('');
    setEvidenceTarget(null);
    setTab('detail');
  }, [effectivePid]);

  const loadData = useCallback(
    async (silent = false, preferredRunId?: string) => {
      const seq = ++listSeqRef.current;
      const reqPid = effectivePid;
      if (!silent) {
        setLoading(true);
        setResearchLoading(true);
        setLoadError('');
        setResearchError('');
      }
      try {
        const [cacheRes, listRes, resRunsRes] = await Promise.all([
          api.getReplicationCacheStatus().catch(() => null),
          api.listProjectReplications(reqPid),
          api.listProjectResearchRuns(reqPid).catch((e: any) => {
            if (seq === listSeqRef.current && effectivePidRef.current === reqPid) {
              setResearchError(e?.message || '加载关联多角色研究失败');
            }
            return { project_id: reqPid, runs: [] as ResearchRunSummary[] };
          }),
        ]);
        if (seq !== listSeqRef.current || effectivePidRef.current !== reqPid) return;
        if (cacheRes) setCacheStatus(cacheRes);
        const list = listRes.runs || [];
        setRuns(list);
        setResearchRuns(resRunsRes.runs || []);
        setSelectedRunId((cur) => {
          if (preferredRunId && list.some((r) => r.id === preferredRunId)) return preferredRunId;
          if (cur && list.some((r) => r.id === cur)) return cur;
          return list[0]?.id || '';
        });
        if (preferredRunId && list.some((r) => r.id === preferredRunId)) {
          onConsumeInitialRunId?.();
        }
        setCompareIds((prev) => {
          const validA = prev[0] && list.some((r) => r.id === prev[0]) ? prev[0] : list[0]?.id || '';
          const validB =
            prev[1] && prev[1] !== validA && list.some((r) => r.id === prev[1])
              ? prev[1]
              : list.find((r) => r.id !== validA)?.id || '';
          return [validA, validB];
        });
      } catch (e: any) {
        if (seq !== listSeqRef.current || effectivePidRef.current !== reqPid) return;
        const msg = e?.message || '加载文献复算记录失败';
        if (!silent) {
          setLoadError(msg);
          onShowToast(msg);
        }
      } finally {
        if (seq === listSeqRef.current && effectivePidRef.current === reqPid && !silent) {
          setLoading(false);
          setResearchLoading(false);
        }
      }
    },
    [effectivePid, onConsumeInitialRunId, onShowToast],
  );

  useEffect(() => {
    void loadData(false, initialRunId || undefined);
  }, [loadData, initialRunId]);

  const runCompare = useCallback(
    async (idA: string, idB: string) => {
      if (!idA || !idB || idA === idB) return;
      const seq = ++cmpSeqRef.current;
      const reqPid = effectivePidRef.current;
      setCompareLoading(true);
      setCompareError('');
      try {
        const res = await api.compareProjectReplications(reqPid, idA, idB);
        if (seq !== cmpSeqRef.current || effectivePidRef.current !== reqPid) return;
        setCompareResult(res);
      } catch (e: any) {
        if (seq !== cmpSeqRef.current || effectivePidRef.current !== reqPid) return;
        setCompareResult(null);
        setCompareError(e?.message || '对照失败');
      } finally {
        if (seq === cmpSeqRef.current && effectivePidRef.current === reqPid) {
          setCompareLoading(false);
        }
      }
    },
    [],
  );

  useEffect(() => {
    if (tab === 'compare' && compareIds[0] && compareIds[1] && compareIds[0] !== compareIds[1]) {
      void runCompare(compareIds[0], compareIds[1]);
    }
  }, [tab, compareIds, runCompare]);

  const handleRunOfflineExample = async () => {
    if (runLockRef.current) return;
    if (cacheStatus && !cacheStatus.available) {
      onShowToast(cacheStatus.reason);
      return;
    }
    runLockRef.current = true;
    setRunningOffline(true);
    const reqPid = effectivePid;
    try {
      const res = await api.runProjectReplication(reqPid, {
        method: 'example',
        offline_cache: true,
        sensitivity: true,
        cloud: false,
        ocr: 'off',
      });
      if (effectivePidRef.current !== reqPid) return;
      const created = res.run;
      setRuns((prev) => {
        const next = [created, ...prev.filter((x) => x.id !== created.id)];
        setCompareIds([created.id, next[1]?.id || '']);
        return next;
      });
      setSelectedRunId(created.id);
      setTab('detail');
      onShowToast(`已完成离线双路复算（${created.id}），结论：${created.record.run_meta.verdict_label}`);
    } catch (e: any) {
      onShowToast(e?.message || '离线复算执行失败');
      void loadData(true);
    } finally {
      runLockRef.current = false;
      setRunningOffline(false);
    }
  };

  const handleToggleCompareId = (runId: string) => {
    setCompareIds(([a, b]) => {
      if (a === runId) return [b, ''];
      if (b === runId) return [a, ''];
      if (!a) return [runId, b];
      return [a, runId];
    });
  };

  const selectedRun = useMemo(
    () => runs.find((r) => r.id === selectedRunId) || runs[0] || null,
    [runs, selectedRunId],
  );

  const linkedResearchForSelected = useMemo(() => {
    if (!selectedRun) return researchRuns;
    const direct = researchRuns.filter((r) => r.source_replication_run_id === selectedRun.id);
    return direct.length > 0 ? direct : researchRuns;
  }, [researchRuns, selectedRun]);

  const handleInspectEvidence = useCallback(
    (conversationId: string, evidenceId: string, runId: string, triggerEl: HTMLElement | null) => {
      setEvidenceTarget({ conversationId, evidenceId, runId, triggerEl });
    },
    [],
  );

  const handleDiagnosisAction = useCallback(
    (targetRun: ResearchRunSummary | null, step: RunDiagnosisStep) => {
      if (step.action_type === 'open_settings') {
        onOpenSettings?.((step.target as 'chat' | 'appearance') || 'chat');
        return;
      }
      if (step.action_type === 'open_custom_lab') {
        onOpenReplicationLab();
        return;
      }
      if (step.action_type === 'switch_compare') {
        setTab('compare');
        return;
      }
      if (step.action_type === 'open_conversation') {
        const cid = targetRun?.conversation_id || selectedRun?.conversation_id;
        if (cid) onOpenConversation(cid);
        return;
      }
      if (step.action_type === 'open_evidence') {
        const r = targetRun || linkedResearchForSelected[0] || null;
        const firstEv = r?.evidence?.[0];
        if (r && firstEv) {
          setEvidenceTarget({
            conversationId: r.conversation_id,
            evidenceId: firstEv.id,
            runId: r.run_id,
            triggerEl: document.activeElement instanceof HTMLElement ? document.activeElement : null,
          });
        } else {
          onShowToast('当前记录暂无已登记工具证据 [E#]，请查看原文锚点或重新执行复算。');
        }
      }
    },
    [linkedResearchForSelected, onOpenConversation, onOpenReplicationLab, onOpenSettings, onShowToast, selectedRun],
  );

  const cacheReady = Boolean(cacheStatus?.available);

  return (
    <div
      data-testid="replication-studio"
      className="h-full flex flex-col overflow-hidden min-w-0"
      style={{ backgroundColor: 'var(--dl-bg)' }}
    >
      {/* Responsive Top Header (clean stacking on 390px, single band on wide) */}
      <div
        data-testid="replication-header"
        className="px-4 sm:px-5 py-3 border-b flex flex-col lg:flex-row lg:items-center lg:justify-between gap-2.5 shrink-0"
        style={{ borderColor: 'var(--dl-border)' }}
      >
        <div className="flex items-start gap-2.5 min-w-0">
          <div
            className="h-9 w-9 rounded-2xl flex items-center justify-center shrink-0 mt-0.5"
            style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
          >
            <FlaskConical className="h-4 w-4" />
          </div>
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-2 min-w-0">
              <h1 className="text-[15.5px] font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
                文献复算与离线核查
              </h1>
              {cacheStatus && (
                <span
                  data-testid="offline-cache-badge"
                  title={cacheStatus.reason}
                  className={`inline-flex items-center gap-1 text-[11.5px] px-2 py-0.5 rounded-full border shrink-0 ${
                    cacheReady
                      ? 'bg-teal-500/14 text-teal-300 border-teal-500/35'
                      : 'bg-rose-500/14 text-rose-300 border-rose-500/35'
                  }`}
                >
                  {cacheReady ? (
                    <ShieldCheck className="h-3 w-3 shrink-0" />
                  ) : (
                    <ShieldAlert className="h-3 w-3 shrink-0" />
                  )}
                  <span>
                    {cacheReady
                      ? '离线样本已验 SHA-256'
                      : cacheStatus.state === 'missing'
                        ? '离线缓存缺失'
                        : '离线缓存校验失败'}
                  </span>
                </span>
              )}
            </div>
            <p className="text-[12px] line-clamp-2 lg:truncate" style={{ color: 'var(--dl-text-muted)' }}>
              核对论文宣称值、主算与独立复算差异，支持同项目运行对照与白名单离线核查包导出。
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          <button
            type="button"
            data-testid="run-offline-case-btn"
            disabled={runningOffline || (cacheStatus !== null && !cacheReady)}
            title={cacheStatus && !cacheReady ? cacheStatus.reason : '使用已验证本机公开缓存离线复算 Horst (2022) 企鹅数据'}
            onClick={() => void handleRunOfflineExample()}
            className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-[12.5px] font-medium disabled:opacity-45 disabled:cursor-not-allowed"
          >
            {runningOffline ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            <span>{runningOffline ? '离线复算中…' : '离线运行已验证案例'}</span>
          </button>

          <button
            type="button"
            onClick={onOpenReplicationLab}
            className="dl-interactive inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            <span>自定义复算</span>
          </button>

          <div
            role="tablist"
            aria-label="复算视图切换"
            className="inline-flex rounded-xl p-0.5 border text-[12px]"
            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
          >
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'detail'}
              onClick={() => setTab('detail')}
              className="px-2.5 py-1 rounded-lg font-medium transition"
              style={{
                backgroundColor: tab === 'detail' ? 'var(--dl-card)' : 'transparent',
                color: tab === 'detail' ? 'var(--dl-text)' : 'var(--dl-text-muted)',
              }}
            >
              详情与核查包
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'compare'}
              onClick={() => setTab('compare')}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg font-medium transition"
              style={{
                backgroundColor: tab === 'compare' ? 'var(--dl-card)' : 'transparent',
                color: tab === 'compare' ? 'var(--dl-text)' : 'var(--dl-text-muted)',
              }}
            >
              <GitCompare className="h-3 w-3 shrink-0" />
              <span>同项目对比</span>
            </button>
          </div>

          <button
            type="button"
            aria-label="刷新复算记录"
            onClick={() => void loadData(false)}
            className="dl-interactive h-8 w-8 rounded-xl border flex items-center justify-center hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
            title="刷新复算记录"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* Actionable local verified sample import when cache is missing or corrupted */}
      {cacheStatus && !cacheStatus.available && (
        <div className="px-4 sm:px-5 pt-3 shrink-0 space-y-2">
          {cacheStatus.state === 'corrupted' && (
            <div
              role="alert"
              className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-3.5 py-2 text-[12.5px] text-rose-300 flex items-start gap-2"
            >
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{cacheStatus.reason}</span>
            </div>
          )}
          <SampleCacheImportPanel
            compact
            cacheStatus={cacheStatus}
            onImported={(next) => setCacheStatus(next)}
            onOpenCustomLab={onOpenReplicationLab}
            onShowToast={onShowToast}
          />
        </div>
      )}

      {loadError && (
        <div className="mx-4 sm:mx-5 mt-3 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3.5 py-2.5 flex items-center justify-between gap-2 text-[12.5px] text-rose-300 shrink-0">
          <span>{loadError}</span>
          <button type="button" aria-label="关闭错误" onClick={() => setLoadError('')}>
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Main Content Area */}
      <div
        data-testid="replication-scroll"
        className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden px-4 sm:px-5 py-4"
      >
        {loading && runs.length === 0 ? (
          <div className="h-full flex items-center justify-center gap-2 text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 正在加载项目复算记录…
          </div>
        ) : tab === 'compare' ? (
          <main data-testid="compare-full-width-main" className="max-w-6xl mx-auto w-full min-w-0">
            <ReplicationCompareView
              projectId={effectivePid}
              runs={runs}
              researchRuns={researchRuns}
              runIdA={compareIds[0]}
              runIdB={compareIds[1]}
              loading={compareLoading}
              error={compareError}
              result={compareResult}
              onChangeRunA={(id) => setCompareIds(([, b]) => [id, b])}
              onChangeRunB={(id) => setCompareIds(([a]) => [a, id])}
              onSwapDirection={() => setCompareIds(([a, b]) => [b, a])}
              onRunCompare={() => void runCompare(compareIds[0], compareIds[1])}
              onInspectEvidence={handleInspectEvidence}
            />
          </main>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start min-w-0">
            <aside className="lg:col-span-4 lg:sticky lg:top-0 lg:max-h-[calc(100vh-145px)] lg:overflow-y-auto min-w-0">
              <ReplicationHistoryList
                runs={runs}
                selectedId={selectedRun?.id || ''}
                compareIds={compareIds}
                onSelectRun={(id) => {
                  setSelectedRunId(id);
                  setTab('detail');
                }}
                onToggleCompareId={handleToggleCompareId}
              />
            </aside>

            <main className="lg:col-span-8 min-w-0">
              <ReplicationRunDetail
                projectId={effectivePid}
                run={selectedRun}
                hasModelKey={hasModelKey}
                researchRuns={linkedResearchForSelected}
                researchLoading={researchLoading}
                researchError={researchError}
                onInspectEvidence={handleInspectEvidence}
                onDiagnosisAction={handleDiagnosisAction}
                onOpenSettings={onOpenSettings}
                onOpenConversation={onOpenConversation}
                onShowToast={onShowToast}
              />
            </main>
          </div>
        )}
      </div>

      {evidenceTarget && (
        <EvidenceInspectorDrawer
          projectId={effectivePid}
          conversationId={evidenceTarget.conversationId}
          evidenceId={evidenceTarget.evidenceId}
          runId={evidenceTarget.runId}
          returnFocusTo={evidenceTarget.triggerEl}
          onClose={() => setEvidenceTarget(null)}
          onShowToast={onShowToast}
        />
      )}
    </div>
  );
};
