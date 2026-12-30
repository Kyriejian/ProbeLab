/**
 * Round 1 research-first workflow modes.
 *
 * The composer exposes exactly 5 canonical modes. Legacy backend mode ids
 * (auto_pilot, deep_survey, idea_spark, ...) are mapped onto the canonical
 * set for display, and resolved back to a backend-known id at the API
 * boundary so the UI works with both the legacy and the Track 1B contract.
 */
export type CanonicalModeId =
  | 'auto'
  | 'literature_research'
  | 'gap_hypothesis'
  | 'data_experiment'
  | 'verify_manuscript';

export interface CanonicalWorkflowMode {
  id: CanonicalModeId;
  label: string;
  name: string;
  description: string;
  icon: 'sparkles' | 'book-open' | 'lightbulb' | 'flask-conical' | 'file-check';
  /** Backend mode ids in preference order (new contract first, legacy after). */
  backendIds: string[];
}

export const CANONICAL_WORKFLOW_MODES: CanonicalWorkflowMode[] = [
  {
    id: 'auto',
    label: '智能默认',
    name: '智能默认',
    description: '自动判断任务类型并选择合适的研究流程',
    icon: 'sparkles',
    backendIds: ['auto', 'auto_pilot'],
  },
  {
    id: 'literature_research',
    label: '文献深研',
    name: '文献深研与综述',
    description: '检索、精读并综述相关文献，形成带出处的调研要点',
    icon: 'book-open',
    backendIds: ['literature_research', 'deep_survey', 'deep_tutor'],
  },
  {
    id: 'gap_hypothesis',
    label: '创新查新',
    name: '创新点与空白查新',
    description: '梳理研究空白，提出可验证的创新假设与查新要点',
    icon: 'lightbulb',
    backendIds: ['gap_hypothesis', 'idea_spark', 'method_design'],
  },
  {
    id: 'data_experiment',
    label: '实验分析',
    name: '实验数据与表征分析',
    description: '分析实验数据与表征结果，生成可追溯的结论与图表建议',
    icon: 'flask-conical',
    backendIds: ['data_experiment', 'data_analysis', 'auto_experiment', 'draw_plot'],
  },
  {
    id: 'verify_manuscript',
    label: '复现与论文核验',
    name: '复现核验与论文核查',
    description: '复现论文关键结果，核查数据、图表与引用一致性',
    icon: 'file-check',
    backendIds: ['verify_manuscript', 'reproduce_paper'],
  },
];

const LEGACY_TO_CANONICAL: Record<string, CanonicalModeId> = {
  auto: 'auto',
  auto_pilot: 'auto',
  literature_research: 'literature_research',
  deep_survey: 'literature_research',
  deep_tutor: 'literature_research',
  gap_hypothesis: 'gap_hypothesis',
  idea_spark: 'gap_hypothesis',
  method_design: 'gap_hypothesis',
  data_experiment: 'data_experiment',
  data_analysis: 'data_experiment',
  auto_experiment: 'data_experiment',
  draw_plot: 'data_experiment',
  verify_manuscript: 'verify_manuscript',
  reproduce_paper: 'verify_manuscript',
};

export function canonicalModeId(raw?: string | null): CanonicalModeId {
  if (!raw) return 'auto';
  return LEGACY_TO_CANONICAL[raw] || 'auto';
}

export function canonicalMode(raw?: string | null): CanonicalWorkflowMode {
  const id = canonicalModeId(raw);
  return CANONICAL_WORKFLOW_MODES.find((m) => m.id === id) || CANONICAL_WORKFLOW_MODES[0];
}

export function canonicalModeLabel(raw?: string | null): string {
  return canonicalMode(raw).label;
}

/**
 * Resolve a canonical mode to the id the connected backend understands.
 * Prefers the new contract id when advertised by /meta, otherwise falls back
 * to the first legacy id the backend exposes.
 */
export function resolveBackendModeId(
  mode: CanonicalModeId | string,
  available?: Array<{ id: string }> | null,
): string {
  const def = canonicalMode(mode);
  const ids = available && available.length ? available.map((m) => m.id) : [];
  if (ids.length) {
    for (const candidate of def.backendIds) {
      if (ids.includes(candidate)) return candidate;
    }
    // Backend does not advertise any known alias: keep the default auto mode.
    if (ids.includes('auto_pilot')) return 'auto_pilot';
    if (ids.includes('auto')) return 'auto';
    return ids[0];
  }
  return def.backendIds[0];
}
