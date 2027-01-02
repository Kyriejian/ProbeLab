import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import DOMPurify from 'dompurify';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Check,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  Download,
  FilePlus2,
  FlaskConical,
  History,
  Image as ImageIcon,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Table2,
  Trash2,
} from 'lucide-react';
import { generateBooktabsViaApiOrLocal } from '../apiMatrixR7';
import { getAnalysisRun, listAnalysisRuns } from '../apiR8Integrity';
import {
  downloadReproBundle,
  downloadSavedRunReproBundle,
  probeR9Capabilities,
  runAdvancedStats,
} from '../apiR9Science';
import type { BooktabsExportResult, BooktabsTableSpec } from '../types/r7Matrix';
import type { AnalysisRunRecord } from '../types/r8Integrity';
import type {
  AdvancedStatMethod,
  AdvancedStatsResult,
  CorrelationMatrixResult,
  DoseResponse4PlResult,
  DunnettResult,
  PcaResult,
  R9Capabilities,
  SurvivalKmResult,
} from '../types/r9Science';
import {
  SCIENTIFIC_UNIT_CHIPS,
  applyUnitChipToLabel,
  buildBooktabsLatex,
  buildCsvTable,
  buildMarkdownTable,
  downloadTextFile,
  fitResultToBooktabsSpec,
  statResultToBooktabsSpec,
} from '../utils/booktabsExport';
import { Badge, EmptyState, SegmentedControl, StatusBanner } from './ui';

// ---------------------------------------------------------------------------
// Public Props & Backend-aligned Contracts (stats_engine.py / pub_figure.py)
// ---------------------------------------------------------------------------

export interface StatsFigureStudioPanelProps {
  projectId: string;
  papers?: Array<{ id: string; title: string }>;
  onSavedToPaper?: (paperId: string, figureLabel: string) => void;
  onNotify?: (msg: string) => void;
  className?: string;
}

type StudioTab = 'stats' | 'fit' | 'figure';

type StatTestType =
  | 'ttest_independent'
  | 'ttest_paired'
  | 'ttest_one_sample'
  | 'anova_one_way'
  | 'mann_whitney_u'
  | 'wilcoxon_signed_rank'
  | 'kruskal_wallis'
  | 'chi2_independence'
  | 'fisher_exact_2x2'
  | 'pearson'
  | 'spearman'
  | 'ols_regression'
  | AdvancedStatMethod;

const ADVANCED_STAT_METHODS: ReadonlySet<string> = new Set<AdvancedStatMethod>([
  'dunnett',
  'correlation_matrix',
  'pca',
  'survival_km',
  'dose_response_4pl',
]);

function isAdvancedStatMethod(t: string): t is AdvancedStatMethod {
  return ADVANCED_STAT_METHODS.has(t);
}

type FitModelType =
  | 'pseudo_first_order'
  | 'pseudo_second_order'
  | 'first_order_decay'
  | 'langmuir'
  | 'freundlich'
  | 'arrhenius'
  | 'spectrum_deconvolution'
  | 'eis_nyquist';

type FigureType =
  | 'group_comparison'
  | 'scatter_fit'
  | 'spectrum_deconv'
  | 'kinetics_isotherm'
  | 'nyquist_eis'
  | 'multi_panel';

type JournalPresetId =
  | 'nature_single'
  | 'nature_double'
  | 'acs_single'
  | 'acs_double'
  | 'science_single'
  | 'rsc_single';

type PaletteId = 'okabe_ito' | 'tol_muted' | 'nature_npg' | 'graphite_mono';

type SpectrumKind = 'xps' | 'xrd' | 'ftir' | 'raman';
type PeakShape = 'gaussian' | 'lorentzian' | 'pseudo_voigt';
type BaselineMode = 'linear' | 'iterative' | 'none';
type ErrorBarMode = 'sd' | 'sem' | 'ci95' | 'none';

interface StatTestResult {
  test?: string;
  recommended?: 'Welch' | 'Student' | string;
  student?: { t: number | null; df: number | null; p: number | null; ci95: [number, number] | null };
  welch?: { t: number | null; df: number | null; p: number | null; ci95: [number, number] | null };
  levene?: { W: number | null; p: number | null };
  t?: number | null;
  df?: number | null;
  df1?: number | null;
  df2?: number | null;
  F?: number | null;
  H?: number | null;
  U?: number | null;
  U1?: number | null;
  U2?: number | null;
  W_plus?: number | null;
  W_minus?: number | null;
  z?: number | null;
  chi2?: number | null;
  p?: number | null;
  p_value?: number | null;
  mean?: number | null;
  mean_diff?: number | null;
  ci95?: [number, number] | null;
  ci95_fisherz?: [number, number] | null;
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
  residuals?: number[];
  analysis_run_id?: string;
  run_id?: string;
  report_snippet_en?: string;
  report_snippet_zh?: string;
  assumptions?: string[];
  warnings?: string[];
  reproduce_python?: string;
}

interface DeconvPeak {
  center: number;
  fwhm: number;
  height: number;
  area: number;
  eta?: number;
  area_pct: number;
  scherrer_nm?: number;
}

interface FitModelResult {
  model?: string;
  params: Record<string, number>;
  param_se?: Record<string, number | null>;
  param_ci95?: Record<string, [number, number] | null>;
  r2?: number | null;
  r2_adj?: number | null;
  rmse?: number | null;
  chi2_red?: number | null;
  aic?: number | null;
  bic?: number | null;
  residuals?: number[];
  x_fit?: number[];
  y_fit?: number[];
  ci_lo?: number[];
  ci_hi?: number[];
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
  peaks?: DeconvPeak[];
  scherrer?: number[];
  report_snippet_en?: string;
  report_snippet_zh?: string;
  assumptions?: string[];
  warnings?: string[];
  reproduce_python?: string;
  analysis_run_id?: string;
  run_id?: string;
}

interface PubFigureSpec {
  figure_type: FigureType;
  preset: JournalPresetId;
  palette: PaletteId;
  x_label?: string;
  y_label?: string;
  title?: string;
  show_title?: boolean;
  data: Record<string, unknown>;
}

interface PubFigureRenderResult {
  ok?: boolean;
  error?: string;
  preset?: string;
  palette?: string;
  width_mm?: number;
  height_mm?: number;
  dpi?: number;
  svg?: string;
  svg_text?: string;
  png_base64?: string;
  caption_suggestion?: string;
  caption_en?: string;
  caption_zh?: string;
  matplotlib_script?: string;
  data_summary?: Record<string, unknown>;
  warnings?: string[];
}

interface SaveToPaperResult {
  ok?: boolean;
  error?: string;
  paper_id?: string;
  figure_id?: string;
  label?: string;
  file_path?: string;
  latex_snippet?: string;
  caption_zh?: string;
  caption_en?: string;
  warnings?: string[];
}

// ---------------------------------------------------------------------------
// Constants aligned verbatim with stats_engine.py & pub_figure.py
// ---------------------------------------------------------------------------

const STAT_TEST_OPTIONS: Array<{
  value: StatTestType;
  label: string;
  group: string;
  apiTestType: string;
  hint: string;
}> = [
  {
    value: 'ttest_independent',
    label: 'Student / Welch 独立 t 检验',
    group: '参数检验',
    apiTestType: 'ttest_independent',
    hint: '两组独立样本均值差异，自动附 Levene 方差齐性检验与 Hedges\' g',
  },
  {
    value: 'ttest_paired',
    label: '配对样本 t 检验',
    group: '参数检验',
    apiTestType: 'ttest_paired',
    hint: '同一样本处理前后成对观测，输出 Cohen\'s dz 与差值 95% CI',
  },
  {
    value: 'ttest_one_sample',
    label: '单样本 t 检验',
    group: '参数检验',
    apiTestType: 'ttest_one_sample',
    hint: '检验样本均值与给定理论基准值 μ₀ 的偏离',
  },
  {
    value: 'anova_one_way',
    label: '单因素 ANOVA + 事后比较',
    group: '参数检验',
    apiTestType: 'anova_one_way',
    hint: '多组均值比较，含 η²/ω²、Tukey-Kramer HSD 与 Holm 校正',
  },
  {
    value: 'mann_whitney_u',
    label: 'Mann-Whitney U 检验',
    group: '非参数检验',
    apiTestType: 'mann_whitney_u',
    hint: '两组独立非正态样本秩和比较，带结值校正与秩双列相关 r',
  },
  {
    value: 'wilcoxon_signed_rank',
    label: 'Wilcoxon 符号秩检验',
    group: '非参数检验',
    apiTestType: 'wilcoxon_signed_rank',
    hint: '配对差值的非参数检验，自动剔除零差并校正结值',
  },
  {
    value: 'kruskal_wallis',
    label: 'Kruskal-Wallis H 检验',
    group: '非参数检验',
    apiTestType: 'kruskal_wallis',
    hint: '多组独立样本非参数比较，附 Dunn-Bonferroni 事后检验',
  },
  {
    value: 'chi2_independence',
    label: '卡方独立性检验 (χ²)',
    group: '列联表',
    apiTestType: 'chi2_independence',
    hint: 'R×C 计数列联表独立性检验，输出期望频数与 Cramér\'s V',
  },
  {
    value: 'fisher_exact_2x2',
    label: 'Fisher 2×2 精确检验',
    group: '列联表',
    apiTestType: 'fisher_exact_2x2',
    hint: '小样本 2×2 四格表双侧精确概率与比值比 OR',
  },
  {
    value: 'pearson',
    label: 'Pearson 线性相关',
    group: '相关与回归',
    apiTestType: 'correlation_analysis',
    hint: '双变量线性相关 r，含 Fisher-z 变换 95% 置信区间',
  },
  {
    value: 'spearman',
    label: 'Spearman 秩相关',
    group: '相关与回归',
    apiTestType: 'correlation_analysis',
    hint: '单调关系 ρ，n≤8 时采用精确置换 p 值',
  },
  {
    value: 'ols_regression',
    label: '多元 OLS 回归 + VIF',
    group: '相关与回归',
    apiTestType: 'ols_regression',
    hint: '多特征最小二乘回归，输出系数 t/p/CI、VIF 共线性与 Durbin-Watson',
  },
  {
    value: 'dunnett',
    label: 'Dunnett 事后检验（多组 vs 对照组）',
    group: '高级科研统计',
    apiTestType: 'dunnett',
    hint: '多个处理组对比单一对照组（Gauss-Legendre 精确多元 t 分布与同时置信区间）',
  },
  {
    value: 'correlation_matrix',
    label: '相关矩阵 + BH-FDR 多重校正',
    group: '高级科研统计',
    apiTestType: 'correlation_matrix',
    hint: 'Pearson / Spearman 相关矩阵，输出原始 p 值与 BH-FDR / Holm / Bonferroni 校正 q 值',
  },
  {
    value: 'pca',
    label: '主成分分析 PCA（方差与载荷）',
    group: '高级科研统计',
    apiTestType: 'pca',
    hint: '奇异值分解 PCA，输出特征值、解释方差比、主成分载荷与样本得分表',
  },
  {
    value: 'survival_km',
    label: 'Kaplan-Meier 生存分析 + Log-Rank',
    group: '高级科研统计',
    apiTestType: 'survival_km',
    hint: 'Greenwood 95% 置信区间生存曲线、中位生存时间与 Mantel-Cox Log-Rank 组间检验',
  },
  {
    value: 'dose_response_4pl',
    label: '4PL / Hill 剂量-效应非线性拟合',
    group: '高级科研统计',
    apiTestType: 'dose_response_4pl',
    hint: '四参数 Hill 曲线阻尼最小二乘拟合，求解 EC50/IC50、Hill 斜率与 95% 置信区间',
  },
];

const FIT_MODEL_OPTIONS: Array<{
  value: FitModelType;
  label: string;
  shortLabel: string;
  xLabel: string;
  yLabel: string;
  formula: string;
}> = [
  {
    value: 'pseudo_first_order',
    label: '拟一级动力学 (PFO)',
    shortLabel: '拟一级动力学',
    xLabel: 't (min)',
    yLabel: 'q_t (mg g⁻¹)',
    formula: 'q(t) = q_e (1 - exp(-k₁ t))',
  },
  {
    value: 'pseudo_second_order',
    label: '拟二级动力学 (PSO)',
    shortLabel: '拟二级动力学',
    xLabel: 't (min)',
    yLabel: 'q_t (mg g⁻¹)',
    formula: 'q(t) = (k₂ q_e² t) / (1 + k₂ q_e t)',
  },
  {
    value: 'first_order_decay',
    label: '衰减一级动力学',
    shortLabel: '衰减一级',
    xLabel: 't (min)',
    yLabel: 'C / C₀',
    formula: 'C(t)/C₀ = exp(-k₁ t)',
  },
  {
    value: 'langmuir',
    label: 'Langmuir 吸附等温线',
    shortLabel: 'Langmuir',
    xLabel: 'C_e (mg L⁻¹)',
    yLabel: 'q_e (mg g⁻¹)',
    formula: 'q_e = (q_max K_L C_e) / (1 + K_L C_e)',
  },
  {
    value: 'freundlich',
    label: 'Freundlich 吸附等温线',
    shortLabel: 'Freundlich',
    xLabel: 'C_e (mg L⁻¹)',
    yLabel: 'q_e (mg g⁻¹)',
    formula: 'q_e = K_F C_e^(1/n)',
  },
  {
    value: 'arrhenius',
    label: 'Arrhenius 活化能',
    shortLabel: 'Arrhenius',
    xLabel: 'T (K)',
    yLabel: 'k (min⁻¹)',
    formula: 'ln(k) = ln(A) - E_a / (R T)',
  },
  {
    value: 'spectrum_deconvolution',
    label: 'XRD / XPS / FTIR / Raman 分峰',
    shortLabel: '谱图多峰分峰',
    xLabel: 'Binding Energy (eV)',
    yLabel: 'Intensity (a.u.)',
    formula: '基线 + Σ Gaussian / Lorentzian / Pseudo-Voigt',
  },
  {
    value: 'eis_nyquist',
    label: 'EIS Nyquist 阻抗半圆',
    shortLabel: 'EIS Nyquist',
    xLabel: "Z' (Ω)",
    yLabel: "-Z'' (Ω)",
    formula: '几何圆弧正交拟合 → R_s 与 R_ct',
  },
];

const FIGURE_TYPE_OPTIONS: Array<{ value: FigureType; label: string; desc: string }> = [
  { value: 'group_comparison', label: '分组柱状散点图', desc: 'group_comparison' },
  { value: 'scatter_fit', label: '散点拟合与置信带', desc: 'scatter_fit' },
  { value: 'spectrum_deconv', label: '谱图多峰分峰图', desc: 'spectrum_deconv' },
  { value: 'kinetics_isotherm', label: '动力学多系列对比', desc: 'kinetics_isotherm' },
  { value: 'nyquist_eis', label: 'EIS Nyquist 等比例图', desc: 'nyquist_eis' },
  { value: 'multi_panel', label: '多子图拼板 (a–d)', desc: 'multi_panel' },
];

const JOURNAL_PRESETS: Array<{ value: JournalPresetId; label: string; mm: string }> = [
  { value: 'nature_single', label: 'Nature 单栏', mm: '89 × 68 mm' },
  { value: 'nature_double', label: 'Nature 双栏', mm: '183 × 110 mm' },
  { value: 'acs_single', label: 'ACS 单栏', mm: '84 × 64 mm' },
  { value: 'acs_double', label: 'ACS 双栏', mm: '178 × 105 mm' },
  { value: 'science_single', label: 'Science 单栏', mm: '55 × 50 mm' },
  { value: 'rsc_single', label: 'RSC 单栏', mm: '83 × 64 mm' },
];

const PALETTE_OPTIONS: Array<{ value: PaletteId; label: string; swatches: string[] }> = [
  {
    value: 'okabe_ito',
    label: 'Okabe-Ito',
    swatches: ['#0072B2', '#E69F00', '#009E73', '#D55E00', '#CC79A7'],
  },
  {
    value: 'tol_muted',
    label: 'Tol Muted',
    swatches: ['#332288', '#88CCEE', '#44AA99', '#117733', '#CC6677'],
  },
  {
    value: 'nature_npg',
    label: 'Nature NPG',
    swatches: ['#E64B35', '#4DBBD5', '#00A087', '#3C5488', '#F39B7F'],
  },
  {
    value: 'graphite_mono',
    label: '石墨单色',
    swatches: ['#1a1a1a', '#4d4d4d', '#808080', '#b3b3b3', '#cccccc'],
  },
];

// ---------------------------------------------------------------------------
// Realistic scientific example datasets
// ---------------------------------------------------------------------------

function buildFitDemoXy(model: FitModelType, spectrumKind: SpectrumKind): { x: number[]; y: number[]; note: string } {
  if (model === 'pseudo_first_order') {
    const x = [0, 1, 2, 4, 6, 8, 10, 12, 15, 20];
    const y = [0, 4.18, 7.05, 10.62, 12.18, 13.05, 13.48, 13.66, 13.84, 13.95];
    return { x, y, note: 'Fe-SAC/PMS 催化吸附拟一级动力学示例' };
  }
  if (model === 'pseudo_second_order') {
    const x = [0, 1, 2, 4, 6, 8, 10, 15, 20, 30];
    const y = [0, 3.6, 5.9, 8.8, 10.5, 11.7, 12.5, 13.8, 14.5, 15.3];
    return { x, y, note: '拟二级动力学示例 (q_t vs t)' };
  }
  if (model === 'first_order_decay') {
    const x = [0, 2, 5, 10, 15, 20, 25, 30];
    const y = [1.0, 0.81, 0.59, 0.35, 0.21, 0.13, 0.08, 0.05];
    return { x, y, note: 'Fe-SAC/PMS 污染物降解 C/C₀ 衰减示例' };
  }
  if (model === 'langmuir') {
    const x = [2, 5, 10, 20, 40, 60, 80, 100];
    const y = [5.1, 10.4, 15.8, 21.5, 26.2, 28.4, 29.6, 30.2];
    return { x, y, note: 'Langmuir 平衡吸附等温线示例 (q_e vs C_e)' };
  }
  if (model === 'freundlich') {
    const x = [1, 2, 5, 10, 20, 40, 60, 100];
    const y = [6.9, 9.1, 13.2, 17.6, 23.1, 30.4, 35.8, 43.9];
    return { x, y, note: 'Freundlich 非均相吸附示例' };
  }
  if (model === 'arrhenius') {
    const x = [293, 303, 313, 323, 333, 343, 353];
    const y = [0.024, 0.043, 0.075, 0.126, 0.205, 0.326, 0.502];
    return { x, y, note: 'Arrhenius 温控反应速率示例 (T in K)' };
  }
  if (model === 'eis_nyquist') {
    const rs = 4.2;
    const rct = 28.0;
    const depth = 3.5;
    const cx = rs + rct / 2;
    const radius = Math.hypot(rct / 2, depth);
    const x: number[] = [];
    const y: number[] = [];
    for (let i = 0; i <= 20; i++) {
      const zv = rs + (rct * i) / 20;
      const val = Math.sqrt(Math.max(0, radius * radius - (zv - cx) * (zv - cx))) - depth;
      const jitter = Math.sin(i * 1.7) * 0.28;
      x.push(Number(zv.toFixed(3)));
      y.push(Number(Math.max(0.05, val + jitter).toFixed(3)));
    }
    return { x, y, note: 'EIS Nyquist 压扁半圆示例 (Rs≈4.2 Ω, Rct≈28 Ω)' };
  }
  // spectrum_deconvolution
  if (spectrumKind === 'xrd') {
    const x: number[] = [];
    const y: number[] = [];
    for (let i = 0; i <= 120; i++) {
      const t = 34 + (i * 14) / 120;
      const p1 = 1800 * Math.exp(-4 * Math.LN2 * Math.pow((t - 38.2) / 0.65, 2));
      const p2 = 950 * Math.exp(-4 * Math.LN2 * Math.pow((t - 44.4) / 0.72, 2));
      const bg = 120 - 1.1 * t;
      x.push(Number(t.toFixed(3)));
      y.push(Number((bg + p1 + p2 + Math.sin(i * 0.9) * 9).toFixed(2)));
    }
    return { x, y, note: 'XRD 双衍射峰示例 (Cu Kα, λ = 0.15406 nm)' };
  }
  if (spectrumKind === 'ftir' || spectrumKind === 'raman') {
    const x: number[] = [];
    const y: number[] = [];
    for (let i = 0; i <= 120; i++) {
      const t = 1000 + (i * 2600) / 120;
      const p1 = 1.45 * Math.exp(-4 * Math.LN2 * Math.pow((t - 1630) / 130, 2));
      const p2 = 2.05 * Math.exp(-4 * Math.LN2 * Math.pow((t - 3380) / 240, 2));
      x.push(Number(t.toFixed(1)));
      y.push(Number((0.18 + p1 + p2 + Math.cos(i * 1.1) * 0.015).toFixed(4)));
    }
    return { x, y, note: `${spectrumKind.toUpperCase()} 双特征峰示例 (cm⁻¹)` };
  }
  // XPS doublet (C 1s / N 1s / Fe 2p style)
  const x: number[] = [];
  const y: number[] = [];
  for (let i = 0; i <= 100; i++) {
    const t = 280 + (i * 14) / 100;
    const bg = 300 + 8 * (t - 280);
    const p1 = 4200 * Math.exp(-4 * Math.LN2 * Math.pow((t - 284.8) / 1.15, 2));
    const p2 = 1650 * Math.exp(-4 * Math.LN2 * Math.pow((t - 286.4) / 1.25, 2));
    const p3 = 1100 * Math.exp(-4 * Math.LN2 * Math.pow((t - 288.6) / 1.35, 2));
    x.push(Number(t.toFixed(3)));
    y.push(Number((bg + p1 + p2 + p3 + Math.sin(i * 1.3) * 28).toFixed(1)));
  }
  return { x, y, note: 'XPS C 1s 三组分分峰示例 (eV)' };
}

function buildDemoFigureSpec(figureType: FigureType, preset: JournalPresetId, palette: PaletteId): PubFigureSpec {
  if (figureType === 'group_comparison') {
    return {
      figure_type: 'group_comparison',
      preset,
      palette,
      x_label: 'Catalyst System',
      y_label: 'k_obs (min⁻¹)',
      data: {
        groups: [
          { label: 'Control', values: [0.042, 0.049, 0.045, 0.051] },
          { label: 'Fe3O4/PMS', values: [0.118, 0.125, 0.112, 0.129] },
          { label: 'Fe-SAC/PMS', values: [0.241, 0.258, 0.236, 0.252] },
        ],
        error: 'ci95',
        stat_annotations: [{ pair: [0, 2], p: 0.0004 }],
      },
    };
  }
  if (figureType === 'scatter_fit') {
    const demo = buildFitDemoXy('pseudo_first_order', 'xps');
    const fitX = Array.from({ length: 41 }, (_, i) => i * 0.5);
    const fitY = fitX.map((t) => 14.02 * (1 - Math.exp(-0.34 * t)));
    return {
      figure_type: 'scatter_fit',
      preset,
      palette,
      x_label: 't (min)',
      y_label: 'q_t (mg g⁻¹)',
      data: {
        x: demo.x,
        y: demo.y,
        fit_x: fitX,
        fit_y: fitY,
        ci_lo: fitY.map((v) => Math.max(0, v - 0.35)),
        ci_hi: fitY.map((v) => v + 0.35),
        r2: 0.9992,
        rmse: 0.118,
        params: { q_e: 14.02, k1: 0.34 },
      },
    };
  }
  if (figureType === 'spectrum_deconv') {
    const demo = buildFitDemoXy('spectrum_deconvolution', 'xps');
    const bl = demo.x.map((t) => 300 + 8 * (t - 280));
    const c1 = demo.x.map((t, i) => bl[i] + 4200 * Math.exp(-4 * Math.LN2 * Math.pow((t - 284.8) / 1.15, 2)));
    const c2 = demo.x.map((t, i) => bl[i] + 1650 * Math.exp(-4 * Math.LN2 * Math.pow((t - 286.4) / 1.25, 2)));
    const c3 = demo.x.map((t, i) => bl[i] + 1100 * Math.exp(-4 * Math.LN2 * Math.pow((t - 288.6) / 1.35, 2)));
    const env = demo.x.map((_, i) => bl[i] + (c1[i] - bl[i]) + (c2[i] - bl[i]) + (c3[i] - bl[i]));
    return {
      figure_type: 'spectrum_deconv',
      preset,
      palette,
      x_label: 'Binding Energy (eV)',
      y_label: 'Intensity (a.u.)',
      data: {
        x: demo.x,
        y: demo.y,
        baseline: bl,
        envelope: env,
        components: [c1, c2, c3],
        peaks: [{ center: 284.8 }, { center: 286.4 }, { center: 288.6 }],
      },
    };
  }
  if (figureType === 'kinetics_isotherm') {
    const t = [0, 2, 5, 10, 15, 20, 30];
    const fitX = Array.from({ length: 31 }, (_, i) => i);
    return {
      figure_type: 'kinetics_isotherm',
      preset,
      palette,
      x_label: 'Reaction time (min)',
      y_label: 'C / C₀',
      data: {
        series: [
          {
            label: 'PMS alone',
            x: t,
            y: [1.0, 0.96, 0.92, 0.86, 0.81, 0.77, 0.71],
            fit_x: fitX,
            fit_y: fitX.map((v) => Math.exp(-0.012 * v)),
            params: { k1: 0.012 },
          },
          {
            label: 'Fe-SAC/PMS',
            x: t,
            y: [1.0, 0.62, 0.31, 0.11, 0.04, 0.018, 0.008],
            fit_x: fitX,
            fit_y: fitX.map((v) => Math.exp(-0.22 * v)),
            params: { k1: 0.22 },
          },
        ],
      },
    };
  }
  if (figureType === 'nyquist_eis') {
    const demo = buildFitDemoXy('eis_nyquist', 'xps');
    const rs = 4.2;
    const rct = 28.0;
    const depth = 3.5;
    const cx = rs + rct / 2;
    const radius = Math.hypot(rct / 2, depth);
    const angle = Math.asin(depth / radius);
    const fitX: number[] = [];
    const fitY: number[] = [];
    for (let i = 0; i <= 60; i++) {
      const th = Math.PI - angle - ((Math.PI - 2 * angle) * i) / 60;
      fitX.push(Number((cx + radius * Math.cos(th)).toFixed(3)));
      fitY.push(Number((-depth + radius * Math.sin(th)).toFixed(3)));
    }
    return {
      figure_type: 'nyquist_eis',
      preset,
      palette,
      x_label: "Z' (Ω)",
      y_label: "-Z'' (Ω)",
      data: {
        "Z'": demo.x,
        "-Z''": demo.y,
        fit_x: fitX,
        fit_y: fitY,
        Rs: rs,
        Rct: rct,
      },
    };
  }
  // multi_panel
  const g = buildDemoFigureSpec('group_comparison', preset, palette);
  const k = buildDemoFigureSpec('kinetics_isotherm', preset, palette);
  const s = buildDemoFigureSpec('spectrum_deconv', preset, palette);
  const e = buildDemoFigureSpec('nyquist_eis', preset, palette);
  return {
    figure_type: 'multi_panel',
    preset: preset === 'science_single' ? 'nature_double' : preset,
    palette,
    data: {
      panels: [
        { label: '(a)', figure_type: g.figure_type, x_label: g.x_label, y_label: g.y_label, data: g.data },
        { label: '(b)', figure_type: k.figure_type, x_label: k.x_label, y_label: k.y_label, data: k.data },
        { label: '(c)', figure_type: s.figure_type, x_label: s.x_label, y_label: s.y_label, data: s.data },
        { label: '(d)', figure_type: e.figure_type, x_label: e.x_label, y_label: e.y_label, data: e.data },
      ],
    },
  };
}

