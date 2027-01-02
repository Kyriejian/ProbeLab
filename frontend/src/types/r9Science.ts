export interface R9Capabilities {
  r9_advanced_stats: boolean;
  r9_repro_bundle: boolean;
  r9_omml_docx: boolean;
  r9_export_gate: boolean;
  r9_library_pagination: boolean;
}

export type AdvancedStatMethod =
  | 'dunnett'
  | 'correlation_matrix'
  | 'pca'
  | 'survival_km'
  | 'dose_response_4pl';

export interface AdvancedStatFigureHint {
  figure_type: string;
  note_zh?: string;
  note_en?: string;
  recommended_spec?: {
    figure_type: string;
    title?: string;
    x_label?: string;
    y_label?: string;
    data: Record<string, unknown>;
  } | null;
}

export interface AdvancedStatBaseResult {
  method: AdvancedStatMethod | string;
  test: string;
  report_snippet_en?: string;
  report_snippet_zh?: string;
  assumptions?: string[];
  warnings?: string[];
  reproduce_python?: string;
  reproduce_r?: string;
  figure_hint?: AdvancedStatFigureHint;
  analysis_run_id?: string;
  data_sha256?: string;
  persisted?: boolean;
}

export interface DunnettComparisonItem {
  treatment: string;
  control: string;
  n_treatment: number;
  n_control: number;
  mean_treatment: number;
  mean_control: number;
  sd_treatment: number;
  sd_control: number;
  mean_diff: number;
  se: number;
  t_stat: number;
  p_value: number;
  ci_low: number | null;
  ci_high: number | null;
  ci_level: number;
  significant: boolean;
}

export interface DunnettGroupSummary {
  label: string;
  role: 'control' | 'treatment' | string;
  n: number;
  mean: number;
  sd: number;
}

export interface DunnettResult extends AdvancedStatBaseResult {
  test: 'dunnett';
  control_label: string;
  alternative: 'two-sided' | 'greater' | 'less' | string;
  alpha: number;
  n_control: number;
  n_treatments: number;
  df_error: number;
  msw: number;
  pooled_sd: number;
  critical_value: number;
  correlations: number[][];
  comparisons: DunnettComparisonItem[];
  n_significant: number;
  groups: DunnettGroupSummary[];
}

export interface CorrelationPairItem {
  var_x: string;
  var_y: string;
  i: number;
  j: number;
  r: number;
  p_value: number;
  q_value: number;
  n: number;
  significant: boolean;
}

export interface CorrelationMatrixResult extends AdvancedStatBaseResult {
  test: 'correlation_matrix';
  correlation_method: 'pearson' | 'spearman' | string;
  adjust_method: string;
  p_method: string;
  alpha: number;
  feature_names: string[];
  n: number;
  n_matrix: number[][];
  r_matrix: number[][];
  p_matrix: number[][];
  q_matrix: number[][];
  n_tests: number;
  n_significant: number;
  significant_pairs: CorrelationPairItem[];
  all_pairs: CorrelationPairItem[];
}

export interface PcaScreeItem {
  component: string;
  index: number;
  singular_value: number;
  eigenvalue: number;
  explained_variance_ratio: number;
  cumulative_variance_ratio: number;
}

export interface PcaResult extends AdvancedStatBaseResult {
  test: 'pca';
  n_samples: number;
  n_features: number;
  n_components: number;
  center: boolean;
  scale: boolean;
  component_names: string[];
  feature_names: string[];
  sample_labels: string[];
  groups: string[] | null;
  feature_means: number[];
  feature_stds: number[];
  singular_values: number[];
  eigenvalues: number[];
  explained_variance_ratio: number[];
  cumulative_variance_ratio: number[];
  scree_data: PcaScreeItem[];
  scores: number[][];
  loadings: number[][];
  feature_contributions_pct: number[][];
  sample_contributions_pct: number[][];
}

export interface SurvivalKmPoint {
  time: number;
  n_risk: number;
  n_event: number;
  n_censored: number;
  survival: number;
  se: number;
  ci_low: number;
  ci_high: number;
}

export interface SurvivalKmCensoredPoint {
  time: number;
  n_censored: number;
  survival: number;
}

export interface SurvivalKmCurve {
  group: string;
  n: number;
  events: number;
  censored: number;
  median_survival: number | null;
  points: SurvivalKmPoint[];
  censored_points: SurvivalKmCensoredPoint[];
}

