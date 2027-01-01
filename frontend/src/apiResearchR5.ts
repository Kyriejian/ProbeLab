/**
 * Round 5 / Round 6 typed API client for ProbeLab:
 * - Universal tabular dataset profiling (`POST /api/repro/profile-csv`)
 * - Self-healing dual-algorithm replication (`POST /api/repro/self-healing-run`)
 * - Hypothesis empirical evidence writeback (`POST /api/repro/writeback-hypothesis`)
 * - Claim-level citation entailment audit (`POST /api/papers/{paperId}/audit-citations`)
 * - Reserved statistical computation & publication figure endpoints (`/api/stats/*`, `/api/figures/*`)
 */
import { ApiError } from './api';

async function r5Request<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    const txt = await resp.text();
    try {
      const data = JSON.parse(txt) as { detail?: string; message?: string };
      msg = data.detail || data.message || msg;
    } catch {
      if (txt) msg = txt.slice(0, 300);
    }
    throw new ApiError(resp.status, msg);
  }
  return resp.json() as Promise<T>;
}

// ---------------------------------------------------------------------------
// 1. Data Profiler & Self-Healing Dual-Algorithm Replication Types
// ---------------------------------------------------------------------------

export type ReproTaskType =
  | 'summary_stats'
  | 'group_diff'
  | 'correlation'
  | 'linear_regression'
  | 'classification_eval'
  | 'regression_eval'
  | 'pca_variance'
  | 'custom_script';

export type ReproColumnType = 'numeric' | 'categorical' | 'id_like' | 'text';

export interface ProfiledColumn {
  column: string;
  name: string;
  unit: string;
  type: ReproColumnType | string;
  count: number;
  non_empty_count: number;
  missing_count: number;
  missing_rate: number;
  nan_count?: number;
  inf_count?: number;
  unique_count: number;
  is_empty: boolean;
  valid_numeric_count?: number;
  dirty_value_count?: number;
  dirty_values?: string[];
  dirty_row_indices?: number[];
  mean?: number | null;
  std?: number | null;
  median?: number | null;
  q1?: number | null;
  q3?: number | null;
  iqr?: number | null;
  min?: number | null;
  max?: number | null;
  iqr_bounds?: [number | null, number | null];
  outlier_count?: number;
  outlier_indices?: number[];
  outlier_values?: number[];
  top_values?: Array<{ value: string; count: number }>;
}

export interface DataQualityWarning {
  code: string;
  severity: 'warning' | 'info' | 'error' | string;
  column: string | null;
  message: string;
  details?: Record<string, unknown>;
}

export interface ReproTaskSpec {
  task_type: ReproTaskType;
  columns?: string[];
  group_col?: string;
  value_col?: string;
  x_col?: string;
  y_col?: string;
  y_true_col?: string;
  y_pred_col?: string;
  standardize?: boolean;
  strict_numeric?: boolean;
  script?: string;
  code?: string;
}

export interface RecommendedAnalysis {
  task_type: string;
  repro_task_type: ReproTaskType;
  confidence: 'high' | 'medium' | 'low' | string;
  reason: string;
  suggested_spec: ReproTaskSpec;
}

export interface DataProfileResult {
  file_path?: string;
  file_name: string;
  file_size_bytes?: number;
  sha256: string;
  encoding: string;
  delimiter: string;
  comment_lines?: string[];
  header_line_index?: number;
  n_rows: number;
  n_cols: number;
  column_names: string[];
  columns: ProfiledColumn[];
  duplicate_row_count?: number;
  duplicate_row_indices?: number[];
  quality_warnings?: DataQualityWarning[];
  recommended_analyses?: RecommendedAnalysis[];
  preview_rows?: Array<Record<string, string>>;
}

export type ReproErrorClass =
  | 'timeout_error'
  | 'missing_optional_package'
  | 'encoding_delimiter_error'
  | 'column_name_mismatch'
  | 'nan_inf_or_dirty_numeric'
  | 'zero_division_or_singular'
  | 'syntax_or_runtime_error';