// ---------------------------------------------------------------------------
// Parsing, formatting & safe SVG sanitization helpers
// ---------------------------------------------------------------------------

function parseNumberList(raw: string): number[] {
  const tokens = raw
    .trim()
    .split(/[\s,;\t\n\r]+/)
    .filter(Boolean);
  const nums: number[] = [];
  for (const tok of tokens) {
    const n = Number(tok);
    if (!Number.isFinite(n)) {
      throw new Error(`无法解析数值："${tok}"`);
    }
    nums.push(n);
  }
  return nums;
}

function parseMatrixRows(raw: string): number[][] {
  const lines = raw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (!lines.length) return [];
  const rows = lines.map((line) => parseNumberList(line));
  const width = rows[0].length;
  if (width === 0 || rows.some((r) => r.length !== width)) {
    throw new Error('每行数值列数必须一致（支持逗号、制表符或空格分隔）');
  }
  return rows;
}

function parseXyPairs(raw: string): { x: number[]; y: number[] } {
  const lines = raw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#'));
  const x: number[] = [];
  const y: number[] = [];
  for (const line of lines) {
    const parts = line.split(/[\s,;\t]+/).filter(Boolean);
    if (parts.length < 2) continue;
    const vx = Number(parts[0]);
    const vy = Number(parts[1]);
    if (!Number.isFinite(vx) || !Number.isFinite(vy)) {
      // Allow a single header row at the top
      if (x.length === 0) continue;
      throw new Error(`无法解析 X/Y 行："${line}"`);
    }
    x.push(vx);
    y.push(vy);
  }
  if (x.length < 3) {
    throw new Error('至少需要 3 对有效的 (X, Y) 数值');
  }
  return { x, y };
}

function formatNum(v: number | null | undefined, digits = 4): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  const av = Math.abs(v);
  if (av === 0) return '0';
  if (av >= 1e5 || av < 1e-3) return v.toExponential(Math.max(1, digits - 1));
  return Number(v.toPrecision(digits)).toString();
}

function formatP(p: number | null | undefined): string {
  if (p === null || p === undefined || !Number.isFinite(p)) return '—';
  if (p < 1e-4) return p.toExponential(2);
  return p.toFixed(4);
}

function sigStars(p: number | null | undefined): { label: string; variant: 'ok' | 'warn' | 'neutral' } {
  if (p === null || p === undefined || !Number.isFinite(p)) return { label: '—', variant: 'neutral' };
  if (p < 0.001) return { label: '***', variant: 'ok' };
  if (p < 0.01) return { label: '**', variant: 'ok' };
  if (p < 0.05) return { label: '*', variant: 'warn' };
  return { label: 'ns', variant: 'neutral' };
}

function formatCi(ci: [number, number] | null | undefined): string {
  if (!ci || ci.length !== 2) return '—';
  return `[${formatNum(ci[0], 4)}, ${formatNum(ci[1], 4)}]`;
}

const ALLOWED_SVG_TAGS = ['svg', 'rect', 'line', 'polyline', 'circle', 'text', 'tspan', 'g'];

const ALLOWED_SVG_ATTR = [
  'xmlns',
  'width',
  'height',
  'viewBox',
  'x',
  'y',
  'x1',
  'y1',
  'x2',
  'y2',
  'cx',
  'cy',
  'r',
  'points',
  'fill',
  'fill-opacity',
  'stroke',
  'stroke-width',
  'stroke-dasharray',
  'opacity',
  'transform',
  'font-family',
  'font-size',
  'font-weight',
  'text-anchor',
  'dominant-baseline',
  'baseline-shift',
];

function sanitizeSvgMarkup(rawSvg: string): string {
  // Note: intentionally omit USE_PROFILES because DOMPurify ignores ALLOWED_TAGS when USE_PROFILES is set.
  return DOMPurify.sanitize(rawSvg, {
    ALLOWED_TAGS: ALLOWED_SVG_TAGS,
    ALLOWED_ATTR: ALLOWED_SVG_ATTR,
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
    FORBID_TAGS: ['script', 'foreignObject', 'iframe', 'object', 'embed', 'image', 'style', 'a', 'use', 'animate', 'set'],
    FORBID_ATTR: [
      'onload',
      'onerror',
      'onclick',
      'onmouseover',
      'onmouseenter',
      'onmouseleave',
      'onfocus',
      'onblur',
      'href',
      'xlink:href',
    ],
  });
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function base64ToBlob(b64: string, mime: string): Blob {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return new Blob([bytes], { type: mime });
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

async function postJson<T>(url: string, body: Record<string, unknown>, signal?: AbortSignal): Promise<T> {
  const resp = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  const text = await resp.text();
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const parsed = JSON.parse(text) as { detail?: string; error?: string; message?: string };
      detail = parsed.detail || parsed.error || parsed.message || detail;
    } catch {
      if (text) detail = text.slice(0, 260);
    }
    throw new Error(detail);
  }
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new Error('接口返回了非 JSON 响应');
  }
}

// ---------------------------------------------------------------------------
// Small internal reusable UI helpers
// ---------------------------------------------------------------------------

const KpiCard: React.FC<{
  label: string;
  value: string;
  sub?: string;
  badge?: React.ReactNode;
}> = ({ label, value, sub, badge }) => (
  <div
    className="rounded-lg border px-3 py-2.5 min-w-0"
    style={{
      backgroundColor: 'var(--dl-card)',
      borderColor: 'var(--dl-border)',
    }}
  >
    <div
      className="text-[11.5px] leading-snug whitespace-normal break-words"
      style={{ color: 'var(--dl-text-muted)' }}
    >
      {label}
    </div>
    <div className="mt-1 flex flex-wrap items-center justify-between gap-1.5 min-w-0">
      <div
        className={`font-semibold leading-tight tabular-nums min-w-0 ${
          value.length > 14 ? 'text-[13.5px] break-words' : 'text-[15.5px] truncate'
        }`}
        style={{ color: 'var(--dl-text)' }}
        title={value}
      >
        {value}
      </div>
      {badge && <span className="shrink-0">{badge}</span>}
    </div>
    {sub && (
      <div className="mt-0.5 text-[11.5px] tabular-nums truncate" style={{ color: 'var(--dl-text-secondary)' }}>
        {sub}
      </div>
    )}
  </div>
);

