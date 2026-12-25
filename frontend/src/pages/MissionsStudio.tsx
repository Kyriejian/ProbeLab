import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  ClipboardCheck,
  ExternalLink,
  EyeOff,
  FileText,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Target,
  Trash2,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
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

const SPRINT_STATUS_META: Record<string, { label: string; color: string; bg: string }> = {
  pending: { label: '待启动', color: '#71717a', bg: 'rgba(113,113,122,0.12)' },
  contract_draft: { label: '契约草案', color: '#6366f1', bg: 'rgba(99,102,241,0.12)' },
  running: { label: '冲刺执行中', color: '#2563eb', bg: 'rgba(37,99,235,0.14)' },
  evaluating: { label: '待独立验收', color: '#d97706', bg: 'rgba(217,119,6,0.14)' },
  needs_rework: { label: '需返工修订', color: '#e11d48', bg: 'rgba(225,29,72,0.13)' },
  passed: { label: '已验收通过', color: '#059669', bg: 'rgba(5,150,105,0.14)' },
};

export const MissionsStudio: React.FC<Props> = ({
  projectId,
  config,
  cliAgents,
  onOpenConversation,
  onShowToast,
}) => {
  const [missions, setMissions] = useState<ResearchMission[]>([]);
  const [activeId, setActiveId] = useState('');
  const [activeSprintId, setActiveSprintId] = useState('');
  const [loading, setLoading] = useState(true);

  // Create Mission form
  const [creating, setCreating] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newObjective, setNewObjective] = useState('');
  const [newTemplate, setNewTemplate] = useState<'full_research' | 'repro_ablation' | 'custom'>('full_research');
  const [genEngine, setGenEngine] = useState('native:primary');
  const [evalEngine, setEvalEngine] = useState('native:primary');
  const [submittingMission, setSubmittingMission] = useState(false);

  // Contract editor state
  const [draftCriteria, setDraftCriteria] = useState<SprintCriterion[]>([]);
  const [savingContract, setSavingContract] = useState(false);
  const [runningSprint, setRunningSprint] = useState(false);
  const [evaluatingSprint, setEvaluatingSprint] = useState(false);
  const [extraNote, setExtraNote] = useState('');
  const [evalNote, setEvalNote] = useState('');

  const effectivePid = projectId === 'all' ? 'default' : projectId;

  const loadMissions = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const res = await api.listMissions(effectivePid);
        setMissions(res.missions);
        setActiveId((cur) => (cur && res.missions.some((m) => m.id === cur) ? cur : res.missions[0]?.id || ''));
      } catch (e: any) {
        if (!silent) onShowToast(e.message || '加载科研冲刺失败');
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [effectivePid, onShowToast],
  );

  useEffect(() => {
    void loadMissions(false);
  }, [loadMissions]);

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

  useEffect(() => {
    setDraftCriteria(activeSprint?.active_contract?.criteria || []);
  }, [activeSprint?.id, activeSprint?.active_contract?.id, activeSprint?.active_contract?.updated_at]);

  const hasRunningSprint = useMemo(
    () => Boolean(activeMission?.sprints.some((s) => s.generator_running || s.status === 'running')),
    [activeMission],
  );

  useEffect(() => {
    if (!hasRunningSprint || !activeMission) return;
    const t = window.setInterval(() => {
      api
        .getMission(activeMission.id)
        .then((res) => setMissions((prev) => prev.map((m) => (m.id === res.mission.id ? res.mission : m))))
        .catch(() => {});
    }, 3500);
    return () => window.clearInterval(t);
  }, [hasRunningSprint, activeMission?.id]);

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

  const replaceMission = (m: ResearchMission) => {
    setMissions((prev) => prev.map((x) => (x.id === m.id ? m : x)));
  };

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
    if (!activeSprint || savingContract) return;
    setSavingContract(true);
    try {
      const cleaned = draftCriteria
        .filter((c) => c.label.trim() || c.check.trim())
        .map((c, idx) => ({
          id: c.id || `c${idx + 1}`,
          label: c.label.trim() || `条款 ${idx + 1}`,
          check: c.check.trim(),
          threshold: c.threshold.trim() || '明确可验证',
          required: Boolean(c.required),
        }));
      const res = await api.saveSprintContract(activeSprint.id, {
        criteria: cleaned,
        status,
        bump_version: bumpVersion,
      });
      replaceMission(res.mission);
      onShowToast(status === 'agreed' ? `已签署验收契约 v${res.contract.version}` : '已保存契约草案');
    } catch (e: any) {
      onShowToast(e.message || '保存契约失败');
    } finally {
      setSavingContract(false);
    }
  };

  const handleRunSprint = async () => {
    if (!activeSprint || runningSprint) return;
    setRunningSprint(true);
    try {
      const res = await api.runMissionSprint(activeSprint.id, { extra_instruction: extraNote.trim() });
      replaceMission(res.mission);
      setExtraNote('');
      onShowToast(`已启动 Sprint ${activeSprint.sprint_number} 执行线程`);
    } catch (e: any) {
      onShowToast(e.message || '启动冲刺失败');
    } finally {
      setRunningSprint(false);
    }
  };

  const handleEvaluateSprint = async (forceVerdict: '' | 'pass' | 'rework' = '') => {
    if (!activeSprint || evaluatingSprint) return;
    setEvaluatingSprint(true);
    try {
      const res = await api.evaluateMissionSprint(activeSprint.id, {
        manual_note: evalNote.trim(),
        force_verdict: forceVerdict,
      });
      replaceMission(res.mission);
      setEvalNote('');
      onShowToast(
        res.evaluation.overall_passed
          ? `Sprint ${activeSprint.sprint_number} 独立验收通过（${res.evaluation.overall_score}/10），已自动沉淀至知识代谢！`
          : `独立验收未通过（${res.evaluation.overall_score}/10），已生成返工指引`,
      );
    } catch (e: any) {
      onShowToast(e.message || '独立验收失败');
    } finally {
      setEvaluatingSprint(false);
    }
  };

  const handleAddSprint = async () => {
    if (!activeMission) return;
    const title = window.prompt('输入新冲刺阶段名称：', `Sprint ${activeMission.sprints.length + 1} · 补充实验验证`);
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
    if (!window.confirm('删除该科研冲刺记录？（已生成的会话与工作区文件仍会保留）')) return;
    try {
      await api.deleteMission(mid);
      setMissions((prev) => prev.filter((m) => m.id !== mid));
      if (activeId === mid) setActiveId('');
      onShowToast('已删除科研冲刺');
    } catch (e: any) {
      onShowToast(e.message || '删除失败');
    }
  };

  return (
    <div className="h-full flex overflow-hidden" style={{ backgroundColor: 'var(--dl-bg)' }}>
      {/* Left Mission List Rail */}
      <aside
        className="w-72 shrink-0 border-r flex flex-col overflow-hidden"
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
              <div>尚未创建长周期科研冲刺</div>
              <button
                type="button"
                onClick={() => setCreating(true)}
                className="text-[12.5px] font-medium hover:underline"
                style={{ color: 'var(--dl-accent)' }}
              >
                + 从模板新建冲刺契约
              </button>
            </div>
          ) : (
            missions.map((m) => {
              const active = activeMission?.id === m.id;
              return (
                <div
                  key={m.id}
                  onClick={() => {
                    setCreating(false);
                    setActiveId(m.id);
                  }}
                  className="group rounded-2xl p-3 border cursor-pointer transition space-y-2"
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
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeleteMission(m.id);
                      }}
                      className="opacity-0 group-hover:opacity-100 p-1 rounded hover:text-rose-500 transition shrink-0"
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

      {/* Right Main Mission & Sprint Workspace */}
      <main className="flex-1 min-w-0 flex flex-col overflow-hidden">
        {creating ? (
          <div className="flex-1 overflow-y-auto p-8">
            <form onSubmit={handleCreateMission} className="max-w-2xl mx-auto dl-card rounded-3xl p-6 space-y-5 dl-fade-up">
              <div>
                <h2 className="text-[18px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  新建长周期科研冲刺 (Mission Harness)
                </h2>
                <p className="text-[13px] mt-1" style={{ color: 'var(--dl-text-muted)' }}>
                  借鉴 Alma Missions 架构：每个冲刺阶段先签署可验证契约，由执行引擎推进，再交由完全隔离（--isolated）的独立盲审 Evaluator 逐条评分验收。
                </p>
              </div>

              <div className="space-y-1.5">
                <label className="text-[13px] font-medium">冲刺标题</label>
                <input
                  required
                  autoFocus
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="例如：固态电解质界面稳定性 DFT + 机器学习势完整验证冲刺"
                  className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                />
              </div>

              <div className="space-y-1.5">
                <label className="text-[13px] font-medium">总科研目标与核心约束</label>
                <textarea
                  rows={3}
                  value={newObjective}
                  onChange={(e) => setNewObjective(e.target.value)}
                  placeholder="说明总体科学假设、目标会场/期刊标准、必备基线与不允许数据泄露等硬约束…"
                  className="w-full rounded-xl border px-3.5 py-2.5 text-[13.5px] outline-none resize-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
              </div>

              <div className="space-y-1.5">
                <label className="text-[13px] font-medium">冲刺阶段模板</label>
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
                    执行引擎 (Generator)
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
                    独立盲审引擎 (Evaluator · --isolated)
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
                  {submittingMission ? '创建中…' : '创建并生成验收契约'}
                </button>
              </div>
            </form>
          </div>
        ) : !activeMission ? (
          <div className="flex-1 flex flex-col items-center justify-center p-8 text-center space-y-3">
            <Target className="h-10 w-10 opacity-30" />
            <div className="text-[16px] font-medium" style={{ color: 'var(--dl-text)' }}>
              长周期科研冲刺与独立验收 (Missions)
            </div>
            <p className="text-[13.5px] max-w-md" style={{ color: 'var(--dl-text-muted)' }}>
              把跨天科研课题拆解为阶段性冲刺：先定可验证契约，再执行，最后由完全隔离的盲审验收官逐条核验打分，杜绝智能体自卖自夸。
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
              className="px-6 py-4 border-b flex flex-wrap items-center justify-between gap-3 shrink-0"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2.5 flex-wrap">
                  <h1 className="text-[17px] font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
                    {activeMission.title}
                  </h1>
                  <span
                    className="px-2.5 py-0.5 rounded-full text-[11.5px] font-medium"
                    style={{
                      backgroundColor: activeMission.status === 'completed' ? 'rgba(16,185,129,0.14)' : 'var(--dl-accent-soft)',
                      color: activeMission.status === 'completed' ? '#059669' : 'var(--dl-accent)',
                    }}
                  >
                    {activeMission.status === 'completed' ? '全部冲刺已通关' : `进度 ${activeMission.progress.percent}%`}
                  </span>
                </div>
                {activeMission.objective && (
                  <p className="text-[12.5px] mt-1 line-clamp-1" style={{ color: 'var(--dl-text-muted)' }}>
                    {activeMission.objective}
                  </p>
                )}
              </div>

              <div className="flex items-center gap-2 shrink-0 text-[12px]">
                <span className="px-2.5 py-1 rounded-xl border" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}>
                  执行：{activeMission.generator_runtime_kind === 'cli' ? `CLI:${activeMission.generator_engine_id}` : activeMission.generator_engine_id}
                </span>
                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl bg-violet-500/12 text-violet-700 dark:text-violet-300">
                  <EyeOff className="h-3 w-3" /> 独立盲审：{activeMission.evaluator_engine_id}
                </span>
                <button
                  type="button"
                  onClick={() => void loadMissions(false)}
                  className="h-8 w-8 rounded-xl border flex items-center justify-center hover:bg-[var(--dl-hover)]"
                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                  title="刷新状态"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {/* Sprint Step Strip + Active Sprint Harness Detail */}
            <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
              {/* Sprint Step List */}
              <div
                className="lg:w-64 shrink-0 border-b lg:border-b-0 lg:border-r p-3 overflow-y-auto space-y-1.5"
                style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
              >
                <div className="flex items-center justify-between px-1 pb-1">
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
                {activeMission.sprints.map((sp) => {
                  const sel = activeSprint?.id === sp.id;
                  const meta = SPRINT_STATUS_META[sp.status] || SPRINT_STATUS_META.pending;
                  return (
                    <button
                      key={sp.id}
                      type="button"
                      onClick={() => setActiveSprintId(sp.id)}
                      className="w-full rounded-2xl border p-3 text-left transition space-y-1.5"
                      style={{
                        backgroundColor: sel ? 'var(--dl-card)' : 'transparent',
                        borderColor: sel ? 'var(--dl-accent)' : 'var(--dl-border)',
                      }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11.5px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                          Sprint {sp.sprint_number}
                        </span>
                        <span
                          className="text-[10.5px] px-2 py-0.5 rounded-full font-medium"
                          style={{ color: meta.color, backgroundColor: meta.bg }}
                        >
                          {meta.label}
                        </span>
                      </div>
                      <div className="text-[13px] font-medium leading-snug" style={{ color: 'var(--dl-text)' }}>
                        {sp.title}
                      </div>
                      <div className="flex items-center justify-between text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                        <span>轮次 {sp.attempt_count}/{sp.max_attempts}</span>
                        {sp.latest_evaluation && (
                          <span className="font-mono" style={{ color: sp.latest_evaluation.overall_passed ? '#059669' : '#e11d48' }}>
                            {sp.latest_evaluation.overall_score}/10
                          </span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>

              {/* Active Sprint Harness Detail */}
              {activeSprint && (
                <div className="flex-1 overflow-y-auto p-6 space-y-5 dl-tab-swap" key={activeSprint.id}>
                  {/* 1. Sprint Contract Card */}
                  <section className="dl-card rounded-2xl p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2 text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                          <ClipboardCheck className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                          <span>阶段验收契约 (Sprint Contract v{activeSprint.active_contract?.version || 1})</span>
                          <span
                            className="text-[11px] px-2 py-0.5 rounded-full"
                            style={{
                              backgroundColor:
                                activeSprint.active_contract?.status === 'agreed'
                                  ? 'rgba(16,185,129,0.14)'
                                  : 'rgba(99,102,241,0.14)',
                              color: activeSprint.active_contract?.status === 'agreed' ? '#059669' : '#6366f1',
                            }}
                          >
                            {activeSprint.active_contract?.status === 'agreed' ? '已签署生效' : '草案待签'}
                          </span>
                        </div>
                        <p className="text-[12.5px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                          {activeSprint.description}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            setDraftCriteria((prev) => [
                              ...prev,
                              { id: `c${prev.length + 1}`, label: '', check: '', threshold: '明确可验证', required: true },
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
                            value={c.label}
                            onChange={(e) =>
                              setDraftCriteria((list) => list.map((x, i) => (i === idx ? { ...x, label: e.target.value } : x)))
                            }
                            placeholder="验收维度"
                            className="md:col-span-3 rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none"
                            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          />
                          <input
                            value={c.check}
                            onChange={(e) =>
                              setDraftCriteria((list) => list.map((x, i) => (i === idx ? { ...x, check: e.target.value } : x)))
                            }
                            placeholder="具体可核查验收要求"
                            className="md:col-span-6 rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none"
                            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          />
                          <input
                            value={c.threshold}
                            onChange={(e) =>
                              setDraftCriteria((list) => list.map((x, i) => (i === idx ? { ...x, threshold: e.target.value } : x)))
                            }
                            placeholder="门槛"
                            className="md:col-span-2 rounded-lg border px-2.5 py-1.5 text-[12px] outline-none"
                            style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          />
                          <div className="md:col-span-1 flex items-center justify-end gap-1">
                            <button
                              type="button"
                              onClick={() => setDraftCriteria((list) => list.filter((_, i) => i !== idx))}
                              className="p-1.5 rounded hover:text-rose-500 opacity-60 hover:opacity-100"
                              title="移除条款"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>

                  {/* 2. Generator Execution Panel */}
                  <section className="dl-card rounded-2xl p-5 space-y-3.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                        <Sparkles className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                        <span>执行器推进 (Generator · Attempt {activeSprint.attempt_count}/{activeSprint.max_attempts})</span>
                      </div>
                      <div className="flex items-center gap-2">
                        {activeSprint.generator_conversation_id && (
                          <button
                            type="button"
                            onClick={() => onOpenConversation(activeSprint.generator_conversation_id)}
                            className="inline-flex items-center gap-1 rounded-xl border px-3 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)]"
                            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                          >
                            <ExternalLink className="h-3.5 w-3.5" /> 打开执行线程
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={runningSprint || activeSprint.generator_running}
                          onClick={() => void handleRunSprint()}
                          className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-[13px] font-medium disabled:opacity-50"
                        >
                          {runningSprint || activeSprint.generator_running ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Play className="h-3.5 w-3.5" />
                          )}
                          <span>
                            {activeSprint.generator_running
                              ? `执行中 (${activeSprint.generator_elapsed_s || 0}s)`
                              : activeSprint.attempt_count > 0
                                ? '带返工反馈再跑一轮'
                                : '签署并启动冲刺'}
                          </span>
                        </button>
                      </div>
                    </div>

                    <input
                      value={extraNote}
                      onChange={(e) => setExtraNote(e.target.value)}
                      placeholder="可选补充执行指示（会连同已签署验收契约一并注入执行线程）"
                      className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none"
                      style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                    />

                    {activeSprint.generator_preview && (
                      <div
                        className="rounded-xl border p-3 text-[12.5px] leading-relaxed"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                      >
                        <div className="text-[11.5px] font-medium mb-1" style={{ color: 'var(--dl-text-muted)' }}>
                          最近产出摘录
                        </div>
                        {activeSprint.generator_preview}
                      </div>
                    )}

                    {Boolean(activeSprint.workspace_files?.length) && (
                      <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
                        <span style={{ color: 'var(--dl-text-muted)' }}>已落盘产物：</span>
                        {activeSprint.workspace_files!.slice(0, 8).map((f) => (
                          <span
                            key={f}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md font-mono"
                            style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                          >
                            <FileText className="h-3 w-3" /> {f}
                          </span>
                        ))}
                      </div>
                    )}
                  </section>

                  {/* 3. Independent Blind Evaluator Scorecard */}
                  <section className="dl-card rounded-2xl p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2 text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                          <ShieldCheck className="h-4 w-4 text-violet-500" />
                          <span>独立盲审验收官 (Independent Evaluator · --isolated)</span>
                        </div>
                        <p className="text-[12.5px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                          完全隔离项目历史偏见，仅按已签署契约条款与真实落盘证据逐条打分；验收通过后自动沉淀至项目知识代谢。
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 shrink-0">
                        <button
                          type="button"
                          disabled={evaluatingSprint}
                          onClick={() => void handleEvaluateSprint('')}
                          className="dl-interactive inline-flex items-center gap-1.5 whitespace-nowrap shrink-0 rounded-xl bg-violet-600 hover:bg-violet-500 text-white px-4 py-1.5 text-[13px] font-medium disabled:opacity-50"
                        >
                          {evaluatingSprint ? <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" /> : <EyeOff className="h-3.5 w-3.5 shrink-0" />}
                          <span>执行独立盲审验收</span>
                        </button>
                        <button
                          type="button"
                          disabled={evaluatingSprint}
                          onClick={() => void handleEvaluateSprint('pass')}
                          className="inline-flex items-center gap-1 whitespace-nowrap shrink-0 rounded-xl border border-emerald-500/40 px-3 py-1.5 text-[12.5px] text-emerald-700 dark:text-emerald-300 hover:bg-emerald-500/10"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" /> 人工通过
                        </button>
                        <button
                          type="button"
                          disabled={evaluatingSprint}
                          onClick={() => void handleEvaluateSprint('rework')}
                          className="inline-flex items-center gap-1 whitespace-nowrap shrink-0 rounded-xl border border-rose-500/40 px-3 py-1.5 text-[12.5px] text-rose-600 dark:text-rose-300 hover:bg-rose-500/10"
                        >
                          <RotateCcw className="h-3.5 w-3.5 shrink-0" /> 打回返工
                        </button>
                      </div>
                    </div>

                    <input
                      value={evalNote}
                      onChange={(e) => setEvalNote(e.target.value)}
                      placeholder="可选审阅重点或人工裁定说明（例如：重点核查多重比较校正与样本量）"
                      className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none"
                      style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                    />

                    {activeSprint.latest_evaluation ? (
                      <div className="space-y-3">
                        <div
                          className="rounded-2xl border p-3.5 flex flex-wrap items-center justify-between gap-2"
                          style={{
                            borderColor: activeSprint.latest_evaluation.overall_passed
                              ? 'rgba(16,185,129,0.35)'
                              : 'rgba(244,63,94,0.35)',
                            backgroundColor: activeSprint.latest_evaluation.overall_passed
                              ? 'rgba(16,185,129,0.08)'
                              : 'rgba(244,63,94,0.08)',
                          }}
                        >
                          <div className="space-y-0.5">
                            <div className="flex items-center gap-2 text-[13.5px] font-semibold">
                              {activeSprint.latest_evaluation.overall_passed ? (
                                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                              ) : (
                                <XCircle className="h-4 w-4 text-rose-600" />
                              )}
                              <span>
                                Attempt #{activeSprint.latest_evaluation.attempt_number} ·{' '}
                                {activeSprint.latest_evaluation.overall_passed ? '验收通过' : '未通过 · 建议返工'}
                              </span>
                              <span className="text-[11.5px] font-mono opacity-75">
                                ({activeSprint.latest_evaluation.evaluator_mode})
                              </span>
                            </div>
                            <div className="text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                              {activeSprint.latest_evaluation.feedback_summary}
                            </div>
                          </div>
                          <div
                            className="text-[22px] font-bold font-mono"
                            style={{
                              color: activeSprint.latest_evaluation.overall_passed ? '#059669' : '#e11d48',
                            }}
                          >
                            {activeSprint.latest_evaluation.overall_score}/10
                          </div>
                        </div>

                        <div className="space-y-2">
                          {activeSprint.latest_evaluation.grades.map((g) => (
                            <div
                              key={g.criterion_id}
                              className="rounded-xl border p-3 flex flex-col sm:flex-row sm:items-start justify-between gap-2"
                              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                            >
                              <div className="space-y-1 min-w-0">
                                <div className="flex items-center gap-2 text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
                                  {g.passed ? (
                                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                                  ) : (
                                    <XCircle className="h-3.5 w-3.5 text-rose-500 shrink-0" />
                                  )}
                                  <span>{g.label}</span>
                                </div>
                                {g.evidence && (
                                  <div className="text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                                    证据：{g.evidence}
                                  </div>
                                )}
                                {g.critique && (
                                  <div className="text-[12px]" style={{ color: g.passed ? 'var(--dl-text-muted)' : '#e11d48' }}>
                                    意见：{g.critique}
                                  </div>
                                )}
                              </div>
                              <span
                                className="font-mono text-[13px] font-semibold px-2.5 py-1 rounded-lg shrink-0 self-start"
                                style={{
                                  backgroundColor: 'var(--dl-card)',
                                  color: g.passed ? '#059669' : '#e11d48',
                                }}
                              >
                                {g.score}/10
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : (
                      <div
                        className="rounded-xl border border-dashed py-6 text-center text-[13px]"
                        style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                      >
                        尚未执行独立盲审验收。运行执行器后点击上方「执行独立盲审验收」即可生成逐条评分报告。
                      </div>
                    )}
                  </section>
                </div>
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
};