export type ReproRunStatus = 'passed' | 'repaired_and_passed' | 'failed';

export interface RepairLogEntry {
  attempt: number;
  error_class: ReproErrorClass | string;
  root_cause: string;
  patch_summary: string;
  repair_source?: 'deterministic' | 'llm_repair_fn' | 'none' | string;
  code_diff?: string;
  returncode?: number | null;
  duration_ms?: number | null;
  stderr_tail?: string;
  stdout_tail?: string;
}

export interface ReproScriptResults {
  task_type?: string;
  dataset_path?: string;
  dataset_sha256?: string;
  n_rows_total?: number;
  n_rows_used?: number;
  dropped_rows?: number;
  dropped_row_indices?: number[];
  resolved_columns?: Record<string, string | string[]>;
  metrics?: Record<string, number>;
  details?: Record<string, unknown>;
}

export interface ReproDiagnostics {
  error_class: ReproErrorClass | string;
  root_cause: string;
  stderr_tail?: string;
  actionable_hint?: string;
}

export interface ReproExecutionReport {
  status: ReproRunStatus;
  passed: boolean;
  task_type: ReproTaskType | string;
  dataset_path?: string;
  dataset_sha256?: string;
  repair_attempts: number;
  max_repairs?: number;
  stop_reason?: string;
  repair_log?: RepairLogEntry[];
  results?: ReproScriptResults | null;
  metrics?: Record<string, number>;
  final_script?: string;
  work_dir?: string;
  script_path?: string;
  results_path?: string;
  final_returncode?: number | null;
  final_duration_ms?: number | null;
  diagnostics?: ReproDiagnostics | null;
}

export type DualVerifyVerdict = 'verified_match' | 'minor_drift' | 'mismatch';

export interface DualVerifyMetricComparison {
  metric: string;
  primary: number | null;
  secondary: number | null;
  abs_diff: number | null;
  rel_diff: number | null;
  status: DualVerifyVerdict | string;
  note?: string;
}

export interface DualVerifyResult {
  task_type?: string;
  verdict: DualVerifyVerdict;
  primary_algorithm: string;
  secondary_algorithm: string;
  dataset_sha256: string;
  sha256_matched: boolean;
  strict_tolerance?: number;
  max_abs_diff?: number;
  max_rel_diff?: number;
  metrics_comparison: DualVerifyMetricComparison[];
  secondary_metrics?: Record<string, number>;
}

/**
 * Response contract for `POST /api/repro/self-healing-run`.
 * Keeps both the structured wrapper fields (`profile`, `execution`, `repair_log`,
 * `dual_verify`, `reproduce_script`, `dataset_sha256`) and optional direct fields
 * from `run_and_verify_repro` (`dual_verification`, `final_script`, `status`).
 */
export interface SelfHealingRunResult {
  profile?: DataProfileResult | null;
  execution?: ReproExecutionReport | null;
  repair_log?: RepairLogEntry[];
  dual_verify?: DualVerifyResult | null;
  dual_verification?: DualVerifyResult | null;
  reproduce_script?: string;
  final_script?: string;
  dataset_sha256?: string;
  status?: ReproRunStatus;
  passed?: boolean;
  task_type?: ReproTaskType | string;
  repair_attempts?: number;
  max_repairs?: number;
  stop_reason?: string;
  results?: ReproScriptResults | null;
  metrics?: Record<string, number>;
  diagnostics?: ReproDiagnostics | null;
}

export type ThresholdOp = '>=' | '>' | '<=' | '<' | '==' | 'abs_diff_le';

export interface FalsificationThresholdRule {
  metric: string;
  op: ThresholdOp;
  target: number;
  tol?: number;
}

export interface ThresholdEvaluationItem {
  metric: string;
  op?: string;
  target?: number;
  observed?: number | null;
  passed: boolean | null;
  expression?: string;
  reason?: string;
}

export type HypothesisVerdict = 'validated' | 'falsified' | 'inconclusive';

