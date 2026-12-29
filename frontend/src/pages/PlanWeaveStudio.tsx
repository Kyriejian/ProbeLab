import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Code2,
  ExternalLink,
  EyeOff,
  FileCheck2,
  GitBranch,
  HelpCircle,
  KanbanSquare,
  Lightbulb,
  Loader2,
  MessageSquarePlus,
  Play,
  Plus,
  RotateCcw,
  Save,
  Trash2,
  X,
} from 'lucide-react';
import { api } from '../api';
import { useDialog } from '../components/ui';
import type { CliAgentPublic, PlanAnnotation, PlanBlock, PublicConfig, ResearchPlan } from '../types';

interface Props {
  projectId: string;
  config: PublicConfig | null;
  cliAgents: CliAgentPublic[];
  initialPlanId?: string;
  onConsumeInitialPlanId?: () => void;
  onOpenConversation: (cid: string) => void;
  onNavigateBoards: (boardId?: string) => void;
  onShowToast: (msg: string) => void;
}

const SEVERITY_META = {
  must_fix: { label: '必须修改', color: '#e11d48', bg: 'rgba(225,29,72,0.12)', icon: <AlertCircle className="h-3.5 w-3.5" /> },
  suggestion: { label: '建议优化', color: '#d97706', bg: 'rgba(217,119,6,0.13)', icon: <Lightbulb className="h-3.5 w-3.5" /> },
  question: { label: '待澄清', color: '#2563eb', bg: 'rgba(37,99,235,0.12)', icon: <HelpCircle className="h-3.5 w-3.5" /> },
};

const BLOCK_STATUS_META: Record<string, { label: string; color: string; bg: string }> = {
  pending: { label: '等待前置依赖', color: '#71717a', bg: 'rgba(113,113,122,0.12)' },
  ready: { label: '就绪可认领', color: '#0284c7', bg: 'rgba(2,132,199,0.12)' },
  running: { label: '执行中', color: '#2563eb', bg: 'rgba(37,99,235,0.14)' },
  in_review: { label: '待审阅门控', color: '#d97706', bg: 'rgba(217,119,6,0.14)' },
  rework: { label: '审阅打回返工', color: '#e11d48', bg: 'rgba(225,29,72,0.13)' },
  blocked: { label: '超轮次阻塞', color: '#be123c', bg: 'rgba(190,18,60,0.16)' },
  passed: { label: '已通过 ✓', color: '#059669', bg: 'rgba(5,150,105,0.14)' },
};

type PlanBlockView = PlanBlock & {
  missing_depends_on?: string[];
  pending_depends_on?: string[];
  can_execute?: boolean;
  execute_disabled_reason?: string;
  can_review?: boolean;
  review_disabled_reason?: string;
  last_run_status?: string;
  last_run_error?: string;
};

function getBlockActionState(blk: PlanBlockView) {
  const missing = blk.missing_depends_on || [];
  const pending = blk.pending_depends_on || [];
  const depsOk = blk.deps_satisfied !== false && missing.length === 0;
  const isRunning = Boolean(blk.running || blk.status === 'running');

  let canExecute = blk.can_execute;
  let executeReason = blk.execute_disabled_reason || '';
  if (typeof canExecute !== 'boolean') {
    if (missing.length > 0) {
      canExecute = false;
      executeReason = `任务块存在未知前置依赖：${missing.join(', ')}。`;
    } else if (isRunning) {
      canExecute = false;
      executeReason = '该任务块正在执行中，请勿重复启动。';
    } else if (!depsOk) {
      canExecute = false;
      executeReason = pending.length
        ? `前置依赖尚未通过验收（${pending.join(', ')}），暂不能启动。`
        : '前置依赖尚未通过验收，暂不能启动。';
    } else if (blk.status === 'ready' || blk.status === 'rework') {
      canExecute = true;
      executeReason = '';
    } else if (blk.status === 'in_review') {
      canExecute = false;
      executeReason = '该任务块已完成本轮执行，请先完成审阅裁定。';
    } else if (blk.status === 'blocked') {
      canExecute = false;
      executeReason = '该任务块已达最大返工次数并处于封锁状态，无法再次启动。';
    } else if (blk.status === 'passed') {
      canExecute = false;
      executeReason = '该任务块已审阅通过，无需重复执行。';
    } else {
      canExecute = false;
      executeReason = `当前状态（${blk.status}）不可启动执行。`;
    }
  }

  let canReview = blk.can_review;
  let reviewReason = blk.review_disabled_reason || '';
  if (typeof canReview !== 'boolean') {
    if (missing.length > 0) {
      canReview = false;
      reviewReason = `任务块存在未知前置依赖：${missing.join(', ')}，不能审阅。`;
    } else if (isRunning) {
      canReview = false;
      reviewReason = '该任务块仍在运行中，完成后才可审阅。';
    } else if (!depsOk) {
      canReview = false;
      reviewReason = pending.length
        ? `前置依赖尚未全部通过（${pending.join(', ')}），不能审阅。`
        : '前置依赖尚未全部通过，不能审阅。';
    } else if (blk.status === 'in_review') {
      canReview = true;
      reviewReason = '';
    } else if (blk.status === 'passed') {
      canReview = false;
      reviewReason = '该任务块已审阅通过，请勿重复审阅。';
    } else if (blk.status === 'blocked') {
      canReview = false;
      reviewReason = '该任务块已达最大返工次数并被封锁，不能继续审阅。';
    } else if (blk.status === 'rework') {
      canReview = false;
      reviewReason = '该返工任务块尚未重新执行，需重跑完成后才可再次审阅。';
    } else {
      canReview = false;
      reviewReason = '该任务块尚未执行完成，请先启动执行并等待完成。';
    }
  }

  return { canExecute, executeReason, canReview, reviewReason, isRunning, missing };
}

