import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  FlaskConical,
  GitCompare,
  Loader2,
  Play,
  RefreshCw,
  ShieldCheck,
  SlidersHorizontal,
} from 'lucide-react';
import { api } from '../api';
import type {
  ReplicationCacheStatus,
  ReplicationCompareResponse,
  ReplicationRunItem,
  ResearchRunSummary,
  RunDiagnosisStep,
} from '../types';
import { Badge, IconButton, SegmentedControl, StatusBanner, WorkspaceHeaderSlot } from '../components/ui';
import { EvidenceInspectorDrawer } from '../components/replication/EvidenceInspectorDrawer';
import { ReplicationCompareView } from '../components/replication/ReplicationCompareView';
import { ReplicationHistoryList } from '../components/replication/ReplicationHistoryList';
import { ReplicationRunDetail } from '../components/replication/ReplicationRunDetail';
import { SampleCacheImportPanel } from '../components/replication/SampleCacheImportPanel';
import { SelfHealingReproPanel } from '../components/SelfHealingReproPanel';
import { StatsFigureStudioPanel } from '../components/StatsFigureStudioPanel';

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
  const [importPanelOpen, setImportPanelOpen] = useState(false);
  const [isNarrow, setIsNarrow] = useState(() => (typeof window !== 'undefined' ? window.innerWidth < 768 : false));

  useEffect(() => {
    const onResize = () => setIsNarrow(window.innerWidth < 768);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const [tab, setTab] = useState<'detail' | 'compare' | 'stats_figure' | 'self_healing'>('detail');
  const [projectPapers, setProjectPapers] = useState<Array<{ id: string; title: string }>>([]);
  const [projectHypotheses, setProjectHypotheses] = useState<Array<{ id: string; title: string; status?: string }>>([]);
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
    setProjectPapers([]);
    setProjectHypotheses([]);
    setTab('detail');
  }, [effectivePid]);

  const loadStudioContext = useCallback(async () => {
    const reqPid = effectivePid;
    const [papersRes, hypRes] = await Promise.all([
      api.listPapers(reqPid).catch(() => ({ papers: [] })),
      api.listLibraryHypotheses(reqPid).catch(() => ({ hypotheses: [] })),
    ]);
    if (effectivePidRef.current !== reqPid) return;
    setProjectPapers(
      (papersRes.papers || []).map((p) => ({ id: p.id, title: p.title || p.id })),
    );
    setProjectHypotheses(
      (hypRes.hypotheses || []).map((h) => ({ id: h.id, title: h.title || h.id, status: h.status })),
    );
  }, [effectivePid]);

  useEffect(() => {
    void loadStudioContext();
  }, [loadStudioContext]);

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
  const topTabValue: 'repro_pack' | 'stats_figure' | 'self_healing' =
    tab === 'stats_figure' ? 'stats_figure' : tab === 'self_healing' ? 'self_healing' : 'repro_pack';
  const topTabOptions = useMemo(
    () => [
      { value: 'repro_pack', label: '文献复现核查包' },
      { value: 'stats_figure', label: '统计分析与期刊出图' },
      { value: 'self_healing', label: '通用数据自修复复现' },
    ],
    [],
  );

  return (
    <div
      data-testid="replication-studio"
      className="h-full flex flex-col overflow-hidden min-w-0"
      style={{ backgroundColor: 'var(--dl-bg)' }}
    >
      {/* Unified Global 42px Top Bar Slot */}
      <WorkspaceHeaderSlot
        leading={<FlaskConical className="h-4 w-4" style={{ color: 'var(--dl-text-secondary)' }} />}
        title="文献复算"
        badge={
          cacheStatus ? (
            <span
              data-testid="offline-cache-badge"
              title={cacheStatus.reason}
              className="hidden sm:inline-flex shrink-0"
            >
              <Badge
                variant={cacheReady ? 'ok' : cacheStatus.state === 'corrupted' ? 'err' : 'neutral'}
                size="sm"
                dot
              >
                {cacheReady
                  ? '离线样例已验'
                  : cacheStatus.state === 'missing'
                    ? '本机样例未导入'
                    : '缓存校验失败'}
              </Badge>
            </span>
          ) : undefined
        }
        center={
          <div className="max-w-full overflow-x-auto no-scrollbar">
            <SegmentedControl
              options={topTabOptions}
              value={topTabValue}
              onChange={(v) => {
                if (v === 'stats_figure' || v === 'self_healing') {
                  setTab(v);
                } else {
                  setTab('detail');
                }
              }}
              ariaLabel="复算工作台切换"
              size="sm"
            />
          </div>
        }
        actions={
          !isNarrow ? (
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={onOpenReplicationLab}
                className="dl-btn dl-btn-sm dl-btn-outline"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                <span>自定义复算</span>
              </button>

              <button
                type="button"
                data-testid="run-offline-case-btn"
                disabled={runningOffline || (cacheStatus !== null && !cacheReady)}
                title={cacheStatus && !cacheReady ? cacheStatus.reason : '使用已验证本机公开缓存离线复算 Horst (2022) 企鹅数据'}
                onClick={() => void handleRunOfflineExample()}
                className="dl-btn dl-btn-sm dl-btn-primary"
              >
                {runningOffline ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                <span>{runningOffline ? '复算中…' : '离线运行已验证案例'}</span>
              </button>

              <IconButton
                icon={<RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />}
                label="刷新复算记录"
                variant="ghost"
                size="sm"
                onClick={() => void loadData(false)}
              />
            </div>
          ) : undefined
        }
      />

      {/* Narrow-Screen Compact Wrapping Sub-Bar (< 768px) */}
      {isNarrow && (
        <div
          className="px-3.5 py-2 border-b space-y-2 shrink-0"
          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-bg)' }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="max-w-full overflow-x-auto no-scrollbar">
              <SegmentedControl
                options={topTabOptions}
                value={topTabValue}
                onChange={(v) => {
                  if (v === 'stats_figure' || v === 'self_healing') {
                    setTab(v);
                  } else {
                    setTab('detail');
                  }
                }}
                ariaLabel="复算工作台切换"
                size="sm"
              />
            </div>
            <IconButton
              icon={<RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />}
              label="刷新复算记录"
              variant="ghost"
              size="sm"
              onClick={() => void loadData(false)}
            />
          </div>
          {topTabValue === 'repro_pack' && (
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                data-testid="run-offline-case-btn"
                disabled={runningOffline || (cacheStatus !== null && !cacheReady)}
                onClick={() => void handleRunOfflineExample()}
                className="dl-btn dl-btn-sm dl-btn-primary"
              >
                {runningOffline ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                <span>{runningOffline ? '复算中…' : '离线运行已验证案例'}</span>
              </button>
              <button
                type="button"
                onClick={onOpenReplicationLab}
                className="dl-btn dl-btn-sm dl-btn-outline"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                <span>自定义复算</span>
              </button>
            </div>
          )}
        </div>
      )}

      {/* Slim Single-Line Collapsible Sample Import Strip (~38px by default) */}
      {topTabValue === 'repro_pack' && cacheStatus && !cacheStatus.available && (
        <div
          className="border-b shrink-0"
          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
        >
          <div className="px-4 py-1.5 min-h-[38px] flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0 flex-1 text-[12px]">
              <ShieldCheck
                className="h-3.5 w-3.5 shrink-0"
                style={{ color: cacheStatus.state === 'corrupted' ? 'var(--dl-status-err)' : 'var(--dl-text-muted)' }}
              />
              <span
                className="truncate sm:whitespace-normal"
                style={{ color: cacheStatus.state === 'corrupted' ? 'var(--dl-status-err)' : 'var(--dl-text-secondary)' }}
              >
                {cacheStatus.state === 'corrupted'
                  ? cacheStatus.reason
                  : '免模型离线样例尚未导入 · 支持本地校验公开 PDF/CSV 或直接使用自有文件'}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 shrink-0">
              <button
                type="button"
                data-testid="toggle-sample-import-btn"
                aria-expanded={importPanelOpen}
                onClick={() => setImportPanelOpen((v) => !v)}
                className="dl-btn dl-btn-sm dl-btn-outline"
              >
                <span>导入公开样例</span>
                {importPanelOpen ? (
                  <ChevronDown className="h-3.5 w-3.5" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5" />
                )}
              </button>
              {!importPanelOpen && (
                <button
                  type="button"
                  onClick={onOpenReplicationLab}
                  className="dl-btn dl-btn-sm dl-btn-ghost"
                >
                  <span>自有 PDF/CSV</span>
                </button>
              )}
            </div>
          </div>

          {importPanelOpen && (
            <div
              className="px-4 pb-3 pt-2 border-t dl-fade-up"
              style={{ borderColor: 'var(--dl-border-soft)' }}
            >
              <SampleCacheImportPanel
                compact
                cacheStatus={cacheStatus}
                onImported={(next) => {
                  setCacheStatus(next);
                  setImportPanelOpen(false);
                }}
                onOpenCustomLab={onOpenReplicationLab}
                onShowToast={onShowToast}
              />
            </div>
          )}
        </div>
      )}

      {loadError && (
        <div className="px-4 pt-3 shrink-0">
          <StatusBanner
            variant="error"
            onDismiss={() => setLoadError('')}
            dismissLabel="关闭错误"
          >
            {loadError}
          </StatusBanner>
        </div>
      )}

      {/* Full-Height Hairline Master-Detail Workbench */}
      <div
        data-testid="replication-scroll"
        className="flex-1 min-h-0 flex flex-col overflow-hidden"
      >
        {tab === 'stats_figure' ? (
          <main data-testid="stats-figure-studio-main" className="flex-1 min-h-0 overflow-y-auto px-4 py-4">
            <div className="max-w-7xl mx-auto w-full min-w-0">
              <StatsFigureStudioPanel
                projectId={effectivePid}
                papers={projectPapers}
                onNotify={onShowToast}
                onSavedToPaper={(_paperId, figureLabel) => {
                  onShowToast(`已保存期刊图件 ${figureLabel} 至论文草稿`);
                  void loadStudioContext();
                }}
              />
            </div>
          </main>
        ) : tab === 'self_healing' ? (
          <main data-testid="self-healing-repro-main" className="flex-1 min-h-0 overflow-y-auto px-4 py-4">
            <div className="max-w-7xl mx-auto w-full min-w-0">
              <SelfHealingReproPanel
                projectId={effectivePid}
                hypotheses={projectHypotheses}
                onWritebackDone={(_hypothesisId, verdict) => {
                  onShowToast(`已回写复现证据至假说（${verdict}）`);
                  void loadStudioContext();
                }}
              />
            </div>
          </main>
        ) : (
          <>
            {/* Sub-switch inside default 文献复现核查包 tab */}
            <div
              className="px-4 py-1.5 border-b flex items-center justify-between gap-2 shrink-0"
              style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-bg)' }}
            >
              <SegmentedControl
                options={[
                  { value: 'detail', label: '详情与核查包' },
                  {
                    value: 'compare',
                    label: '同项目对比',
                    icon: <GitCompare className="h-3 w-3" />,
                  },
                ]}
                value={tab}
                onChange={(v) => setTab(v as 'detail' | 'compare')}
                ariaLabel="复算核查子视图"
                size="sm"
              />
            </div>
            {loading && runs.length === 0 ? (
              <div className="flex-1 min-h-0 flex items-center justify-center gap-2 text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                <Loader2 className="h-4 w-4 animate-spin" /> 正在加载项目复算记录…
              </div>
            ) : tab === 'compare' ? (
              <main data-testid="compare-full-width-main" className="flex-1 min-h-0 overflow-y-auto px-4 py-4">
                <div className="max-w-6xl mx-auto w-full min-w-0">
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
                </div>
              </main>
            ) : (
              <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-y-auto lg:overflow-hidden min-w-0">
                <aside
                  className="lg:w-[300px] lg:shrink-0 lg:h-full lg:overflow-y-auto border-b lg:border-b-0 lg:border-r min-w-0 max-h-[260px] lg:max-h-none overflow-y-auto"
                  style={{ borderColor: 'var(--dl-border)' }}
                >
                  <ReplicationHistoryList
                    runs={runs}
                    selectedId={selectedRun?.id || ''}
                    compareIds={compareIds}
                    showCompareControls={false}
                    onSelectRun={(id) => {
                      setSelectedRunId(id);
                      setTab('detail');
                    }}
                    onToggleCompareId={handleToggleCompareId}
                  />
                </aside>

                <main className="flex-1 min-w-0 lg:h-full lg:overflow-y-auto px-4 py-4 lg:px-5 lg:py-4">
                  <ReplicationRunDetail
                    projectId={effectivePid}
                    run={selectedRun}
                    hasModelKey={hasModelKey}
                    cacheReady={cacheReady}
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
          </>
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