const CollapsibleCode: React.FC<{
  title: string;
  code: string;
  copyKey: string;
  copiedKey: string | null;
  onCopy: (key: string, value: string) => void;
  defaultOpen?: boolean;
}> = ({ title, code, copyKey, copiedKey, onCopy, defaultOpen = false }) => {
  const [open, setOpen] = useState(defaultOpen);
  if (!code) return null;
  return (
    <div
      className="rounded-lg border overflow-hidden"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      <div
        className="flex items-center justify-between gap-2 px-3 py-2"
        style={{ backgroundColor: 'var(--dl-subtle)' }}
      >
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="inline-flex items-center gap-1.5 text-[12.5px] font-medium min-w-0"
          style={{ color: 'var(--dl-text-secondary)' }}
        >
          {open ? <ChevronDown className="h-3.5 w-3.5 shrink-0" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0" />}
          <Code2 className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate">{title}</span>
        </button>
        <button
          type="button"
          onClick={() => onCopy(copyKey, code)}
          className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[12px] font-medium shrink-0 transition-colors"
          style={{
            borderColor: 'var(--dl-border)',
            backgroundColor: 'var(--dl-card)',
            color: 'var(--dl-text-secondary)',
          }}
        >
          {copiedKey === copyKey ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
          {copiedKey === copyKey ? '已复制' : '复制脚本'}
        </button>
      </div>
      {open && (
        <pre
          className="m-0 max-h-64 overflow-auto px-3.5 py-2.5 text-[12px] leading-relaxed font-mono whitespace-pre"
          style={{ backgroundColor: 'var(--dl-code-surface)', color: 'var(--dl-text)' }}
        >
          {code}
        </pre>
      )}
    </div>
  );
};

const DualReproCode: React.FC<{
  pythonCode?: string;
  rCode?: string;
  copyPrefix: string;
  copiedKey: string | null;
  onCopy: (key: string, value: string) => void;
  defaultOpen?: boolean;
}> = ({ pythonCode = '', rCode = '', copyPrefix, copiedKey, onCopy, defaultOpen = false }) => {
  const [open, setOpen] = useState(defaultOpen);
  const [lang, setLang] = useState<'python' | 'r'>('python');
  const hasPy = Boolean(pythonCode.trim());
  const hasR = Boolean(rCode.trim());
  if (!hasPy && !hasR) return null;

  const activeLang: 'python' | 'r' =
    lang === 'r' && hasR ? 'r' : hasPy ? 'python' : 'r';
  const activeCode = activeLang === 'r' ? rCode : pythonCode;
  const activeFilename = activeLang === 'r' ? 'reproduce.R' : 'reproduce.py';
  const copyKey = `${copyPrefix}-${activeLang}`;

  return (
    <div
      data-testid={`${copyPrefix}-code-box`}
      className="rounded-lg border overflow-hidden"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      <div
        className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
        style={{ backgroundColor: 'var(--dl-subtle)' }}
      >
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="inline-flex items-center gap-1.5 text-[12.5px] font-medium min-w-0 cursor-pointer"
          style={{ color: 'var(--dl-text-secondary)' }}
        >
          {open ? <ChevronDown className="h-3.5 w-3.5 shrink-0" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0" />}
          <Code2 className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate">{activeFilename} — 独立可复现脚本</span>
        </button>
        <div className="flex items-center gap-1.5 shrink-0">
          {hasPy && hasR && (
            <SegmentedControl<'python' | 'r'>
              size="sm"
              mode="radiogroup"
              ariaLabel="选择复现脚本语言"
              value={activeLang}
              onChange={(next) => {
                setLang(next);
                setOpen(true);
              }}
              options={[
                { value: 'python', label: 'Python' },
                { value: 'r', label: 'R' },
              ]}
            />
          )}
          <button
            type="button"
            onClick={() => onCopy(copyKey, activeCode)}
            className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[12px] font-medium shrink-0 transition-colors cursor-pointer"
            style={{
              borderColor: 'var(--dl-border)',
              backgroundColor: 'var(--dl-card)',
              color: 'var(--dl-text-secondary)',
            }}
          >
            {copiedKey === copyKey ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
            {copiedKey === copyKey ? '已复制' : '复制脚本'}
          </button>
        </div>
      </div>
      {open && (
        <pre
          data-testid={`${copyPrefix}-code-pre`}
          className="m-0 max-h-64 overflow-auto px-3.5 py-2.5 text-[12px] leading-relaxed font-mono whitespace-pre select-text"
          style={{ backgroundColor: 'var(--dl-code-surface)', color: 'var(--dl-text)' }}
        >
          {activeCode}
        </pre>
      )}
    </div>
  );
};

const BooktabsExportCard: React.FC<{
  spec: BooktabsTableSpec;
  copyPrefix: string;
  copiedKey: string | null;
  onCopy: (key: string, value: string) => void;
}> = ({ spec, copyPrefix, copiedKey, onCopy }) => {
  const [open, setOpen] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [result, setResult] = useState<BooktabsExportResult>(() => ({
    latex: buildBooktabsLatex(spec),
    markdown: buildMarkdownTable(spec),
    csv: buildCsvTable(spec),
    mode: 'local',
  }));

  const specKey = useMemo(() => JSON.stringify(spec), [spec]);
  const reqSeqRef = useRef(0);

  useEffect(() => {
    reqSeqRef.current += 1;
    setSyncing(false);
    setResult({
      latex: buildBooktabsLatex(spec),
      markdown: buildMarkdownTable(spec),
      csv: buildCsvTable(spec),
      mode: 'local',
    });
    // Reset only when spec content changes, not on parent re-renders (e.g. copy feedback).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [specKey]);

  const handleToggle = () => {
    const next = !open;
    setOpen(next);
    if (next) {
      const seq = ++reqSeqRef.current;
      setSyncing(true);
      void generateBooktabsViaApiOrLocal(spec)
        .then((res) => {
          if (reqSeqRef.current === seq) setResult(res);
        })
        .finally(() => {
          if (reqSeqRef.current === seq) setSyncing(false);
        });
    } else {
      reqSeqRef.current += 1;
      setSyncing(false);
    }
  };

  return (
    <div
      data-testid={`${copyPrefix}-booktabs-card`}
      className="rounded-xl border overflow-hidden"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      <div
        className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
        style={{ backgroundColor: 'var(--dl-subtle)' }}
      >
        <button
          type="button"
          data-testid={`${copyPrefix}-booktabs-toggle`}
          onClick={handleToggle}
          className="inline-flex items-center gap-1.5 text-[12.5px] font-medium min-w-0"
          style={{ color: 'var(--dl-text)' }}
        >
          {open ? <ChevronDown className="h-3.5 w-3.5 shrink-0" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0" />}
          <Table2 className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate">生成 LaTeX booktabs 三线表</span>
          {syncing && <Loader2 className="h-3 w-3 animate-spin shrink-0" />}
        </button>
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => onCopy(`${copyPrefix}-bt-latex`, result.latex)}
            className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[12px] font-medium"
            style={{
              borderColor: 'var(--dl-border)',
              backgroundColor: 'var(--dl-card)',
              color: 'var(--dl-text)',
            }}
          >
            {copiedKey === `${copyPrefix}-bt-latex` ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
            {copiedKey === `${copyPrefix}-bt-latex` ? '已复制 LaTeX' : '复制 LaTeX'}
          </button>
          <button
            type="button"
            onClick={() => onCopy(`${copyPrefix}-bt-md`, result.markdown)}
            className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[12px] font-medium"
            style={{
              borderColor: 'var(--dl-border)',
              backgroundColor: 'var(--dl-card)',
              color: 'var(--dl-text-secondary)',
            }}
          >
            {copiedKey === `${copyPrefix}-bt-md` ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
            {copiedKey === `${copyPrefix}-bt-md` ? '已复制 MD' : 'Markdown'}
          </button>
          <button
            type="button"
            onClick={() =>
              downloadTextFile(
                result.csv,
                `${(spec.label || copyPrefix).replace(/[^A-Za-z0-9_-]+/g, '-')}.csv`,
                'text/csv;charset=utf-8',
                true,
              )
            }
            className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[12px] font-medium"
            style={{
              borderColor: 'var(--dl-border)',
              backgroundColor: 'var(--dl-card)',
              color: 'var(--dl-text-secondary)',
            }}
          >
            <Download className="h-3 w-3" />
            CSV
          </button>
        </div>
      </div>
      {open && (
        <div className="p-3 space-y-2 border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
          <div className="flex items-center justify-between text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
            <span>Nature / ACS 标准三线表（依赖 \usepackage&#123;booktabs&#125;）</span>
            <span>{result.mode === 'server' ? '后端模板生成' : '本地即时生成'}</span>
          </div>
          <pre
            className="m-0 max-h-72 overflow-auto rounded-lg border px-3.5 py-2.5 text-[12px] leading-relaxed font-mono whitespace-pre"
            style={{
              backgroundColor: 'var(--dl-code-surface)',
              borderColor: 'var(--dl-border-soft)',
              color: 'var(--dl-text)',
            }}
          >
            {result.latex}
          </pre>
        </div>
      )}
    </div>
  );
};

// ---------------------------------------------------------------------------
// Main Component
// ---------------------------------------------------------------------------

export const StatsFigureStudioPanel: React.FC<StatsFigureStudioPanelProps> = ({
  projectId,
  papers = [],
  onSavedToPaper,
  onNotify,
  className = '',
}) => {
  const [activeTab, setActiveTab] = useState<StudioTab>('stats');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [datasetLabel, setDatasetLabel] = useState('');
  const [lastAnalysisRunId, setLastAnalysisRunId] = useState<string | null>(null);
  const [savedRuns, setSavedRuns] = useState<AnalysisRunRecord[]>([]);
  const [savedRunsAvailable, setSavedRunsAvailable] = useState(false);
  const [savedRunsLoading, setSavedRunsLoading] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState('');
  const [r9Caps, setR9Caps] = useState<R9Capabilities | null>(null);
  const [exportingZipKey, setExportingZipKey] = useState<string | null>(null);
  const projectIdRef = useRef(projectId);
  projectIdRef.current = projectId;
  const savedRunsSeqRef = useRef(0);
  const savedRunsAbortRef = useRef<AbortController | null>(null);
  const loadRunSeqRef = useRef(0);
  const loadRunAbortRef = useRef<AbortController | null>(null);
  const statSeqRef = useRef(0);
  const statAbortRef = useRef<AbortController | null>(null);
  const fitSeqRef = useRef(0);
  const fitAbortRef = useRef<AbortController | null>(null);
  const figSeqRef = useRef(0);
  const figAbortRef = useRef<AbortController | null>(null);
  const exportPngSeqRef = useRef(0);
  const exportPngAbortRef = useRef<AbortController | null>(null);
  const savePaperSeqRef = useRef(0);
  const savePaperAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    let cancelled = false;
    void probeR9Capabilities().then((caps) => {
      if (!cancelled) setR9Caps(caps);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const refreshSavedRuns = useCallback(async () => {
    savedRunsAbortRef.current?.abort();
    const controller = new AbortController();
    savedRunsAbortRef.current = controller;
    const seq = ++savedRunsSeqRef.current;
    setSavedRunsLoading(true);
    try {
      const res = await listAnalysisRuns(projectId, { limit: 30, signal: controller.signal });
      if (controller.signal.aborted || savedRunsSeqRef.current !== seq) return;
      setSavedRunsAvailable(res.available);
      setSavedRuns(res.runs);
    } finally {
      if (!controller.signal.aborted && savedRunsSeqRef.current === seq) {
        setSavedRunsLoading(false);
      }
    }
  }, [projectId]);

  useEffect(() => {
    void refreshSavedRuns();
    return () => {
      savedRunsAbortRef.current?.abort();
      savedRunsSeqRef.current += 1;
      setSavedRunsLoading(false);
    };
  }, [refreshSavedRuns]);

  const handleCopy = useCallback(async (key: string, value: string) => {
    const ok = await copyText(value);
    if (ok) {
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 1800);
    }
  }, []);

  // -------------------------------------------------------------------------
  // Tab 1: Hypothesis Testing & Regression State
  // -------------------------------------------------------------------------
  const [testType, setTestType] = useState<StatTestType>('ttest_independent');
  const [groupALabel, setGroupALabel] = useState('Control');
  const [groupAInput, setGroupAInput] = useState('0.042, 0.049, 0.045, 0.051, 0.047');
  const [groupBLabel, setGroupBLabel] = useState('Fe-SAC/PMS');
  const [groupBInput, setGroupBInput] = useState('0.241, 0.258, 0.236, 0.252, 0.249');
  const [oneSampleMu, setOneSampleMu] = useState('0.05');
  const [multiGroups, setMultiGroups] = useState<Array<{ label: string; values: string }>>([
    { label: 'Control', values: '0.042, 0.049, 0.045, 0.051' },
    { label: 'Fe3O4/PMS', values: '0.118, 0.125, 0.112, 0.129' },
    { label: 'Fe-SAC/PMS', values: '0.241, 0.258, 0.236, 0.252' },
  ]);
  const [contingencyInput, setContingencyInput] = useState('18, 6\n5, 19');
  const [olsXInput, setOlsXInput] = useState('1.0, 2.0\n2.0, 1.5\n3.0, 3.8\n4.0, 3.2\n5.0, 5.5\n6.0, 5.1\n7.0, 7.2');
  const [olsYInput, setOlsYInput] = useState('2.9, 3.4, 7.1, 6.8, 10.6, 10.4, 13.7');
  const [olsFeaturesInput, setOlsFeaturesInput] = useState('loading_wt%, pH_offset');
  const [snippetLang, setSnippetLang] = useState<'zh' | 'en'>('zh');
  const [statLoading, setStatLoading] = useState(false);
  const [statError, setStatError] = useState<string | null>(null);
  const [statResult, setStatResult] = useState<StatTestResult | null>(null);
  const [advResult, setAdvResult] = useState<AdvancedStatsResult | null>(null);
  const [lastAdvRequest, setLastAdvRequest] = useState<{
    method: AdvancedStatMethod;
    data: Record<string, unknown>;
    options: Record<string, unknown>;
  } | null>(null);
  const [lastStatRequest, setLastStatRequest] = useState<{
    testType: string;
    data: Record<string, unknown>;
    options: Record<string, unknown>;
  } | null>(null);
  const [lastStatParsed, setLastStatParsed] = useState<{
    testType: StatTestType;
    groups?: Array<{ label: string; values: number[] }>;
    mu?: number;
    x?: number[];
    y?: number[];
    olsX?: number[][];
    featureNames?: string[];
  } | null>(null);

  // Round 9 Advanced 5-Method Input States (strictly real user input, never fabricated results)
  const [advAlpha, setAdvAlpha] = useState('0.05');
  const [dunnettControlLabel, setDunnettControlLabel] = useState('Control');
  const [dunnettControlInput, setDunnettControlInput] = useState('');
  const [dunnettTreatments, setDunnettTreatments] = useState<Array<{ label: string; values: string }>>([
    { label: 'Treatment_1', values: '' },
    { label: 'Treatment_2', values: '' },
  ]);
  const [dunnettAlternative, setDunnettAlternative] = useState<'two-sided' | 'greater' | 'less'>('two-sided');
  const [corrMatrixInput, setCorrMatrixInput] = useState('');
  const [corrFeatureNamesInput, setCorrFeatureNamesInput] = useState('');
  const [corrMethod, setCorrMethod] = useState<'pearson' | 'spearman'>('pearson');
  const [corrAdjustMethod, setCorrAdjustMethod] = useState<'bh_fdr' | 'holm' | 'bonferroni'>('bh_fdr');
  const [pcaMatrixInput, setPcaMatrixInput] = useState('');
  const [pcaFeatureNamesInput, setPcaFeatureNamesInput] = useState('');
  const [pcaSampleLabelsInput, setPcaSampleLabelsInput] = useState('');
  const [pcaGroupsInput, setPcaGroupsInput] = useState('');
  const [pcaCenter, setPcaCenter] = useState(true);
  const [pcaScale, setPcaScale] = useState(true);
  const [pcaNComponents, setPcaNComponents] = useState('');
  const [kmTimesInput, setKmTimesInput] = useState('');
  const [kmEventsInput, setKmEventsInput] = useState('');
  const [kmGroupsInput, setKmGroupsInput] = useState('');
  const [fourPlXyInput, setFourPlXyInput] = useState('');
  const [fourPlMaxIter, setFourPlMaxIter] = useState('500');

  const loadStatDemo = useCallback((target: StatTestType) => {
    setStatError(null);
    if (target === 'ttest_independent' || target === 'mann_whitney_u') {
      setGroupALabel('Control');
      setGroupAInput('0.042, 0.049, 0.045, 0.051, 0.047');
      setGroupBLabel('Fe-SAC/PMS');
      setGroupBInput('0.241, 0.258, 0.236, 0.252, 0.249');
    } else if (target === 'ttest_paired' || target === 'wilcoxon_signed_rank') {
      setGroupALabel('Before');
      setGroupAInput('12.4, 15.1, 13.8, 16.2, 14.5');
      setGroupBLabel('After');
      setGroupBInput('18.9, 21.3, 19.6, 22.8, 20.4');
    } else if (target === 'ttest_one_sample') {
      setGroupALabel('Fe-SAC Batch');
      setGroupAInput('0.241, 0.258, 0.236, 0.252, 0.249, 0.244');
      setOneSampleMu('0.20');
    } else if (target === 'anova_one_way' || target === 'kruskal_wallis') {
      setMultiGroups([
        { label: 'Control', values: '0.042, 0.049, 0.045, 0.051' },
        { label: 'Fe3O4/PMS', values: '0.118, 0.125, 0.112, 0.129' },
        { label: 'Fe-SAC/PMS', values: '0.241, 0.258, 0.236, 0.252' },
      ]);
    } else if (target === 'chi2_independence') {
      setContingencyInput('18, 6, 4\n5, 14, 9');
    } else if (target === 'fisher_exact_2x2') {
      setContingencyInput('11, 2\n3, 10');
    } else if (target === 'pearson' || target === 'spearman') {
      setGroupALabel('X (BET m²/g)');
      setGroupAInput('120, 210, 340, 480, 620, 790');
      setGroupBLabel('Y (k_obs min⁻¹)');
      setGroupBInput('0.05, 0.09, 0.14, 0.21, 0.26, 0.34');
    } else if (target === 'ols_regression') {
      setOlsXInput('1.0, 2.0\n2.0, 1.5\n3.0, 3.8\n4.0, 3.2\n5.0, 5.5\n6.0, 5.1\n7.0, 7.2');
      setOlsYInput('2.9, 3.4, 7.1, 6.8, 10.6, 10.4, 13.7');
      setOlsFeaturesInput('loading_wt%, pH_offset');
    }
  }, []);

  const runStatisticalTest = useCallback(async () => {
    setStatError(null);
    statAbortRef.current?.abort();
    const controller = new AbortController();
    statAbortRef.current = controller;
    const seq = ++statSeqRef.current;
    const meta = STAT_TEST_OPTIONS.find((o) => o.value === testType)!;

    if (isAdvancedStatMethod(testType)) {
      let data: Record<string, unknown> = {};
      const options: Record<string, unknown> = {};
      try {
        const alphaVal = Number(advAlpha);
        if (!Number.isFinite(alphaVal) || alphaVal <= 0 || alphaVal >= 1) {
          throw new Error('显著性水平 α 必须严格介于 0 与 1 之间');
        }
        const splitLabels = (raw: string) =>
          raw
            .split(/[,;\n\r]+/)
            .map((s) => s.trim())
            .filter(Boolean);

        if (testType === 'dunnett') {
          const ctrl = parseNumberList(dunnettControlInput);
          if (ctrl.length < 2) throw new Error('对照组至少需要 2 个有限数值');
          const trValues: number[][] = [];
          const trLabels: string[] = [];
          for (let i = 0; i < dunnettTreatments.length; i++) {
            const row = dunnettTreatments[i];
            const vals = parseNumberList(row.values);
            if (vals.length < 2) {
              throw new Error(`实验组 ${row.label.trim() || `#${i + 1}`} 至少需要 2 个有限数值`);
            }
            trValues.push(vals);
            trLabels.push(row.label.trim() || `Treatment_${i + 1}`);
          }
          if (trValues.length < 1) throw new Error('至少需要 1 个实验组');
          const ctrlLbl = dunnettControlLabel.trim() || 'Control';
          data = { control: ctrl, treatments: trValues, treatment_labels: trLabels, control_label: ctrlLbl };
          options.treatment_labels = trLabels;
          options.control_label = ctrlLbl;
          options.alternative = dunnettAlternative;
          options.alpha = alphaVal;
        } else if (testType === 'correlation_matrix') {
          const mat = parseMatrixRows(corrMatrixInput);
          if (mat.length < 3 || mat[0].length < 2) {
            throw new Error('相关矩阵至少需要 3 行样本与 2 列变量');
          }
          const fNames = splitLabels(corrFeatureNamesInput);
          if (fNames.length > 0 && fNames.length !== mat[0].length) {
            throw new Error(`特征名数量 (${fNames.length}) 必须与矩阵列数 (${mat[0].length}) 一致`);
          }
          data = { matrix: mat, ...(fNames.length ? { feature_names: fNames } : {}) };
          if (fNames.length) options.feature_names = fNames;
          options.method = corrMethod;
          options.adjust_method = corrAdjustMethod;
          options.alpha = alphaVal;
        } else if (testType === 'pca') {
          const mat = parseMatrixRows(pcaMatrixInput);
          if (mat.length < 2 || mat[0].length < 2) {
            throw new Error('PCA 至少需要 2 行样本与 2 列特征');
          }
          const fNames = splitLabels(pcaFeatureNamesInput);
          if (fNames.length > 0 && fNames.length !== mat[0].length) {
            throw new Error(`特征名数量 (${fNames.length}) 必须与矩阵列数 (${mat[0].length}) 一致`);
          }
          const sLabels = splitLabels(pcaSampleLabelsInput);
          if (sLabels.length > 0 && sLabels.length !== mat.length) {
            throw new Error(`样本标签数量 (${sLabels.length}) 必须与矩阵行数 (${mat.length}) 一致`);
          }
          const grpLabels = splitLabels(pcaGroupsInput);
          if (grpLabels.length > 0 && grpLabels.length !== mat.length) {
            throw new Error(`分组标签数量 (${grpLabels.length}) 必须与矩阵行数 (${mat.length}) 一致`);
          }
          data = {
            matrix: mat,
            ...(fNames.length ? { feature_names: fNames } : {}),
            ...(sLabels.length ? { sample_labels: sLabels } : {}),
            ...(grpLabels.length ? { groups: grpLabels } : {}),
          };
          if (fNames.length) options.feature_names = fNames;
          if (sLabels.length) options.sample_labels = sLabels;
          if (grpLabels.length) options.groups = grpLabels;
          options.center = pcaCenter;
          options.scale = pcaScale;
          if (pcaNComponents.trim()) {
            const kVal = Number(pcaNComponents);
            const maxK = Math.min(mat.length, mat[0].length);
            if (!Number.isInteger(kVal) || kVal < 1 || kVal > maxK) {
              throw new Error(`保留主成分数 n_components 必须是 1 到 ${maxK} 之间的整数`);
            }
            options.n_components = kVal;
          }
        } else if (testType === 'survival_km') {
          const times = parseNumberList(kmTimesInput);
          const events = parseNumberList(kmEventsInput);
          if (times.length < 2) throw new Error('生存时间序列至少需要 2 个观测值');
          if (times.some((v) => v < 0)) throw new Error('生存时间 times 不能包含负数');
          if (events.length !== times.length) {
            throw new Error(`events 长度 (${events.length}) 必须与 times 长度 (${times.length}) 一致`);
          }
          if (events.some((ev) => ev !== 0 && ev !== 1)) {
            throw new Error('events 仅允许 0（右删失）或 1（事件发生）');
          }
          const grpLabels = splitLabels(kmGroupsInput);
          if (grpLabels.length > 0 && grpLabels.length !== times.length) {
            throw new Error(`分组标签数量 (${grpLabels.length}) 必须与样本数 (${times.length}) 一致`);
          }
          data = {
            times,
            events,
            ...(grpLabels.length ? { groups: grpLabels } : {}),
          };
          if (grpLabels.length) options.groups = grpLabels;
          options.alpha = alphaVal;
        } else if (testType === 'dose_response_4pl') {
          const { x, y } = parseXyPairs(fourPlXyInput);
          if (x.length < 5) throw new Error('四参数 4PL/Hill 拟合至少需要 5 对有效数据');
          if (x.some((v) => v < 0)) throw new Error('剂量/浓度 x 不能包含负数');
          const maxIterVal = Number(fourPlMaxIter);
          if (!Number.isInteger(maxIterVal) || maxIterVal < 1 || maxIterVal > 10000) {
            throw new Error('max_iter 必须是 1 到 10000 之间的整数');
          }
          data = { x, y };
          options.max_iter = maxIterVal;
          options.alpha = alphaVal;
        }
      } catch (err) {
        setStatError(err instanceof Error ? err.message : String(err));
        return;
      }

      setStatLoading(true);
      try {
        const res = await runAdvancedStats(
          {
            method: testType,
            data,
            options,
            project_id: projectId,
            dataset_label: datasetLabel.trim(),
          },
          { signal: controller.signal },
        );
        if (controller.signal.aborted || statSeqRef.current !== seq) return;
        if (!res.available || res.error || !res.result) {
          setAdvResult(null);
          setStatError(res.error || '高级统计分析未返回有效结果。');
          return;
        }
        setStatResult(null);
        setAdvResult(res.result);
        setLastAdvRequest({ method: testType, data, options });
        const runId = res.result.analysis_run_id || null;
        setLastAnalysisRunId(runId);
        if (runId || savedRunsAvailable) void refreshSavedRuns();
      } finally {
        if (!controller.signal.aborted && statSeqRef.current === seq) {
          setStatLoading(false);
        }
      }
      return;
    }

    let data: Record<string, unknown> = {};
    const options: Record<string, unknown> = {};
    let parsedSnap: typeof lastStatParsed = null;

    try {
      if (testType === 'ttest_independent' || testType === 'mann_whitney_u' || testType === 'ttest_paired' || testType === 'wilcoxon_signed_rank') {
        const a = parseNumberList(groupAInput);
        const b = parseNumberList(groupBInput);
        data = { a, b };
        parsedSnap = {
          testType,
          groups: [
            { label: groupALabel.trim() || 'Group A', values: a },
            { label: groupBLabel.trim() || 'Group B', values: b },
          ],
        };
      } else if (testType === 'ttest_one_sample') {
        const a = parseNumberList(groupAInput);
        const mu = Number(oneSampleMu);
        if (!Number.isFinite(mu)) throw new Error('理论均值 μ₀ 必须为有限数值');
        data = { a, mu };
        options.mu = mu;
        parsedSnap = { testType, groups: [{ label: groupALabel.trim() || 'Sample', values: a }], mu };
      } else if (testType === 'anova_one_way' || testType === 'kruskal_wallis') {
        const parsedGroups = multiGroups.map((g, idx) => ({
          label: g.label.trim() || `G${idx + 1}`,
          values: parseNumberList(g.values),
        }));
        if (parsedGroups.length < 2) throw new Error('至少需要 2 组数据');
        data = { groups: parsedGroups.map((g) => g.values) };
        parsedSnap = { testType, groups: parsedGroups };
      } else if (testType === 'chi2_independence') {
        const observed = parseMatrixRows(contingencyInput);
        data = { observed };
        parsedSnap = { testType };
      } else if (testType === 'fisher_exact_2x2') {
        const table = parseMatrixRows(contingencyInput);
        if (table.length !== 2 || table[0].length !== 2) throw new Error('Fisher 精确检验要求严格 2×2 整数矩阵');
        data = { table };
        parsedSnap = { testType };
      } else if (testType === 'pearson' || testType === 'spearman') {
        const x = parseNumberList(groupAInput);
        const y = parseNumberList(groupBInput);
        if (x.length !== y.length) throw new Error('X 与 Y 样本长度必须一致');
        data = { x, y };
        options.method = testType;
        parsedSnap = { testType, x, y };
      } else if (testType === 'ols_regression') {
        const X = parseMatrixRows(olsXInput);
        const y = parseNumberList(olsYInput);
        if (X.length !== y.length) throw new Error(`自变量行数 (${X.length}) 与因变量长度 (${y.length}) 不一致`);
        const names = olsFeaturesInput
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean);
        data = { X, y };
        if (names.length === X[0].length) options.feature_names = names;
        parsedSnap = {
          testType,
          x: X.map((row) => row[0]),
          y,
          olsX: X,
          featureNames: names.length === X[0].length ? names : undefined,
        };
      }
    } catch (err) {
      setStatError(err instanceof Error ? err.message : String(err));
      return;
    }

    setStatLoading(true);
    try {
      const resp = await postJson<StatTestResult & { result?: StatTestResult }>('/api/stats/run', {
        project_id: projectId,
        dataset_label: datasetLabel.trim() || undefined,
        test_type: meta.apiTestType,
        data,
        options,
      });
      if (controller.signal.aborted || statSeqRef.current !== seq) return;
      const unwrapped = (resp && typeof resp === 'object' && resp.result ? resp.result : resp) as StatTestResult;
      const runId = resp.analysis_run_id || resp.run_id || unwrapped.analysis_run_id || unwrapped.run_id || null;
      setAdvResult(null);
      setLastAdvRequest(null);
      setStatResult(unwrapped);
      setLastStatParsed(parsedSnap);
      setLastStatRequest({ testType: meta.apiTestType, data, options });
      setLastAnalysisRunId(runId);
      if (runId || savedRunsAvailable) void refreshSavedRuns();
    } catch (err) {
      if (controller.signal.aborted || statSeqRef.current !== seq) return;
      setStatError(`统计计算失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      if (!controller.signal.aborted && statSeqRef.current === seq) {
        setStatLoading(false);
      }
    }
  }, [
    testType,
    advAlpha,
    dunnettControlLabel,
    dunnettControlInput,
    dunnettTreatments,
    dunnettAlternative,
    corrMatrixInput,
    corrFeatureNamesInput,
    corrMethod,
    corrAdjustMethod,
    pcaMatrixInput,
    pcaFeatureNamesInput,
    pcaSampleLabelsInput,
    pcaGroupsInput,
    pcaCenter,
    pcaScale,
    pcaNComponents,
    kmTimesInput,
    kmEventsInput,
    kmGroupsInput,
    fourPlXyInput,
    fourPlMaxIter,
    groupAInput,
    groupBInput,
    groupALabel,
    groupBLabel,
    oneSampleMu,
    multiGroups,
    contingencyInput,
    olsXInput,
    olsYInput,
    olsFeaturesInput,
    projectId,
    datasetLabel,
    savedRunsAvailable,
    refreshSavedRuns,
  ]);

  const statSummaryCards = useMemo(() => {
    if (!statResult) return null;
    const r = statResult;
    const recIsStudent = String(r.recommended || '').toLowerCase() === 'student';
    const picked = r.test === 'independent_samples' ? (recIsStudent ? r.student : r.welch) : null;
    const pVal = picked?.p ?? r.p ?? r.p_value ?? null;
    const star = sigStars(pVal);

    let statLabel = '检验统计量';
    let statVal = '—';
    let statSub = '';
    let effectLabel = '效应量';
    let effectVal = '—';
    let effectSub = '';
    let fourthLabel = '95% 置信区间';
    let fourthVal = formatCi(picked?.ci95 ?? r.ci95 ?? r.ci95_fisherz);
    let fourthSub = '';

    if (r.test === 'independent_samples' && picked) {
      statLabel = `${r.recommended || 'Welch'} t 统计量`;
      statVal = `t = ${formatNum(picked.t, 4)}`;
      statSub = `df = ${formatNum(picked.df, 3)}`;
      effectLabel = "Hedges' g / Cohen's d";
      effectVal = formatNum(r.hedges_g ?? r.cohens_d, 4);
      effectSub = `d = ${formatNum(r.cohens_d, 4)}`;
      fourthLabel = '均值差 95% CI';
      fourthVal = formatCi(picked.ci95 ?? r.ci95);
      fourthSub = `Δ = ${formatNum(r.mean_diff, 4)}`;
    } else if (r.test === 'paired' || r.test === 'one_sample') {
      statLabel = r.test === 'paired' ? '配对 t 统计量' : '单样本 t 统计量';
      statVal = `t = ${formatNum(r.t, 4)}`;
      statSub = `df = ${formatNum(r.df, 3)}`;
      effectLabel = "Cohen's dz";
      effectVal = formatNum(r.cohens_dz ?? r.cohens_d, 4);
      fourthVal = formatCi(r.ci95);
      fourthSub = r.mean_diff !== undefined ? `Δ = ${formatNum(r.mean_diff, 4)}` : r.mean !== undefined ? `mean = ${formatNum(r.mean, 4)}` : '';
    } else if (r.test === 'anova_one_way') {
      statLabel = 'F 统计量';
      statVal = `F = ${formatNum(r.F, 4)}`;
      statSub = `df = (${r.df1 ?? '—'}, ${r.df2 ?? '—'})`;
      effectLabel = 'η² / ω²';
      effectVal = `η² = ${formatNum(r.eta2, 4)}`;
      effectSub = `ω² = ${formatNum(r.omega2, 4)}`;
      fourthLabel = 'Levene 方差齐性';
      fourthVal = r.levene?.W != null ? `W = ${formatNum(r.levene.W, 4)}` : '—';
      fourthSub = r.levene?.p != null ? `p = ${formatP(r.levene.p)}` : '无法估计';
    } else if (r.test === 'mann_whitney_u') {
      statLabel = 'Mann-Whitney U';
      statVal = `U = ${formatNum(r.U ?? r.U1, 4)}`;
      statSub = `z = ${formatNum(r.z, 4)}`;
      effectLabel = '秩双列相关 r';
      effectVal = formatNum(r.r_rb ?? r.rank_biserial_r, 4);
      fourthLabel = 'U₁ / U₂';
      fourthVal = `${formatNum(r.U1, 4)} / ${formatNum(r.U2, 4)}`;
    } else if (r.test === 'wilcoxon_signed_rank') {
      statLabel = 'Wilcoxon W+';
      statVal = `W+ = ${formatNum(r.W_plus, 4)}`;
      statSub = `W- = ${formatNum(r.W_minus, 4)}`;
      effectLabel = '正态近似 z';
      effectVal = formatNum(r.z, 4);
      fourthLabel = '检验模式';
      fourthVal = '结值校正';
    } else if (r.test === 'kruskal_wallis') {
      statLabel = 'Kruskal-Wallis H';
      statVal = `H = ${formatNum(r.H, 4)}`;
      statSub = `df = ${r.df ?? '—'}`;
      effectLabel = '事后比较组数';
      effectVal = `${r.posthoc_dunn?.length ?? 0}`;
      fourthLabel = '检验方法';
      fourthVal = 'Dunn-Bonferroni';
    } else if (r.test === 'chi2_independence') {
      statLabel = '卡方 χ²';
      statVal = `χ² = ${formatNum(r.chi2, 4)}`;
      statSub = `df = ${r.df ?? '—'}`;
      effectLabel = "Cramér's V";
      effectVal = formatNum(r.cramers_v, 4);
      fourthLabel = '最小期望频数';
      fourthVal = formatNum(r.min_expected, 3);
    } else if (r.test === 'fisher_exact_2x2') {
      statLabel = '比值比 OR';
      statVal = formatNum(r.odds_ratio, 4);
      statSub = '双侧精确检验';
      effectLabel = '检验类型';
      effectVal = 'Fisher 2×2';
      fourthLabel = '精确概率';
      fourthVal = formatP(pVal);
    } else if (r.test === 'pearson') {
      statLabel = 'Pearson r';
      statVal = `r = ${formatNum(r.r, 4)}`;
      statSub = `n = ${r.n ?? '—'}`;
      effectLabel = '决定系数 R²';
      effectVal = r.r != null ? formatNum(r.r * r.r, 4) : '—';
      fourthLabel = 'Fisher-z 95% CI';
      fourthVal = formatCi(r.ci95_fisherz);
    } else if (r.test === 'spearman') {
      statLabel = 'Spearman ρ';
      statVal = `ρ = ${formatNum(r.rho, 4)}`;
      statSub = `n = ${r.n ?? '—'}`;
      effectLabel = 'p 值计算';
      effectVal = r.p_method === 'exact permutation' ? '精确置换' : 't 近似';
      fourthLabel = '单调相关性';
      fourthVal = r.rho != null ? (Math.abs(r.rho) >= 0.7 ? '强相关' : Math.abs(r.rho) >= 0.4 ? '中等相关' : '弱相关') : '—';
    } else if (r.test === 'ols') {
      const maxVif = (r.vif || []).filter((v): v is number => v !== null && Number.isFinite(v));
      statLabel = '决定系数 R²';
      statVal = formatNum(r.r2, 4);
      statSub = `adj R² = ${formatNum(r.r2_adj, 4)}`;
      effectLabel = 'RMSE / MAE';
      effectVal = formatNum(r.rmse, 4);
      effectSub = `MAE = ${formatNum(r.mae, 4)}`;
      fourthLabel = '最大 VIF / DW';
      fourthVal = maxVif.length ? formatNum(Math.max(...maxVif), 3) : '—';
      fourthSub = r.durbin_watson != null ? `DW = ${formatNum(r.durbin_watson, 3)}` : '';
    }

    return { statLabel, statVal, statSub, pVal, star, effectLabel, effectVal, effectSub, fourthLabel, fourthVal, fourthSub };
  }, [statResult]);

  // -------------------------------------------------------------------------
  // Tab 2: Materials / Chemical Kinetics & Spectroscopy Fitting State
  // -------------------------------------------------------------------------
  const [fitModel, setFitModel] = useState<FitModelType>('pseudo_first_order');
  const [spectrumKind, setSpectrumKind] = useState<SpectrumKind>('xps');
  const [peakShape, setPeakShape] = useState<PeakShape>('pseudo_voigt');
  const [baselineMode, setBaselineMode] = useState<BaselineMode>('linear');
  const [nPeaksInput, setNPeaksInput] = useState('');
  const [prominenceInput, setProminenceInput] = useState('0.05');
  const [wavelengthNm, setWavelengthNm] = useState('0.15406');
  const [scherrerK, setScherrerK] = useState('0.9');
  const [langmuirC0, setLangmuirC0] = useState('100');
  const [tempUnit, setTempUnit] = useState<'K' | 'C'>('K');
  const [fitXyInput, setFitXyInput] = useState(() => {
    const d = buildFitDemoXy('pseudo_first_order', 'xps');
    return d.x.map((xv, i) => `${xv}\t${d.y[i]}`).join('\n');
  });
  const [fitDemoNote, setFitDemoNote] = useState<string>('Fe-SAC/PMS 催化吸附拟一级动力学示例');
  const [fitLoading, setFitLoading] = useState(false);
  const [fitError, setFitError] = useState<string | null>(null);
  const [fitResult, setFitResult] = useState<FitModelResult | null>(null);
  const [lastFitInput, setLastFitInput] = useState<{ model: FitModelType; x: number[]; y: number[]; spectrumKind: SpectrumKind } | null>(null);

  const loadFitDemo = useCallback(
    (model: FitModelType, spKind?: SpectrumKind) => {
      const k = spKind ?? spectrumKind;
      const d = buildFitDemoXy(model, k);
      setFitXyInput(d.x.map((xv, i) => `${xv}\t${d.y[i]}`).join('\n'));
      setFitDemoNote(d.note);
      setFitError(null);
    },
    [spectrumKind],
  );

  const parsedFitCount = useMemo(() => {
    try {
      return parseXyPairs(fitXyInput).x.length;
    } catch {
      return 0;
    }
  }, [fitXyInput]);

  const runCurveFit = useCallback(async () => {
    setFitError(null);
    let x: number[] = [];
    let y: number[] = [];
    try {
      const parsed = parseXyPairs(fitXyInput);
      x = parsed.x;
      y = parsed.y;
    } catch (err) {
      setFitError(err instanceof Error ? err.message : String(err));
      return;
    }

    const options: Record<string, unknown> = {};
    if (fitModel === 'langmuir' && langmuirC0.trim()) {
      const c0 = Number(langmuirC0);
      if (!Number.isFinite(c0) || c0 < 0) {
        setFitError('Langmuir 初始浓度 C₀ 必须为非负有限数值');
        return;
      }
      options.C0 = c0;
    }
    if (fitModel === 'arrhenius') {
      options.temperature_unit = tempUnit;
    }
    if (fitModel === 'spectrum_deconvolution') {
      options.spectrum_kind = spectrumKind;
      options.peak_shape = peakShape;
      options.baseline = baselineMode;
      const prom = Number(prominenceInput);
      if (Number.isFinite(prom) && prom > 0) options.prominence = prom;
      if (nPeaksInput.trim()) {
        const npVal = Number(nPeaksInput);
        if (!Number.isInteger(npVal) || npVal < 1) {
          setFitError('指定峰数必须为正整数，或留空自动寻峰');
          return;
        }
        options.n_peaks = npVal;
      }
      if (spectrumKind === 'xrd') {
        const wl = Number(wavelengthNm);
        const sk = Number(scherrerK);
        if (Number.isFinite(wl) && wl > 0) options.wavelength_nm = wl;
        if (Number.isFinite(sk) && sk > 0) options.scherrer_K = sk;
      }
    }

    fitAbortRef.current?.abort();
    const controller = new AbortController();
    fitAbortRef.current = controller;
    const seq = ++fitSeqRef.current;
    const reqProjectId = projectId;
    setFitLoading(true);
    try {
      const resp = await postJson<FitModelResult & { result?: FitModelResult }>(
        '/api/stats/fit',
        {
          project_id: reqProjectId,
          dataset_label: datasetLabel.trim() || undefined,
          model_type: fitModel,
          x,
          y,
          options,
        },
        controller.signal,
      );
      if (controller.signal.aborted || fitSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
        return;
      }
      const unwrapped = (resp && typeof resp === 'object' && resp.result ? resp.result : resp) as FitModelResult;
      const runId = resp.analysis_run_id || resp.run_id || unwrapped.analysis_run_id || unwrapped.run_id || null;
      setFitResult(unwrapped);
      setLastFitInput({ model: fitModel, x, y, spectrumKind });
      setLastAnalysisRunId(runId);
      if (runId || savedRunsAvailable) void refreshSavedRuns();
    } catch (err) {
      if (controller.signal.aborted || fitSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
        return;
      }
      setFitError(`模型拟合失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      if (!controller.signal.aborted && fitSeqRef.current === seq && projectIdRef.current === reqProjectId) {
        setFitLoading(false);
      }
    }
  }, [fitXyInput, fitModel, langmuirC0, tempUnit, spectrumKind, peakShape, baselineMode, prominenceInput, nPeaksInput, wavelengthNm, scherrerK, projectId, datasetLabel, savedRunsAvailable, refreshSavedRuns]);

  // -------------------------------------------------------------------------
  // Tab 3: 300 DPI Publication Figure Studio State
  // -------------------------------------------------------------------------
  const [figType, setFigType] = useState<FigureType>('group_comparison');
  const [figPreset, setFigPreset] = useState<JournalPresetId>('nature_single');
  const [figPalette, setFigPalette] = useState<PaletteId>('okabe_ito');
  const [figTitle, setFigTitle] = useState('');
  const [figShowTitle, setFigShowTitle] = useState(false);
  const [unitTargetAxis, setUnitTargetAxis] = useState<'y' | 'x'>('y');
  const [figXLabel, setFigXLabel] = useState('Catalyst System');
  const [figYLabel, setFigYLabel] = useState('k_obs (min⁻¹)');
  const [figErrorBar, setFigErrorBar] = useState<ErrorBarMode>('ci95');
  const [figDataJson, setFigDataJson] = useState(() =>
    JSON.stringify(buildDemoFigureSpec('group_comparison', 'nature_single', 'okabe_ito').data, null, 2),
  );
  const [figSourceLabel, setFigSourceLabel] = useState<string>('催化对照示例规格');
  const [figJsonOpen, setFigJsonOpen] = useState(false);
  const [figLoading, setFigLoading] = useState(false);
  const [figExportingPng, setFigExportingPng] = useState(false);
  const [figError, setFigError] = useState<string | null>(null);
  const [figResult, setFigResult] = useState<PubFigureRenderResult | null>(null);
  const [targetPaperId, setTargetPaperId] = useState<string>(papers[0]?.id ?? '');
  const [paperFigureLabel, setPaperFigureLabel] = useState('fig:analysis');
  const [savingToPaper, setSavingToPaper] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState<{ paperId: string; label: string; latex?: string; path?: string } | null>(null);

  useEffect(() => {
    projectIdRef.current = projectId;
    loadRunAbortRef.current?.abort();
    loadRunSeqRef.current += 1;
    statAbortRef.current?.abort();
    statSeqRef.current += 1;
    fitAbortRef.current?.abort();
    fitSeqRef.current += 1;
    figAbortRef.current?.abort();
    figSeqRef.current += 1;
    exportPngAbortRef.current?.abort();
    exportPngSeqRef.current += 1;
    savePaperAbortRef.current?.abort();
    savePaperSeqRef.current += 1;
    setLastAnalysisRunId(null);
    setSelectedRunId('');
    setStatResult(null);
    setAdvResult(null);
    setLastAdvRequest(null);
    setLastStatRequest(null);
    setLastStatParsed(null);
    setStatError(null);
    setStatLoading(false);
    setFitResult(null);
    setLastFitInput(null);
    setFitError(null);
    setFitLoading(false);
    setFigResult(null);
    setFigError(null);
    setFigLoading(false);
    setFigExportingPng(false);
    setSavingToPaper(false);
    setSaveSuccess(null);
    setSavedRuns([]);
    setSavedRunsAvailable(false);
    setTargetPaperId('');
    return () => {
      statAbortRef.current?.abort();
      statSeqRef.current += 1;
      loadRunAbortRef.current?.abort();
      loadRunSeqRef.current += 1;
      fitAbortRef.current?.abort();
      fitSeqRef.current += 1;
      figAbortRef.current?.abort();
      figSeqRef.current += 1;
      exportPngAbortRef.current?.abort();
      exportPngSeqRef.current += 1;
      savePaperAbortRef.current?.abort();
      savePaperSeqRef.current += 1;
    };
  }, [projectId]);

  useEffect(() => {
    if (papers.length === 0) {
      if (targetPaperId) setTargetPaperId('');
      return;
    }
    if (!targetPaperId || !papers.some((p) => p.id === targetPaperId)) {
      setTargetPaperId(papers[0].id);
    }
  }, [papers, targetPaperId]);

  const assembleFigureSpec = useCallback(
    (override?: Partial<PubFigureSpec>): PubFigureSpec => {
      const parsedData = JSON.parse(figDataJson) as Record<string, unknown>;
      const dataCopy = { ...parsedData };
      if ((override?.figure_type ?? figType) === 'group_comparison' && !override?.data) {
        dataCopy.error = figErrorBar;
      }
      return {
        figure_type: override?.figure_type ?? figType,
        preset: override?.preset ?? figPreset,
        palette: override?.palette ?? figPalette,
        x_label: (override?.x_label ?? figXLabel).trim() || undefined,
        y_label: (override?.y_label ?? figYLabel).trim() || undefined,
        title: (override?.title ?? figTitle).trim() || undefined,
        show_title: override?.show_title ?? figShowTitle,
        data: override?.data ?? dataCopy,
      };
    },
    [figDataJson, figType, figPreset, figPalette, figXLabel, figYLabel, figTitle, figShowTitle, figErrorBar],
  );

  const renderFigureSpec = useCallback(
    async (specOverride?: PubFigureSpec) => {
      setFigError(null);
      setSaveSuccess(null);
      let spec: PubFigureSpec;
      try {
        spec = specOverride ?? assembleFigureSpec();
      } catch (err) {
        setFigError(`规格 JSON 解析失败：${err instanceof Error ? err.message : String(err)}`);
        return;
      }

      figAbortRef.current?.abort();
      const controller = new AbortController();
      figAbortRef.current = controller;
      const seq = ++figSeqRef.current;
      const reqProjectId = projectId;
      setFigLoading(true);
      try {
        const resp = await postJson<PubFigureRenderResult & { result?: PubFigureRenderResult }>(
          '/api/figures/render',
          {
            project_id: reqProjectId,
            spec,
          },
          controller.signal,
        );
        if (controller.signal.aborted || figSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
          return;
        }
        const unwrapped = (resp && typeof resp === 'object' && resp.result ? resp.result : resp) as PubFigureRenderResult;
        if (unwrapped.ok === false) {
          throw new Error(unwrapped.error || '图表渲染失败');
        }
        setFigResult(unwrapped);
      } catch (err) {
        if (controller.signal.aborted || figSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
          return;
        }
        setFigError(`渲染失败：${err instanceof Error ? err.message : String(err)}`);
      } finally {
        if (!controller.signal.aborted && figSeqRef.current === seq && projectIdRef.current === reqProjectId) {
          setFigLoading(false);
        }
      }
    },
    [assembleFigureSpec, projectId],
  );

  const loadDemoSpec = useCallback(
    (type: FigureType, autoRender = false) => {
      const nextPreset: JournalPresetId =
        type === 'multi_panel' && figPreset === 'science_single' ? 'nature_double' : figPreset;
      const spec = buildDemoFigureSpec(type, nextPreset, figPalette);
      setFigType(type);
      setFigPreset(nextPreset);
      setFigXLabel(spec.x_label ?? '');
      setFigYLabel(spec.y_label ?? '');
      setFigDataJson(JSON.stringify(spec.data, null, 2));
      setFigSourceLabel('内置示例规格');
      setFigError(null);
      setSaveSuccess(null);
      if (autoRender) {
        void renderFigureSpec(spec);
      }
    },
    [figPreset, figPalette, renderFigureSpec],
  );

  const isContingencyTest =
    testType === 'chi2_independence' ||
    testType === 'fisher_exact_2x2' ||
    statResult?.test === 'chi2_independence' ||
    statResult?.test === 'fisher_exact_2x2';

  const handleLoadSavedRun = useCallback(
    async (runId: string) => {
      loadRunAbortRef.current?.abort();
      setSelectedRunId(runId);
      if (!runId) {
        loadRunSeqRef.current += 1;
        return;
      }
      const controller = new AbortController();
      loadRunAbortRef.current = controller;
      const seq = ++loadRunSeqRef.current;
      const targetProjectId = projectId;
      const local = savedRuns.find((r) => r.id === runId) || null;
      const fetched = await getAnalysisRun(targetProjectId, runId, { signal: controller.signal });
      if (controller.signal.aborted || loadRunSeqRef.current !== seq) return;
      const record = fetched.run || local;
      if (!record) {
        onNotify?.('未找到对应的已保存分析记录');
        return;
      }
      if (record.dataset_label) setDatasetLabel(record.dataset_label);
      setLastAnalysisRunId(record.id);

      const inputData = record.data || record.inputs || {};
      const opts = record.options || {};
      const rawGroupNames = Array.isArray(opts.group_names)
        ? opts.group_names.map((n) => String(n || '').trim())
        : Array.isArray(inputData.group_names)
          ? inputData.group_names.map((n) => String(n || '').trim())
          : [];
      const resultObj = record.result ? { ...record.result } : null;
      if (resultObj && record.reproduce_python && !resultObj.reproduce_python) {
        resultObj.reproduce_python = record.reproduce_python;
      }

      const rawAdvMethod = String(
        record.test_type || record.model_type || record.method || resultObj?.method || resultObj?.test || '',
      )
        .trim()
        .toLowerCase();
      if (isAdvancedStatMethod(rawAdvMethod)) {
        setTestType(rawAdvMethod);
        setStatResult(null);
        setStatError(null);
        if (typeof opts.alpha === 'number') setAdvAlpha(String(opts.alpha));

        if (rawAdvMethod === 'dunnett') {
          setDunnettControlLabel(String(opts.control_label || inputData.control_label || 'Control'));
          if (Array.isArray(inputData.control)) {
            setDunnettControlInput(inputData.control.map(Number).join(', '));
          }
          const tLabels = Array.isArray(opts.treatment_labels)
            ? opts.treatment_labels.map(String)
            : Array.isArray(inputData.treatment_labels)
              ? inputData.treatment_labels.map(String)
              : [];
          if (Array.isArray(inputData.treatments)) {
            setDunnettTreatments(
              (inputData.treatments as unknown[]).map((arr, idx) => ({
                label: tLabels[idx] || `Treatment_${idx + 1}`,
                values: Array.isArray(arr) ? arr.map(Number).join(', ') : '',
              })),
            );
          } else if (inputData.treatments && typeof inputData.treatments === 'object') {
            setDunnettTreatments(
              Object.entries(inputData.treatments as Record<string, unknown[]>).map(([k, arr]) => ({
                label: k,
                values: Array.isArray(arr) ? arr.map(Number).join(', ') : '',
              })),
            );
          }
          if (opts.alternative === 'two-sided' || opts.alternative === 'greater' || opts.alternative === 'less') {
            setDunnettAlternative(opts.alternative);
          }
        } else if (rawAdvMethod === 'correlation_matrix') {
          const mat = (inputData.matrix || inputData.data || inputData.columns) as unknown;
          if (Array.isArray(mat)) {
            setCorrMatrixInput(mat.map((row) => (Array.isArray(row) ? row.join(', ') : String(row))).join('\n'));
          }
          const fNames = opts.feature_names || inputData.feature_names;
          setCorrFeatureNamesInput(Array.isArray(fNames) ? fNames.map(String).join(', ') : '');
          if (opts.method === 'pearson' || opts.method === 'spearman') setCorrMethod(opts.method);
          if (opts.adjust_method === 'bh_fdr' || opts.adjust_method === 'holm' || opts.adjust_method === 'bonferroni') {
            setCorrAdjustMethod(opts.adjust_method);
          }
        } else if (rawAdvMethod === 'pca') {
          const mat = (inputData.matrix || inputData.data || inputData.X) as unknown;
          if (Array.isArray(mat)) {
            setPcaMatrixInput(mat.map((row) => (Array.isArray(row) ? row.join(', ') : String(row))).join('\n'));
          }
          const fNames = opts.feature_names || inputData.feature_names;
          const sLabels = opts.sample_labels || inputData.sample_labels;
          const grps = opts.groups || inputData.groups;
          setPcaFeatureNamesInput(Array.isArray(fNames) ? fNames.map(String).join(', ') : '');
          setPcaSampleLabelsInput(Array.isArray(sLabels) ? sLabels.map(String).join(', ') : '');
          setPcaGroupsInput(Array.isArray(grps) ? grps.map(String).join(', ') : '');
          setPcaCenter(opts.center !== false);
          setPcaScale(opts.scale !== false);
          setPcaNComponents(opts.n_components != null ? String(opts.n_components) : '');
        } else if (rawAdvMethod === 'survival_km') {
          if (Array.isArray(inputData.times)) setKmTimesInput(inputData.times.map(Number).join(', '));
          if (Array.isArray(inputData.events)) setKmEventsInput(inputData.events.map(Number).join(', '));
          const grps = inputData.groups || opts.groups;
          setKmGroupsInput(Array.isArray(grps) ? grps.map(String).join(', ') : '');
        } else if (rawAdvMethod === 'dose_response_4pl') {
          const xs = Array.isArray(inputData.x) ? inputData.x.map(Number) : [];
          const ys = Array.isArray(inputData.y) ? inputData.y.map(Number) : [];
          if (xs.length > 0 && xs.length === ys.length) {
            setFourPlXyInput(xs.map((xv, i) => `${xv}\t${ys[i]}`).join('\n'));
          }
          if (opts.max_iter != null) setFourPlMaxIter(String(opts.max_iter));
        }

        setLastAdvRequest({
          method: rawAdvMethod,
          data: inputData as Record<string, unknown>,
          options: opts as Record<string, unknown>,
        });
        if (resultObj) setAdvResult(resultObj as unknown as AdvancedStatsResult);
        setActiveTab('stats');
        onNotify?.(`已载入高级统计记录：${record.dataset_label || rawAdvMethod}`);
        return;
      }

      if (record.kind === 'curve_fit' || record.model_type) {
        const modelKey = (record.model_type || record.method || 'pseudo_first_order') as FitModelType;
        setFitModel(modelKey);
        const xs = Array.isArray(inputData.x) ? inputData.x.map(Number) : [];
        const ys = Array.isArray(inputData.y) ? inputData.y.map(Number) : [];
        if (xs.length > 0 && xs.length === ys.length) {
          setFitXyInput(xs.map((xv, i) => `${xv}\t${ys[i]}`).join('\n'));
          setLastFitInput({ model: modelKey, x: xs, y: ys, spectrumKind });
        }
        if (resultObj) setFitResult(resultObj as unknown as FitModelResult);
        setActiveTab('fit');
        onNotify?.(`已载入拟合记录：${record.dataset_label || modelKey}`);
        return;
      }

      // Restore stats test record
      const rawTest = String(record.test_type || record.method || resultObj?.test || '');
      const matchedOpt = STAT_TEST_OPTIONS.find(
        (o) => o.value === rawTest || o.apiTestType === rawTest,
      );
      const nextTest = matchedOpt?.value || testType;
      setTestType(nextTest);

      const nextParsed: {
        testType: StatTestType;
        groups?: Array<{ label: string; values: number[] }>;
        mu?: number;
        x?: number[];
        y?: number[];
        olsX?: number[][];
        featureNames?: string[];
      } = { testType: nextTest };

      if (Array.isArray(inputData.a)) {
        const aVals = inputData.a.map(Number).filter(Number.isFinite);
        setGroupAInput(aVals.join(', '));
        if (Array.isArray(inputData.b)) {
          const bVals = inputData.b.map(Number).filter(Number.isFinite);
          setGroupBInput(bVals.join(', '));
          const isPaired = nextTest === 'ttest_paired' || nextTest === 'wilcoxon_signed_rank';
          const defaultLabelA = isPaired ? 'Before' : 'Group A';
          const defaultLabelB = isPaired ? 'After' : 'Group B';
          const labelA = rawGroupNames[0] || defaultLabelA;
          const labelB = rawGroupNames[1] || defaultLabelB;
          setGroupALabel(labelA);
          setGroupBLabel(labelB);
          nextParsed.groups = [
            { label: labelA, values: aVals },
            { label: labelB, values: bVals },
          ];
        } else {
          const mu = typeof inputData.mu === 'number' ? inputData.mu : typeof opts.mu === 'number' ? opts.mu : Number(oneSampleMu);
          if (Number.isFinite(mu)) {
            setOneSampleMu(String(mu));
            nextParsed.mu = mu;
          }
          const labelA = rawGroupNames[0] || 'Sample';
          setGroupALabel(labelA);
          setGroupBLabel('Group B');
          nextParsed.groups = [{ label: labelA, values: aVals }];
        }
      } else if (Array.isArray(inputData.groups)) {
        const rawGroups = inputData.groups as unknown[];
        const built = rawGroups.map((g, idx) => {
          const vals = Array.isArray(g) ? g.map(Number).filter(Number.isFinite) : [];
          return { label: rawGroupNames[idx] || `G${idx + 1}`, values: vals };
        });
        setMultiGroups(built.map((g) => ({ label: g.label, values: g.values.join(', ') })));
        nextParsed.groups = built;
      } else if (Array.isArray(inputData.X) && Array.isArray(inputData.y)) {
        const mat = (inputData.X as unknown[]).map((row) =>
          Array.isArray(row) ? row.map(Number) : [Number(row)],
        );
        const yVals = (inputData.y as unknown[]).map(Number);
        setOlsXInput(mat.map((row) => row.join(', ')).join('\n'));
        setOlsYInput(yVals.join(', '));
        if (Array.isArray(opts.feature_names)) {
          const names = opts.feature_names.map(String);
          setOlsFeaturesInput(names.join(', '));
          nextParsed.featureNames = names;
        }
        nextParsed.olsX = mat;
        nextParsed.x = mat.map((row) => row[0]);
        nextParsed.y = yVals;
      } else if (Array.isArray(inputData.x) && Array.isArray(inputData.y)) {
        const xs = inputData.x.map(Number);
        const ys = inputData.y.map(Number);
        setGroupALabel(rawGroupNames[0] || 'X');
        setGroupBLabel(rawGroupNames[1] || 'Y');
        setGroupAInput(xs.join(', '));
        setGroupBInput(ys.join(', '));
        nextParsed.x = xs;
        nextParsed.y = ys;
      } else if (Array.isArray(inputData.observed) || Array.isArray(inputData.table)) {
        const mat = ((inputData.observed || inputData.table) as unknown[][])
          .map((row) => row.join(', '))
          .join('\n');
        setContingencyInput(mat);
      }

      if (resultObj) setStatResult(resultObj as unknown as StatTestResult);
      setAdvResult(null);
      setLastAdvRequest(null);
      setLastStatParsed(nextParsed);
      setLastStatRequest({
        testType: rawTest || nextTest,
        data: inputData as Record<string, unknown>,
        options: opts as Record<string, unknown>,
      });
      setActiveTab('stats');
      onNotify?.(`已载入统计记录：${record.dataset_label || matchedOpt?.label || rawTest}`);
    },
    [savedRuns, projectId, onNotify, spectrumKind, testType, oneSampleMu],
  );

  const sendAdvToFigure = useCallback(() => {
    if (!advResult) return;
    setStatError(null);
    const rec = advResult.figure_hint?.recommended_spec;
    if (!rec || !rec.data) {
      setStatError(
        advResult.figure_hint?.note_zh ||
          '当前分析结果暂不满足无损出图条件，已拒绝使用示例数据替代。',
      );
      return;
    }
    const figTypeCandidate = (
      ['group_comparison', 'scatter_fit', 'spectrum_deconv', 'kinetics_isotherm', 'nyquist_eis', 'multi_panel'].includes(
        rec.figure_type,
      )
        ? rec.figure_type
        : 'scatter_fit'
    ) as FigureType;
    const spec: PubFigureSpec = {
      figure_type: figTypeCandidate,
      preset: figPreset,
      palette: figPalette,
      x_label: rec.x_label,
      y_label: rec.y_label,
      title: rec.title,
      show_title: Boolean(rec.title),
      data: rec.data,
    };
    setFigType(spec.figure_type);
    setFigXLabel(spec.x_label ?? '');
    setFigYLabel(spec.y_label ?? '');
    setFigTitle(spec.title ?? '');
    setFigShowTitle(Boolean(spec.show_title));
    setFigDataJson(JSON.stringify(spec.data, null, 2));
    setFigSourceLabel(`来自高级统计（${advResult.method}）`);
    setActiveTab('figure');
    void renderFigureSpec(spec);
  }, [advResult, figPreset, figPalette, renderFigureSpec]);

  const handleExportCurrentStatReproZip = useCallback(async () => {
    if (exportingZipKey) return;
    if (advResult) {
      setExportingZipKey('current-adv');
      setStatError(null);
      try {
        const res = await downloadReproBundle({
          method: advResult.method,
          kind: advResult.method === 'dose_response_4pl' ? 'curve_fit' : 'stats_test',
          data: lastAdvRequest?.data ?? null,
          options: lastAdvRequest?.options ?? null,
          result: advResult as unknown as Record<string, unknown>,
          run_id: advResult.analysis_run_id || lastAnalysisRunId || '',
          dataset_label: datasetLabel.trim(),
        });
        if (!res.ok) {
          setStatError(res.error || '可复现数据包导出失败。');
        } else {
          onNotify?.(`已导出可复现数据包：${res.filename}`);
        }
      } finally {
        setExportingZipKey(null);
      }
      return;
    }

    if (statResult) {
      setExportingZipKey('current-stat');
      setStatError(null);
      try {
        const effMethod = String(statResult.test || lastStatRequest?.testType || testType);
        const res = await downloadReproBundle({
          method: effMethod,
          kind: 'stats_test',
          data: lastStatRequest?.data ?? null,
          options: lastStatRequest?.options ?? null,
          result: statResult as unknown as Record<string, unknown>,
          run_id: statResult.analysis_run_id || statResult.run_id || lastAnalysisRunId || '',
          dataset_label: datasetLabel.trim(),
        });
        if (!res.ok) {
          setStatError(res.error || '可复现数据包导出失败。');
        } else {
          onNotify?.(`已导出可复现数据包：${res.filename}`);
        }
      } finally {
        setExportingZipKey(null);
      }
    }
  }, [
    exportingZipKey,
    advResult,
    lastAdvRequest,
    statResult,
    lastStatRequest,
    testType,
    lastAnalysisRunId,
    datasetLabel,
    onNotify,
  ]);

  const handleExportCurrentFitReproZip = useCallback(async () => {
    if (!fitResult || exportingZipKey) return;
    setExportingZipKey('current-fit');
    setFitError(null);
    try {
      const effMethod = String(fitResult.model || lastFitInput?.model || fitModel);
      const res = await downloadReproBundle({
        method: effMethod,
        kind: 'curve_fit',
        data: lastFitInput ? { x: lastFitInput.x, y: lastFitInput.y } : null,
        options: null,
        result: fitResult as unknown as Record<string, unknown>,
        run_id: fitResult.analysis_run_id || fitResult.run_id || lastAnalysisRunId || '',
        dataset_label: datasetLabel.trim(),
      });
      if (!res.ok) {
        setFitError(res.error || '可复现数据包导出失败。');
      } else {
        onNotify?.(`已导出可复现数据包：${res.filename}`);
      }
    } finally {
      setExportingZipKey(null);
    }
  }, [exportingZipKey, fitResult, lastFitInput, fitModel, lastAnalysisRunId, datasetLabel, onNotify]);

  const handleExportSavedRunZip = useCallback(
    async (run: AnalysisRunRecord) => {
      if (!run.id || exportingZipKey) return;
      setExportingZipKey(run.id);
      try {
        const res = await downloadSavedRunReproBundle(projectId, run.id, {
          fallbackMethod: run.test_type || run.model_type || run.kind,
        });
        if (!res.ok) {
          const msg = res.error || '可复现数据包导出失败。';
          setStatError(msg);
          onNotify?.(msg);
        } else {
          onNotify?.(`已导出历史分析复现包：${res.filename}`);
        }
      } finally {
        setExportingZipKey(null);
      }
    },
    [exportingZipKey, projectId, onNotify],
  );

  // Seamless cross-tab handoff: Statistics -> Figure Studio (STRICTLY NO demo fallback!)
  const sendStatToFigure = useCallback(() => {
    if (!statResult || !lastStatParsed) return;
    setStatError(null);

    if (
      lastStatParsed.testType === 'chi2_independence' ||
      lastStatParsed.testType === 'fisher_exact_2x2' ||
      statResult.test === 'chi2_independence' ||
      statResult.test === 'fisher_exact_2x2'
    ) {
      setStatError('当前检验类型（列联表）暂不支持自动转图，避免失真。');
      return;
    }

    let spec: PubFigureSpec;

    if (lastStatParsed.testType === 'ttest_one_sample' && lastStatParsed.groups && lastStatParsed.groups.length === 1) {
      const grp = lastStatParsed.groups[0];
      const mu =
        typeof lastStatParsed.mu === 'number' && Number.isFinite(lastStatParsed.mu)
          ? lastStatParsed.mu
          : Number(oneSampleMu);
      if (!grp.values.length || !Number.isFinite(mu)) {
        setStatError('单样本数据或参考均值 μ₀ 缺失，无法生成真实样本图。');
        return;
      }
      const xs = grp.values.map((_, i) => i + 1);
      const fitX = xs.length > 1 ? [1, xs.length] : [0.5, 1.5];
      spec = {
        figure_type: 'scatter_fit',
        preset: figPreset,
        palette: figPalette,
        x_label: `${grp.label} (Sample Index, n = ${grp.values.length})`,
        y_label: 'Observed value',
        title: `One-sample t-test vs μ₀ = ${mu}`,
        show_title: true,
        data: {
          x: xs,
          y: grp.values,
          fit_x: fitX,
          fit_y: [mu, mu],
          params: { mu0: mu },
          annotation: `ref μ₀ = ${formatNum(mu, 4)}, p = ${formatP(statResult.p)}`,
        },
      };
    } else if (lastStatParsed.groups && lastStatParsed.groups.length >= 2) {
      const pVal =
        statResult.test === 'independent_samples'
          ? (String(statResult.recommended).toLowerCase() === 'student' ? statResult.student?.p : statResult.welch?.p)
          : statResult.p;
      const annotations: Array<{ pair: [number, number]; p: number }> = [];
      if (lastStatParsed.groups.length === 2 && typeof pVal === 'number' && Number.isFinite(pVal)) {
        annotations.push({ pair: [0, 1], p: pVal });
      } else if (Array.isArray(statResult.posthoc_tukey) && statResult.posthoc_tukey.length > 0) {
        const sigs = statResult.posthoc_tukey
          .filter((row) => Number.isFinite(row.p))
          .slice(0, 3)
          .map((row) => ({ pair: row.pair, p: row.p }));
        annotations.push(...sigs);
      }
      spec = {
        figure_type: 'group_comparison',
        preset: figPreset,
        palette: figPalette,
        x_label: 'Group',
        y_label: 'Measured value',
        data: {
          groups: lastStatParsed.groups,
          error: figErrorBar,
          stat_annotations: annotations,
        },
      };
    } else if (
      (lastStatParsed.testType === 'ols_regression' || statResult.test === 'ols') &&
      lastStatParsed.olsX &&
      lastStatParsed.y &&
      lastStatParsed.olsX.length === lastStatParsed.y.length &&
      lastStatParsed.y.length >= 3 &&
      (lastStatParsed.olsX[0]?.length ?? 0) > 1
    ) {
      // Multivariate OLS: plot Observed y vs Predicted ŷ with y=x identity reference line and REAL R²
      const obsY = lastStatParsed.y;
      let predY: number[] | null = null;
      if (Array.isArray(statResult.residuals) && statResult.residuals.length === obsY.length) {
        predY = obsY.map((val, i) => val - statResult.residuals![i]);
      } else if (Array.isArray(statResult.coefficients) && lastStatParsed.olsX) {
        const coefs = statResult.coefficients;
        const hasIntercept = coefs.length === (lastStatParsed.olsX[0]?.length ?? 0) + 1;
        predY = lastStatParsed.olsX.map((row) => {
          let sum = hasIntercept ? coefs[0].coef : 0;
          const offset = hasIntercept ? 1 : 0;
          for (let j = 0; j < row.length; j++) {
            sum += row[j] * (coefs[j + offset]?.coef ?? 0);
          }
          return sum;
        });
      }
      if (!predY || predY.some((v) => !Number.isFinite(v))) {
        setStatError('多元回归结果缺少预测值与残差，无法绘制实测 vs 预测图。');
        return;
      }
      const combined = [...obsY, ...predY];
      const lo = Math.min(...combined);
      const hi = Math.max(...combined);
      spec = {
        figure_type: 'scatter_fit',
        preset: figPreset,
        palette: figPalette,
        x_label: 'Observed y',
        y_label: 'Predicted ŷ (Multivariate OLS)',
        data: {
          x: obsY,
          y: predY,
          fit_x: [lo, hi],
          fit_y: [lo, hi],
          r2: typeof statResult.r2 === 'number' ? statResult.r2 : undefined,
          params: { slope: 1, intercept: 0 },
          annotation: `y = x ref (${lastStatParsed.olsX[0].length} features)`,
        },
      };
    } else if (lastStatParsed.x && lastStatParsed.y && lastStatParsed.x.length >= 3) {
      const xs = lastStatParsed.x;
      const ys = lastStatParsed.y;
      const xMean = xs.reduce((a, b) => a + b, 0) / xs.length;
      const yMean = ys.reduce((a, b) => a + b, 0) / ys.length;
      let num = 0;
      let den = 0;
      for (let i = 0; i < xs.length; i++) {
        num += (xs[i] - xMean) * (ys[i] - yMean);
        den += (xs[i] - xMean) * (xs[i] - xMean);
      }
      const slope = den > 0 ? num / den : 0;
      const intercept = yMean - slope * xMean;
      const minX = Math.min(...xs);
      const maxX = Math.max(...xs);
      const fitX = Array.from({ length: 41 }, (_, i) => minX + ((maxX - minX) * i) / 40);
      const fitY = fitX.map((v) => intercept + slope * v);
      const r2Val =
        statResult.r2 ?? (typeof statResult.r === 'number' ? statResult.r * statResult.r : undefined);
      spec = {
        figure_type: 'scatter_fit',
        preset: figPreset,
        palette: figPalette,
        x_label:
          lastStatParsed.testType === 'ols_regression'
            ? lastStatParsed.featureNames?.[0] || 'X1'
            : groupALabel || 'X',
        y_label: lastStatParsed.testType === 'ols_regression' ? 'y' : groupBLabel || 'Y',
        data: {
          x: xs,
          y: ys,
          fit_x: fitX,
          fit_y: fitY,
          r2: r2Val,
          params: typeof statResult.r === 'number' ? { r: statResult.r } : typeof statResult.rho === 'number' ? { rho: statResult.rho } : { slope },
        },
      };
    } else {
      setStatError('当前检验结果缺少可用于无损绘图的真实数据，已阻止使用示例数据替代。');
      return;
    }

    setFigType(spec.figure_type);
    setFigXLabel(spec.x_label ?? '');
    setFigYLabel(spec.y_label ?? '');
    setFigDataJson(JSON.stringify(spec.data, null, 2));
    setFigSourceLabel(`来自假设检验（${statResult.test || testType}）`);
    setActiveTab('figure');
    void renderFigureSpec(spec);
  }, [statResult, lastStatParsed, oneSampleMu, figPreset, figPalette, figErrorBar, groupALabel, groupBLabel, testType, renderFigureSpec]);

  // Seamless cross-tab handoff: Fitting -> Figure Studio
  const sendFitToFigure = useCallback(() => {
    if (!fitResult || !lastFitInput) return;
    const modelMeta = FIT_MODEL_OPTIONS.find((m) => m.value === lastFitInput.model);
    let spec: PubFigureSpec;

    if (lastFitInput.model === 'spectrum_deconvolution') {
      const nextPreset: JournalPresetId = figPreset === 'science_single' ? 'nature_double' : figPreset;
      spec = {
        figure_type: 'spectrum_deconv',
        preset: nextPreset,
        palette: figPalette,
        x_label:
          lastFitInput.spectrumKind === 'xrd'
            ? '2θ (°)'
            : lastFitInput.spectrumKind === 'ftir' || lastFitInput.spectrumKind === 'raman'
              ? 'Wavenumber (cm⁻¹)'
              : 'Binding Energy (eV)',
        y_label: 'Intensity (a.u.)',
        data: {
          x: lastFitInput.x,
          y: lastFitInput.y,
          baseline: fitResult.baseline,
          envelope: fitResult.envelope,
          components: fitResult.components,
          peaks: (fitResult.peaks || []).map((pk) => ({ center: pk.center })),
        },
      };
      setFigPreset(nextPreset);
    } else if (lastFitInput.model === 'eis_nyquist') {
      spec = {
        figure_type: 'nyquist_eis',
        preset: figPreset,
        palette: figPalette,
        x_label: "Z' (Ω)",
        y_label: "-Z'' (Ω)",
        data: {
          "Z'": lastFitInput.x,
          "-Z''": lastFitInput.y,
          fit_x: fitResult.x_fit,
          fit_y: fitResult.y_fit,
          Rs: fitResult.Rs,
          Rct: fitResult.Rct,
          r2: fitResult.r2,
          rmse: fitResult.rmse,
        },
      };
    } else {
      spec = {
        figure_type: 'scatter_fit',
        preset: figPreset,
        palette: figPalette,
        x_label: modelMeta?.xLabel ?? 'X',
        y_label: modelMeta?.yLabel ?? 'Y',
        data: {
          x: lastFitInput.x,
          y: lastFitInput.y,
          fit_x: fitResult.x_fit,
          fit_y: fitResult.y_fit,
          ci_lo: fitResult.ci_lo,
          ci_hi: fitResult.ci_hi,
          params: fitResult.params,
          r2: fitResult.r2,
          rmse: fitResult.rmse,
        },
      };
    }

    setFigType(spec.figure_type);
    setFigXLabel(spec.x_label ?? '');
    setFigYLabel(spec.y_label ?? '');
    setFigDataJson(JSON.stringify(spec.data, null, 2));
    setFigSourceLabel(`来自模型拟合（${modelMeta?.shortLabel ?? lastFitInput.model}）`);
    setActiveTab('figure');
    void renderFigureSpec(spec);
  }, [fitResult, lastFitInput, figPreset, figPalette, renderFigureSpec]);

  const sanitizedSvg = useMemo(() => {
    const raw = figResult?.svg || figResult?.svg_text || '';
    if (!raw) return '';
    return sanitizeSvgMarkup(raw);
  }, [figResult]);

  const handleDownloadSvg = useCallback(() => {
    if (!sanitizedSvg) return;
    downloadBlob(new Blob([sanitizedSvg], { type: 'image/svg+xml;charset=utf-8' }), `probelab-${figType}-${figPreset}.svg`);
  }, [sanitizedSvg, figType, figPreset]);

  const handleExportPng = useCallback(async () => {
    setFigError(null);
    let spec: PubFigureSpec;
    try {
      spec = assembleFigureSpec();
    } catch (err) {
      setFigError(`规格 JSON 解析失败：${err instanceof Error ? err.message : String(err)}`);
      return;
    }

    exportPngAbortRef.current?.abort();
    const controller = new AbortController();
    exportPngAbortRef.current = controller;
    const seq = ++exportPngSeqRef.current;
    const reqProjectId = projectId;
    setFigExportingPng(true);
    try {
      const resp = await fetch('/api/figures/export-png', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: reqProjectId, spec, dpi: 300 }),
        signal: controller.signal,
      });
      if (controller.signal.aborted || exportPngSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
        return;
      }
      if (!resp.ok) {
        const errText = await resp.text();
        if (controller.signal.aborted || exportPngSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
          return;
        }
        let detail = `HTTP ${resp.status}`;
        try {
          const parsed = JSON.parse(errText) as { detail?: string; error?: string };
          detail = parsed.detail || parsed.error || detail;
        } catch {
          if (errText) detail = errText.slice(0, 220);
        }
        throw new Error(detail);
      }
      const contentType = resp.headers.get('content-type') || '';
      if (contentType.includes('image/png') || contentType.includes('octet-stream')) {
        const blob = await resp.blob();
        if (controller.signal.aborted || exportPngSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
          return;
        }
        downloadBlob(blob, `probelab-${figType}-${figPreset}-300dpi.png`);
      } else {
        const json = (await resp.json()) as { png_base64?: string; data_url?: string };
        if (controller.signal.aborted || exportPngSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
          return;
        }
        const b64 = json.png_base64 || (json.data_url ? json.data_url.split(',')[1] : '');
        if (!b64) throw new Error('未返回 PNG 图像数据');
        downloadBlob(base64ToBlob(b64, 'image/png'), `probelab-${figType}-${figPreset}-300dpi.png`);
      }
    } catch (err) {
      if (controller.signal.aborted || exportPngSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
        return;
      }
      if (figResult?.png_base64) {
        setFigError(`300 DPI 导出接口异常（${err instanceof Error ? err.message : String(err)}），可点击右侧按钮保存当前预览 PNG。`);
      } else {
        setFigError(`导出 300 DPI PNG 失败：${err instanceof Error ? err.message : String(err)}`);
      }
    } finally {
      if (!controller.signal.aborted && exportPngSeqRef.current === seq && projectIdRef.current === reqProjectId) {
        setFigExportingPng(false);
      }
    }
  }, [assembleFigureSpec, projectId, figType, figPreset, figResult]);

  const handleSaveToPaper = useCallback(async () => {
    if (!targetPaperId) {
      setFigError('请先选择目标论文草稿');
      return;
    }
    setFigError(null);
    setSaveSuccess(null);
    let spec: PubFigureSpec;
    try {
      spec = assembleFigureSpec();
    } catch (err) {
      setFigError(`规格 JSON 解析失败：${err instanceof Error ? err.message : String(err)}`);
      return;
    }

    const label = paperFigureLabel.trim() || `fig:${figType}`;
    savePaperAbortRef.current?.abort();
    const controller = new AbortController();
    savePaperAbortRef.current = controller;
    const seq = ++savePaperSeqRef.current;
    const reqProjectId = projectId;
    const reqPaperId = targetPaperId;
    setSavingToPaper(true);
    try {
      const resp = await postJson<SaveToPaperResult>(
        '/api/figures/save-to-paper',
        {
          project_id: reqProjectId,
          paper_id: reqPaperId,
          spec,
          label,
          ...(lastAnalysisRunId ? { analysis_run_id: lastAnalysisRunId } : {}),
          ...(datasetLabel.trim() ? { dataset_label: datasetLabel.trim() } : {}),
        },
        controller.signal,
      );
      if (controller.signal.aborted || savePaperSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
        return;
      }
      if (resp.ok === false) {
        throw new Error(resp.error || '写入论文工坊失败');
      }
      const savedLabel = resp.label || label;
      setSaveSuccess({
        paperId: resp.paper_id || reqPaperId,
        label: savedLabel,
        latex: resp.latex_snippet,
        path: resp.file_path,
      });
      onSavedToPaper?.(resp.paper_id || reqPaperId, savedLabel);
    } catch (err) {
      if (controller.signal.aborted || savePaperSeqRef.current !== seq || projectIdRef.current !== reqProjectId) {
        return;
      }
      setFigError(`插入论文工坊失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      if (!controller.signal.aborted && savePaperSeqRef.current === seq && projectIdRef.current === reqProjectId) {
        setSavingToPaper(false);
      }
    }
  }, [targetPaperId, assembleFigureSpec, paperFigureLabel, figType, projectId, onSavedToPaper, lastAnalysisRunId, datasetLabel]);

  const activeStatMeta = STAT_TEST_OPTIONS.find((o) => o.value === testType)!;
  const activeFitMeta = FIT_MODEL_OPTIONS.find((m) => m.value === fitModel)!;

  const activeBooktabsSource = advResult || statResult;
  const statBooktabsSpec = useMemo(() => {
    if (!activeBooktabsSource) return null;
    const methodKey = ('method' in activeBooktabsSource ? activeBooktabsSource.method : undefined) || testType;
    return statResultToBooktabsSpec(
      activeBooktabsSource as unknown as Record<string, any>,
      String(methodKey),
      activeStatMeta.label,
      lastStatParsed?.groups?.map((g) => g.label),
    );
  }, [activeBooktabsSource, testType, activeStatMeta.label, lastStatParsed]);

  const fitBooktabsSpec = useMemo(() => {
    if (!fitResult) return null;
    return fitResultToBooktabsSpec(
      fitResult as unknown as Record<string, any>,
      fitModel,
      activeFitMeta.label,
    );
  }, [fitResult, fitModel, activeFitMeta.label]);
  const activePresetMeta = JOURNAL_PRESETS.find((p) => p.value === figPreset)!;

  return (
    <section
      className={`flex flex-col rounded-xl border overflow-hidden ${className}`}
      style={{
        backgroundColor: 'var(--dl-bg)',
        borderColor: 'var(--dl-border)',
        color: 'var(--dl-text)',
      }}
      aria-label="统计检验、表征拟合与期刊出图工作台"
    >
      {/* Top Instrument Bar */}
      <div
        role="region"
        aria-label="统计分析与期刊出图工作台导航"
        className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b"
        style={{
          backgroundColor: 'var(--dl-sidebar-card)',
          borderColor: 'var(--dl-border)',
        }}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <div
            className="flex h-7 w-7 items-center justify-center rounded-lg border shrink-0"
            style={{
              backgroundColor: 'var(--dl-subtle)',
              borderColor: 'var(--dl-border)',
              color: 'var(--dl-text)',
            }}
          >
            <FlaskConical className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <h2 className="text-[14px] font-semibold leading-tight truncate">
              统计分析与期刊矢量出图工作台
            </h2>
            <p className="text-[12px] leading-tight mt-0.5 truncate" style={{ color: 'var(--dl-text-muted)' }}>
              纯数值精确检验 · 动力学/谱图拟合 · 300 DPI Nature/ACS 矢量出图
            </p>
          </div>
        </div>

        <SegmentedControl<StudioTab>
          value={activeTab}
          onChange={setActiveTab}
          size="sm"
          ariaLabel="选择分析子工作区"
          options={[
            { value: 'stats', label: '假设检验与回归', icon: <BarChart3 className="h-3.5 w-3.5" /> },
            { value: 'fit', label: '动力学与谱图拟合', icon: <Activity className="h-3.5 w-3.5" /> },
            { value: 'figure', label: '期刊矢量出图', icon: <ImageIcon className="h-3.5 w-3.5" /> },
          ]}
        />
      </div>

      {/* Compact Saved Analysis Runs Strip (gracefully degrades when backend endpoint is not yet enabled) */}
      <div
        className="px-4 py-2 border-b flex flex-wrap items-center justify-between gap-2 text-[12px]"
        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-soft)' }}
      >
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <button
            type="button"
            onClick={() => setHistoryOpen((v) => !v)}
            className="dl-interactive inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-medium"
            style={{
              backgroundColor: 'var(--dl-card)',
              borderColor: 'var(--dl-border)',
              color: 'var(--dl-text)',
            }}
          >
            <History className="h-3.5 w-3.5 shrink-0" />
            <span>已保存分析记录</span>
            <Badge variant="neutral" size="sm" mono>
              {savedRuns.length}
            </Badge>
            {historyOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          </button>

          {savedRuns.length > 0 && (
            <select
              aria-label="载入已保存分析记录"
              value={selectedRunId}
              onChange={(e) => void handleLoadSavedRun(e.target.value)}
              className="rounded-md border px-2 py-1 text-[12px] max-w-[260px] outline-none"
              style={{
                backgroundColor: 'var(--dl-card)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            >
              <option value="">快速载入历史记录…</option>
              {savedRuns.map((run) => (
                <option key={run.id} value={run.id}>
                  {(run.dataset_label || run.title || run.test_type || run.model_type || run.id).slice(0, 38)}
                </option>
              ))}
            </select>
          )}

          {lastAnalysisRunId && (
            <span className="font-mono text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
              当前血缘 ID: {lastAnalysisRunId.slice(0, 12)}
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={() => void refreshSavedRuns()}
          disabled={savedRunsLoading}
          className="dl-interactive inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11.5px]"
          style={{
            backgroundColor: 'var(--dl-card)',
            borderColor: 'var(--dl-border)',
            color: 'var(--dl-text-secondary)',
          }}
        >
          <RefreshCw className={`h-3 w-3 ${savedRunsLoading ? 'animate-spin' : ''}`} />
          <span>刷新记录</span>
        </button>
      </div>

      {historyOpen && (
        <div
          className="px-4 py-2.5 border-b space-y-1.5 text-[12px]"
          style={{ backgroundColor: 'var(--dl-bg)', borderColor: 'var(--dl-border-soft)' }}
        >
          {!savedRunsAvailable ? (
            <div style={{ color: 'var(--dl-text-muted)' }}>
              当前后端暂未启用分析记录持久化接口（<span className="font-mono">/api/projects/&#123;pid&#125;/analysis-runs</span>）。
            </div>
          ) : savedRuns.length === 0 ? (
            <div style={{ color: 'var(--dl-text-muted)' }}>
              当前项目暂无已保存的统计/拟合记录；运行检验或拟合后会自动归档。
            </div>
          ) : (
            <div
              className={`grid grid-cols-1 gap-2 max-h-48 overflow-y-auto ${
                savedRuns.length <= 4 ? 'sm:grid-cols-2' : 'md:grid-cols-2 lg:grid-cols-3'
              }`}
            >
              {savedRuns.map((run) => {
                const isExportingRun = exportingZipKey === run.id;
                return (
                  <div
                    key={run.id}
                    data-testid={`saved-run-card-${run.id}`}
                    className="rounded-lg border px-2.5 py-2 flex items-center justify-between gap-2"
                    style={{
                      backgroundColor: selectedRunId === run.id ? 'var(--dl-sel)' : 'var(--dl-card)',
                      borderColor: selectedRunId === run.id ? 'var(--dl-border-strong)' : 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    <button
                      type="button"
                      data-testid={`load-saved-run-${run.id}`}
                      onClick={() => void handleLoadSavedRun(run.id)}
                      className="dl-interactive text-left min-w-0 flex-1 flex items-center justify-between gap-2 cursor-pointer"
                    >
                      <div className="min-w-0">
                        <div className="font-medium truncate">
                          {run.dataset_label || run.title || run.test_type || run.model_type || '分析记录'}
                        </div>
                        <div className="font-mono text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                          {run.test_type || run.model_type || run.kind}
                        </div>
                      </div>
                      <Badge variant="neutral" size="sm">载入</Badge>
                    </button>
                    <button
                      type="button"
                      data-testid={`saved-run-repro-zip-${run.id}`}
                      disabled={Boolean(exportingZipKey)}
                      onClick={() => void handleExportSavedRunZip(run)}
                      title={
                        r9Caps && !r9Caps.r9_repro_bundle
                          ? '当前服务尚未启用可复现打包接口'
                          : '下载 data.csv + reproduce.py + reproduce.R + result.json + manifest.json'
                      }
                      className="dl-interactive inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11.5px] font-medium shrink-0 cursor-pointer disabled:opacity-50"
                      style={{
                        backgroundColor: 'var(--dl-subtle)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text-secondary)',
                      }}
                    >
                      {isExportingRun ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Download className="h-3 w-3" />
                      )}
                      <span>导出可复现包 (.zip)</span>
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Body Content */}
      <div className="p-4">
        {/* ================================================================= */}
        {/* SUB-WORKSPACE 1: Hypothesis Testing & Regression                  */}
        {/* ================================================================= */}
        {activeTab === 'stats' && (
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
            {/* Input Column */}
            <div
              className="xl:col-span-5 rounded-xl border p-3.5 space-y-3"
              style={{
                backgroundColor: 'var(--dl-card)',
                borderColor: 'var(--dl-border)',
              }}
            >
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label
                    htmlFor="sf-test-type"
                    className="block text-[12px] font-medium"
                    style={{ color: 'var(--dl-text-secondary)' }}
                  >
                    统计检验方法
                  </label>
                  <SegmentedControl<'classic' | 'advanced'>
                    size="sm"
                    mode="radiogroup"
                    ariaLabel="选择统计方法分组"
                    value={isAdvancedStatMethod(testType) ? 'advanced' : 'classic'}
                    onChange={(mode) => {
                      setStatError(null);
                      setStatResult(null);
                      setAdvResult(null);
                      if (mode === 'advanced') {
                        if (!isAdvancedStatMethod(testType)) setTestType('dunnett');
                      } else if (isAdvancedStatMethod(testType)) {
                        setTestType('ttest_independent');
                      }
                    }}
                    options={[
                      { value: 'classic', label: '常规检验 (12)' },
                      { value: 'advanced', label: '高级科研统计 (5)' },
                    ]}
                  />
                </div>
                {isAdvancedStatMethod(testType) && (
                  <div className="flex flex-wrap gap-1.5" role="group" aria-label="高级科研统计方法快选">
                    {(
                      [
                        { value: 'dunnett', label: 'Dunnett 事后' },
                        { value: 'correlation_matrix', label: '相关矩阵 + FDR' },
                        { value: 'pca', label: 'PCA 主成分' },
                        { value: 'survival_km', label: 'Kaplan-Meier' },
                        { value: 'dose_response_4pl', label: '4PL / Hill' },
                      ] as const
                    ).map((pill) => {
                      const active = testType === pill.value;
                      return (
                        <button
                          key={pill.value}
                          type="button"
                          data-testid={`adv-stat-pill-${pill.value}`}
                          onClick={() => {
                            setTestType(pill.value);
                            setStatError(null);
                            setStatResult(null);
                            setAdvResult(null);
                          }}
                          className="dl-interactive rounded-md border px-2 py-1 text-[11.5px] font-medium cursor-pointer"
                          style={{
                            backgroundColor: active ? 'var(--dl-accent)' : 'var(--dl-bg)',
                            borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                            color: active ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                          }}
                        >
                          {pill.label}
                        </button>
                      );
                    })}
                  </div>
                )}
                <select
                  id="sf-test-type"
                  value={testType}
                  onChange={(e) => {
                    const next = e.target.value as StatTestType;
                    setTestType(next);
                    setStatError(null);
                    setStatResult(null);
                    setAdvResult(null);
                  }}
                  className="w-full rounded-lg border px-3 py-2 text-[13px] outline-none"
                  style={{
                    backgroundColor: 'var(--dl-bg)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text)',
                  }}
                >
                  {['参数检验', '非参数检验', '列联表', '相关与回归', '高级科研统计'].map((grp) => (
                    <optgroup key={grp} label={grp}>
                      {STAT_TEST_OPTIONS.filter((o) => o.group === grp).map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
                <p className="text-[12px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
                  {activeStatMeta.hint}
                </p>
              </div>

              {/* Round 9 Advanced 5-Method Inputs */}
              {testType === 'dunnett' && (
                <div className="space-y-2.5" data-testid="adv-input-dunnett">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        value={dunnettControlLabel}
                        onChange={(e) => setDunnettControlLabel(e.target.value)}
                        aria-label="对照组名称"
                        placeholder="Control"
                        className="w-36 rounded-md border px-2 py-1 text-[12px] font-medium outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        对照组观测值（≥ 2 个）
                      </span>
                    </div>
                    <textarea
                      rows={2}
                      value={dunnettControlInput}
                      onChange={(e) => setDunnettControlInput(e.target.value)}
                      placeholder="例如: 10.2, 11.1, 10.8, 11.4"
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                        实验组（{dunnettTreatments.length} 组 vs {dunnettControlLabel || 'Control'}）
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setDunnettTreatments((prev) => [
                            ...prev,
                            { label: `Treatment_${prev.length + 1}`, values: '' },
                          ])
                        }
                        className="inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[12px] font-medium cursor-pointer"
                        style={{
                          borderColor: 'var(--dl-border)',
                          backgroundColor: 'var(--dl-bg)',
                          color: 'var(--dl-text-secondary)',
                        }}
                      >
                        <Plus className="h-3 w-3" /> 添加实验组
                      </button>
                    </div>
                    {dunnettTreatments.map((t, idx) => (
                      <div key={idx} className="space-y-1">
                        <div className="flex items-center gap-1.5">
                          <input
                            type="text"
                            value={t.label}
                            onChange={(e) =>
                              setDunnettTreatments((prev) =>
                                prev.map((row, i) => (i === idx ? { ...row, label: e.target.value } : row)),
                              )
                            }
                            aria-label={`实验组 ${idx + 1} 名称`}
                            className="w-36 rounded-md border px-2 py-1 text-[12px] font-medium outline-none"
                            style={{
                              backgroundColor: 'var(--dl-bg)',
                              borderColor: 'var(--dl-border)',
                              color: 'var(--dl-text)',
                            }}
                          />
                          {dunnettTreatments.length > 1 && (
                            <button
                              type="button"
                              aria-label={`删除实验组 ${idx + 1}`}
                              onClick={() =>
                                setDunnettTreatments((prev) => prev.filter((_, i) => i !== idx))
                              }
                              className="rounded-md p-1 cursor-pointer"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                        <input
                          type="text"
                          value={t.values}
                          onChange={(e) =>
                            setDunnettTreatments((prev) =>
                              prev.map((row, i) => (i === idx ? { ...row, values: e.target.value } : row)),
                            )
                          }
                          placeholder="逗号或空格分隔数值（≥ 2 个）"
                          className="w-full rounded-lg border px-3 py-1.5 text-[12.5px] font-mono tabular-nums outline-none"
                          style={{
                            backgroundColor: 'var(--dl-code-surface)',
                            borderColor: 'var(--dl-border)',
                            color: 'var(--dl-text)',
                          }}
                        />
                      </div>
                    ))}
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        备择假设
                      </label>
                      <select
                        value={dunnettAlternative}
                        onChange={(e) =>
                          setDunnettAlternative(e.target.value as 'two-sided' | 'greater' | 'less')
                        }
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        <option value="two-sided">双侧 (two-sided)</option>
                        <option value="greater">单侧大于 (greater)</option>
                        <option value="less">单侧小于 (less)</option>
                      </select>
                    </div>
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        显著性水平 α
                      </label>
                      <input
                        type="text"
                        value={advAlpha}
                        onChange={(e) => setAdvAlpha(e.target.value)}
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] font-mono tabular-nums outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                  </div>
                </div>
              )}

              {testType === 'correlation_matrix' && (
                <div className="space-y-2.5" data-testid="adv-input-correlation-matrix">
                  <div className="space-y-1">
                    <label className="block text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      变量名称（逗号分隔，可选）
                    </label>
                    <input
                      type="text"
                      value={corrFeatureNamesInput}
                      onChange={(e) => setCorrFeatureNamesInput(e.target.value)}
                      placeholder="例如: BET, Loading, k_obs, E_a"
                      className="w-full rounded-md border px-2.5 py-1.5 text-[12.5px] outline-none"
                      style={{
                        backgroundColor: 'var(--dl-bg)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="block text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      观测数据矩阵（每行 1 个样本，至少 3 行 × 2 列）
                    </label>
                    <textarea
                      rows={5}
                      value={corrMatrixInput}
                      onChange={(e) => setCorrMatrixInput(e.target.value)}
                      placeholder={'每行数值用逗号、制表符或空格分隔，例如:\n1.0, 2.1, 10.2\n2.0, 4.9, 8.1\n3.0, 6.2, 5.9'}
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        相关系数
                      </label>
                      <select
                        value={corrMethod}
                        onChange={(e) => setCorrMethod(e.target.value as 'pearson' | 'spearman')}
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        <option value="pearson">Pearson</option>
                        <option value="spearman">Spearman</option>
                      </select>
                    </div>
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        多重校正
                      </label>
                      <select
                        value={corrAdjustMethod}
                        onChange={(e) =>
                          setCorrAdjustMethod(e.target.value as 'bh_fdr' | 'holm' | 'bonferroni')
                        }
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        <option value="bh_fdr">BH-FDR</option>
                        <option value="holm">Holm</option>
                        <option value="bonferroni">Bonferroni</option>
                      </select>
                    </div>
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        α 阈值
                      </label>
                      <input
                        type="text"
                        value={advAlpha}
                        onChange={(e) => setAdvAlpha(e.target.value)}
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] font-mono tabular-nums outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                  </div>
                </div>
              )}

              {testType === 'pca' && (
                <div className="space-y-2.5" data-testid="adv-input-pca">
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        特征名称（可选）
                      </label>
                      <input
                        type="text"
                        value={pcaFeatureNamesInput}
                        onChange={(e) => setPcaFeatureNamesInput(e.target.value)}
                        placeholder="F1, F2, F3"
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        样本标签（可选）
                      </label>
                      <input
                        type="text"
                        value={pcaSampleLabelsInput}
                        onChange={(e) => setPcaSampleLabelsInput(e.target.value)}
                        placeholder="S1, S2, S3..."
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        分组标签（可选，用于得分着色）
                      </label>
                      <input
                        type="text"
                        value={pcaGroupsInput}
                        onChange={(e) => setPcaGroupsInput(e.target.value)}
                        placeholder="Ctrl, Ctrl, Treat, Treat"
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        主成分数（留空全保留）
                      </label>
                      <input
                        type="text"
                        value={pcaNComponents}
                        onChange={(e) => setPcaNComponents(e.target.value)}
                        placeholder="自动"
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] font-mono tabular-nums outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                  </div>
                  <div className="space-y-1">
                    <label className="block text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      数值矩阵（每行 1 个样本，至少 2 行 × 2 列）
                    </label>
                    <textarea
                      rows={5}
                      value={pcaMatrixInput}
                      onChange={(e) => setPcaMatrixInput(e.target.value)}
                      placeholder={'每行数值用逗号或空格分隔，例如:\n2.5, 2.4, 0.5\n0.5, 0.7, 2.1\n2.2, 2.9, 0.8'}
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-4 text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={pcaCenter}
                        onChange={(e) => setPcaCenter(e.target.checked)}
                      />
                      均值中心化 (center)
                    </label>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={pcaScale}
                        onChange={(e) => setPcaScale(e.target.checked)}
                      />
                      单位方差标准化 (scale)
                    </label>
                  </div>
                </div>
              )}

              {testType === 'survival_km' && (
                <div className="space-y-2.5" data-testid="adv-input-survival-km">
                  <div className="space-y-1">
                    <label className="block text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      生存时间 times（非负数值，逗号/空格分隔）
                    </label>
                    <textarea
                      rows={2}
                      value={kmTimesInput}
                      onChange={(e) => setKmTimesInput(e.target.value)}
                      placeholder="例如: 2, 3, 4, 5, 6, 7, 8, 10, 12, 12"
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="block text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      事件指示 events（1 = 发生事件，0 = 右删失，与 times 等长）
                    </label>
                    <textarea
                      rows={2}
                      value={kmEventsInput}
                      onChange={(e) => setKmEventsInput(e.target.value)}
                      placeholder="例如: 1, 1, 0, 1, 1, 1, 0, 1, 1, 0"
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <div className="col-span-2 space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        分组标签（可选，逗号分隔）
                      </label>
                      <input
                        type="text"
                        value={kmGroupsInput}
                        onChange={(e) => setKmGroupsInput(e.target.value)}
                        placeholder="Ctrl, Ctrl, ..., Treat, Treat"
                        className="w-full rounded-md border px-2.5 py-1.5 text-[12px] outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        α 阈值
                      </label>
                      <input
                        type="text"
                        value={advAlpha}
                        onChange={(e) => setAdvAlpha(e.target.value)}
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] font-mono tabular-nums outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                  </div>
                </div>
              )}

              {testType === 'dose_response_4pl' && (
                <div className="space-y-2.5" data-testid="adv-input-4pl">
                  <div className="space-y-1">
                    <label className="block text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      剂量 / 浓度 (X) 与响应 (Y) 对（每行两列，≥ 5 组）
                    </label>
                    <textarea
                      rows={6}
                      value={fourPlXyInput}
                      onChange={(e) => setFourPlXyInput(e.target.value)}
                      placeholder={'每行一对 X  Y（非负剂量，至少 4 个不同浓度），例如:\n0\t100\n0.1\t94.2\n1.0\t66.8\n10\t18.5\n100\t4.1'}
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        最大迭代数 max_iter
                      </label>
                      <input
                        type="text"
                        value={fourPlMaxIter}
                        onChange={(e) => setFourPlMaxIter(e.target.value)}
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] font-mono tabular-nums outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        α 阈值
                      </label>
                      <input
                        type="text"
                        value={advAlpha}
                        onChange={(e) => setAdvAlpha(e.target.value)}
                        className="w-full rounded-md border px-2 py-1.5 text-[12px] font-mono tabular-nums outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                  </div>
                </div>
              )}

              {/* Dynamic Data Inputs */}
              {(testType === 'ttest_independent' ||
                testType === 'ttest_paired' ||
                testType === 'mann_whitney_u' ||
                testType === 'wilcoxon_signed_rank' ||
                testType === 'pearson' ||
                testType === 'spearman') && (
                <div className="space-y-2.5">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        value={groupALabel}
                        onChange={(e) => setGroupALabel(e.target.value)}
                        aria-label="组 A 名称"
                        className="w-36 rounded-md border px-2 py-1 text-[12px] font-medium outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        支持逗号 / 制表符 / 换行分隔
                      </span>
                    </div>
                    <textarea
                      rows={2}
                      value={groupAInput}
                      onChange={(e) => setGroupAInput(e.target.value)}
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                      placeholder="例如: 0.042, 0.049, 0.045, 0.051"
                    />
                  </div>
                  <div className="space-y-1">
                    <input
                      type="text"
                      value={groupBLabel}
                      onChange={(e) => setGroupBLabel(e.target.value)}
                      aria-label="组 B 名称"
                      className="w-36 rounded-md border px-2 py-1 text-[12px] font-medium outline-none"
                      style={{
                        backgroundColor: 'var(--dl-bg)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                    <textarea
                      rows={2}
                      value={groupBInput}
                      onChange={(e) => setGroupBInput(e.target.value)}
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                      placeholder="例如: 0.241, 0.258, 0.236, 0.252"
                    />
                  </div>
                </div>
              )}

              {testType === 'ttest_one_sample' && (
                <div className="space-y-2.5">
                  <div className="space-y-1">
                    <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      样本观测值
                    </label>
                    <textarea
                      rows={3}
                      value={groupAInput}
                      onChange={(e) => setGroupAInput(e.target.value)}
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="flex items-center gap-2">
                    <label htmlFor="sf-mu0" className="text-[12px] font-medium shrink-0" style={{ color: 'var(--dl-text-secondary)' }}>
                      理论基准值 μ₀
                    </label>
                    <input
                      id="sf-mu0"
                      type="text"
                      value={oneSampleMu}
                      onChange={(e) => setOneSampleMu(e.target.value)}
                      className="w-32 rounded-md border px-2.5 py-1.5 text-[12.5px] font-mono tabular-nums outline-none"
                      style={{
                        backgroundColor: 'var(--dl-bg)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                </div>
              )}

              {(testType === 'anova_one_way' || testType === 'kruskal_wallis') && (
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      分组观测值（{multiGroups.length} 组）
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setMultiGroups((prev) => [
                          ...prev,
                          { label: `Group ${prev.length + 1}`, values: '' },
                        ])
                      }
                      className="inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[12px] font-medium"
                      style={{
                        borderColor: 'var(--dl-border)',
                        backgroundColor: 'var(--dl-bg)',
                        color: 'var(--dl-text-secondary)',
                      }}
                    >
                      <Plus className="h-3 w-3" /> 添加分组
                    </button>
                  </div>
                  {multiGroups.map((g, idx) => (
                    <div key={idx} className="space-y-1">
                      <div className="flex items-center gap-1.5">
                        <input
                          type="text"
                          value={g.label}
                          onChange={(e) =>
                            setMultiGroups((prev) =>
                              prev.map((row, i) => (i === idx ? { ...row, label: e.target.value } : row)),
                            )
                          }
                          aria-label={`分组 ${idx + 1} 名称`}
                          className="w-36 rounded-md border px-2 py-1 text-[12px] font-medium outline-none"
                          style={{
                            backgroundColor: 'var(--dl-bg)',
                            borderColor: 'var(--dl-border)',
                            color: 'var(--dl-text)',
                          }}
                        />
                        {multiGroups.length > 2 && (
                          <button
                            type="button"
                            aria-label={`删除分组 ${idx + 1}`}
                            onClick={() => setMultiGroups((prev) => prev.filter((_, i) => i !== idx))}
                            className="rounded-md p-1 transition-colors"
                            style={{ color: 'var(--dl-text-muted)' }}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                      <input
                        type="text"
                        value={g.values}
                        onChange={(e) =>
                          setMultiGroups((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, values: e.target.value } : row)),
                          )
                        }
                        placeholder="逗号或空格分隔数值"
                        className="w-full rounded-lg border px-3 py-1.5 text-[12.5px] font-mono tabular-nums outline-none"
                        style={{
                          backgroundColor: 'var(--dl-code-surface)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                  ))}
                </div>
              )}

              {(testType === 'chi2_independence' || testType === 'fisher_exact_2x2') && (
                <div className="space-y-1.5">
                  <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                    {testType === 'fisher_exact_2x2' ? '2×2 计数列联表（非负整数）' : 'R×C 计数列联表（每行一组）'}
                  </label>
                  <textarea
                    rows={3}
                    value={contingencyInput}
                    onChange={(e) => setContingencyInput(e.target.value)}
                    className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none"
                    style={{
                      backgroundColor: 'var(--dl-code-surface)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  />
                </div>
              )}

              {testType === 'ols_regression' && (
                <div className="space-y-2.5">
                  <div className="space-y-1">
                    <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      特征名称（逗号分隔，可选）
                    </label>
                    <input
                      type="text"
                      value={olsFeaturesInput}
                      onChange={(e) => setOlsFeaturesInput(e.target.value)}
                      className="w-full rounded-md border px-2.5 py-1.5 text-[12.5px] outline-none"
                      style={{
                        backgroundColor: 'var(--dl-bg)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      设计矩阵 X（每行一个样本，列用逗号或制表符分隔）
                    </label>
                    <textarea
                      rows={5}
                      value={olsXInput}
                      onChange={(e) => setOlsXInput(e.target.value)}
                      className="w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono tabular-nums outline-none"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      因变量 y
                    </label>
                    <input
                      type="text"
                      value={olsYInput}
                      onChange={(e) => setOlsYInput(e.target.value)}
                      className="w-full rounded-lg border px-3 py-1.5 text-[12.5px] font-mono tabular-nums outline-none"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                </div>
              )}

              <div className="space-y-1">
                <label
                  htmlFor="sf-dataset-label"
                  className="block text-[12px] font-medium"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  数据来源标签（可选，写入分析历史血缘）
                </label>
                <input
                  id="sf-dataset-label"
                  type="text"
                  value={datasetLabel}
                  onChange={(e) => setDatasetLabel(e.target.value)}
                  placeholder="例如：batch3_kinetics_raw.csv"
                  className="w-full rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none"
                  style={{
                    backgroundColor: 'var(--dl-bg)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text)',
                  }}
                />
              </div>

              {/* Actions */}
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => void runStatisticalTest()}
                  disabled={statLoading}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-[13px] font-medium disabled:opacity-60"
                  style={{
                    backgroundColor: 'var(--dl-accent)',
                    color: 'var(--dl-accent-fg)',
                  }}
                >
                  {statLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                  {statLoading ? '计算中…' : '运行统计检验'}
                </button>
                {!isAdvancedStatMethod(testType) && (
                  <button
                    type="button"
                    onClick={() => loadStatDemo(testType)}
                    className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-[12.5px] font-medium"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text-secondary)',
                    }}
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    载入催化对照示例数据
                  </button>
                )}
              </div>
            </div>

            {/* Results Column */}
            <div className="xl:col-span-7 space-y-3 min-w-0">
              {statError && (
                <StatusBanner variant="error" title="统计计算异常" onDismiss={() => setStatError(null)}>
                  {statError}
                </StatusBanner>
              )}

              {!statResult && !advResult && !statLoading && (
                <div
                  className="rounded-xl border p-8"
                  style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                >
                  <EmptyState
                    icon={<BarChart3 className="h-6 w-6" />}
                    title="等待运行统计检验"
                    description={
                      isAdvancedStatMethod(testType)
                        ? '输入真实实验数据后点击「运行统计检验」，系统将仅展示后端实测统计结果、Python / R 复现代码与一键可复现压缩包。'
                        : '粘贴实验观测值或点击「载入催化对照示例数据」，运行后将输出精确 p 值、效应量、前置假设诊断及可供核对的中英统计参考表述。'
                    }
                  />
                </div>
              )}

              {/* Round 9 Advanced Statistics Result View */}
              {advResult && (
                <div className="space-y-3" data-testid="adv-stat-result-panel">
                  {/* Method-specific KPI Strip */}
                  {advResult.test === 'dunnett' && (() => {
                    const dr = advResult as DunnettResult;
                    return (
                      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
                        <KpiCard
                          label="显著处理组数"
                          value={`${dr.n_significant} / ${dr.n_treatments}`}
                          sub={`对照组：${dr.control_label} (n=${dr.n_control})`}
                        />
                        <KpiCard
                          label="Dunnett 临界值"
                          value={formatNum(dr.critical_value, 4)}
                          sub={dr.alternative}
                        />
                        <KpiCard
                          label="残差自由度 df"
                          value={String(dr.df_error)}
                          sub={`α = ${formatNum(dr.alpha, 3)}`}
                        />
                        <KpiCard
                          label="合并标准差 Sp"
                          value={formatNum(dr.pooled_sd, 4)}
                          sub={`MSW = ${formatNum(dr.msw, 4)}`}
                        />
                      </div>
                    );
                  })()}

                  {advResult.test === 'correlation_matrix' && (() => {
                    const cr = advResult as CorrelationMatrixResult;
                    return (
                      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
                        <KpiCard
                          label="变量 × 样本"
                          value={`${cr.feature_names.length} × ${cr.n}`}
                          sub={cr.correlation_method}
                        />
                        <KpiCard
                          label="配对检验总数"
                          value={String(cr.n_tests)}
                          sub={`α = ${formatNum(cr.alpha, 3)}`}
                        />
                        <KpiCard
                          label="FDR 显著配对"
                          value={`${cr.n_significant} / ${cr.n_tests}`}
                          badge={
                            <Badge variant={cr.n_significant > 0 ? 'ok' : 'neutral'} size="sm">
                              {cr.adjust_method}
                            </Badge>
                          }
                        />
                        <KpiCard
                          label="p 值算法"
                          value={cr.p_method}
                        />
                      </div>
                    );
                  })()}

                  {advResult.test === 'pca' && (() => {
                    const pr = advResult as PcaResult;
                    const pc1 = (pr.explained_variance_ratio?.[0] ?? 0) * 100;
                    const pc2 = pr.explained_variance_ratio?.[1] !== undefined ? pr.explained_variance_ratio[1] * 100 : null;
                    const cum2 = (pr.cumulative_variance_ratio?.[Math.min(1, pr.cumulative_variance_ratio.length - 1)] ?? 0) * 100;
                    return (
                      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
                        <KpiCard
                          label="样本 × 特征"
                          value={`${pr.n_samples} × ${pr.n_features}`}
                          sub={`保留 ${pr.n_components} 成分`}
                        />
                        <KpiCard
                          label="PC1 解释方差"
                          value={`${formatNum(pc1, 4)}%`}
                        />
                        <KpiCard
                          label="PC2 解释方差"
                          value={pc2 !== null ? `${formatNum(pc2, 4)}%` : '—'}
                        />
                        <KpiCard
                          label="前两主成分累计"
                          value={`${formatNum(cum2, 4)}%`}
                          sub={`center=${String(pr.center)}, scale=${String(pr.scale)}`}
                        />
                      </div>
                    );
                  })()}

                  {advResult.test === 'survival_km' && (() => {
                    const km = advResult as SurvivalKmResult;
                    return (
                      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
                        <KpiCard
                          label="总样本 / 事件数"
                          value={`${km.n_total} / ${km.n_events_total}`}
                          sub={`右删失 ${km.n_censored_total}`}
                        />
                        <KpiCard
                          label="分组数量"
                          value={String(km.group_order.length)}
                        />
                        <KpiCard
                          label="Log-Rank χ²"
                          value={km.logrank?.chi2 != null ? formatNum(km.logrank.chi2, 4) : '—'}
                          sub={km.logrank ? `df = ${km.logrank.df}` : '单组未检验'}
                        />
                        <KpiCard
                          label="Log-Rank p 值"
                          value={km.logrank?.p_value != null ? `p = ${formatP(km.logrank.p_value)}` : '—'}
                          badge={
                            km.logrank?.p_value != null ? (
                              <Badge variant={sigStars(km.logrank.p_value).variant} size="sm">
                                {sigStars(km.logrank.p_value).label}
                              </Badge>
                            ) : undefined
                          }
                        />
                      </div>
                    );
                  })()}

                  {advResult.test === 'dose_response_4pl' && (() => {
                    const dr4 = advResult as DoseResponse4PlResult;
                    return (
                      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
                        <KpiCard
                          label="EC50 / IC50 (c)"
                          value={formatNum(dr4.ec50_ic50, 5)}
                          badge={
                            <Badge variant={dr4.converged ? 'ok' : 'err'} size="sm">
                              {dr4.converged ? '已收敛' : '未收敛'}
                            </Badge>
                          }
                        />
                        <KpiCard
                          label="Hill 斜率 (b)"
                          value={formatNum(dr4.hill_slope, 4)}
                          sub={dr4.direction}
                        />
                        <KpiCard
                          label="决定系数 R²"
                          value={formatNum(dr4.r2, 5)}
                          sub={`adj R² = ${formatNum(dr4.r2_adj, 5)}`}
                        />
                        <KpiCard
                          label="Top / Bottom"
                          value={`${formatNum(dr4.top, 4)} / ${formatNum(dr4.bottom, 4)}`}
                          sub={`RMSE = ${formatNum(dr4.rmse, 4)}`}
                        />
                      </div>
                    );
                  })()}

                  {/* Report Snippet + Repro Bundle + Figure Handoff */}
                  {(advResult.report_snippet_zh || advResult.report_snippet_en) && (
                    <div
                      className="rounded-xl border p-3.5 space-y-2"
                      style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="text-[12.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                            统计结果参考表述（真实后端计算输出）
                          </span>
                          <div
                            className="inline-flex rounded-md border p-0.5 text-[11.5px]"
                            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            <button
                              type="button"
                              onClick={() => setSnippetLang('zh')}
                              className="rounded px-2 py-0.5 font-medium cursor-pointer"
                              style={{
                                backgroundColor: snippetLang === 'zh' ? 'var(--dl-card)' : 'transparent',
                                color: snippetLang === 'zh' ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                              }}
                            >
                              中文
                            </button>
                            <button
                              type="button"
                              onClick={() => setSnippetLang('en')}
                              className="rounded px-2 py-0.5 font-medium cursor-pointer"
                              style={{
                                backgroundColor: snippetLang === 'en' ? 'var(--dl-card)' : 'transparent',
                                color: snippetLang === 'en' ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                              }}
                            >
                              EN
                            </button>
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() =>
                              void handleCopy(
                                'adv-snippet',
                                (snippetLang === 'zh' ? advResult.report_snippet_zh : advResult.report_snippet_en) || '',
                              )
                            }
                            className="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[12px] font-medium cursor-pointer"
                            style={{
                              borderColor: 'var(--dl-border)',
                              backgroundColor: 'var(--dl-bg)',
                              color: 'var(--dl-text-secondary)',
                            }}
                          >
                            {copiedKey === 'adv-snippet' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                            {copiedKey === 'adv-snippet' ? '已复制' : '复制表述'}
                          </button>
                          <button
                            type="button"
                            data-testid="adv-export-repro-zip-btn"
                            disabled={Boolean(exportingZipKey)}
                            onClick={() => void handleExportCurrentStatReproZip()}
                            className="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[12px] font-medium cursor-pointer disabled:opacity-50"
                            style={{
                              borderColor: 'var(--dl-border)',
                              backgroundColor: 'var(--dl-bg)',
                              color: 'var(--dl-text)',
                            }}
                          >
                            {exportingZipKey === 'current-adv' ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Download className="h-3.5 w-3.5" />
                            )}
                            导出可复现包 (.zip)
                          </button>
                          <button
                            type="button"
                            disabled={!advResult.figure_hint?.recommended_spec}
                            onClick={sendAdvToFigure}
                            className="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[12px] font-medium disabled:opacity-45 disabled:cursor-not-allowed cursor-pointer"
                            style={{
                              backgroundColor: 'var(--dl-accent)',
                              color: 'var(--dl-accent-fg)',
                            }}
                          >
                            转入期刊出图 <ArrowRight className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                      <p className="text-[13px] leading-relaxed select-text tabular-nums" style={{ color: 'var(--dl-text-secondary)' }}>
                        {snippetLang === 'zh' ? advResult.report_snippet_zh : advResult.report_snippet_en}
                      </p>
                      {advResult.figure_hint?.note_zh && (
                        <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                          出图提示：{advResult.figure_hint.note_zh}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Assumptions & Diagnostics */}
                  {((advResult.assumptions && advResult.assumptions.length > 0) ||
                    (advResult.warnings && advResult.warnings.length > 0)) && (
                    <div
                      className="rounded-lg border px-3 py-2.5 space-y-1 text-[12px]"
                      style={{
                        backgroundColor: 'var(--dl-status-warn-bg)',
                        borderColor: 'var(--dl-status-warn-border)',
                        color: 'var(--dl-status-warn)',
                      }}
                    >
                      <div className="flex items-center gap-1.5 font-semibold">
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                        前置假设与计算诊断
                      </div>
                      <ul className="list-disc pl-5 space-y-0.5 leading-snug">
                        {[...(advResult.assumptions || []), ...(advResult.warnings || [])].map((msg, i) => (
                          <li key={i}>{msg}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Method-specific Detailed Tables */}
                  {advResult.test === 'dunnett' && (() => {
                    const dr = advResult as DunnettResult;
                    return (
                      <div
                        className="rounded-xl border overflow-x-auto"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                      >
                        <div
                          className="px-3 py-2 text-[12px] font-semibold border-b"
                          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                        >
                          Dunnett 多重比较表（vs {dr.control_label}）
                        </div>
                        <table className="w-full text-[12.5px] tabular-nums">
                          <thead>
                            <tr style={{ color: 'var(--dl-text-muted)' }}>
                              <th className="text-left px-3 py-1.5 font-medium">处理组</th>
                              <th className="text-right px-3 py-1.5 font-medium">n</th>
                              <th className="text-right px-3 py-1.5 font-medium">均值 ± SD</th>
                              <th className="text-right px-3 py-1.5 font-medium">均值差</th>
                              <th className="text-right px-3 py-1.5 font-medium">t</th>
                              <th className="text-right px-3 py-1.5 font-medium">p 值</th>
                              <th className="text-right px-3 py-1.5 font-medium">置信区间</th>
                              <th className="text-right px-3 py-1.5 font-medium">显著性</th>
                            </tr>
                          </thead>
                          <tbody>
                            {dr.comparisons.map((c) => {
                              const star = sigStars(c.p_value);
                              const ciText =
                                c.ci_low != null || c.ci_high != null
                                  ? `[${c.ci_low != null ? formatNum(c.ci_low, 4) : '-∞'}, ${c.ci_high != null ? formatNum(c.ci_high, 4) : '+∞'}]`
                                  : '—';
                              return (
                                <tr key={c.treatment} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                  <td className="px-3 py-1.5 font-medium">{c.treatment}</td>
                                  <td className="text-right px-3 py-1.5">{c.n_treatment}</td>
                                  <td className="text-right px-3 py-1.5">
                                    {formatNum(c.mean_treatment, 4)} ± {formatNum(c.sd_treatment, 4)}
                                  </td>
                                  <td className="text-right px-3 py-1.5">{formatNum(c.mean_diff, 4)}</td>
                                  <td className="text-right px-3 py-1.5">{formatNum(c.t_stat, 4)}</td>
                                  <td className="text-right px-3 py-1.5">{formatP(c.p_value)}</td>
                                  <td className="text-right px-3 py-1.5 font-mono text-[11.5px]">{ciText}</td>
                                  <td className="text-right px-3 py-1.5">
                                    <Badge variant={star.variant} size="sm">
                                      {star.label}
                                    </Badge>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    );
                  })()}

                  {advResult.test === 'correlation_matrix' && (() => {
                    const cr = advResult as CorrelationMatrixResult;
                    return (
                      <div className="space-y-3">
                        <div
                          className="rounded-xl border overflow-x-auto"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <div
                            className="px-3 py-2 text-[12px] font-semibold border-b"
                            style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            相关系数矩阵（r / 校正 q 值）
                          </div>
                          <table className="w-full text-[12px] tabular-nums">
                            <thead>
                              <tr style={{ color: 'var(--dl-text-muted)' }}>
                                <th className="text-left px-3 py-1.5 font-medium">变量</th>
                                {cr.feature_names.map((fn) => (
                                  <th key={fn} className="text-right px-3 py-1.5 font-medium">
                                    {fn}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {cr.feature_names.map((rowName, i) => (
                                <tr key={rowName} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                  <td className="px-3 py-1.5 font-medium">{rowName}</td>
                                  {cr.feature_names.map((_, j) => {
                                    const rv = cr.r_matrix[i]?.[j];
                                    const qv = cr.q_matrix[i]?.[j];
                                    const isSig = i !== j && qv !== undefined && qv < cr.alpha;
                                    return (
                                      <td
                                        key={j}
                                        className="text-right px-3 py-1.5 font-mono"
                                        style={{
                                          backgroundColor: isSig ? 'var(--dl-status-ok-bg)' : undefined,
                                          color: isSig ? 'var(--dl-status-ok)' : undefined,
                                        }}
                                        title={i === j ? 'diagonal' : `p=${formatP(cr.p_matrix[i]?.[j])}, q=${formatP(qv)}`}
                                      >
                                        {formatNum(rv, 3)}
                                      </td>
                                    );
                                  })}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        <div
                          className="rounded-xl border overflow-x-auto"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <div
                            className="px-3 py-2 text-[12px] font-semibold border-b"
                            style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            配对变量检验明细（{cr.adjust_method} 校正）
                          </div>
                          <table className="w-full text-[12px] tabular-nums">
                            <thead>
                              <tr style={{ color: 'var(--dl-text-muted)' }}>
                                <th className="text-left px-3 py-1.5 font-medium">变量对</th>
                                <th className="text-right px-3 py-1.5 font-medium">r</th>
                                <th className="text-right px-3 py-1.5 font-medium">p (原始)</th>
                                <th className="text-right px-3 py-1.5 font-medium">q (校正)</th>
                                <th className="text-right px-3 py-1.5 font-medium">显著性</th>
                              </tr>
                            </thead>
                            <tbody>
                              {cr.all_pairs.map((p) => (
                                <tr key={`${p.var_x}-${p.var_y}`} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                  <td className="px-3 py-1.5 font-medium">
                                    {p.var_x} vs {p.var_y}
                                  </td>
                                  <td className="text-right px-3 py-1.5">{formatNum(p.r, 4)}</td>
                                  <td className="text-right px-3 py-1.5">{formatP(p.p_value)}</td>
                                  <td className="text-right px-3 py-1.5">{formatP(p.q_value)}</td>
                                  <td className="text-right px-3 py-1.5">
                                    <Badge variant={p.significant ? 'ok' : 'neutral'} size="sm">
                                      {sigStars(p.q_value).label}
                                    </Badge>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    );
                  })()}

                  {advResult.test === 'pca' && (() => {
                    const pr = advResult as PcaResult;
                    return (
                      <div className="space-y-3">
                        <div
                          className="rounded-xl border overflow-x-auto"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <div
                            className="px-3 py-2 text-[12px] font-semibold border-b"
                            style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            主成分解释方差表 (Scree)
                          </div>
                          <table className="w-full text-[12px] tabular-nums">
                            <thead>
                              <tr style={{ color: 'var(--dl-text-muted)' }}>
                                <th className="text-left px-3 py-1.5 font-medium">主成分</th>
                                <th className="text-right px-3 py-1.5 font-medium">奇异值</th>
                                <th className="text-right px-3 py-1.5 font-medium">特征值</th>
                                <th className="text-right px-3 py-1.5 font-medium">解释方差 %</th>
                                <th className="text-right px-3 py-1.5 font-medium">累计方差 %</th>
                              </tr>
                            </thead>
                            <tbody>
                              {pr.scree_data.map((row) => (
                                <tr key={row.component} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                  <td className="px-3 py-1.5 font-mono font-medium">{row.component}</td>
                                  <td className="text-right px-3 py-1.5">{formatNum(row.singular_value, 4)}</td>
                                  <td className="text-right px-3 py-1.5">{formatNum(row.eigenvalue, 4)}</td>
                                  <td className="text-right px-3 py-1.5">{formatNum(row.explained_variance_ratio * 100, 3)}%</td>
                                  <td className="text-right px-3 py-1.5">{formatNum(row.cumulative_variance_ratio * 100, 3)}%</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        <div
                          className="rounded-xl border overflow-x-auto"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <div
                            className="px-3 py-2 text-[12px] font-semibold border-b"
                            style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            特征载荷与贡献度 (Loadings / Contrib %)
                          </div>
                          <table className="w-full text-[12px] tabular-nums">
                            <thead>
                              <tr style={{ color: 'var(--dl-text-muted)' }}>
                                <th className="text-left px-3 py-1.5 font-medium">特征</th>
                                {pr.component_names.map((pc) => (
                                  <th key={pc} className="text-right px-3 py-1.5 font-medium">
                                    {pc}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {pr.feature_names.map((fn, j) => (
                                <tr key={fn} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                  <td className="px-3 py-1.5 font-medium">{fn}</td>
                                  {pr.component_names.map((pc, k) => (
                                    <td key={pc} className="text-right px-3 py-1.5 font-mono">
                                      {formatNum(pr.loadings[j]?.[k], 4)}{' '}
                                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                        ({formatNum(pr.feature_contributions_pct[j]?.[k], 3)}%)
                                      </span>
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        <div
                          className="rounded-xl border overflow-x-auto"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <div
                            className="px-3 py-2 text-[12px] font-semibold border-b"
                            style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            样本主成分得分表 (Scores)
                          </div>
                          <table className="w-full text-[12px] tabular-nums">
                            <thead>
                              <tr style={{ color: 'var(--dl-text-muted)' }}>
                                <th className="text-left px-3 py-1.5 font-medium">样本</th>
                                {pr.groups && <th className="text-left px-3 py-1.5 font-medium">分组</th>}
                                {pr.component_names.map((pc) => (
                                  <th key={pc} className="text-right px-3 py-1.5 font-medium">
                                    {pc}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {pr.sample_labels.map((sl, i) => (
                                <tr key={sl} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                  <td className="px-3 py-1.5 font-medium">{sl}</td>
                                  {pr.groups && <td className="px-3 py-1.5">{pr.groups[i]}</td>}
                                  {pr.component_names.map((pc, k) => (
                                    <td key={pc} className="text-right px-3 py-1.5 font-mono">
                                      {formatNum(pr.scores[i]?.[k], 4)}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    );
                  })()}

                  {advResult.test === 'survival_km' && (() => {
                    const km = advResult as SurvivalKmResult;
                    const lrMap = new Map(
                      (km.logrank?.groups || []).map((g) => [g.group, g]),
                    );
                    return (
                      <div className="space-y-3">
                        <div
                          className="rounded-xl border overflow-x-auto"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <div
                            className="px-3 py-2 text-[12px] font-semibold border-b"
                            style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            分组生存汇总（Greenwood 95% CI）
                          </div>
                          <table className="w-full text-[12.5px] tabular-nums">
                            <thead>
                              <tr style={{ color: 'var(--dl-text-muted)' }}>
                                <th className="text-left px-3 py-1.5 font-medium">分组</th>
                                <th className="text-right px-3 py-1.5 font-medium">N</th>
                                <th className="text-right px-3 py-1.5 font-medium">事件</th>
                                <th className="text-right px-3 py-1.5 font-medium">删失</th>
                                <th className="text-right px-3 py-1.5 font-medium">中位生存时间</th>
                                {km.logrank && <th className="text-right px-3 py-1.5 font-medium">期望事件</th>}
                              </tr>
                            </thead>
                            <tbody>
                              {km.group_order.map((gName) => {
                                const c = km.curves[gName];
                                const lr = lrMap.get(gName);
                                if (!c) return null;
                                return (
                                  <tr key={gName} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                    <td className="px-3 py-1.5 font-medium">{c.group}</td>
                                    <td className="text-right px-3 py-1.5">{c.n}</td>
                                    <td className="text-right px-3 py-1.5">{c.events}</td>
                                    <td className="text-right px-3 py-1.5">{c.censored}</td>
                                    <td className="text-right px-3 py-1.5">
                                      {c.median_survival != null ? formatNum(c.median_survival, 4) : '未达中位'}
                                    </td>
                                    {km.logrank && (
                                      <td className="text-right px-3 py-1.5">{lr ? formatNum(lr.expected, 3) : '—'}</td>
                                    )}
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>

                        <div
                          className="rounded-xl border overflow-x-auto max-h-64 overflow-y-auto"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                        >
                          <div
                            className="px-3 py-2 text-[12px] font-semibold border-b"
                            style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            Kaplan-Meier 生存率时间节点表
                          </div>
                          <table className="w-full text-[12px] tabular-nums">
                            <thead>
                              <tr style={{ color: 'var(--dl-text-muted)' }}>
                                <th className="text-left px-3 py-1.5 font-medium">分组</th>
                                <th className="text-right px-3 py-1.5 font-medium">Time</th>
                                <th className="text-right px-3 py-1.5 font-medium">在险数</th>
                                <th className="text-right px-3 py-1.5 font-medium">事件</th>
                                <th className="text-right px-3 py-1.5 font-medium">生存率</th>
                                <th className="text-right px-3 py-1.5 font-medium">95% CI</th>
                              </tr>
                            </thead>
                            <tbody>
                              {km.group_order.flatMap((gName) =>
                                (km.curves[gName]?.points || []).map((pt, idx) => (
                                  <tr
                                    key={`${gName}-${pt.time}-${idx}`}
                                    className="border-t"
                                    style={{ borderColor: 'var(--dl-border-soft)' }}
                                  >
                                    <td className="px-3 py-1.5 font-medium">{gName}</td>
                                    <td className="text-right px-3 py-1.5">{formatNum(pt.time, 4)}</td>
                                    <td className="text-right px-3 py-1.5">{pt.n_risk}</td>
                                    <td className="text-right px-3 py-1.5">{pt.n_event}</td>
                                    <td className="text-right px-3 py-1.5">{formatNum(pt.survival, 4)}</td>
                                    <td className="text-right px-3 py-1.5 font-mono text-[11.5px]">
                                      [{formatNum(pt.ci_low, 4)}, {formatNum(pt.ci_high, 4)}]
                                    </td>
                                  </tr>
                                )),
                              )}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    );
                  })()}

                  {advResult.test === 'dose_response_4pl' && (() => {
                    const dr4 = advResult as DoseResponse4PlResult;
                    const paramRows = [
                      { key: 'top', label: 'Top (a)', val: dr4.params?.top ?? dr4.top },
                      { key: 'bottom', label: 'Bottom (d)', val: dr4.params?.bottom ?? dr4.bottom },
                      { key: 'ec50_ic50', label: 'EC50 / IC50 (c)', val: dr4.params?.EC50_IC50 ?? dr4.ec50_ic50 },
                      { key: 'Hill_slope', label: 'Hill_slope (b)', val: dr4.params?.Hill_slope ?? dr4.hill_slope },
                    ];
                    return (
                      <div
                        className="rounded-xl border overflow-x-auto"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                      >
                        <div
                          className="px-3 py-2 text-[12px] font-semibold border-b flex items-center justify-between"
                          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                        >
                          <span>4PL / Hill 拟合参数（{dr4.formula}）</span>
                          <span className="font-mono text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                            AIC = {formatNum(dr4.aic, 3)} · BIC = {formatNum(dr4.bic, 3)}
                          </span>
                        </div>
                        <table className="w-full text-[12.5px] tabular-nums">
                          <thead>
                            <tr style={{ color: 'var(--dl-text-muted)' }}>
                              <th className="text-left px-3 py-1.5 font-medium">参数</th>
                              <th className="text-right px-3 py-1.5 font-medium">估值</th>
                              <th className="text-right px-3 py-1.5 font-medium">SE</th>
                              <th className="text-right px-3 py-1.5 font-medium">95% CI</th>
                            </tr>
                          </thead>
                          <tbody>
                            {paramRows.map((row) => (
                              <tr key={row.key} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                <td className="px-3 py-1.5 font-mono font-medium">{row.label}</td>
                                <td className="text-right px-3 py-1.5">{formatNum(row.val, 5)}</td>
                                <td className="text-right px-3 py-1.5">{formatNum(dr4.param_se?.[row.key], 4)}</td>
                                <td className="text-right px-3 py-1.5">{formatCi(dr4.param_ci95?.[row.key])}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    );
                  })()}

                  {statBooktabsSpec && (
                    <BooktabsExportCard
                      copyPrefix="adv-stat"
                      copiedKey={copiedKey}
                      onCopy={handleCopy}
                      spec={statBooktabsSpec}
                    />
                  )}

                  <DualReproCode
                    pythonCode={advResult.reproduce_python}
                    rCode={advResult.reproduce_r}
                    copyPrefix="adv-repro"
                    copiedKey={copiedKey}
                    onCopy={handleCopy}
                  />
                </div>
              )}

              {statResult && statSummaryCards && (
                <>
                  {/* 4 Metric KPI Cards */}
                  <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
                    <KpiCard
                      label={statSummaryCards.statLabel}
                      value={statSummaryCards.statVal}
                      sub={statSummaryCards.statSub || undefined}
                    />
                    <KpiCard
                      label="精确 p 值 (双侧)"
                      value={`p = ${formatP(statSummaryCards.pVal)}`}
                      badge={
                        <Badge variant={statSummaryCards.star.variant} size="sm">
                          {statSummaryCards.star.label}
                        </Badge>
                      }
                    />
                    <KpiCard
                      label={statSummaryCards.effectLabel}
                      value={statSummaryCards.effectVal}
                      sub={statSummaryCards.effectSub || undefined}
                    />
                    <KpiCard
                      label={statSummaryCards.fourthLabel}
                      value={statSummaryCards.fourthVal}
                      sub={statSummaryCards.fourthSub || undefined}
                    />
                  </div>

                  {/* Report Snippet Card */}
                  {(statResult.report_snippet_zh || statResult.report_snippet_en) && (
                    <div
                      className="rounded-xl border p-3.5 space-y-2"
                      style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="text-[12.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                            统计结果参考表述（请结合实验设计核对）
                          </span>
                          <div
                            className="inline-flex rounded-md border p-0.5 text-[11.5px]"
                            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                          >
                            <button
                              type="button"
                              onClick={() => setSnippetLang('zh')}
                              className="rounded px-2 py-0.5 font-medium"
                              style={{
                                backgroundColor: snippetLang === 'zh' ? 'var(--dl-card)' : 'transparent',
                                color: snippetLang === 'zh' ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                              }}
                            >
                              中文
                            </button>
                            <button
                              type="button"
                              onClick={() => setSnippetLang('en')}
                              className="rounded px-2 py-0.5 font-medium"
                              style={{
                                backgroundColor: snippetLang === 'en' ? 'var(--dl-card)' : 'transparent',
                                color: snippetLang === 'en' ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                              }}
                            >
                              EN
                            </button>
                          </div>
                        </div>
                        <div className="flex flex-col items-end gap-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() =>
                                void handleCopy(
                                  'stat-snippet',
                                  (snippetLang === 'zh' ? statResult.report_snippet_zh : statResult.report_snippet_en) || '',
                                )
                              }
                              className="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[12px] font-medium cursor-pointer"
                              style={{
                                borderColor: 'var(--dl-border)',
                                backgroundColor: 'var(--dl-bg)',
                                color: 'var(--dl-text-secondary)',
                              }}
                            >
                              {copiedKey === 'stat-snippet' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                              {copiedKey === 'stat-snippet' ? '已复制' : '复制表述'}
                            </button>
                            <button
                              type="button"
                              data-testid="stat-export-repro-zip-btn"
                              disabled={Boolean(exportingZipKey)}
                              onClick={() => void handleExportCurrentStatReproZip()}
                              className="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[12px] font-medium cursor-pointer disabled:opacity-50"
                              style={{
                                borderColor: 'var(--dl-border)',
                                backgroundColor: 'var(--dl-bg)',
                                color: 'var(--dl-text)',
                              }}
                            >
                              {exportingZipKey === 'current-stat' ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Download className="h-3.5 w-3.5" />
                              )}
                              导出可复现包 (.zip)
                            </button>
                            <button
                              type="button"
                              disabled={isContingencyTest}
                              onClick={sendStatToFigure}
                              className="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[12px] font-medium disabled:opacity-45 disabled:cursor-not-allowed cursor-pointer"
                              style={{
                                backgroundColor: 'var(--dl-accent)',
                                color: 'var(--dl-accent-fg)',
                              }}
                            >
                              转入期刊出图 <ArrowRight className="h-3.5 w-3.5" />
                            </button>
                          </div>
                          {isContingencyTest && (
                            <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                              当前检验类型（列联表）暂不支持自动转图，避免失真
                            </span>
                          )}
                        </div>
                      </div>
                      <p className="text-[13px] leading-relaxed select-text tabular-nums" style={{ color: 'var(--dl-text-secondary)' }}>
                        {snippetLang === 'zh' ? statResult.report_snippet_zh : statResult.report_snippet_en}
                      </p>
                    </div>
                  )}

                  {/* Assumptions & Warnings */}
                  {((statResult.assumptions && statResult.assumptions.length > 0) ||
                    (statResult.warnings && statResult.warnings.length > 0)) && (
                    <div
                      className="rounded-lg border px-3 py-2.5 space-y-1 text-[12px]"
                      style={{
                        backgroundColor: 'var(--dl-status-warn-bg)',
                        borderColor: 'var(--dl-status-warn-border)',
                        color: 'var(--dl-status-warn)',
                      }}
                    >
                      <div className="flex items-center gap-1.5 font-semibold">
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                        前置假设与样本诊断
                      </div>
                      <ul className="list-disc pl-5 space-y-0.5 leading-snug">
                        {[...(statResult.assumptions || []), ...(statResult.warnings || [])].map((msg, i) => (
                          <li key={i}>{msg}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Detail Table: Independent t-test Student vs Welch */}
                  {statResult.test === 'independent_samples' && statResult.student && statResult.welch && (
                    <div
                      className="rounded-xl border overflow-x-auto"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      <table className="w-full text-[12.5px] tabular-nums">
                        <thead>
                          <tr style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}>
                            <th className="text-left px-3 py-2 font-medium">检验变体</th>
                            <th className="text-right px-3 py-2 font-medium">t</th>
                            <th className="text-right px-3 py-2 font-medium">df</th>
                            <th className="text-right px-3 py-2 font-medium">p 值</th>
                            <th className="text-right px-3 py-2 font-medium">95% CI</th>
                          </tr>
                        </thead>
                        <tbody>
                          {[
                            { name: 'Student (等方差)', row: statResult.student, rec: statResult.recommended === 'Student' },
                            { name: 'Welch (异方差)', row: statResult.welch, rec: statResult.recommended === 'Welch' },
                          ].map((item) => (
                            <tr key={item.name} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                              <td className="px-3 py-2 font-medium">
                                {item.name}{' '}
                                {item.rec && (
                                  <Badge variant="info" size="sm">
                                    推荐
                                  </Badge>
                                )}
                              </td>
                              <td className="text-right px-3 py-2">{formatNum(item.row.t, 4)}</td>
                              <td className="text-right px-3 py-2">{formatNum(item.row.df, 3)}</td>
                              <td className="text-right px-3 py-2">{formatP(item.row.p)}</td>
                              <td className="text-right px-3 py-2">{formatCi(item.row.ci95)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      {statResult.levene && (
                        <div
                          className="border-t px-3 py-1.5 text-[12px] tabular-nums"
                          style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
                        >
                          Levene 方差齐性检验：W = {formatNum(statResult.levene.W, 4)}，p = {formatP(statResult.levene.p)}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Detail Table: ANOVA Group Summary + Holm */}
                  {statResult.test === 'anova_one_way' && Array.isArray(statResult.groups) && statResult.groups.length > 0 && (
                    <div
                      className="rounded-xl border overflow-x-auto"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      <div className="px-3 py-2 text-[12px] font-semibold border-b" style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}>
                        各组描述统计
                      </div>
                      <table className="w-full text-[12.5px] tabular-nums">
                        <thead>
                          <tr style={{ color: 'var(--dl-text-muted)' }}>
                            <th className="text-left px-3 py-1.5 font-medium">分组</th>
                            <th className="text-right px-3 py-1.5 font-medium">n</th>
                            <th className="text-right px-3 py-1.5 font-medium">均值</th>
                            <th className="text-right px-3 py-1.5 font-medium">SD</th>
                            <th className="text-right px-3 py-1.5 font-medium">SEM</th>
                          </tr>
                        </thead>
                        <tbody>
                          {statResult.groups.map((g, idx) => (
                            <tr key={idx} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                              <td className="px-3 py-1.5 font-medium">{lastStatParsed?.groups?.[idx]?.label ?? `G${idx + 1}`}</td>
                              <td className="text-right px-3 py-1.5">{g.n}</td>
                              <td className="text-right px-3 py-1.5">{formatNum(g.mean, 4)}</td>
                              <td className="text-right px-3 py-1.5">{formatNum(g.sd, 4)}</td>
                              <td className="text-right px-3 py-1.5">{formatNum(g.sem, 4)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {/* Detail Table: ANOVA / Kruskal-Wallis post-hoc */}
                  {Array.isArray(statResult.posthoc_tukey) && statResult.posthoc_tukey.length > 0 && (
                    <div
                      className="rounded-xl border overflow-x-auto"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      <div className="px-3 py-2 text-[12px] font-semibold border-b" style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}>
                        Tukey-Kramer 事后两两比较
                      </div>
                      <table className="w-full text-[12.5px] tabular-nums">
                        <thead>
                          <tr style={{ color: 'var(--dl-text-muted)' }}>
                            <th className="text-left px-3 py-1.5 font-medium">对比组</th>
                            <th className="text-right px-3 py-1.5 font-medium">均值差</th>
                            <th className="text-right px-3 py-1.5 font-medium">q</th>
                            <th className="text-right px-3 py-1.5 font-medium">p (Tukey)</th>
                            <th className="text-right px-3 py-1.5 font-medium">显著性</th>
                          </tr>
                        </thead>
                        <tbody>
                          {statResult.posthoc_tukey.map((row, idx) => {
                            const nameA = lastStatParsed?.groups?.[row.pair[0]]?.label ?? `G${row.pair[0] + 1}`;
                            const nameB = lastStatParsed?.groups?.[row.pair[1]]?.label ?? `G${row.pair[1] + 1}`;
                            return (
                              <tr key={idx} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                <td className="px-3 py-1.5 font-medium">
                                  {nameA} vs {nameB}
                                </td>
                                <td className="text-right px-3 py-1.5">{formatNum(row.diff, 4)}</td>
                                <td className="text-right px-3 py-1.5">{formatNum(row.q, 4)}</td>
                                <td className="text-right px-3 py-1.5">{formatP(row.p)}</td>
                                <td className="text-right px-3 py-1.5">
                                  <Badge variant={row.significant ? 'ok' : 'neutral'} size="sm">
                                    {sigStars(row.p).label}
                                  </Badge>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {Array.isArray(statResult.posthoc_dunn) && statResult.posthoc_dunn.length > 0 && (
                    <div
                      className="rounded-xl border overflow-x-auto"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      <div className="px-3 py-2 text-[12px] font-semibold border-b" style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}>
                        Dunn-Bonferroni 事后比较
                      </div>
                      <table className="w-full text-[12.5px] tabular-nums">
                        <thead>
                          <tr style={{ color: 'var(--dl-text-muted)' }}>
                            <th className="text-left px-3 py-1.5 font-medium">对比组</th>
                            <th className="text-right px-3 py-1.5 font-medium">z</th>
                            <th className="text-right px-3 py-1.5 font-medium">p (原始)</th>
                            <th className="text-right px-3 py-1.5 font-medium">p (Bonferroni)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {statResult.posthoc_dunn.map((row, idx) => {
                            const nameA = lastStatParsed?.groups?.[row.pair[0]]?.label ?? `G${row.pair[0] + 1}`;
                            const nameB = lastStatParsed?.groups?.[row.pair[1]]?.label ?? `G${row.pair[1] + 1}`;
                            return (
                              <tr key={idx} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                <td className="px-3 py-1.5 font-medium">
                                  {nameA} vs {nameB}
                                </td>
                                <td className="text-right px-3 py-1.5">{formatNum(row.z, 4)}</td>
                                <td className="text-right px-3 py-1.5">{formatP(row.p_raw)}</td>
                                <td className="text-right px-3 py-1.5">{formatP(row.p_bonf)}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {/* Detail Table: Chi-square Expected Frequencies */}
                  {statResult.test === 'chi2_independence' && Array.isArray(statResult.expected) && statResult.expected.length > 0 && (
                    <div
                      className="rounded-xl border overflow-x-auto"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      <div className="px-3 py-2 text-[12px] font-semibold border-b" style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}>
                        理论期望频数矩阵
                      </div>
                      <table className="w-full text-[12.5px] tabular-nums">
                        <tbody>
                          {statResult.expected.map((row, ri) => (
                            <tr key={ri} className={ri > 0 ? 'border-t' : ''} style={{ borderColor: 'var(--dl-border-soft)' }}>
                              <td className="px-3 py-1.5 font-medium" style={{ color: 'var(--dl-text-muted)' }}>Row {ri + 1}</td>
                              {row.map((cell, ci) => (
                                <td key={ci} className="text-right px-3 py-1.5">
                                  {formatNum(cell, 4)}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {/* Detail Table: OLS Coefficients + VIF */}
                  {statResult.test === 'ols' && Array.isArray(statResult.coefficients) && (
                    <div
                      className="rounded-xl border overflow-x-auto"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      <table className="w-full text-[12.5px] tabular-nums">
                        <thead>
                          <tr style={{ backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}>
                            <th className="text-left px-3 py-2 font-medium">变量</th>
                            <th className="text-right px-3 py-2 font-medium">系数 β</th>
                            <th className="text-right px-3 py-2 font-medium">SE</th>
                            <th className="text-right px-3 py-2 font-medium">t</th>
                            <th className="text-right px-3 py-2 font-medium">p 值</th>
                            <th className="text-right px-3 py-2 font-medium">VIF</th>
                          </tr>
                        </thead>
                        <tbody>
                          {statResult.coefficients.map((c, idx) => {
                            const vifVal = statResult.vif?.[idx] ?? null;
                            const highVif = vifVal !== null && vifVal >= 5;
                            return (
                              <tr key={c.name} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                <td className="px-3 py-2 font-mono font-medium">{c.name}</td>
                                <td className="text-right px-3 py-2">{formatNum(c.coef, 4)}</td>
                                <td className="text-right px-3 py-2">{formatNum(c.se, 4)}</td>
                                <td className="text-right px-3 py-2">{formatNum(c.t, 4)}</td>
                                <td className="text-right px-3 py-2">{formatP(c.p)}</td>
                                <td className="text-right px-3 py-2">
                                  {vifVal === null ? (
                                    '—'
                                  ) : highVif ? (
                                    <Badge variant="warn" size="sm">
                                      {formatNum(vifVal, 3)}
                                    </Badge>
                                  ) : (
                                    formatNum(vifVal, 3)
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {/* Nature/ACS LaTeX booktabs Three-Line Table */}
                  {statBooktabsSpec && (
                    <BooktabsExportCard
                      copyPrefix="stat"
                      copiedKey={copiedKey}
                      onCopy={handleCopy}
                      spec={statBooktabsSpec}
                    />
                  )}

                  {/* Reproducible Python Script */}
                  <CollapsibleCode
                    title="reproduce.py — 独立纯 NumPy 复现脚本"
                    code={statResult.reproduce_python || ''}
                    copyKey="stat-repro"
                    copiedKey={copiedKey}
                    onCopy={handleCopy}
                  />
                </>
              )}
            </div>
          </div>
        )}

        {/* ================================================================= */}
        {/* SUB-WORKSPACE 2: Kinetics / Isotherm / Spectroscopy / EIS Fitting */}
        {/* ================================================================= */}
        {activeTab === 'fit' && (
          <div className="space-y-3.5">
            {/* Model Chips */}
            <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="拟合模型选择">
              {FIT_MODEL_OPTIONS.map((m) => {
                const active = fitModel === m.value;
                return (
                  <button
                    key={m.value}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => {
                      setFitModel(m.value);
                      setFitResult(null);
                      setFitError(null);
                      loadFitDemo(m.value);
                    }}
                    className="rounded-lg border px-2.5 py-1.5 text-[12.5px] font-medium transition-colors"
                    style={{
                      backgroundColor: active ? 'var(--dl-accent)' : 'var(--dl-card)',
                      borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                      color: active ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                    }}
                  >
                    {m.shortLabel}
                  </button>
                );
              })}
            </div>

            <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
              {/* Left Input Rail */}
              <div
                className="xl:col-span-5 rounded-xl border p-3.5 space-y-3"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
              >
                <div className="space-y-0.5">
                  <div className="text-[13px] font-semibold">{activeFitMeta.label}</div>
                  <div className="text-[12px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                    {activeFitMeta.formula}
                  </div>
                </div>

                {/* Model-specific parameters */}
                {fitModel === 'langmuir' && (
                  <div className="flex items-center gap-2 text-[12px]">
                    <label htmlFor="sf-c0" className="shrink-0" style={{ color: 'var(--dl-text-secondary)' }}>
                      初始浓度 C₀ (mg/L)
                    </label>
                    <input
                      id="sf-c0"
                      type="text"
                      value={langmuirC0}
                      onChange={(e) => setLangmuirC0(e.target.value)}
                      className="w-28 rounded-md border px-2 py-1 font-mono tabular-nums outline-none"
                      style={{
                        backgroundColor: 'var(--dl-bg)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                )}

                {fitModel === 'arrhenius' && (
                  <div className="flex items-center gap-2 text-[12px]">
                    <span style={{ color: 'var(--dl-text-secondary)' }}>温度单位</span>
                    <SegmentedControl<'K' | 'C'>
                      value={tempUnit}
                      onChange={setTempUnit}
                      size="sm"
                      mode="radiogroup"
                      options={[
                        { value: 'K', label: 'Kelvin (K)' },
                        { value: 'C', label: 'Celsius (°C)' },
                      ]}
                    />
                  </div>
                )}

                {fitModel === 'spectrum_deconvolution' && (
                  <div className="grid grid-cols-2 gap-2.5 text-[12px]">
                    <div className="space-y-1">
                      <label className="block" style={{ color: 'var(--dl-text-secondary)' }}>
                        谱图类型
                      </label>
                      <select
                        value={spectrumKind}
                        onChange={(e) => {
                          const next = e.target.value as SpectrumKind;
                          setSpectrumKind(next);
                          loadFitDemo('spectrum_deconvolution', next);
                        }}
                        className="w-full rounded-md border px-2 py-1.5 outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        <option value="xps">XPS</option>
                        <option value="xrd">XRD（含 Scherrer）</option>
                        <option value="ftir">FTIR</option>
                        <option value="raman">Raman</option>
                      </select>
                    </div>
                    <div className="space-y-1">
                      <label className="block" style={{ color: 'var(--dl-text-secondary)' }}>
                        峰形函数
                      </label>
                      <select
                        value={peakShape}
                        onChange={(e) => setPeakShape(e.target.value as PeakShape)}
                        className="w-full rounded-md border px-2 py-1.5 outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        <option value="gaussian">Gaussian</option>
                        <option value="lorentzian">Lorentzian</option>
                        <option value="pseudo_voigt">Pseudo-Voigt</option>
                      </select>
                    </div>
                    <div className="space-y-1">
                      <label className="block" style={{ color: 'var(--dl-text-secondary)' }}>
                        基线扣除
                      </label>
                      <select
                        value={baselineMode}
                        onChange={(e) => setBaselineMode(e.target.value as BaselineMode)}
                        className="w-full rounded-md border px-2 py-1.5 outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        <option value="linear">线性 (linear)</option>
                        <option value="iterative">迭代二次 (iterative)</option>
                        <option value="none">无基线 (none)</option>
                      </select>
                    </div>
                    <div className="space-y-1">
                      <label className="block" style={{ color: 'var(--dl-text-secondary)' }}>
                        峰数 / 显著度
                      </label>
                      <div className="flex gap-1.5">
                        <input
                          type="text"
                          value={nPeaksInput}
                          onChange={(e) => setNPeaksInput(e.target.value)}
                          placeholder="自动"
                          aria-label="指定峰数"
                          className="w-1/2 rounded-md border px-2 py-1 font-mono tabular-nums outline-none"
                          style={{
                            backgroundColor: 'var(--dl-bg)',
                            borderColor: 'var(--dl-border)',
                            color: 'var(--dl-text)',
                          }}
                        />
                        <input
                          type="text"
                          value={prominenceInput}
                          onChange={(e) => setProminenceInput(e.target.value)}
                          placeholder="0.05"
                          aria-label="峰显著度阈值"
                          className="w-1/2 rounded-md border px-2 py-1 font-mono tabular-nums outline-none"
                          style={{
                            backgroundColor: 'var(--dl-bg)',
                            borderColor: 'var(--dl-border)',
                            color: 'var(--dl-text)',
                          }}
                        />
                      </div>
                    </div>
                    {spectrumKind === 'xrd' && (
                      <>
                        <div className="space-y-1">
                          <label className="block" style={{ color: 'var(--dl-text-secondary)' }}>
                            X 射线波长 λ (nm)
                          </label>
                          <input
                            type="text"
                            value={wavelengthNm}
                            onChange={(e) => setWavelengthNm(e.target.value)}
                            className="w-full rounded-md border px-2 py-1 font-mono tabular-nums outline-none"
                            style={{
                              backgroundColor: 'var(--dl-bg)',
                              borderColor: 'var(--dl-border)',
                              color: 'var(--dl-text)',
                            }}
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="block" style={{ color: 'var(--dl-text-secondary)' }}>
                            Scherrer 常数 K
                          </label>
                          <input
                            type="text"
                            value={scherrerK}
                            onChange={(e) => setScherrerK(e.target.value)}
                            className="w-full rounded-md border px-2 py-1 font-mono tabular-nums outline-none"
                            style={{
                              backgroundColor: 'var(--dl-bg)',
                              borderColor: 'var(--dl-border)',
                              color: 'var(--dl-text)',
                            }}
                          />
                        </div>
                      </>
                    )}
                  </div>
                )}

                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2 text-[12px]">
                    <span className="font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      X / Y 数据（每行两列，制表符/逗号/空格）
                    </span>
                    <span className="tabular-nums" style={{ color: 'var(--dl-text-muted)' }}>
                      {parsedFitCount} 点
                    </span>
                  </div>
                  <textarea
                    rows={8}
                    value={fitXyInput}
                    onChange={(e) => setFitXyInput(e.target.value)}
                    className="w-full rounded-lg border px-3 py-2 text-[12px] font-mono tabular-nums outline-none resize-y leading-relaxed"
                    style={{
                      backgroundColor: 'var(--dl-code-surface)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  />
                  <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    当前示例：{fitDemoNote}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void runCurveFit()}
                    disabled={fitLoading}
                    className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-[13px] font-medium disabled:opacity-60"
                    style={{
                      backgroundColor: 'var(--dl-accent)',
                      color: 'var(--dl-accent-fg)',
                    }}
                  >
                    {fitLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                    {fitLoading ? '拟合中…' : '执行非线性拟合'}
                  </button>
                  <button
                    type="button"
                    onClick={() => loadFitDemo(fitModel)}
                    className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-[12.5px] font-medium"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text-secondary)',
                    }}
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    载入物理示例
                  </button>
                </div>
              </div>

              {/* Right Results Column */}
              <div className="xl:col-span-7 space-y-3 min-w-0">
                {fitError && (
                  <StatusBanner variant="error" title="模型拟合异常" onDismiss={() => setFitError(null)}>
                    {fitError}
                  </StatusBanner>
                )}

                {!fitResult && !fitLoading && (
                  <div
                    className="rounded-xl border p-8"
                    style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                  >
                    <EmptyState
                      icon={<Activity className="h-6 w-6" />}
                      title="等待执行曲线或谱图拟合"
                      description="选择左侧物理模型并载入示例或粘贴实验数据，拟合完成后可一键将曲线、95% 置信带与分峰包络线推送到期刊矢量出图工作台。"
                    />
                  </div>
                )}

                {fitResult && (
                  <>
                    {/* Goodness-of-fit strip */}
                    <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
                      <KpiCard
                        label="决定系数 R²"
                        value={formatNum(fitResult.r2, 5)}
                        badge={
                          <Badge variant={fitResult.converged === false ? 'err' : 'ok'} size="sm">
                            {fitResult.converged === false ? '未收敛' : '已收敛'}
                          </Badge>
                        }
                      />
                      <KpiCard label="调整 R²" value={formatNum(fitResult.r2_adj, 5)} />
                      <KpiCard label="RMSE" value={formatNum(fitResult.rmse, 4)} />
                      <KpiCard label="AIC" value={formatNum(fitResult.aic, 4)} />
                      <KpiCard label="BIC" value={formatNum(fitResult.bic, 4)} />
                    </div>

                    {/* Action strip */}
                    <div
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5"
                      style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                    >
                      <div className="text-[12.5px] leading-snug min-w-0 flex-1" style={{ color: 'var(--dl-text-secondary)' }}>
                        {fitResult.report_snippet_zh || fitResult.report_snippet_en || `${fitResult.model} 拟合已完成。`}
                        {fitResult.R_L != null && (
                          <span className="ml-2 font-mono tabular-nums" style={{ color: 'var(--dl-text)' }}>
                            · R_L = {formatNum(fitResult.R_L, 4)}
                          </span>
                        )}
                        {fitResult.depression_angle_deg != null && (
                          <span className="ml-2 font-mono tabular-nums" style={{ color: 'var(--dl-text)' }}>
                            · 压扁角 = {formatNum(fitResult.depression_angle_deg, 3)}°
                          </span>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                        <button
                          type="button"
                          data-testid="fit-export-repro-zip-btn"
                          disabled={Boolean(exportingZipKey)}
                          onClick={() => void handleExportCurrentFitReproZip()}
                          className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[12px] font-medium cursor-pointer disabled:opacity-50"
                          style={{
                            borderColor: 'var(--dl-border)',
                            backgroundColor: 'var(--dl-bg)',
                            color: 'var(--dl-text)',
                          }}
                        >
                          {exportingZipKey === 'current-fit' ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Download className="h-3.5 w-3.5" />
                          )}
                          导出可复现包 (.zip)
                        </button>
                        <button
                          type="button"
                          onClick={sendFitToFigure}
                          disabled={fitResult.converged === false}
                          className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12.5px] font-medium shrink-0 disabled:opacity-50 cursor-pointer"
                          style={{
                            backgroundColor: 'var(--dl-accent)',
                            color: 'var(--dl-accent-fg)',
                          }}
                        >
                          生成期刊级拟合图 <ArrowRight className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    {/* Parameter Table */}
                    <div
                      className="rounded-xl border overflow-x-auto"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      <div
                        className="px-3 py-2 text-[12px] font-semibold border-b"
                        style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                      >
                        拟合参数与局部线性不确定度
                      </div>
                      <table className="w-full text-[12.5px] tabular-nums">
                        <thead>
                          <tr style={{ color: 'var(--dl-text-muted)' }}>
                            <th className="text-left px-3 py-1.5 font-medium">参数</th>
                            <th className="text-right px-3 py-1.5 font-medium">估值</th>
                            <th className="text-right px-3 py-1.5 font-medium">SE</th>
                            <th className="text-right px-3 py-1.5 font-medium">95% CI</th>
                          </tr>
                        </thead>
                        <tbody>
                          {Object.entries(fitResult.params || {}).map(([name, val]) => (
                            <tr key={name} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                              <td className="px-3 py-1.5 font-mono font-medium">{name}</td>
                              <td className="text-right px-3 py-1.5">{formatNum(val, 5)}</td>
                              <td className="text-right px-3 py-1.5">{formatNum(fitResult.param_se?.[name], 4)}</td>
                              <td className="text-right px-3 py-1.5">{formatCi(fitResult.param_ci95?.[name])}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    {/* Deconvolution Sub-Peak Table */}
                    {Array.isArray(fitResult.peaks) && fitResult.peaks.length > 0 && (
                      <div
                        className="rounded-xl border overflow-x-auto"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                      >
                        <div
                          className="px-3 py-2 text-[12px] font-semibold border-b flex items-center justify-between"
                          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-subtle)' }}
                        >
                          <span>分峰子峰参数表（{fitResult.peak_shape || peakShape}，{fitResult.peaks.length} 峰）</span>
                        </div>
                        <table className="w-full text-[12.5px] tabular-nums">
                          <thead>
                            <tr style={{ color: 'var(--dl-text-muted)' }}>
                              <th className="text-left px-3 py-1.5 font-medium">子峰</th>
                              <th className="text-right px-3 py-1.5 font-medium">中心位置</th>
                              <th className="text-right px-3 py-1.5 font-medium">FWHM</th>
                              <th className="text-right px-3 py-1.5 font-medium">峰高</th>
                              <th className="text-right px-3 py-1.5 font-medium">面积占比 %</th>
                              {fitResult.peaks.some((p) => p.scherrer_nm !== undefined) && (
                                <th className="text-right px-3 py-1.5 font-medium">晶粒尺寸 (nm)</th>
                              )}
                            </tr>
                          </thead>
                          <tbody>
                            {fitResult.peaks.map((pk, idx) => (
                              <tr key={idx} className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                                <td className="px-3 py-1.5 font-medium">Peak {idx + 1}</td>
                                <td className="text-right px-3 py-1.5">{formatNum(pk.center, 5)}</td>
                                <td className="text-right px-3 py-1.5">{formatNum(pk.fwhm, 4)}</td>
                                <td className="text-right px-3 py-1.5">{formatNum(pk.height, 4)}</td>
                                <td className="text-right px-3 py-1.5">{formatNum(pk.area_pct, 4)}%</td>
                                {fitResult.peaks!.some((p) => p.scherrer_nm !== undefined) && (
                                  <td className="text-right px-3 py-1.5">{formatNum(pk.scherrer_nm, 4)}</td>
                                )}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {/* Assumptions / Warnings */}
                    {fitResult.assumptions && fitResult.assumptions.length > 0 && (
                      <div
                        className="rounded-lg border px-3 py-2 text-[12px]"
                        style={{
                          backgroundColor: 'var(--dl-status-info-bg)',
                          borderColor: 'var(--dl-status-info-border)',
                          color: 'var(--dl-status-info)',
                        }}
                      >
                        <ul className="list-disc pl-5 space-y-0.5">
                          {fitResult.assumptions.map((a, i) => (
                            <li key={i}>{a}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* Nature/ACS LaTeX booktabs Three-Line Table */}
                    {fitBooktabsSpec && (
                      <BooktabsExportCard
                        copyPrefix="fit"
                        copiedKey={copiedKey}
                        onCopy={handleCopy}
                        spec={fitBooktabsSpec}
                      />
                    )}

                    <CollapsibleCode
                      title="reproduce.py — 独立纯 NumPy 拟合复现脚本"
                      code={fitResult.reproduce_python || ''}
                      copyKey="fit-repro"
                      copiedKey={copiedKey}
                      onCopy={handleCopy}
                    />
                  </>
                )}
              </div>
            </div>
          </div>
        )}

        {/* ================================================================= */}
        {/* SUB-WORKSPACE 3: 300 DPI Publication Figure Studio                */}
        {/* ================================================================= */}
        {activeTab === 'figure' && (
          <div className="space-y-3.5">
            <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
              {/* Left Control Rail */}
              <div
                className="xl:col-span-4 rounded-xl border p-3.5 space-y-3"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12.5px] font-semibold">出图规格参数</span>
                  <Badge variant="neutral" size="sm">
                    {figSourceLabel}
                  </Badge>
                </div>

                {/* Figure Type */}
                <div className="space-y-1">
                  <label htmlFor="sf-fig-type" className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                    图型（figure_type）
                  </label>
                  <select
                    id="sf-fig-type"
                    value={figType}
                    onChange={(e) => loadDemoSpec(e.target.value as FigureType, false)}
                    className="w-full rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    {FIGURE_TYPE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label} ({opt.desc})
                      </option>
                    ))}
                  </select>
                </div>

                {/* Journal Preset */}
                <div className="space-y-1">
                  <label htmlFor="sf-preset" className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                    期刊版心预设
                  </label>
                  <select
                    id="sf-preset"
                    value={figPreset}
                    onChange={(e) => setFigPreset(e.target.value as JournalPresetId)}
                    className="w-full rounded-lg border px-2.5 py-1.5 text-[12.5px] outline-none"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    {JOURNAL_PRESETS.map((p) => (
                      <option key={p.value} value={p.value}>
                        {p.label}（{p.mm}）
                      </option>
                    ))}
                  </select>
                </div>

                {/* Colorblind-safe Palette */}
                <div className="space-y-1.5">
                  <span className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                    色盲安全色板
                  </span>
                  <div className="grid grid-cols-2 gap-1.5">
                    {PALETTE_OPTIONS.map((pal) => {
                      const active = figPalette === pal.value;
                      return (
                        <button
                          key={pal.value}
                          type="button"
                          onClick={() => setFigPalette(pal.value)}
                          className="rounded-lg border px-2.5 py-1.5 text-left transition-colors"
                          style={{
                            borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                            backgroundColor: active ? 'var(--dl-accent-soft)' : 'var(--dl-bg)',
                          }}
                        >
                          <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text)' }}>
                            {pal.label}
                          </div>
                          <div className="mt-1 flex items-center gap-1">
                            {pal.swatches.map((hex) => (
                              <span
                                key={hex}
                                className="h-2.5 w-2.5 rounded-full border border-black/15"
                                style={{ backgroundColor: hex }}
                              />
                            ))}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Error bar mode for group_comparison */}
                {figType === 'group_comparison' && (
                  <div className="space-y-1">
                    <span className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      误差棒定义
                    </span>
                    <SegmentedControl<ErrorBarMode>
                      value={figErrorBar}
                      onChange={setFigErrorBar}
                      size="sm"
                      mode="radiogroup"
                      options={[
                        { value: 'sd', label: 'SD' },
                        { value: 'sem', label: 'SEM' },
                        { value: 'ci95', label: '95% CI' },
                        { value: 'none', label: '无' },
                      ]}
                    />
                  </div>
                )}

                {/* Title & Axis Labels */}
                <div className="space-y-2">
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <label htmlFor="sf-title" className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        图标题（可选）
                      </label>
                      <label
                        className="inline-flex items-center gap-1.5 text-[11.5px] cursor-pointer select-none"
                        style={{ color: 'var(--dl-text-muted)' }}
                      >
                        <input
                          type="checkbox"
                          data-testid="sf-show-title-toggle"
                          checked={figShowTitle}
                          onChange={(e) => setFigShowTitle(e.target.checked)}
                          style={{ accentColor: 'var(--dl-accent)' }}
                        />
                        画布内显示标题
                      </label>
                    </div>
                    <input
                      id="sf-title"
                      type="text"
                      value={figTitle}
                      onChange={(e) => setFigTitle(e.target.value)}
                      placeholder="投稿版默认不在画布内渲染标题，写入 Caption"
                      className="w-full rounded-md border px-2.5 py-1.5 text-[12.5px] outline-none"
                      style={{
                        backgroundColor: 'var(--dl-bg)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </div>
                  <div className="grid grid-cols-1 gap-2">
                    <div className="space-y-1">
                      <label htmlFor="sf-xlabel" className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        X 轴标签
                      </label>
                      <input
                        id="sf-xlabel"
                        type="text"
                        value={figXLabel}
                        onFocus={() => setUnitTargetAxis('x')}
                        onChange={(e) => setFigXLabel(e.target.value)}
                        className="w-full rounded-md border px-2 py-1 text-[12px] outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: unitTargetAxis === 'x' ? 'var(--dl-accent)' : 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                    <div className="space-y-1">
                      <label htmlFor="sf-ylabel" className="block text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        Y 轴标签
                      </label>
                      <input
                        id="sf-ylabel"
                        type="text"
                        value={figYLabel}
                        onFocus={() => setUnitTargetAxis('y')}
                        onChange={(e) => setFigYLabel(e.target.value)}
                        className="w-full rounded-md border px-2 py-1 text-[12px] outline-none"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: unitTargetAxis === 'y' ? 'var(--dl-accent)' : 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </div>
                  </div>
                  {/* Mixed Chinese-English Scientific Unit Quick Chips */}
                  <div className="space-y-1 pt-0.5">
                    <div className="flex items-center justify-between text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                      <span>高频科学单位快填（当前：{unitTargetAxis === 'y' ? 'Y 轴' : 'X 轴'}）</span>
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {SCIENTIFIC_UNIT_CHIPS.map((chip) => (
                        <button
                          key={chip.value}
                          type="button"
                          data-testid={`sf-unit-chip-${chip.value}`}
                          title={`${chip.hint} — 点击填入${unitTargetAxis === 'y' ? 'Y' : 'X'}轴标签`}
                          onClick={() => {
                            if (unitTargetAxis === 'y') {
                              setFigYLabel((prev) => applyUnitChipToLabel(prev, chip.value));
                            } else {
                              setFigXLabel((prev) => applyUnitChipToLabel(prev, chip.value));
                            }
                          }}
                          className="rounded-md border px-2 py-0.5 text-[11.5px] font-mono transition hover:bg-[var(--dl-hover)]"
                          style={{
                            borderColor: 'var(--dl-border)',
                            backgroundColor: 'var(--dl-subtle)',
                            color: 'var(--dl-text-secondary)',
                          }}
                        >
                          {chip.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                {/* Collapsible raw spec JSON */}
                <div className="border-t pt-2.5" style={{ borderColor: 'var(--dl-border-soft)' }}>
                  <button
                    type="button"
                    onClick={() => setFigJsonOpen((v) => !v)}
                    className="inline-flex items-center gap-1 text-[12px] font-medium"
                    style={{ color: 'var(--dl-text-secondary)' }}
                  >
                    {figJsonOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                    高级数据 JSON 规格
                  </button>
                  {figJsonOpen && (
                    <textarea
                      rows={6}
                      value={figDataJson}
                      onChange={(e) => {
                        setFigDataJson(e.target.value);
                        setFigSourceLabel('手动编辑 JSON');
                      }}
                      className="mt-1.5 w-full rounded-lg border px-2.5 py-2 text-[11.5px] font-mono outline-none resize-y"
                      style={{
                        backgroundColor: 'var(--dl-code-surface)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  )}
                </div>

                {/* Render Actions */}
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => void renderFigureSpec()}
                    disabled={figLoading}
                    className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-[13px] font-medium flex-1 justify-center disabled:opacity-60"
                    style={{
                      backgroundColor: 'var(--dl-accent)',
                      color: 'var(--dl-accent-fg)',
                    }}
                  >
                    {figLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                    {figLoading ? '渲染中…' : '渲染矢量预览'}
                  </button>
                  <button
                    type="button"
                    onClick={() => loadDemoSpec(figType, false)}
                    className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-2 text-[12px] font-medium"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text-secondary)',
                    }}
                  >
                    载入示例
                  </button>
                </div>
              </div>

              {/* Right Live Vector Canvas */}
              <div className="xl:col-span-8 space-y-3 min-w-0">
                {figError && (
                  <StatusBanner
                    variant="error"
                    title="出图操作提示"
                    onDismiss={() => setFigError(null)}
                    action={
                      figResult?.png_base64 ? (
                        <button
                          type="button"
                          onClick={() =>
                            downloadBlob(
                              base64ToBlob(figResult.png_base64!, 'image/png'),
                              `probelab-${figType}-${figPreset}-preview.png`,
                            )
                          }
                          className="rounded-md border border-current/25 px-2 py-0.5 text-[12px] font-medium"
                        >
                          保存预览 PNG
                        </button>
                      ) : undefined
                    }
                  >
                    {figError}
                  </StatusBanner>
                )}

                {saveSuccess && (
                  <StatusBanner variant="success" title="已写入论文工坊（绑定源数据快照 (CSV)）" onDismiss={() => setSaveSuccess(null)}>
                    <span>
                      标签 <code className="font-mono">{saveSuccess.label}</code>
                      {saveSuccess.path ? ` · 文件：${saveSuccess.path}` : ''}
                    </span>
                    {saveSuccess.latex && (
                      <button
                        type="button"
                        onClick={() => void handleCopy('latex-snippet', saveSuccess.latex!)}
                        className="ml-2 inline-flex items-center gap-1 rounded border border-current/25 px-1.5 py-0.5 text-[11.5px] font-medium"
                      >
                        {copiedKey === 'latex-snippet' ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                        复制 LaTeX
                      </button>
                    )}
                  </StatusBanner>
                )}

                <div
                  className="rounded-xl border overflow-hidden"
                  style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                >
                  <div
                    className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2 border-b text-[12px]"
                    style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-secondary)' }}
                  >
                    <span className="font-medium tabular-nums">
                      {activePresetMeta.label} · {figResult?.width_mm && figResult?.height_mm ? `${figResult.width_mm} × ${figResult.height_mm} mm` : activePresetMeta.mm} · {figResult?.dpi ?? 300} DPI
                    </span>
                    <span className="font-mono">{figPalette}</span>
                  </div>

                  {/* Crisp white paper container for accurate ink/tick inspection in both light & dark themes */}
                  <div
                    className="p-5 flex items-center justify-center min-h-[300px]"
                    style={{ backgroundColor: 'var(--dl-subtle)' }}
                  >
                    {sanitizedSvg ? (
                      <div
                        className="bg-white rounded-lg border p-3 w-full max-w-[680px] flex items-center justify-center [&>svg]:w-full [&>svg]:h-auto"
                        style={{ borderColor: 'var(--dl-border)' }}
                        dangerouslySetInnerHTML={{ __html: sanitizedSvg }}
                      />
                    ) : figResult?.png_base64 ? (
                      <img
                        src={`data:image/png;base64,${figResult.png_base64}`}
                        alt="出版级图表预览"
                        className="bg-white rounded-lg border max-w-full h-auto"
                        style={{ borderColor: 'var(--dl-border)' }}
                      />
                    ) : (
                      <div className="bg-white rounded-lg border p-8 w-full max-w-[620px]" style={{ borderColor: 'var(--dl-border)', color: '#1c1c21' }}>
                        <EmptyState
                          icon={<ImageIcon className="h-6 w-6" />}
                          title="白底科研画纸就绪"
                          description="点击左侧「渲染矢量预览」，或从「假设检验」/「动力学与谱图拟合」一键传入数据生成 SVG 与 300 DPI 图像。"
                        />
                      </div>
                    )}
                  </div>
                </div>

                {/* Caption & Warnings */}
                {(figResult?.caption_suggestion || figResult?.caption_en) && (
                  <div
                    className="rounded-lg border px-3.5 py-2.5 flex items-start justify-between gap-3 text-[12.5px]"
                    style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="text-[11.5px] font-semibold" style={{ color: 'var(--dl-text-muted)' }}>
                        建议图注（Caption）
                      </div>
                      <p className="leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                        {figResult.caption_zh || figResult.caption_suggestion || figResult.caption_en}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        void handleCopy('fig-caption', figResult.caption_suggestion || figResult.caption_en || '')
                      }
                      className="inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[12px] font-medium shrink-0"
                      style={{
                        borderColor: 'var(--dl-border)',
                        backgroundColor: 'var(--dl-bg)',
                        color: 'var(--dl-text-secondary)',
                      }}
                    >
                      {copiedKey === 'fig-caption' ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                      {copiedKey === 'fig-caption' ? '已复制' : '复制 EN'}
                    </button>
                  </div>
                )}

                {figResult?.warnings && figResult.warnings.length > 0 && (
                  <StatusBanner variant="warning" title="排版与数据提醒">
                    {figResult.warnings.join('；')}
                  </StatusBanner>
                )}

                {/* Collapsible Matplotlib Script */}
                <CollapsibleCode
                  title="figure.py — 可编辑 Matplotlib 矢量复现脚本"
                  code={figResult?.matplotlib_script || ''}
                  copyKey="fig-mpl"
                  copiedKey={copiedKey}
                  onCopy={handleCopy}
                />
              </div>
            </div>

            {/* Bottom Export & Paper Studio Persistence Bar */}
            <div
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5"
              style={{ backgroundColor: 'var(--dl-sidebar-card)', borderColor: 'var(--dl-border)' }}
            >
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={handleDownloadSvg}
                  disabled={!sanitizedSvg}
                  className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-[12.5px] font-medium disabled:opacity-50"
                  style={{
                    backgroundColor: 'var(--dl-bg)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text)',
                  }}
                >
                  <Download className="h-3.5 w-3.5" />
                  下载矢量 SVG
                </button>
                <button
                  type="button"
                  onClick={() => void handleExportPng()}
                  disabled={figExportingPng}
                  className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-[12.5px] font-medium disabled:opacity-50"
                  style={{
                    backgroundColor: 'var(--dl-bg)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text)',
                  }}
                >
                  {figExportingPng ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                  下载 300 DPI PNG
                </button>
                <button
                  type="button"
                  onClick={() => void handleCopy('mpl-bar', figResult?.matplotlib_script || '')}
                  disabled={!figResult?.matplotlib_script}
                  className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-[12.5px] font-medium disabled:opacity-50"
                  style={{
                    backgroundColor: 'var(--dl-bg)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text-secondary)',
                  }}
                >
                  {copiedKey === 'mpl-bar' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                  {copiedKey === 'mpl-bar' ? '已复制脚本' : '复制可编辑 Matplotlib 脚本'}
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {papers.length > 0 ? (
                  <>
                    <select
                      aria-label="选择目标论文草稿"
                      value={targetPaperId}
                      onChange={(e) => setTargetPaperId(e.target.value)}
                      className="rounded-lg border px-2.5 py-1.5 text-[12.5px] max-w-[200px] outline-none"
                      style={{
                        backgroundColor: 'var(--dl-bg)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    >
                      {papers.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.title}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      value={paperFigureLabel}
                      onChange={(e) => setPaperFigureLabel(e.target.value)}
                      aria-label="图表 LaTeX 标签"
                      placeholder="fig:result"
                      className="w-28 rounded-lg border px-2 py-1.5 text-[12px] font-mono outline-none"
                      style={{
                        backgroundColor: 'var(--dl-bg)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    />
                  </>
                ) : (
                  <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                    当前项目暂无论文草稿
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => void handleSaveToPaper()}
                  disabled={savingToPaper || papers.length === 0}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12.5px] font-medium disabled:opacity-50"
                  style={{
                    backgroundColor: 'var(--dl-accent)',
                    color: 'var(--dl-accent-fg)',
                  }}
                >
                  {savingToPaper ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FilePlus2 className="h-3.5 w-3.5" />}
                  插入论文工坊（绑定源数据快照 (CSV)）
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
};

export default StatsFigureStudioPanel;