export const PlanWeaveStudio: React.FC<Props> = ({
  projectId,
  config,
  cliAgents,
  initialPlanId,
  onConsumeInitialPlanId,
  onOpenConversation,
  onNavigateBoards,
  onShowToast,
}) => {
  const { confirm, prompt } = useDialog();
  const [plans, setPlans] = useState<ResearchPlan[]>([]);
  const [activeId, setActiveId] = useState('');
  const [loading, setLoading] = useState(true);
  const [mode, setMode] = useState<'review' | 'edit' | 'dag'>('review');
  const [exportingBoard, setExportingBoard] = useState(false);

  // Create new plan
  const [creating, setCreating] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newGoal, setNewGoal] = useState('');
  const [submittingPlan, setSubmittingPlan] = useState(false);

  // Inline line-by-line annotation composer
  const [annotatingLine, setAnnotatingLine] = useState<number | null>(null);
  const [annSeverity, setAnnSeverity] = useState<'must_fix' | 'suggestion' | 'question'>('must_fix');
  const [annComment, setAnnComment] = useState('');
  const [savingAnn, setSavingAnn] = useState(false);

  // Revision & direct edit
  const [revising, setRevising] = useState(false);
  const [editDraft, setEditDraft] = useState('');
  const [editDirty, setEditDirty] = useState(false);
  const [savingMd, setSavingMd] = useState(false);

  // DAG block creation & review
  const [addingBlock, setAddingBlock] = useState(false);
  const [blkTitle, setBlkTitle] = useState('');
  const [blkBrief, setBlkBrief] = useState('');
  const [blkKind, setBlkKind] = useState<'implementation' | 'review'>('implementation');
  const [blkDep, setBlkDep] = useState('');
  const [blkEngine, setBlkEngine] = useState('native:primary');
  const [busyBlockId, setBusyBlockId] = useState<string | null>(null);

  const effectivePid = projectId === 'all' ? 'default' : projectId;

  const loadPlans = useCallback(
    async (silent = false, preferredPlanId?: string) => {
      if (!silent) setLoading(true);
      try {
        const res = await api.listPlans(effectivePid);
        setPlans(res.plans);
        setActiveId((cur) => {
          if (preferredPlanId && res.plans.some((p) => p.id === preferredPlanId)) return preferredPlanId;
          if (cur && res.plans.some((p) => p.id === cur)) return cur;
          return res.plans[0]?.id || '';
        });
        if (preferredPlanId && res.plans.some((p) => p.id === preferredPlanId)) {
          setMode('dag');
          onConsumeInitialPlanId?.();
        }
      } catch (e: any) {
        if (!silent) onShowToast(e.message || '加载实验方案失败');
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [effectivePid, onConsumeInitialPlanId, onShowToast],
  );

  useEffect(() => {
    void loadPlans(false, initialPlanId || undefined);
  }, [loadPlans, initialPlanId]);

  const activePlan = useMemo(() => plans.find((p) => p.id === activeId) || plans[0] || null, [plans, activeId]);

  useEffect(() => {
    setEditDraft(activePlan?.plan_md || '');
    setEditDirty(false);
    setAnnotatingLine(null);
  }, [activePlan?.id]);

  useEffect(() => {
    if (!editDirty) {
      setEditDraft(activePlan?.plan_md || '');
    }
  }, [activePlan?.version, activePlan?.plan_md, editDirty]);

  const activePlanId = activePlan?.id || '';
  const hasRunningBlock = useMemo(
    () => Boolean(activePlan?.blocks.some((b) => b.running || b.status === 'running')),
    [activePlan],
  );

  useEffect(() => {
    if (!hasRunningBlock || !activePlanId) return;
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
        const res = await api.getPlan(activePlanId);
        if (cancelled || res.plan.id !== activePlanId) return;
        stillRunning = Boolean(res.plan.blocks.some((b) => b.running || b.status === 'running'));
        setPlans((prev) => prev.map((p) => (p.id === activePlanId ? res.plan : p)));
      } catch {
        // Ignore transient poll errors; retry on next tick unless unmounted/switched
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
  }, [hasRunningBlock, activePlanId]);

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

  const replacePlan = (updated: ResearchPlan) => {
    setPlans((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
  };

  const handleCreatePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim() || submittingPlan) return;
    setSubmittingPlan(true);
    try {
      const res = await api.createPlan({
        project_id: effectivePid,
        title: newTitle.trim(),
        goal: newGoal.trim(),
      });
      setPlans((prev) => [res.plan, ...prev]);
      setActiveId(res.plan.id);
      setCreating(false);
      setNewTitle('');
      setNewGoal('');
      setMode('review');
      onShowToast(`已生成实验方案「${res.plan.title}」并同步落盘 .probelab/plans/`);
    } catch (err: any) {
      onShowToast(err.message || '创建实验方案失败');
    } finally {
      setSubmittingPlan(false);
    }
  };

  const handleAddAnnotation = async (lineNumber: number, quote: string) => {
    if (!activePlan || !annComment.trim() || savingAnn) return;
    setSavingAnn(true);
    try {
      const res = await api.addPlanAnnotation(activePlan.id, {
        line_number: lineNumber,
        comment: annComment.trim(),
        quote,
        severity: annSeverity,
      });
      replacePlan(res.plan);
      setAnnotatingLine(null);
      setAnnComment('');
      onShowToast(`已在第 ${lineNumber} 行添加审阅批注`);
    } catch (e: any) {
      onShowToast(e.message || '添加批注失败');
    } finally {
      setSavingAnn(false);
    }
  };

  const handleToggleAnnotation = async (ann: PlanAnnotation) => {
    if (!activePlan) return;
    try {
      const next = ann.status === 'resolved' ? 'open' : 'resolved';
      const res = await api.updatePlanAnnotation(activePlan.id, ann.id, { status: next });
      replacePlan(res.plan);
    } catch (e: any) {
      onShowToast(e.message || '更新批注失败');
    }
  };

  const handleDeleteAnnotation = async (annId: string) => {
    if (!activePlan) return;
    try {
      const res = await api.deletePlanAnnotation(activePlan.id, annId);
      replacePlan(res.plan);
    } catch (e: any) {
      onShowToast(e.message || '删除批注失败');
    }
  };

  const handleRevisePlan = async () => {
    if (!activePlan || revising) return;
    setRevising(true);
    try {
      const res = await api.revisePlan(activePlan.id);
      replacePlan(res.plan);
      setEditDraft(res.plan.plan_md);
      setEditDirty(false);
      onShowToast(
        `方案已升级至 v${res.plan.version}（已落实 ${res.addressed_count} 条行内批注 · ${
          res.used_model ? 'AI 修订' : '本地结构化修订'
        }）`,
      );
    } catch (e: any) {
      onShowToast(e.message || '按批注修订失败');
    } finally {
      setRevising(false);
    }
  };

  const handleSaveManualMd = async () => {
    if (!activePlan || savingMd) return;
    setSavingMd(true);
    try {
      const res = await api.updatePlan(activePlan.id, { plan_md: editDraft });
      replacePlan(res.plan);
      setEditDraft(res.plan.plan_md);
      setEditDirty(false);
      setMode('review');
      onShowToast('已保存方案正文并同步至磁盘');
    } catch (e: any) {
      onShowToast(e.message || '保存失败');
    } finally {
      setSavingMd(false);
    }
  };

  const handleAddBlock = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activePlan || !blkTitle.trim()) return;
    const [rk, eid] = blkEngine.split(':');
    try {
      const res = await api.addPlanBlock(activePlan.id, {
        title: blkTitle.trim(),
        brief: blkBrief.trim(),
        kind: blkKind,
        depends_on: blkDep ? [blkDep] : [],
        runtime_kind: rk === 'cli' ? 'cli' : 'native',
        engine_id: eid || 'primary',
      });
      replacePlan(res.plan);
      setAddingBlock(false);
      setBlkTitle('');
      setBlkBrief('');
      setBlkDep('');
      onShowToast('已新增 DAG 任务块');
    } catch (err: any) {
      onShowToast(err.message || '新增块失败');
    }
  };

  const handleExecuteBlock = async (blk: PlanBlockView) => {
    if (!activePlan || busyBlockId === blk.id) return;
    const actionState = getBlockActionState(blk);
    if (!actionState.canExecute) {
      onShowToast(actionState.executeReason || '当前状态不可启动该任务块');
      return;
    }
    setBusyBlockId(blk.id);
    try {
      const res = await api.executePlanBlock(activePlan.id, blk.id);
      replacePlan(res.plan);
      const updatedBlk = (res.plan.blocks as PlanBlockView[]).find((b) => b.id === blk.id);
      if (updatedBlk?.last_run_error) {
        onShowToast(updatedBlk.last_run_error);
      } else if (updatedBlk?.status === 'in_review') {
        onShowToast(`「${blk.title}」已完成执行，已进入待审阅门控`);
      } else {
        onShowToast(`已启动「${blk.title}」执行线程`);
      }
    } catch (e: any) {
      onShowToast(e.message || '启动块失败');
      void loadPlans(true);
    } finally {
      setBusyBlockId(null);
    }
  };

  const handleReviewBlock = async (blk: PlanBlockView, passed: boolean) => {
    if (!activePlan || busyBlockId === blk.id) return;
    const actionState = getBlockActionState(blk);
    if (!actionState.canReview) {
      onShowToast(actionState.reviewReason || '当前状态不可审阅该任务块');
      return;
    }
    let notes = '';
    if (!passed) {
      const input = await prompt({
        title: `打回「${blk.title}」返工`,
        description: '请说明返工原因，便于执行器针对性补充验证。',
        defaultValue: '请补充统计显著性验证与原始数据核对',
        confirmLabel: '确认打回',
        multiline: true,
        danger: true,
      });
      if (input === null) return;
      notes = input;
    }
    setBusyBlockId(blk.id);
    try {
      const res = await api.reviewPlanBlock(activePlan.id, blk.id, { passed, notes });
      replacePlan(res.plan);
      onShowToast(passed ? `「${blk.title}」审阅通过，已解锁下游依赖` : `已打回「${blk.title}」返工`);
    } catch (e: any) {
      onShowToast(e.message || '提交审阅失败');
      void loadPlans(true);
    } finally {
      setBusyBlockId(null);
    }
  };

  const handleExportToBoard = async () => {
    if (!activePlan || exportingBoard) return;
    setExportingBoard(true);
    try {
      const res = await api.exportPlanToBoard(activePlan.id);
      onShowToast(
        res.reused
          ? '已同步更新关联科研看板（未产生重复卡片）'
          : '已将本方案 DAG 任务块导出至科研看板',
      );
      onNavigateBoards(res.board?.id);
    } catch (e: any) {
      onShowToast(e.message || '导出看板失败');
    } finally {
      setExportingBoard(false);
    }
  };

  const handleDeletePlan = async (pid: string) => {
    const ok = await confirm({
      title: '删除该实验方案？',
      description: '删除后方案内容与批注将无法恢复。',
      confirmLabel: '确认删除',
      danger: true,
    });
    if (!ok) return;
    try {
      await api.deletePlan(pid);
      setPlans((prev) => prev.filter((p) => p.id !== pid));
      if (activeId === pid) setActiveId('');
    } catch (e: any) {
      onShowToast(e.message || '删除失败');
    }
  };

  const lines = useMemo(() => (activePlan?.plan_md || '').split('\n'), [activePlan?.plan_md]);
  const annsByLine = useMemo(() => {
    const map = new Map<number, PlanAnnotation[]>();
    for (const a of activePlan?.annotations || []) {
      const arr = map.get(a.line_number) || [];
      arr.push(a);
      map.set(a.line_number, arr);
    }
    return map;
  }, [activePlan?.annotations]);

  return (
    <div className="h-full flex overflow-hidden" style={{ backgroundColor: 'var(--dl-bg)' }}>
      {/* Left Plans List */}
      <aside
        className="w-68 shrink-0 border-r flex flex-col overflow-hidden"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
      >
        <div className="px-4 py-4 border-b flex items-center justify-between gap-2" style={{ borderColor: 'var(--dl-border)' }}>
          <div className="flex items-center gap-2 text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            <FileCheck2 className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
            <span>方案编排</span>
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
          {loading && !plans.length ? (
            <div className="py-10 flex items-center justify-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
              <Loader2 className="h-4 w-4 animate-spin" /> 加载中…
            </div>
          ) : plans.length === 0 ? (
            <div
              className="rounded-2xl border border-dashed p-4 text-center space-y-2 text-[12.5px]"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
            >
              <div>尚未创建实验方案</div>
              <button
                type="button"
                onClick={() => setCreating(true)}
                className="text-[12.5px] font-medium hover:underline"
                style={{ color: 'var(--dl-accent)' }}
              >
                + 新建可批注实验方案
              </button>
            </div>
          ) : (
            plans.map((p) => {
              const sel = activePlan?.id === p.id;
              return (
                <div
                  key={p.id}
                  onClick={() => {
                    setCreating(false);
                    setActiveId(p.id);
                  }}
                  className="group rounded-2xl p-3 border cursor-pointer transition space-y-1.5"
                  style={{
                    backgroundColor: sel ? 'var(--dl-card)' : 'transparent',
                    borderColor: sel ? 'var(--dl-border-strong)' : 'transparent',
                  }}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-[13.5px] font-medium leading-snug line-clamp-2" style={{ color: 'var(--dl-text)' }}>
                      {p.title}
                    </span>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeletePlan(p.id);
                      }}
                      className="opacity-0 group-hover:opacity-100 p-1 rounded hover:text-rose-500 transition shrink-0"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="flex items-center gap-2 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    <span className="font-mono">v{p.version}</span>
                    <span>·</span>
                    <span>
                      DAG {p.stats.passed_blocks}/{p.stats.total_blocks}
                    </span>
                    {p.stats.open_annotations > 0 && (
                      <span className="px-1.5 py-0.2 rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-300">
                        {p.stats.open_annotations} 批注
                      </span>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </aside>

      {/* Main Plan Weave Stage */}
      <main className="flex-1 min-w-0 flex flex-col overflow-hidden">
        {creating ? (
          <div className="flex-1 overflow-y-auto p-8">
            <form onSubmit={handleCreatePlan} className="max-w-xl mx-auto dl-card rounded-3xl p-6 space-y-4 dl-fade-up">
              <div>
                <h2 className="text-[18px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  新建科研实验方案 (Plan Weave)
                </h2>
                <p className="text-[13px] mt-1" style={{ color: 'var(--dl-text-muted)' }}>
                  生成可逐行批注修订的结构化实验方案与文件落盘 DAG 任务图（支持依赖门控与独立盲审块）。
                </p>
              </div>
              <div className="space-y-1.5">
                <label className="text-[13px] font-medium">实验方案名称</label>
                <input
                  required
                  autoFocus
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="例如：图神经网络分子性质预测五折消融实验方案"
                  className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-[13px] font-medium">核心研究目标与约束</label>
                <textarea
                  rows={3}
                  value={newGoal}
                  onChange={(e) => setNewGoal(e.target.value)}
                  placeholder="简述核心科学问题、对照基线与预期验证指标…"
                  className="w-full rounded-xl border px-3.5 py-2.5 text-[13.5px] outline-none resize-none"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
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
                  disabled={submittingPlan || !newTitle.trim()}
                  className="dl-interactive dl-btn-primary rounded-xl px-5 py-2 text-[13.5px] font-medium disabled:opacity-50"
                >
                  {submittingPlan ? '创建中…' : '生成方案并落盘'}
                </button>
              </div>
            </form>
          </div>
        ) : !activePlan ? (
          <div className="flex-1 flex flex-col items-center justify-center p-8 text-center space-y-3">
            <FileCheck2 className="h-10 w-10 opacity-30" />
            <div className="text-[16px] font-medium" style={{ color: 'var(--dl-text)' }}>
              实验方案行内审阅与 DAG 编排 (Plan Weave)
            </div>
            <p className="text-[13.5px] max-w-md" style={{ color: 'var(--dl-text-muted)' }}>
              像代码 PR Review 一样点击实验方案任意行留下批注，一键按批注自动修订版本，并通过带依赖门控的 DAG 块驱动多 Agent 执行与独立盲审。
            </p>
            <button
              type="button"
              onClick={() => setCreating(true)}
              className="dl-interactive dl-btn-primary rounded-xl px-4 py-2 text-[13.5px] font-medium"
            >
              + 创建首个实验方案
            </button>
          </div>
        ) : (
          <>
            {/* Top Bar */}
            <div
              className="px-6 py-3.5 border-b flex flex-wrap items-center justify-between gap-3 shrink-0"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <h1 className="dl-page-title truncate">
                    {activePlan.title}
                  </h1>
                  <span
                    className="font-mono text-[11.5px] px-2 py-0.5 rounded-full"
                    style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
                  >
                    v{activePlan.version}
                  </span>
                  {activePlan.disk_dir && (
                    <span
                      className="hidden xl:inline text-[11px] font-mono px-2 py-0.5 rounded-md truncate max-w-[260px]"
                      style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-muted)' }}
                      title={activePlan.disk_dir}
                    >
                      .probelab/plans/{activePlan.id}
                    </span>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {/* Mode Segmented Switcher */}
                <div
                  className="inline-flex rounded-xl p-0.5 border text-[12.5px]"
                  style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
                >
                  {(
                    [
                      ['review', '逐行行内审阅'],
                      ['edit', '源码编辑'],
                      ['dag', `DAG 任务图 (${activePlan.stats.passed_blocks}/${activePlan.stats.total_blocks})`],
                    ] as const
                  ).map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setMode(id)}
                      className="px-2.5 py-1 rounded-lg transition font-medium"
                      style={{
                        backgroundColor: mode === id ? 'var(--dl-card)' : 'transparent',
                        color: mode === id ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                {activePlan.stats.open_annotations > 0 && (
                  <button
                    type="button"
                    disabled={revising}
                    onClick={() => void handleRevisePlan()}
                    className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-[12.5px] font-medium disabled:opacity-50"
                  >
                    {revising ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCcw className="h-3.5 w-3.5" />}
                    <span>按批注一键修订 ({activePlan.stats.open_annotations})</span>
                  </button>
                )}

                <button
                  type="button"
                  disabled={exportingBoard}
                  onClick={() => void handleExportToBoard()}
                  className="dl-interactive inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)] disabled:opacity-50"
                  style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                >
                  {exportingBoard ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <KanbanSquare className="h-3.5 w-3.5" />}
                  <span>导出看板</span>
                </button>
              </div>
            </div>

            {/* Body */}
            <div className="flex-1 min-h-0 overflow-y-auto p-6">
              {mode === 'review' && (
                <div className="max-w-4xl mx-auto space-y-4 dl-tab-swap">
                  <div
                    className="rounded-2xl border px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px]"
                    style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)', color: 'var(--dl-text-secondary)' }}
                  >
                    <span>
                      点击下方实验方案<strong>任意行</strong>（或行首 <code>+</code> 按钮）即可挂载行内审阅批注，汇总后点击右上角「按批注一键修订」。
                    </span>
                    <span className="font-mono text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                      待解决 {activePlan.stats.open_annotations} / 共 {activePlan.stats.total_annotations} 条批注
                    </span>
                  </div>

                  {/* Interactive Line-by-Line Protocol Review Sheet */}
                  <div
                    className="rounded-2xl border overflow-hidden"
                    style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)' }}
                  >
                    {lines.map((line, idx) => {
                      const lineNo = idx + 1;
                      const lineAnns = annsByLine.get(lineNo) || [];
                      const hasOpen = lineAnns.some((a) => a.status !== 'resolved');
                      const isHeading = /^#{1,3}\s/.test(line);
                      const isComposerHere = annotatingLine === lineNo;

                      return (
                        <div key={lineNo} className="border-b last:border-b-0" style={{ borderColor: 'var(--dl-border)' }}>
                          <div
                            onClick={() => {
                              setAnnotatingLine(isComposerHere ? null : lineNo);
                              setAnnComment('');
                            }}
                            className="group flex items-start gap-2 px-3 py-1.5 cursor-pointer transition hover:bg-[var(--dl-hover)]"
                            style={{
                              backgroundColor: hasOpen ? 'rgba(245, 158, 11, 0.07)' : undefined,
                            }}
                          >
                            <span
                              className="w-9 text-right font-mono text-[11.5px] select-none shrink-0 pt-0.5"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              {lineNo}
                            </span>
                            <button
                              type="button"
                              title={`在第 ${lineNo} 行添加行内批注`}
                              className="opacity-30 group-hover:opacity-100 h-5 w-5 rounded-md flex items-center justify-center shrink-0 mt-0.5 transition"
                              style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
                            >
                              <MessageSquarePlus className="h-3 w-3" />
                            </button>
                            <div
                              className={`flex-1 min-w-0 whitespace-pre-wrap break-words leading-relaxed ${
                                isHeading ? 'font-semibold text-[15px]' : 'text-[13.5px]'
                              }`}
                              style={{ color: isHeading ? 'var(--dl-text)' : 'var(--dl-text-secondary)' }}
                            >
                              {line || ' '}
                            </div>
                          </div>

                          {/* Threaded Inline Annotations Anchored Directly Under Line */}
                          {lineAnns.length > 0 && (
                            <div
                              className="pl-14 pr-4 py-2 space-y-2 border-t"
                              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
                            >
                              {lineAnns.map((ann) => {
                                const sm = SEVERITY_META[ann.severity] || SEVERITY_META.must_fix;
                                const resolved = ann.status === 'resolved';
                                return (
                                  <div
                                    key={ann.id}
                                    className={`rounded-xl border px-3 py-2 flex items-start justify-between gap-3 ${
                                      resolved ? 'opacity-60' : ''
                                    }`}
                                    style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                                  >
                                    <div className="space-y-1 min-w-0">
                                      <div className="flex items-center gap-1.5 text-[11.5px]">
                                        <span
                                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full font-medium"
                                          style={{ color: sm.color, backgroundColor: sm.bg }}
                                        >
                                          {sm.icon} {sm.label}
                                        </span>
                                        {resolved && (
                                          <span className="inline-flex items-center gap-0.5 text-emerald-600 font-medium">
                                            <Check className="h-3 w-3" /> 已落实
                                          </span>
                                        )}
                                      </div>
                                      <div className="text-[13px]" style={{ color: 'var(--dl-text)' }}>
                                        {ann.comment}
                                      </div>
                                    </div>
                                    <div className="flex items-center gap-1 shrink-0">
                                      <button
                                        type="button"
                                        onClick={() => void handleToggleAnnotation(ann)}
                                        className="px-2 py-1 rounded-lg border text-[11.5px] hover:bg-[var(--dl-hover)]"
                                        style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                                      >
                                        {resolved ? '重开' : '解决'}
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleDeleteAnnotation(ann.id)}
                                        className="p-1 rounded hover:text-rose-500 opacity-60 hover:opacity-100"
                                      >
                                        <Trash2 className="h-3.5 w-3.5" />
                                      </button>
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          )}

                          {/* Inline Annotation Composer */}
                          {isComposerHere && (
                            <div
                              className="pl-14 pr-4 py-3 border-t space-y-2.5 dl-fade-up"
                              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-1.5">
                                  {(Object.keys(SEVERITY_META) as ('must_fix' | 'suggestion' | 'question')[]).map((sev) => (
                                    <button
                                      key={sev}
                                      type="button"
                                      onClick={() => setAnnSeverity(sev)}
                                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11.5px] font-medium border transition"
                                      style={{
                                        borderColor: annSeverity === sev ? SEVERITY_META[sev].color : 'var(--dl-border)',
                                        backgroundColor: annSeverity === sev ? SEVERITY_META[sev].bg : 'var(--dl-card)',
                                        color: annSeverity === sev ? SEVERITY_META[sev].color : 'var(--dl-text-secondary)',
                                      }}
                                    >
                                      {SEVERITY_META[sev].icon}
                                      {SEVERITY_META[sev].label}
                                    </button>
                                  ))}
                                </div>
                                <button
                                  type="button"
                                  onClick={() => setAnnotatingLine(null)}
                                  className="p-1 rounded hover:bg-[var(--dl-hover)]"
                                >
                                  <X className="h-3.5 w-3.5" />
                                </button>
                              </div>
                              <textarea
                                autoFocus
                                rows={2}
                                value={annComment}
                                onChange={(e) => setAnnComment(e.target.value)}
                                placeholder={`针对第 ${lineNo} 行的具体修改要求（如：请改用 5 折分层交叉验证并补充 Wilcoxon 检验）…`}
                                className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none resize-none"
                                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                              />
                              <div className="flex justify-end gap-2">
                                <button
                                  type="button"
                                  onClick={() => setAnnotatingLine(null)}
                                  className="px-3 py-1 rounded-lg text-[12.5px]"
                                  style={{ color: 'var(--dl-text-muted)' }}
                                >
                                  取消
                                </button>
                                <button
                                  type="button"
                                  disabled={savingAnn || !annComment.trim()}
                                  onClick={() => void handleAddAnnotation(lineNo, line)}
                                  className="dl-interactive dl-btn-primary px-3.5 py-1.5 rounded-xl text-[12.5px] font-medium disabled:opacity-50"
                                >
                                  {savingAnn ? '保存中…' : '提交行内批注'}
                                </button>
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>

                  {/* Revision History Strip */}
                  {activePlan.revisions.length > 0 && (
                    <div className="dl-card rounded-2xl p-4 space-y-2">
                      <div className="text-[12.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                        方案修订轨迹
                      </div>
                      <div className="space-y-1">
                        {[...activePlan.revisions].reverse().slice(0, 5).map((r) => (
                          <div key={r.version} className="flex items-center justify-between text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                            <span>
                              <strong className="font-mono">v{r.version}</strong> · {r.summary}
                            </span>
                            <span className="font-mono text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                              {new Date(r.ts * 1000).toLocaleTimeString()}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {mode === 'edit' && (
                <div className="max-w-4xl mx-auto space-y-3 dl-tab-swap">
                  <div className="flex items-center justify-between">
                    <span className="text-[13px] flex items-center gap-1.5" style={{ color: 'var(--dl-text-secondary)' }}>
                      <Code2 className="h-4 w-4" /> 直接编辑 Markdown 实验方案源码
                    </span>
                    <button
                      type="button"
                      disabled={savingMd}
                      onClick={() => void handleSaveManualMd()}
                      className="dl-interactive dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-[13px] font-medium"
                    >
                      <Save className="h-3.5 w-3.5" /> {savingMd ? '保存中…' : '保存并同步磁盘'}
                    </button>
                  </div>
                  <textarea
                    rows={22}
                    value={editDraft}
                    onChange={(e) => {
                      setEditDraft(e.target.value);
                      setEditDirty(true);
                    }}
                    className="w-full rounded-2xl border p-4 font-mono text-[13px] leading-relaxed outline-none"
                    style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  />
                </div>
              )}

              {mode === 'dag' && (
                <div className="max-w-4xl mx-auto space-y-4 dl-tab-swap">
                  <div className="flex items-center justify-between">
                    <div className="text-[13px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      每个块声明前置依赖（<code>depends_on</code>），仅当前置全部通过审阅门控后才解锁执行；<code>review</code> 块默认开启 <code>--isolated</code> 盲审隔离。
                    </div>
                    <button
                      type="button"
                      onClick={() => setAddingBlock((v) => !v)}
                      className="dl-interactive dl-btn-primary inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-[12.5px] font-medium shrink-0"
                    >
                      <Plus className="h-3.5 w-3.5" /> 新增 DAG 块
                    </button>
                  </div>

                  {addingBlock && (
                    <form onSubmit={handleAddBlock} className="dl-card rounded-2xl p-4 space-y-3 dl-fade-up">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <input
                          required
                          value={blkTitle}
                          onChange={(e) => setBlkTitle(e.target.value)}
                          placeholder="任务块名称（如：OOD 鲁棒性压力测试）"
                          className="rounded-xl border px-3 py-2 text-[13px] outline-none"
                          style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                        />
                        <select
                          value={blkKind}
                          onChange={(e) => setBlkKind(e.target.value as 'implementation' | 'review')}
                          className="rounded-xl border px-3 py-2 text-[13px] outline-none"
                          style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        >
                          <option value="implementation">执行块 (implementation)</option>
                          <option value="review">独立盲审门控块 (review · --isolated)</option>
                        </select>
                      </div>
                      <textarea
                        rows={2}
                        value={blkBrief}
                        onChange={(e) => setBlkBrief(e.target.value)}
                        placeholder="任务块执行或审阅简报…"
                        className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none resize-none"
                        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                      />
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <select
                          value={blkDep}
                          onChange={(e) => setBlkDep(e.target.value)}
                          className="rounded-xl border px-3 py-2 text-[13px] outline-none"
                          style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        >
                          <option value="">无前置依赖（立即就绪）</option>
                          {activePlan.blocks.map((b) => (
                            <option key={b.id} value={b.id}>
                              依赖：{b.title} ({b.id})
                            </option>
                          ))}
                        </select>
                        <select
                          value={blkEngine}
                          onChange={(e) => setBlkEngine(e.target.value)}
                          className="rounded-xl border px-3 py-2 text-[13px] outline-none"
                          style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        >
                          {engineOptions.map((o) => (
                            <option key={o.key} value={o.key}>
                              {o.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setAddingBlock(false)} className="px-3 py-1.5 text-[12.5px]">
                          取消
                        </button>
                        <button type="submit" className="dl-btn-primary rounded-xl px-4 py-1.5 text-[12.5px] font-medium">
                          加入任务图
                        </button>
                      </div>
                    </form>
                  )}

                  <div className="space-y-3">
                    {(activePlan.blocks as PlanBlockView[]).map((blk, idx) => {
                      const sm = BLOCK_STATUS_META[blk.status] || BLOCK_STATUS_META.pending;
                      const isBusy = busyBlockId === blk.id;
                      const actionState = getBlockActionState(blk);
                      const hintParts: string[] = [];
                      if (!actionState.canExecute && actionState.executeReason) {
                        hintParts.push(`启动受限：${actionState.executeReason}`);
                      }
                      if (!actionState.canReview && actionState.reviewReason && actionState.reviewReason !== actionState.executeReason) {
                        hintParts.push(`审阅受限：${actionState.reviewReason}`);
                      }
                      return (
                        <div key={blk.id} className="dl-card rounded-2xl p-4 space-y-2.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2 min-w-0">
                              <span
                                className="h-6 w-6 rounded-full flex items-center justify-center text-[11.5px] font-mono font-semibold shrink-0"
                                style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                              >
                                {idx + 1}
                              </span>
                              <span className="text-[14.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                                {blk.title}
                              </span>
                              {blk.kind === 'review' ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] bg-violet-500/14 text-violet-700 dark:text-violet-300">
                                  <EyeOff className="h-3 w-3" /> 盲审门控
                                </span>
                              ) : (
                                <span
                                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px]"
                                  style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                                >
                                  <Play className="h-3 w-3" /> 执行块
                                </span>
                              )}
                              <span
                                className="px-2 py-0.5 rounded-full text-[11px] font-medium"
                                style={{ color: sm.color, backgroundColor: sm.bg }}
                              >
                                {sm.label}
                              </span>
                            </div>

                            <div className="flex items-center gap-1.5 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                              {blk.depends_on.length > 0 && (
                                <span className="inline-flex items-center gap-1 font-mono px-2 py-0.5 rounded bg-black/5 dark:bg-white/5">
                                  <GitBranch className="h-3 w-3" /> 依赖 {blk.depends_on.join(', ')}
                                </span>
                              )}
                              <span className="font-mono">
                                返工 {blk.review_cycles}/{blk.max_review_cycles}
                              </span>
                            </div>
                          </div>

                          {blk.brief && (
                            <p className="text-[13px]" style={{ color: 'var(--dl-text-secondary)' }}>
                              {blk.brief}
                            </p>
                          )}

                          {blk.last_run_error && (
                            <div
                              className="rounded-xl p-2.5 text-[12px] border flex items-start gap-2"
                              style={{
                                borderColor: 'rgba(225,29,72,0.35)',
                                backgroundColor: 'rgba(225,29,72,0.08)',
                                color: '#e11d48',
                              }}
                            >
                              <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                              <span>{blk.last_run_error}</span>
                            </div>
                          )}

                          {blk.result_summary && (
                            <div
                              className="rounded-xl p-2.5 text-[12.5px] border"
                              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                            >
                              本轮产出摘要：{blk.result_summary}
                            </div>
                          )}

                          {blk.review_notes && (
                            <div
                              className="text-[12px]"
                              style={{ color: blk.status === 'passed' ? '#059669' : '#e11d48' }}
                            >
                              审阅门控记录：{blk.review_notes}
                            </div>
                          )}

                          <div className="pt-2 border-t space-y-1.5" style={{ borderColor: 'var(--dl-border)' }}>
                            <div className="flex flex-wrap items-center gap-2">
                              <button
                                type="button"
                                disabled={!actionState.canExecute || isBusy}
                                title={actionState.executeReason || undefined}
                                onClick={() => void handleExecuteBlock(blk)}
                                className="dl-interactive dl-btn-primary inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-[12.5px] font-medium disabled:opacity-40 disabled:cursor-not-allowed"
                              >
                                {isBusy || actionState.isRunning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                                <span>{blk.status === 'rework' ? '返工重新执行' : '启动块执行'}</span>
                              </button>

                              {blk.conversation_id && (
                                <button
                                  type="button"
                                  onClick={() => onOpenConversation(blk.conversation_id)}
                                  className="inline-flex items-center gap-1 rounded-xl border px-3 py-1.5 text-[12.5px] hover:bg-[var(--dl-hover)]"
                                  style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                                >
                                  <ExternalLink className="h-3.5 w-3.5" /> 打开线程
                                </button>
                              )}

                              <button
                                type="button"
                                disabled={!actionState.canReview || isBusy}
                                title={actionState.reviewReason || undefined}
                                onClick={() => void handleReviewBlock(blk, true)}
                                className="inline-flex items-center gap-1 rounded-xl border border-emerald-500/40 px-3 py-1.5 text-[12.5px] text-emerald-700 dark:text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40 disabled:cursor-not-allowed"
                              >
                                <CheckCircle2 className="h-3.5 w-3.5" /> 审阅通过
                              </button>
                              <button
                                type="button"
                                disabled={!actionState.canReview || isBusy}
                                title={actionState.reviewReason || undefined}
                                onClick={() => void handleReviewBlock(blk, false)}
                                className="inline-flex items-center gap-1 rounded-xl border border-rose-500/40 px-3 py-1.5 text-[12.5px] text-rose-600 dark:text-rose-300 hover:bg-rose-500/10 disabled:opacity-40 disabled:cursor-not-allowed"
                              >
                                <RotateCcw className="h-3.5 w-3.5" /> 打回返工
                              </button>
                            </div>
                            {hintParts.length > 0 && (
                              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                {hintParts.join(' · ')}
                              </div>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
};
