import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ClipboardCheck,
  Loader2,
  Plus,
  RefreshCw,
  Target,
  Trash2,
} from 'lucide-react';
import { api } from '../api';
import {
  allocateNextCriterionId,
  describeEvaluationSource,
  isLocalEndpointUrl,
  SPRINT_STATUS_META,
} from '../components/missions/missionUiHelpers';
import { SprintAttemptHistory } from '../components/missions/SprintAttemptHistory';
import { SprintEvaluationPanel } from '../components/missions/SprintEvaluationPanel';
import { useDialog } from '../components/ui';
import type {
  CliAgentPublic,
  MissionSprint,
  PublicConfig,
  ResearchMission,
  SprintCriterion,
} from '../types';

interface Props {
  projectId: string;
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  onOpenConversation: (cid: string) => void;
  onShowToast: (msg: string) => void;
}

export const MissionsStudio: React.FC<Props> = ({
  projectId,
  config,
  cliAgents,
  onOpenConversation,
  onShowToast,
}) => {
  const { confirm, prompt } = useDialog();
  const [missions, setMissions] = useState<ResearchMission[]>([]);
  const [activeId, setActiveId] = useState('');
  const [activeSprintId, setActiveSprintId] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');

  // Create Mission form
  const [creating, setCreating] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newObjective, setNewObjective] = useState('');
  const [newTemplate, setNewTemplate] = useState<'full_research' | 'repro_ablation' | 'custom'>('full_research');
  const [genEngine, setGenEngine] = useState('native:primary');
  const [evalEngine, setEvalEngine] = useState('native:primary');
  const [submittingMission, setSubmittingMission] = useState(false);

  // Per-sprint preserved drafts (isolated by sprintId so switching sprints never leaks previous drafts)
  const [contractDrafts, setContractDrafts] = useState<Record<string, SprintCriterion[]>>({});
  const [contractDirty, setContractDirty] = useState<Record<string, boolean>>({});
  const [extraNotes, setExtraNotes] = useState<Record<string, string>>({});
  const [evalNotes, setEvalNotes] = useState<Record<string, string>>({});

  // Action busy states + synchronous double-click refs
  const [savingContract, setSavingContract] = useState(false);
  const [runningSprint, setRunningSprint] = useState(false);
  const [evaluatingSprint, setEvaluatingSprint] = useState(false);
  const saveLockRef = useRef(false);
  const runLockRef = useRef(false);
  const evalLockRef = useRef(false);
  const listSeqRef = useRef(0);

  const effectivePid = projectId === 'all' ? 'default' : projectId;

  const loadMissions = useCallback(
    async (silent = false) => {
      const seq = ++listSeqRef.current;
      if (!silent) {
        setLoading(true);
        setLoadError('');
      }
      try {
        const res = await api.listMissions(effectivePid);
        if (seq !== listSeqRef.current) return;
        setMissions(res.missions);
        setLoadError('');
        setActiveId((cur) => (cur && res.missions.some((m) => m.id === cur) ? cur : res.missions[0]?.id || ''));
      } catch (e: any) {
        if (seq !== listSeqRef.current) return;
        const msg = e.message || '加载科研冲刺失败';
        if (!silent) {
          setLoadError(msg);
          onShowToast(msg);
        }
      } finally {
        if (seq === listSeqRef.current && !silent) {
          setLoading(false);
        }
      }
    },
    [effectivePid, onShowToast],
  );

  // Clear previous project's visible mission immediately on project switch (zero stale flash!)
  useEffect(() => {
    setMissions([]);
    setActiveId('');
    setActiveSprintId('');
    setCreating(false);
    setLoadError('');
    void loadMissions(false);
  }, [effectivePid, loadMissions]);

  const activeMission = useMemo(
    () => missions.find((m) => m.id === activeId) || missions[0] || null,
    [missions, activeId],
  );

  useEffect(() => {
    if (!activeMission) {
      setActiveSprintId('');
      return;
    }
    setActiveSprintId((cur) =>
      cur && activeMission.sprints.some((s) => s.id === cur) ? cur : activeMission.sprints[0]?.id || '',
    );
  }, [activeMission?.id, activeMission?.sprints.length]);

  const activeSprint: MissionSprint | null = useMemo(
    () => activeMission?.sprints.find((s) => s.id === activeSprintId) || activeMission?.sprints[0] || null,
    [activeMission, activeSprintId],
  );

  // Sync server contract into per-sprint draft ONLY when user does not have unsaved edits on that sprint
  useEffect(() => {
    if (!activeSprint) return;
    const sid = activeSprint.id;
    const serverCriteria = activeSprint.active_contract?.criteria || [];
    setContractDrafts((prev) => {
      if (contractDirty[sid]) return prev;
      return { ...prev, [sid]: serverCriteria };
    });
  }, [
    activeSprint?.id,
    activeSprint?.active_contract?.id,
    activeSprint?.active_contract?.revision,
    activeSprint?.active_contract?.updated_at,
    contractDirty,
  ]);

  const draftCriteria: SprintCriterion[] = useMemo(() => {
    if (!activeSprint) return [];
    return contractDrafts[activeSprint.id] ?? activeSprint.active_contract?.criteria ?? [];
  }, [activeSprint, contractDrafts]);

  const updateActiveDraftCriteria = useCallback(
    (updater: (prev: SprintCriterion[]) => SprintCriterion[]) => {
      if (!activeSprint) return;
      const sid = activeSprint.id;
      const base = contractDrafts[sid] ?? activeSprint.active_contract?.criteria ?? [];
      setContractDrafts((prev) => ({ ...prev, [sid]: updater(prev[sid] ?? base) }));
      setContractDirty((prev) => ({ ...prev, [sid]: true }));
    },
    [activeSprint, contractDrafts],
  );

  const activeMissionId = activeMission?.id || '';
  const hasRunningSprint = useMemo(
    () => Boolean(activeMission?.sprints.some((s) => s.generator_running || s.status === 'running')),
    [activeMission],
  );

  // Lightweight non-overlapping polling while any sprint in active mission is running
  useEffect(() => {
    if (!hasRunningSprint || !activeMissionId) return;
    const capturedPid = effectivePid;
    let cancelled = false;
    let inFlight = false;
    let timer: number | null = null;

    const scheduleNext = () => {
      if (cancelled) return;
      timer = window.setTimeout(() => {
        void pollOnce();
      }, 2500);
    };

    const pollOnce = async () => {
      if (cancelled || inFlight) return;
      inFlight = true;
      let stillRunning = true;
      try {
        const res = await api.getMission(activeMissionId);
        if (cancelled || res.mission.id !== activeMissionId || res.mission.project_id !== capturedPid) return;
        stillRunning = Boolean(res.mission.sprints.some((s) => s.generator_running || s.status === 'running'));
        setMissions((prev) => prev.map((m) => (m.id === activeMissionId ? res.mission : m)));
      } catch {
        // Ignore transient poll errors
      } finally {
        inFlight = false;
        if (!cancelled && stillRunning) {
          scheduleNext();
        }
      }
    };

    scheduleNext();
    return () => {
      cancelled = true;
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
    };
  }, [hasRunningSprint, activeMissionId, effectivePid]);

  // Close create form on Escape
  useEffect(() => {
    if (!creating) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setCreating(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [creating]);

  const evaluatorModelConfigured = useMemo(() => {
    if (!config) return false;
    const eid = activeMission?.evaluator_engine_id || 'primary';
    if (!eid || eid === 'primary') {
      return Boolean(config.chat.has_api_key || isLocalEndpointUrl(config.chat.base_url));
    }
    const profile = (config.model_pool || []).find((p) => p.id === eid && p.enabled);
    if (!profile) {
      return Boolean(config.chat.has_api_key || isLocalEndpointUrl(config.chat.base_url));
    }
    return Boolean(profile.has_api_key || profile.is_local || isLocalEndpointUrl(profile.base_url));
  }, [config, activeMission?.evaluator_engine_id]);

  const engineOptions = useMemo(() => {
    const opts: { key: string; label: string }[] = [
      { key: 'native:primary', label: `ProbeLab 主模型 (${config?.chat.model || '默认'})` },
    ];
    for (const p of (config?.model_pool || []).filter((m) => m.enabled)) {
      opts.push({ key: `native:${p.id}`, label: `模型池 · ${p.name}` });
    }
    for (const a of cliAgents.filter((x) => x.enabled)) {
      opts.push({ key: `cli:${a.id}`, label: `CLI · ${a.name}${a.detected ? ' (就绪)' : ''}` });
    }
    return opts;
  }, [config, cliAgents]);

  const replaceMission = useCallback((m: ResearchMission) => {
    setMissions((prev) => prev.map((x) => (x.id === m.id ? m : x)));
  }, []);

  const handleCreateMission = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim() || submittingMission) return;
    const [grk, geid] = genEngine.split(':');
    const [erk, eeid] = evalEngine.split(':');
    setSubmittingMission(true);
    try {
      const res = await api.createMission({
        project_id: effectivePid,
        title: newTitle.trim(),
        objective: newObjective.trim(),
        template: newTemplate,
        generator_runtime_kind: grk === 'cli' ? 'cli' : 'native',
        generator_engine_id: geid || 'primary',
        evaluator_runtime_kind: erk === 'cli' ? 'cli' : 'native',
        evaluator_engine_id: eeid || 'primary',
      });
      setMissions((prev) => [res.mission, ...prev]);
      setActiveId(res.mission.id);
      setActiveSprintId(res.mission.sprints[0]?.id || '');
      setNewTitle('');
      setNewObjective('');
      setCreating(false);
      onShowToast(`已创建科研冲刺「${res.mission.title}」(${res.mission.sprints.length} 个阶段)`);
    } catch (err: any) {
      onShowToast(err.message || '创建冲刺失败');
    } finally {
      setSubmittingMission(false);
    }
  };

  const handleSaveContract = async (status: 'draft' | 'agreed', bumpVersion = false) => {
    if (!activeSprint || saveLockRef.current) return;
    const sid = activeSprint.id;
    const usedIds = new Set<string>();
    const cleaned = draftCriteria
      .filter((c) => c.label.trim() || c.check.trim())
      .map((c, idx) => {
        let cid = (c.id || '').trim();
        if (!cid || usedIds.has(cid)) {
          let seq = 1;
          while (usedIds.has(`c${seq}`)) seq += 1;
          cid = `c${seq}`;
        }
        usedIds.add(cid);
        return {
          id: cid,
          label: c.label.trim() || `条款 ${idx + 1}`,
          check: c.check.trim(),
          threshold: c.threshold.trim() || '明确可验证',
          required: Boolean(c.required),
        };
      });
    if (!cleaned.length) {
      onShowToast('请至少填写一条验收条款后再签署');
      return;
    }
    saveLockRef.current = true;
    setSavingContract(true);
    try {
      const res = await api.saveSprintContract(sid, {
        criteria: cleaned,
        status,
        bump_version: bumpVersion,
      });
      replaceMission(res.mission);
      setContractDrafts((prev) => ({ ...prev, [sid]: res.contract.criteria }));
      setContractDirty((prev) => ({ ...prev, [sid]: false }));
      onShowToast(status === 'agreed' ? `已签署验收契约 v${res.contract.version}` : '已保存契约草案');
    } catch (e: any) {
      onShowToast(e.message || '保存契约失败');
    } finally {
      saveLockRef.current = false;
      setSavingContract(false);
    }
  };

  const handleRunSprint = async () => {
    if (!activeSprint || runLockRef.current) return;
    const sid = activeSprint.id;
    const note = (extraNotes[sid] || '').trim();
    runLockRef.current = true;
    setRunningSprint(true);
    try {
      const res = await api.runMissionSprint(sid, { extra_instruction: note });
      replaceMission(res.mission);
      setExtraNotes((prev) => ({ ...prev, [sid]: '' }));
      const att = res.attempt;
      if (att && att.status === 'completed') {
        onShowToast(`第 ${att.attempt_number} 次尝试已完成，可查看产物并发起复核`);
      } else if (att && att.status !== 'running' && att.status !== 'launching') {
        onShowToast(`第 ${att.attempt_number} 次尝试未正常完成：${att.error_detail || att.status}`);
      } else {
        onShowToast(`已启动第 ${activeSprint.sprint_number} 阶段执行`);
      }
    } catch (e: any) {
      onShowToast(e.message || '启动冲刺失败');
      if (activeMissionId) {
        api
          .getMission(activeMissionId)
          .then((r) => replaceMission(r.mission))
          .catch(() => {});
      }
    } finally {
      runLockRef.current = false;
      setRunningSprint(false);
    }
  };

  const handleEvaluateSprint = async (opts: {
    forceVerdict?: '' | 'pass' | 'rework';
    mode?: '' | 'auto' | 'offline_precheck';
  }) => {
    if (!activeSprint || evalLockRef.current) return;
    const sid = activeSprint.id;
    const forceVerdict = opts.forceVerdict || '';
    const mode = opts.mode || '';
    const isRunning = Boolean(activeSprint.generator_running || activeSprint.status === 'running');
    if (isRunning) {
      onShowToast('本轮仍在执行中，请等待结束后再复核');
      return;
    }
    if (!forceVerdict && activeSprint.active_contract?.status !== 'agreed') {
      onShowToast('请先签署验收契约后再执行自动复核');
      return;
    }
    evalLockRef.current = true;
    setEvaluatingSprint(true);
    try {
      const res = await api.evaluateMissionSprint(sid, {
        manual_note: (evalNotes[sid] || '').trim(),
        force_verdict: forceVerdict,
        mode,
        expected_contract_id: activeSprint.active_contract?.id || '',
        expected_contract_revision: activeSprint.active_contract?.revision,
        expected_attempt_id: activeSprint.latest_attempt?.id || '',
      });
      replaceMission(res.mission);
      setEvalNotes((prev) => ({ ...prev, [sid]: '' }));
      const ev = res.evaluation;
      const src = describeEvaluationSource(ev.evaluator_mode);
      if (src.kind === 'offline_precheck') {
        onShowToast(`离线预检完成（参考 ${ev.overall_score}/10），正式通过请运行独立模型复核或人工裁定`);
      } else if (src.kind === 'llm_blind_error') {
        onShowToast('独立模型复核异常或未通过校验，已拒绝自动通过');
      } else if (src.kind === 'manual_verdict') {
        onShowToast(ev.overall_passed ? `已人工裁定第 ${activeSprint.sprint_number} 阶段通过` : '已打回本阶段返工');
      } else {
        onShowToast(
          ev.overall_passed
            ? `第 ${activeSprint.sprint_number} 阶段独立复核通过（${ev.overall_score}/10）`
            : `独立复核未通过（${ev.overall_score}/10），已生成返工意见`,
        );
      }
    } catch (e: any) {
      onShowToast(e.message || '复核操作失败');
      if (activeMissionId) {
        api
          .getMission(activeMissionId)
          .then((r) => replaceMission(r.mission))
          .catch(() => {});
      }
    } finally {
      evalLockRef.current = false;
      setEvaluatingSprint(false);
    }
  };

  const handleAddSprint = async () => {
    if (!activeMission) return;
    const title = await prompt({
      title: '添加新阶段',
      defaultValue: `Sprint ${activeMission.sprints.length + 1} · 补充验证`,
      confirmLabel: '添加',
    });
    if (!title?.trim()) return;
    try {
      const res = await api.createMissionSprint(activeMission.id, { title: title.trim() });
      replaceMission(res.mission);
      const lastSp = res.mission.sprints[res.mission.sprints.length - 1];
      if (lastSp) setActiveSprintId(lastSp.id);
    } catch (e: any) {
      onShowToast(e.message || '添加阶段失败');
    }
  };

  const handleDeleteMission = async (mid: string) => {
    const ok = await confirm({
      title: '删除该科研冲刺记录？',
      description: '已生成的会话与工作区文件仍会保留。',
      confirmLabel: '确认删除',
      danger: true,
    });
    if (!ok) return;
    try {
      await api.deleteMission(mid);
      setMissions((prev) => prev.filter((m) => m.id !== mid));
      if (activeId === mid) setActiveId('');
      onShowToast('已删除科研冲刺');
    } catch (e: any) {
      onShowToast(e.message || '删除失败');
    }
  };

  const isActiveContractDirty = Boolean(activeSprint && contractDirty[activeSprint.id]);

  return (
    <div
      data-testid="missions-studio"
      className="h-full w-full flex flex-col md:flex-row overflow-hidden"
      style={{ backgroundColor: 'var(--dl-bg)' }}
    >
      {/* Desktop Left Mission Rail */}
      <aside
        className="hidden md:flex w-64 lg:w-72 shrink-0 border-r flex-col overflow-hidden"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
      >
        <div className="px-4 py-4 border-b flex items-center justify-between gap-2" style={{ borderColor: 'var(--dl-border)' }}>
          <div className="flex items-center gap-2 text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            <Target className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
            <span>科研冲刺</span>
          </div>
          <button
            type="button"
            onClick={() => setCreating((v) => !v)}
            className="dl-interactive dl-btn-primary inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-[12.5px] font-medium"
          >
            <Plus className="h-3.5 w-3.5" /> 新建
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-2.5 space-y-1.5">
          {loading && !missions.length ? (
            <div className="py-10 flex items-center justify-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
              <Loader2 className="h-4 w-4 animate-spin" /> 加载中…
            </div>
          ) : missions.length === 0 ? (
            <div
              className="rounded-2xl border border-dashed p-4 text-center space-y-2 text-[12.5px]"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
            >
              <div>当前项目尚未创建科研冲刺</div>
              <button
                type="button"
                onClick={() => setCreating(true)}
                className="text-[12.5px] font-medium hover:underline"
                style={{ color: 'var(--dl-accent)' }}
              >
                + 从模板新建冲刺
              </button>
            </div>
          ) : (
            missions.map((m) => {
              const active = activeMission?.id === m.id;
              return (
                <div
                  key={m.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => {
                    setCreating(false);
                    setActiveId(m.id);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      setCreating(false);
                      setActiveId(m.id);
                    }
                  }}
                  className="group rounded-2xl p-3 border cursor-pointer transition space-y-2 focus-visible:outline-none focus-visible:ring-2"
                  style={{
                    backgroundColor: active ? 'var(--dl-card)' : 'transparent',
                    borderColor: active ? 'var(--dl-border-strong)' : 'transparent',
                  }}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-[13.5px] font-medium leading-snug line-clamp-2" style={{ color: 'var(--dl-text)' }}>
                      {m.title}
                    </span>
                    <button
                      type="button"
                      aria-label={`删除冲刺 ${m.title}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeleteMission(m.id);
                      }}
                      className="opacity-0 group-hover:opacity-100 focus:opacity-100 p-1 rounded hover:text-rose-400 transition shrink-0"
                      title="删除冲刺"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="space-y-1">
                    <div className="flex items-center justify-between text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                      <span>
                        {m.progress.passed}/{m.progress.total} 阶段通过
                      </span>
                      <span className="font-mono">{m.progress.percent}%</span>
                    </div>
                    <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--dl-subtle)' }}>
                      <div
                        className="h-full rounded-full transition-all"
                        style={{
                          width: `${m.progress.percent}%`,
                          backgroundColor: m.progress.percent === 100 ? '#10b981' : 'var(--dl-accent)',
                        }}
                      />
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </aside>

      {/* Narrow-Screen Compact Mission Switcher Bar */}
      <div
        className="flex md:hidden items-center gap-2 px-3 py-2.5 border-b shrink-0 min-w-0"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
      >
        <Target className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
        <select
          aria-label="选择科研冲刺"
          value={activeMission?.id || ''}
          onChange={(e) => {
            setCreating(false);
            setActiveId(e.target.value);
          }}
          className="flex-1 min-w-0 rounded-xl border px-2.5 py-1.5 text-[13px] outline-none truncate"
          style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
        >
          {missions.length === 0 ? (
            <option value="">暂无科研冲刺</option>
          ) : (
            missions.map((m) => (
              <option key={m.id} value={m.id}>
                {m.title} ({m.progress.passed}/{m.progress.total})
              </option>
            ))
          )}
        </select>
        <button
          type="button"
          onClick={() => setCreating((v) => !v)}
          className="dl-interactive dl-btn-primary inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-[12px] font-medium shrink-0"
        >
          <Plus className="h-3.5 w-3.5" /> 新建
        </button>
      </div>

      {/* Main Mission & Sprint Workspace */}
      <main className="flex-1 min-w-0 min-h-0 flex flex-col overflow-hidden">
        {loadError && (
          <div className="mx-4 mt-3 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px] text-rose-300">
            <span className="inline-flex items-center gap-1.5">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{loadError}</span>
            </span>
            <button
              type="button"
              onClick={() => void loadMissions(false)}
              className="px-2.5 py-1 rounded-lg border border-rose-500/40 hover:bg-rose-500/15 text-[12px]"
            >
              重试
            </button>
          </div>
        )}

        {creating ? (
          <div className="flex-1 overflow-y-auto overflow-x-hidden p-4 sm:p-8">
            <form onSubmit={handleCreateMission} className="max-w-2xl mx-auto dl-card rounded-3xl p-5 sm:p-6 space-y-5 dl-fade-up">
              <div>
                <h2 className="text-[18px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  新建科研冲刺计划
                </h2>
                <p className="text-[13px] mt-1" style={{ color: 'var(--dl-text-muted)' }}>
                  将课题拆分为阶段性冲刺：每阶段先明确可检验契约，再执行并记录每次尝试与产物，最后由独立复核或人工裁定验收。
                </p>
              </div>

              <div className="space-y-1.5">
                <label className="text-[13px] font-medium">冲刺标题</label>
                <input
                  required
                  autoFocus
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="例如：固态电解质界面稳定性复算与消融验证"
                  className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                />
              </div>

              <div className="space-y-1.5">
                <label className="text-[13px] font-medium">研究目标与核心约束</label>
                <textarea
                  rows={3}
                  value={newObjective}
                  onChange={(e) => setNewObjective(e.target.value)}
                  placeholder="说明科学假设、必备对照基线及防数据泄露等关键要求…"
                  className="w-full rounded-xl border px-3.5 py-2.5 text-[13.5px] outline-none resize-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
              </div>

              <div className="space-y-1.5">
                <label className="text-[13px] font-medium">阶段模板</label>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  {(
                    [
                      ['full_research', '完整实验与投稿', '4 阶段 · 文献→实验→检验→成稿'],
                      ['repro_ablation', '论文复现与消融', '3 阶段 · 拆解→复算→消融裁定'],
                      ['custom', '自定义单阶段', '1 阶段起步 · 自由追加'],
                    ] as const
                  ).map(([id, title, sub]) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setNewTemplate(id)}
                      className="rounded-2xl border p-3 text-left transition"
                      style={{
                        backgroundColor: newTemplate === id ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                        borderColor: newTemplate === id ? 'var(--dl-accent)' : 'var(--dl-border)',
                      }}
                    >
                      <div className="text-[13.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
                        {title}
                      </div>
                      <div className="text-[11.5px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                        {sub}
                      </div>
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    执行引擎
                  </label>
                  <select
                    value={genEngine}
                    onChange={(e) => setGenEngine(e.target.value)}
                    className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none"
                    style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  >
                    {engineOptions.map((o) => (
                      <option key={o.key} value={o.key}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1">
                  <label className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    独立复核模型
                  </label>
                  <select
                    value={evalEngine}
                    onChange={(e) => setEvalEngine(e.target.value)}
                    className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none"
                    style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  >
                    {engineOptions.filter((o) => o.key.startsWith('native:')).map((o) => (
                      <option key={o.key} value={o.key}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="flex justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setCreating(false)}
                  className="rounded-xl border px-4 py-2 text-[13.5px] hover:bg-[var(--dl-hover)]"
                  style={{ borderColor: 'var(--dl-border-strong)' }}
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={submittingMission || !newTitle.trim()}
                  className="dl-interactive dl-btn-primary rounded-xl px-5 py-2 text-[13.5px] font-medium disabled:opacity-50"
                >
                  {submittingMission ? '创建中…' : '创建并生成契约'}
                </button>
              </div>
            </form>
          </div>
        ) : loading && !activeMission ? (
          <div className="flex-1 flex items-center justify-center gap-2 text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 正在加载项目冲刺记录…
          </div>
        ) : !activeMission ? (
          <div className="flex-1 flex flex-col items-center justify-center p-6 sm:p-8 text-center space-y-3">
            <Target className="h-10 w-10 opacity-30" />
            <div className="text-[16px] font-medium" style={{ color: 'var(--dl-text)' }}>
              阶段性科研冲刺与独立复核
            </div>
            <p className="text-[13.5px] max-w-md" style={{ color: 'var(--dl-text-muted)' }}>
              为每个研究阶段签署明确验收标准，按次保存执行摘要与产物，并基于当次记录完成独立复核或人工裁定。
            </p>
            <button
              type="button"
              onClick={() => setCreating(true)}
              className="dl-interactive dl-btn-primary rounded-xl px-4 py-2 text-[13.5px] font-medium"
            >
              + 创建首个科研冲刺
            </button>
          </div>
        ) : (
          <>
            {/* Top Mission Header */}
            <div
              className="px-4 sm:px-6 py-3.5 border-b flex flex-wrap items-center justify-between gap-3 shrink-0 min-w-0"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <h1 className="dl-page-title break-words">
                    {activeMission.title}
                  </h1>
                  <span
                    className={`px-2.5 py-0.5 rounded-full text-[11.5px] font-medium border ${
                      activeMission.status === 'completed'
                        ? 'bg-emerald-500/14 text-emerald-300 border-emerald-500/35'
                        : 'border-[var(--dl-border)]'
                    }`}
                    style={
                      activeMission.status !== 'completed'
                        ? { backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }
                        : undefined
                    }
                  >
                    {activeMission.status === 'completed' ? '全部阶段已通过' : `进度 ${activeMission.progress.percent}%`}
                  </span>
                </div>
                {activeMission.objective && (
                  <p className="text-[12.5px] mt-1 line-clamp-2 break-words" style={{ color: 'var(--dl-text-muted)' }}>
                    {activeMission.objective}
                  </p>
                )}
              </div>

              <div className="flex items-center gap-2 shrink-0 text-[12px]">
                <button
                  type="button"
                  onClick={() => void loadMissions(false)}
                  className="h-8 px-2.5 rounded-xl border inline-flex items-center gap-1.5 hover:bg-[var(--dl-hover)]"
                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                  title="刷新状态"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">刷新</span>
                </button>
              </div>
            </div>

            {/* Sprint Step List + Active Sprint Detail */}
            <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
              {/* Sprint Step List (compact horizontal strip on narrow/tablet, left rail on lg) */}
              <div
                className="lg:w-64 shrink-0 border-b lg:border-b-0 lg:border-r p-3 overflow-y-auto overflow-x-hidden space-y-2"
                style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
              >
                <div className="flex items-center justify-between px-1">
                  <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                    冲刺阶段 ({activeMission.sprints.length})
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleAddSprint()}
                    className="text-[12px] hover:underline"
                    style={{ color: 'var(--dl-accent)' }}
                  >
                    + 追加
                  </button>
                </div>

                <div className="flex flex-wrap lg:flex-col gap-1.5" role="tablist" aria-label="冲刺阶段列表">
                  {activeMission.sprints.map((sp) => {
                    const sel = activeSprint?.id === sp.id;
                    const meta = SPRINT_STATUS_META[sp.status] || SPRINT_STATUS_META.pending;
                    const attCount = Math.max(sp.attempts?.length || 0, sp.attempt_count || 0);
                    return (
                      <button
                        key={sp.id}
                        type="button"
                        role="tab"
                        aria-selected={sel}
                        onClick={() => setActiveSprintId(sp.id)}
                        className="rounded-xl lg:rounded-2xl border px-2.5 py-1.5 lg:p-3 text-left transition lg:w-full lg:space-y-1 focus-visible:outline-none focus-visible:ring-2"
                        style={{
                          backgroundColor: sel ? 'var(--dl-card)' : 'transparent',
                          borderColor: sel ? 'var(--dl-accent)' : 'var(--dl-border)',
                        }}
                      >
                        <div className="flex items-center justify-between gap-1.5 lg:gap-2">
                          <span className="text-[11.5px] font-mono font-medium lg:font-normal" style={{ color: sel ? 'var(--dl-text)' : 'var(--dl-text-muted)' }}>
                            阶段 {sp.sprint_number}
                          </span>
                          <span className={`text-[10.5px] px-1.5 lg:px-2 py-0.5 rounded-full font-medium border ${meta.badgeClass}`}>
                            {meta.label}
                          </span>
                        </div>
                        <div className="hidden lg:block text-[13px] font-medium leading-snug break-words" style={{ color: 'var(--dl-text)' }}>
                          {sp.title}
                        </div>
                        <div className="hidden lg:flex items-center justify-between text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                          <span>{attCount} 次尝试</span>
                          {sp.latest_evaluation && (
                            <span
                              className={`font-mono ${
                                sp.latest_evaluation.overall_passed ? 'text-emerald-300' : 'text-rose-300'
                              }`}
                            >
                              {sp.latest_evaluation.overall_score}/10
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Active Sprint Detail */}
              {activeSprint && (
                <div
                  data-testid="missions-detail-scroll"
                  className="flex-1 min-w-0 overflow-y-auto overflow-x-hidden p-4 sm:p-6 space-y-5 dl-tab-swap"
                  key={activeSprint.id}
                >
                  {/* 1. Sprint Contract Card */}
                  <section className="dl-card rounded-2xl p-4 sm:p-5 space-y-3.5 min-w-0">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2 text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                          <ClipboardCheck className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                          <span>阶段验收契约</span>
                          <span
                            className="text-[11.5px] font-mono px-2 py-0.5 rounded-full border"
                            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                          >
                            v{activeSprint.active_contract?.version || 1}
                          </span>
                          <span
                            className={`text-[11px] px-2 py-0.5 rounded-full border ${
                              activeSprint.active_contract?.status === 'agreed'
                                ? 'bg-emerald-500/14 text-emerald-300 border-emerald-500/35'
                                : 'bg-indigo-500/14 text-indigo-300 border-indigo-500/35'
                            }`}
                          >
                            {activeSprint.active_contract?.status === 'agreed' ? '已签署' : '草案待签'}
                          </span>
                          {isActiveContractDirty && (
                            <span className="text-[11px] px-2 py-0.5 rounded-full border bg-amber-500/14 text-amber-300 border-amber-500/35">
                              未保存修改
                            </span>
                          )}
                        </div>
                        {activeSprint.description && (
                          <p className="text-[12.5px] break-words" style={{ color: 'var(--dl-text-muted)' }}>
                            {activeSprint.description}
                          </p>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-2 shrink-0">
                        <button
                          type="button"
                          onClick={() =>
                            updateActiveDraftCriteria((prev) => [
                              ...prev,
                              {
                                id: allocateNextCriterionId(prev),
                                label: '',
                                check: '',
                                threshold: '明确可验证',
                                required: true,
                              },
                            ])
                          }
                          className="rounded-xl border px-2.5 py-1.5 text-[12px] hover:bg-[var(--dl-hover)]"
                          style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                        >
                          + 条款
                        </button>
                        <button
                          type="button"
                          disabled={savingContract}
                          onClick={() => void handleSaveContract('agreed', false)}
                          className="dl-interactive dl-btn-primary rounded-xl px-3.5 py-1.5 text-[12.5px] font-medium disabled:opacity-50"
                        >
                          {savingContract ? '保存中…' : '签署生效契约'}
                        </button>
                      </div>
                    </div>

                    <div className="space-y-2">
                      {draftCriteria.map((c, idx) => (
                        <div
                          key={c.id + idx}
                          className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center rounded-xl p-2.5 border"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                        >
                          <input
                            aria-label={`条款 ${idx + 1} 名称`}
                            value={c.label}
                            onChange={(e) =>
                              updateActiveDraftCriteria((list) =>
                                list.map((x, i) => (i === idx ? { ...x, label: e.target.value } : x)),
                              )
                            }
                            placeholder="验收维度"
                            className="md:col-span-3 rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none min-w-0"
                            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          />
                          <input
                            aria-label={`条款 ${idx + 1} 要求`}
                            value={c.check}
                            onChange={(e) =>
                              updateActiveDraftCriteria((list) =>
                                list.map((x, i) => (i === idx ? { ...x, check: e.target.value } : x)),
                              )
                            }
                            placeholder="具体可核查验收要求"
                            className="md:col-span-6 rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none min-w-0"
                            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          />
                          <input
                            aria-label={`条款 ${idx + 1} 门槛`}
                            value={c.threshold}
                            onChange={(e) =>
                              updateActiveDraftCriteria((list) =>
                                list.map((x, i) => (i === idx ? { ...x, threshold: e.target.value } : x)),
                              )
                            }
                            placeholder="门槛"
                            className="md:col-span-2 rounded-lg border px-2.5 py-1.5 text-[12px] outline-none min-w-0"
                            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          />
                          <div className="md:col-span-1 flex items-center justify-end gap-1">
                            <button
                              type="button"
                              aria-label={`移除条款 ${c.label || idx + 1}`}
                              onClick={() => updateActiveDraftCriteria((list) => list.filter((_, i) => i !== idx))}
                              className="p-1.5 rounded hover:text-rose-400 opacity-65 hover:opacity-100"
                              title="移除条款"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>

                  {/* 2. Modular Execution & Attempt History Panel */}
                  <SprintAttemptHistory
                    sprint={activeSprint}
                    evaluatorModelConfigured={evaluatorModelConfigured}
                    extraNote={extraNotes[activeSprint.id] || ''}
                    onExtraNoteChange={(val) => setExtraNotes((prev) => ({ ...prev, [activeSprint.id]: val }))}
                    runningSprint={runningSprint}
                    onRunSprint={() => void handleRunSprint()}
                    onOpenConversation={onOpenConversation}
                  />

                  {/* 3. Modular Independent Review & Verdict Panel */}
                  <SprintEvaluationPanel
                    sprint={activeSprint}
                    evaluatorModelConfigured={evaluatorModelConfigured}
                    evalNote={evalNotes[activeSprint.id] || ''}
                    onEvalNoteChange={(val) => setEvalNotes((prev) => ({ ...prev, [activeSprint.id]: val }))}
                    evaluatingSprint={evaluatingSprint}
                    onEvaluate={(opts) => void handleEvaluateSprint(opts)}
                  />
                </div>
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
};