export interface HypothesisWritebackResult {
  ok: boolean;
  project_id: string;
  hypothesis_id: string;
  verdict: HypothesisVerdict;
  forced_downgrade: boolean;
  warnings: string[];
  threshold_evaluation: ThresholdEvaluationItem[];
  recorded_evidence?: Record<string, unknown>;
  hypothesis?: Record<string, unknown>;
}

// ---------------------------------------------------------------------------
// 2. Claim-Level Citation Entailment Types (`claim_entailment.py`)
// ---------------------------------------------------------------------------

export type ClaimVerdict =
  | 'supported'
  | 'partial'
  | 'contradicted'
  | 'unverified_no_fulltext'
  | 'missing_bib_entry';

export type CiteKeyResolutionStatus =
  | 'mapped_with_fulltext'
  | 'mapped_abstract_only'
  | 'unmapped_in_library'
  | 'missing_bib_entry';

export interface ClaimMismatchDetail {
  type:
    | 'numeric_conflict'
    | 'polarity_conflict'
    | 'unmatched_numeric'
    | 'missing_bib_entry'
    | 'missing_fulltext'
    | 'no_matching_evidence'
    | 'guard_override'
    | string;
  dimension?: string;
  claim_value?: string;
  evidence_value?: string;
  claim_polarity?: string;
  evidence_polarity?: string;
  claim_cue?: string;
  evidence_cue?: string;
  bib_key?: string;
  page_number?: number;
  quote?: string;
  llm_verdict?: string;
  reason?: string;
}

export interface ClaimEvidenceItem {
  bib_key: string;
  paper_id: string;
  title: string;
  year: number | null;
  page_number: number;
  exact_quote: string;
  source_scope: 'fulltext' | 'abstract' | string;
}

export interface ClaimAuditItem {
  line_no: number;
  cite_keys: string[];
  claim_text: string;
  verdict: ClaimVerdict;
  confidence: number;
  rationale: string;
  mismatch_details: ClaimMismatchDetail[];
  evidence: ClaimEvidenceItem[];
}

export interface CiteKeyResolutionEntry {
  bib_key: string;
  status: CiteKeyResolutionStatus | string;
  match_method: 'doi' | 'title_similarity' | 'first_author_year' | null;
  match_score: number;
  paper_id: string | null;
  title: string;
  year: number | null;
  doi: string;
}

export interface ClaimEntailmentSummary {
  total_claims: number;
  supported: number;
  partial: number;
  contradicted: number;
  unverified_no_fulltext: number;
  missing_bib_entry: number;
  entailment_score: number;
}

export interface ClaimEntailmentReport {
  summary: ClaimEntailmentSummary;
  mode: 'hybrid_llm' | 'deterministic_local' | string;
  privacy_blocked_llm: boolean;
  key_resolution: Record<string, CiteKeyResolutionEntry>;
  claims: ClaimAuditItem[];
}

// ---------------------------------------------------------------------------
// 3. Stats & Publication Figure Types (stats_engine.py / pub_figure.py / main.py)
// ---------------------------------------------------------------------------

export interface StatsSubTest {
  t: number | null;
  df: number | null;
  p: number | null;
  ci95: [number, number] | null;
}

export interface DeconvPeakSummary {
  center: number;
  fwhm: number;
  height: number;
  area: number;
  eta?: number;
  area_pct: number;
  scherrer_nm?: number;
}

export interface StatsRunRequest {
  test_type: string;
  data: Record<string, unknown>;
  options?: Record<string, unknown>;
}

