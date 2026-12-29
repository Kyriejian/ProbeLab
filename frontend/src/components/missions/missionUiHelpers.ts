import type { MissionSprint, SprintAttempt, SprintAttemptStatus, SprintCriterion } from '../../types';

export const SPRINT_STATUS_META: Record<string, { label: string; badgeClass: string }> = {
  pending: {
    label: '待启动',
    badgeClass: 'dl-pill-quiet border border-[var(--dl-border)]',
  },
  contract_draft: {
    label: '契约待签',
    badgeClass: 'dl-status-info border',
  },
  running: {
    label: '执行中',
    badgeClass: 'dl-status-info border',
  },
  evaluating: {
    label: '待复核',
    badgeClass: 'dl-status-warn border',
  },
  needs_rework: {
    label: '需返工',
    badgeClass: 'dl-status-err border',
  },
  failed: {
    label: '执行失败',
    badgeClass: 'dl-status-err border',
  },
  passed: {
    label: '已通过',
    badgeClass: 'dl-status-ok border',
  },
};

export const ATTEMPT_STATUS_META: Record<
  SprintAttemptStatus,
  { label: string; badgeClass: string; isFailure: boolean }
> = {
  launching: {
    label: '启动中',
    badgeClass: 'dl-status-info border',
    isFailure: false,
  },
  running: {
    label: '执行中',
    badgeClass: 'dl-status-info border',
    isFailure: false,
  },
  completed: {
    label: '产出就绪',
    badgeClass: 'dl-status-ok border',
    isFailure: false,
  },
  failed: {
    label: '执行失败',
    badgeClass: 'dl-status-err border',
    isFailure: true,
  },
  stopped: {
    label: '已中止',
    badgeClass: 'dl-status-warn border',
    isFailure: true,
  },
  needs_api_key: {
    label: '缺少密钥',
    badgeClass: 'dl-status-warn border',
    isFailure: true,
  },
  interrupted: {
    label: '重启中断',
    badgeClass: 'dl-status-err border',
    isFailure: true,
  },
  missing_record: {
    label: '记录缺失',
    badgeClass: 'dl-status-err border',
    isFailure: true,
  },
  launch_failed: {
    label: '启动异常',
    badgeClass: 'dl-status-err border',
    isFailure: true,
  },
};

export function allocateNextCriterionId(existing: SprintCriterion[]): string {
  const used = new Set(existing.map((c) => (c.id || '').trim()).filter(Boolean));
  let seq = 1;
  while (used.has(`c${seq}`)) {
    seq += 1;
  }
  return `c${seq}`;
}

export function isLocalEndpointUrl(url?: string): boolean {
  const low = (url || '').trim().toLowerCase();
  return (
    low.startsWith('http://localhost') ||
    low.startsWith('http://127.0.0.1') ||
    low.startsWith('http://0.0.0.0') ||
    low.startsWith('http://[::1]') ||
    low.startsWith('https://localhost') ||
    low.startsWith('https://127.0.0.1')
  );
}

export function describeEvaluationSource(mode: string): {
  kind: 'llm_blind' | 'llm_blind_error' | 'offline_precheck' | 'manual_verdict';
  badge: string;
  detail: string;
  badgeClass: string;
} {
  if (mode === 'manual_verdict') {
    return {
      kind: 'manual_verdict',
      badge: '人工裁定',
      detail: '研究者核验后显式裁定',
      badgeClass: 'dl-status-info border',
    };
  }
  if (mode.startsWith('llm_blind_error:')) {
    const model = mode.slice('llm_blind_error:'.length) || '未命名模型';
    return {
      kind: 'llm_blind_error',
      badge: '模型复核异常',
      detail: `复核模型 ${model} 调用异常或输出未通过校验，已拒绝自动通过`,
      badgeClass: 'dl-status-err border',
    };
  }
  if (mode.startsWith('llm_blind:')) {
    const model = mode.slice('llm_blind:'.length) || '未命名模型';
    return {
      kind: 'llm_blind',
      badge: '独立模型复核',
      detail: `由独立复核模型（${model}）对照本轮契约与产物评分`,
      badgeClass: 'dl-pill-quiet border border-[var(--dl-border-strong)]',
    };
  }
  return {
    kind: 'offline_precheck',
    badge: '离线预检',
    detail: '仅检查基本证据形式，不计入正式通过，也不写入已确认结论',
    badgeClass: 'dl-status-warn border',
  };
}

export function formatShortTime(ts?: number): string {
  if (!ts) return '—';
  try {
    return new Date(ts * 1000).toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return '—';
  }
}

export function getAttemptDisplayStatus(attempt: SprintAttempt): { label: string; badgeClass: string } {
  if (attempt.is_passed_attempt) {
    return {
      label: '已通过',
      badgeClass: 'dl-status-ok border',
    };
  }
  if (attempt.status === 'completed') {
    if (attempt.evaluation_count && !attempt.latest_evaluation_passed && attempt.latest_evaluator_mode !== 'offline_precheck') {
      return {
        label: '需返工',
        badgeClass: 'dl-status-err border',
      };
    }
    return {
      label: '待复核',
      badgeClass: 'dl-status-warn border',
    };
  }
  const meta = ATTEMPT_STATUS_META[attempt.status] || ATTEMPT_STATUS_META.failed;
  return { label: meta.label, badgeClass: meta.badgeClass };
}

export function getSprintNextStep(sprint: MissionSprint, evaluatorModelConfigured: boolean): string {
  if (sprint.generator_running || sprint.status === 'running') {
    return '本轮正在执行中，等待结束后再核查产物与发起复核。';
  }
  if (!sprint.active_contract?.criteria?.length) {
    return '请先补充至少一条可验证的验收条款并签署契约。';
  }
  if (sprint.active_contract.status !== 'agreed') {
    return '先点击「签署生效契约」，再启动本阶段执行。';
  }
  if (sprint.status === 'passed') {
    if (sprint.contract_stale) {
      return '当前契约已在通过后被修订，如需按新标准重验，请重新执行一轮。';
    }
    return sprint.passed_attempt_number
      ? `本阶段已于第 ${sprint.passed_attempt_number} 次尝试通过验收，可继续推进下一阶段。`
      : '本阶段已通过验收，可继续推进下一阶段。';
  }
  if (sprint.legacy_unbound) {
    return '旧版记录未绑定单次运行，建议重新运行一轮建立完整溯源，或直接由研究者人工裁定。';
  }
  const latest = sprint.latest_attempt;
  if (!latest) {
    return '契约已就绪，点击「启动本轮执行」开始首次尝试。';
  }
  if (latest.status === 'needs_api_key') {
    return '请先在设置中配置对话模型密钥或本地模型端点，然后重新发起执行。';
  }
  if (latest.status !== 'completed') {
    return '上次执行未正常完成，检查失败原因后点击「重新执行一轮」。';
  }
  if (sprint.contract_stale) {
    return '验收契约已修改或重新签署，请按当前契约重新执行一轮再复核。';
  }
  if (sprint.status === 'needs_rework') {
    return '对照下方返工意见补充实验或修改说明，再点击「带返工意见再跑一轮」。';
  }
  return evaluatorModelConfigured
    ? '本轮产出与产物已就绪，可先做「离线预检」，再发起「独立模型复核」或「人工裁定」。'
    : '本轮产出已就绪，可先做「离线预检」，确认无误后配置复核模型或点击「人工裁定通过」。';
}