export interface SurvivalLogRankGroup {
  group: string;
  n: number;
  observed: number;
  expected: number;
}

export interface SurvivalLogRankResult {
  chi2: number | null;
  df: number;
  p_value: number | null;
  significant: boolean;
  groups: SurvivalLogRankGroup[];
}

export interface SurvivalKmResult extends AdvancedStatBaseResult {
  test: 'survival_km';
  alpha: number;
  n_total: number;
  n_events_total: number;
  n_censored_total: number;
  group_order: string[];
  curves: Record<string, SurvivalKmCurve>;
  logrank: SurvivalLogRankResult | null;
}

export interface DoseResponse4PlResult extends AdvancedStatBaseResult {
  test: 'dose_response_4pl';
  model: 'dose_response_4pl';
  formula: string;
  direction: 'decreasing_ic50' | 'increasing_ec50' | 'flat' | string;
  converged: boolean;
  bottom: number;
  top: number;
  ec50_ic50: number;
  hill_slope: number;
  params: {
    a: number;
    b: number;
    c: number;
    d: number;
    top: number;
    Hill_slope: number;
    EC50_IC50: number;
    bottom: number;
  };
  param_se: Record<string, number | null>;
  param_ci95: Record<string, [number, number] | null>;
  r2: number;
  r2_adj: number;
  rmse: number;
  aic: number | null;
  bic: number | null;
  residuals: number[];
  x_fit: number[];
  y_fit: number[];
  ci_lo: number[] | null;
  ci_hi: number[] | null;
}

export type AdvancedStatsResult =
  | DunnettResult
  | CorrelationMatrixResult
  | PcaResult
  | SurvivalKmResult
  | DoseResponse4PlResult;

export interface AdvancedStatsRequest {
  method: AdvancedStatMethod;
  data: Record<string, unknown>;
  options?: Record<string, unknown>;
  project_id?: string;
  dataset_label?: string;
}

export interface ReproBundleRequest {
  method?: string;
  kind?: string;
  data?: unknown;
  options?: Record<string, unknown> | null;
  result?: Record<string, unknown> | null;
  run_id?: string;
  dataset_label?: string;
  filename?: string;
  sanitize_csv?: boolean;
}

export interface ExportFigureDpiCheck {
  figure_id: string;
  label: string;
  file_path: string;
  file_kind: string;
  layout_span: 'single' | 'double' | string;
  target_width_mm: number;
  min_required_dpi: number;
  required_min_width_px: number;
  exists: boolean;
  is_vector: boolean;
  width_px: number;
  height_px: number;
  metadata_dpi: number | null;
  metadata_dpi_x: number | null;
  metadata_dpi_y: number | null;
  metadata_dpi_source: string;
  effective_dpi: number | null;
  effective_dpi_85mm: number | null;
  effective_dpi_170mm: number | null;
  sha256: string;
  status: 'pass' | 'vector_ok' | 'low_dpi' | 'missing' | 'invalid' | string;
  warnings: string[];
  notes: string[];
}

export interface ExportLineageEdge {
  edge_id: string;
  source_kind: string;
  source_id: string;
  source_label: string;
  target_kind: string;
  target_id: string;
  target_label: string;
  reason: string;
  recorded_source_sha256: string;
  current_source_sha256: string;
  affects_this_paper: boolean;
}

export interface ExportLineageStatus {
  status: 'clean' | 'stale_project' | 'stale_blocking' | string;
  paper_edge_count: number;
  stale_count: number;
  paper_stale_count: number;
  stale_edges: ExportLineageEdge[];
}

export interface ExportReadinessCheck {
  code: string;
  category: string;
  severity: 'pass' | 'warn' | 'block' | string;
  title: string;
  detail: string;
  items?: Array<Record<string, unknown>>;
}

export interface ExportReadinessReport {
  paper_id: string;
  project_id: string;
  export_format: string;
  verdict: 'pass' | 'warn' | 'block' | string;
  ready_for_export: boolean;
  summary: {
    passed: number;
    warnings: number;
    blockers: number;
  };
  checks: ExportReadinessCheck[];
  figure_dpi_checks: ExportFigureDpiCheck[];
  lineage_status: ExportLineageStatus;
  quality_gate?: Record<string, unknown>;
  export_audit_manifest?: Record<string, unknown>;
  export_audit_manifest_json?: string;
}