export interface StatsRunResult {
  test?: string;
  test_type: string;
  recommended?: 'Welch' | 'Student' | string;
  student?: StatsSubTest;
  welch?: StatsSubTest;
  levene?: { W: number | null; p: number | null };
  t?: number | null;
  df?: number | null;
  df1?: number | null;
  df2?: number | null;
  F?: number | null;
  H?: number | null;
  H_uncorrected?: number | null;
  U?: number | null;
  U1?: number | null;
  U2?: number | null;
  W_plus?: number | null;
  W_minus?: number | null;
  z?: number | null;
  chi2?: number | null;
  p?: number | null;
  p_value?: number | null;
  statistic?: number | null;
  effect_size?: number | null;
  mean?: number | null;
  mean_diff?: number | null;
  ci95?: [number, number] | null;
  ci95_fisherz?: [number, number] | null;
  confidence_interval?: [number, number] | null;
  cohens_d?: number | null;
  cohens_dz?: number | null;
  hedges_g?: number | null;
  eta2?: number | null;
  omega2?: number | null;
  r?: number | null;
  rho?: number | null;
  p_method?: string;
  r_rb?: number | null;
  rank_biserial_r?: number | null;
  cramers_v?: number | null;
  min_expected?: number | null;
  expected?: number[][];
  odds_ratio?: number | null;
  tie_correction?: number | null;
  n?: number;
  groups?: Array<{ n: number; mean: number; sd: number; sem: number }>;
  posthoc_holm?: Array<{ pair: [number, number]; diff: number; p_raw: number; p_holm: number }>;
  posthoc_tukey?: Array<{ pair: [number, number]; diff: number; q: number; p: number; hsd: number; significant: boolean }>;
  posthoc_dunn?: Array<{ pair: [number, number]; z: number; p_raw: number; p_bonf: number }>;
  coefficients?: Array<{ name: string; coef: number; se: number; t: number | null; p: number | null; ci95: [number, number] | null }>;
  r2?: number | null;
  r2_adj?: number | null;
  rmse?: number | null;
  mae?: number | null;
  vif?: Array<number | null>;
  durbin_watson?: number | null;
  cooks_distance?: number[];
  leverage?: number[];
  residuals?: number[];
  report_snippet_en?: string;
  report_snippet_zh?: string;
  reproduce_python?: string;
  assumptions?: string[];
  summary?: string;
  details?: Record<string, unknown>;
  warnings?: string[];
}

export interface StatsFitRequest {
  model_type: string;
  x: number[];
  y: number[];
  options?: Record<string, unknown>;
}

export interface StatsFitResult {
  model?: string;
  model_type: string;
  params: Record<string, number>;
  param_se?: Record<string, number | null>;
  param_ci95?: Record<string, [number, number] | null>;
  r2?: number | null;
  r2_adj?: number | null;
  rmse?: number | null;
  mae?: number | null;
  chi2_red?: number | null;
  aic?: number | null;
  bic?: number | null;
  x_fit?: number[];
  y_fit?: number[];
  ci_lo?: number[];
  ci_hi?: number[];
  residuals?: number[];
  converged?: boolean;
  R_L?: number | null;
  C0?: number | null;
  Rs?: number | null;
  Rct?: number | null;
  center_x?: number | null;
  center_y?: number | null;
  radius?: number | null;
  depression_angle_deg?: number | null;
  peak_shape?: string;
  n_peaks?: number;
  baseline?: number[];
  background_subtracted?: number[];
  envelope?: number[];
  components?: number[][];
  peaks?: DeconvPeakSummary[];
  scherrer?: number[];
  report_snippet_en?: string;
  report_snippet_zh?: string;
  reproduce_python?: string;
  assumptions?: string[];
  warnings?: string[];
  details?: Record<string, unknown>;
}

export interface FigureSpec {
  figure_type: string;
  preset?: string;
  palette?: string;
  title?: string;
  x_label?: string;
  y_label?: string;
  data?: Record<string, unknown>;
  style?: Record<string, unknown>;
  width?: number;
  height?: number;
  dpi?: number;
  format?: 'svg' | 'png' | 'pdf' | string;
  [key: string]: unknown;
}

export interface FigureRenderResult {
  ok?: boolean;
  error?: string;
  format: string;
  preset?: string;
  palette?: string;
  width_mm?: number;
  height_mm?: number;
  dpi?: number;
  content?: string;
  data_url?: string;
  svg?: string;
  svg_text?: string;
  png_base64?: string;
  caption_suggestion?: string;
  caption_en?: string;
  caption_zh?: string;
  matplotlib_script?: string;
  data_summary?: Record<string, unknown>;
  path?: string;
  warnings?: string[];
  meta?: Record<string, unknown>;
}

export interface FigureSaveToPaperResult {
  ok: boolean;
  error?: string;
  paper_id: string;
  figure_id?: string;
  label?: string;
  file_path?: string;
  latex_snippet?: string;
  caption_zh?: string;
  caption_en?: string;
  warnings?: string[];
}

// ---------------------------------------------------------------------------
// 4. API Methods
// ---------------------------------------------------------------------------

export interface ProfileCsvJsonPayload {
  project_id: string;
  file_path: string;
}

export interface SelfHealingRunJsonPayload {
  project_id: string;
  file_path: string;
  task_spec: ReproTaskSpec;
  max_repairs?: number;
}

export interface WritebackHypothesisPayload {
  project_id: string;
  hypothesis_id: string;
  repro_report: SelfHealingRunResult | ReproExecutionReport | Record<string, unknown>;
  threshold_rule?: FalsificationThresholdRule | FalsificationThresholdRule[] | null;
}

export const apiResearchR5 = {
  /** Profile an uploaded CSV/TSV file or a workspace file path. */
  profileCsv: (input: File | ProfileCsvJsonPayload): Promise<DataProfileResult> => {
    if (input instanceof File) {
      const form = new FormData();
      form.append('file', input);
      return r5Request<DataProfileResult>('/api/repro/profile-csv', {
        method: 'POST',
        body: form,
      });
    }
    return r5Request<DataProfileResult>('/api/repro/profile-csv', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    });
  },

  /** Execute self-healing replication with independent dual-algorithm verification. */
  runSelfHealingRepro: (
    input:
      | { file: File; task_spec: ReproTaskSpec; max_repairs?: number; project_id?: string }
      | SelfHealingRunJsonPayload,
  ): Promise<SelfHealingRunResult> => {
    if ('file' in input && input.file instanceof File) {
      const form = new FormData();
      form.append('file', input.file);
      form.append('task_spec', JSON.stringify(input.task_spec));
      if (typeof input.max_repairs === 'number') {
        form.append('max_repairs', String(input.max_repairs));
      }
      if (input.project_id) {
        form.append('project_id', input.project_id);
      }
      return r5Request<SelfHealingRunResult>('/api/repro/self-healing-run', {
        method: 'POST',
        body: form,
      });
    }
    return r5Request<SelfHealingRunResult>('/api/repro/self-healing-run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    });
  },

  /** Persist empirical replication evidence back into a project hypothesis card. */
  writebackReproToHypothesis: (
    payload: WritebackHypothesisPayload,
  ): Promise<HypothesisWritebackResult> =>
    r5Request<HypothesisWritebackResult>('/api/repro/writeback-hypothesis', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** Run claim-level citation entailment audit against cited papers' fulltext chunks. */
  auditPaperCitations: (
    paperId: string,
    options?: { use_llm?: boolean },
  ): Promise<ClaimEntailmentReport> =>
    r5Request<ClaimEntailmentReport>(
      `/api/papers/${encodeURIComponent(paperId)}/audit-citations`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ use_llm: Boolean(options?.use_llm) }),
      },
    ),

  /** Reserved: run statistical hypothesis testing. */
  runStatsTest: (payload: StatsRunRequest): Promise<StatsRunResult> =>
    r5Request<StatsRunResult>('/api/stats/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** Reserved: run curve/model fitting. */
  fitStatsModel: (payload: StatsFitRequest): Promise<StatsFitResult> =>
    r5Request<StatsFitResult>('/api/stats/fit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** Reserved: render publication-grade figure preview. */
  renderFigure: (payload: { spec: FigureSpec }): Promise<FigureRenderResult> =>
    r5Request<FigureRenderResult>('/api/figures/render', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** Reserved: save rendered figure into a Paper Studio manuscript. */
  saveFigureToPaper: (payload: {
    paper_id: string;
    spec: FigureSpec;
    label?: string;
  }): Promise<FigureSaveToPaperResult> =>
    r5Request<FigureSaveToPaperResult>('/api/figures/save-to-paper', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
};
