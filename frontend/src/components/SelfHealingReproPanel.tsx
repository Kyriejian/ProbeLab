import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ClipboardCheck,
  Code2,
  Copy,
  Database,
  FileSpreadsheet,
  FlaskConical,
  GitCompare,
  Loader2,
  Play,
  ShieldAlert,
  ShieldCheck,
  Upload,
  Wrench,
  XCircle,
} from 'lucide-react';
import {
  apiResearchR5,
  type DataProfileResult,
  type DualVerifyMetricComparison,
  type DualVerifyResult,
  type DualVerifyVerdict,
  type FalsificationThresholdRule,
  type HypothesisWritebackResult,
  type ProfiledColumn,
  type RecommendedAnalysis,
  type RepairLogEntry,
  type ReproExecutionReport,
  type ReproRunStatus,
  type ReproTaskSpec,
  type ReproTaskType,
  type SelfHealingRunResult,
  type ThresholdOp,
} from '../apiResearchR5';
import { Badge, type BadgeVariant } from './ui/Badge';
import { StatusBanner } from './ui/StatusBanner';
import { ToggleSwitch } from './ui/ToggleSwitch';

export interface SelfHealingReproPanelProps {
  projectId: string;
  hypotheses?: Array<{ id: string; title: string; status?: string }>;
  onWritebackDone?: (hypothesisId: string, verdict: string) => void;
  className?: string;
}

const TASK_OPTIONS: Array<{ value: ReproTaskType; label: string; desc: string }> = [
  { value: 'summary_stats', label: '描述统计', desc: '均值、标准差、中位数与分位区间' },
  { value: 'group_diff', label: '组间差异', desc: '分组均值、ANOVA F 与 Welch t / Cohen d' },
  { value: 'correlation', label: '相关性分析', desc: 'Pearson r 与 Spearman rho 秩相关' },
  { value: 'linear_regression', label: '线性回归', desc: 'OLS 斜率、截距、R2、RMSE、MAE' },
  { value: 'classification_eval', label: '分类评估', desc: '准确率、Macro-F1 与混淆矩阵核验' },
  { value: 'regression_eval', label: '回归评估', desc: '真实值/预测值 RMSE、MAE、MSE、R2' },
  { value: 'pca_variance', label: '主成分方差', desc: '协方差特征分解与 SVD 方差解释率' },
];

const ERROR_CLASS_LABELS: Record<string, string> = {
  timeout_error: '执行超时',
  missing_optional_package: '缺少可选依赖包',
  encoding_delimiter_error: '编码或分隔符不匹配',
  column_name_mismatch: '列名不匹配',
  nan_inf_or_dirty_numeric: '非数值或缺失值异常',
  zero_division_or_singular: '零方差或矩阵奇异',
  syntax_or_runtime_error: '语法或运行时异常',
};

const COL_TYPE_LABELS: Record<string, string> = {
  numeric: '数值',
  categorical: '分类',
  id_like: '编号',
  text: '文本',
};

const DELIMITER_LABELS: Record<string, string> = {
  ',': '逗号 (CSV)',
  '\t': '制表符 (TSV)',
  ';': '分号 (;)',
  '|': '竖线 (|)',
  whitespace: '空白分隔',
};

const THRESHOLD_OPS: Array<{ value: ThresholdOp; label: string }> = [
  { value: '>=', label: '>=' },
  { value: '>', label: '>' },
  { value: '<=', label: '<=' },
  { value: '<', label: '<' },
  { value: '==', label: '==' },
  { value: 'abs_diff_le', label: '误差 <= tol' },
];

const HYPOTHESIS_VERDICT_LABELS: Record<string, { label: string; variant: BadgeVariant }> = {
  validated: { label: '已验证 (validated)', variant: 'ok' },
  falsified: { label: '已证伪 (falsified)', variant: 'err' },
  inconclusive: { label: '证据不足 (inconclusive)', variant: 'warn' },
};

function formatNumber(val: number | null | undefined, digits = 6): string {
  if (val === null || val === undefined || typeof val !== 'number' || !Number.isFinite(val)) {
    return '—';
  }
  const abs = Math.abs(val);
  if (abs === 0) return '0';
  if (abs < 1e-4 || abs >= 1e6) return val.toExponential(3);
  return Number(val.toPrecision(digits)).toString();
}

function formatDiff(val: number | null | undefined): string {
  if (val === null || val === undefined || typeof val !== 'number' || !Number.isFinite(val)) {
    return '—';
  }
  if (val === 0) return '0';
  if (Math.abs(val) < 1e-3 || Math.abs(val) >= 1e5) return val.toExponential(2);
  return val.toFixed(6).replace(/\.?0+$/, '');
}

function formatPercent(val: number | null | undefined): string {
  if (val === null || val === undefined || typeof val !== 'number' || !Number.isFinite(val)) {
    return '—';
  }
  return `${(val * 100).toFixed(1)}%`;
}

function formatBytes(bytes?: number): string {
  if (!bytes || !Number.isFinite(bytes)) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function getDualVerifyMeta(verdict?: DualVerifyVerdict | string | null): {
  label: string;
  variant: BadgeVariant;
} {
  switch (verdict) {
    case 'verified_match':
      return { label: '双算法一致', variant: 'ok' };
    case 'minor_drift':
      return { label: '轻微漂移', variant: 'warn' };
    case 'mismatch':
      return { label: '存在偏差', variant: 'err' };
    default:
      return { label: '未执行双算法核验', variant: 'neutral' };
  }
}

function getExecutionStatusMeta(
  status: ReproRunStatus | string | undefined,
  repairCount: number,
): { label: string; variant: BadgeVariant } {
  if (status === 'passed') {
    return { label: '首轮通过', variant: 'ok' };
  }
  if (status === 'repaired_and_passed') {
    return {
      label: `自修复后通过 (共 ${repairCount} 轮)`,
      variant: 'ok',
    };
  }
  return { label: '复算失败（已达上限）', variant: 'err' };
}

function normalizeRunResult(raw: SelfHealingRunResult | null): {
  profile: DataProfileResult | null;
  execution: ReproExecutionReport | null;
  repairLog: RepairLogEntry[];
  dualVerify: DualVerifyResult | null;
  reproduceScript: string;
  datasetSha256: string;
  status: ReproRunStatus | undefined;
  repairAttempts: number;
  metrics: Record<string, number>;
} {
  if (!raw) {
    return {
      profile: null,
      execution: null,
      repairLog: [],
      dualVerify: null,
      reproduceScript: '',
      datasetSha256: '',
      status: undefined,
      repairAttempts: 0,
      metrics: {},
    };
  }
  const execution = raw.execution ?? null;
  const repairLog = Array.isArray(raw.repair_log)
    ? raw.repair_log
    : Array.isArray(execution?.repair_log)
      ? execution.repair_log
      : [];
  const dualVerify = raw.dual_verify ?? raw.dual_verification ?? null;
  const reproduceScript =
    raw.reproduce_script ?? raw.final_script ?? execution?.final_script ?? '';
  const datasetSha256 =
    raw.dataset_sha256 ??
    execution?.dataset_sha256 ??
    dualVerify?.dataset_sha256 ??
    raw.profile?.sha256 ??
    '';
  const status = (execution?.status ?? raw.status) as ReproRunStatus | undefined;
  const repairAttempts =
    typeof execution?.repair_attempts === 'number'
      ? execution.repair_attempts
      : typeof raw.repair_attempts === 'number'
        ? raw.repair_attempts
        : repairLog.length;
  const metrics =
    execution?.metrics ??
    execution?.results?.metrics ??
    raw.metrics ??
    raw.results?.metrics ??
    {};

  return {
    profile: raw.profile ?? null,
    execution,
    repairLog,
    dualVerify,
    reproduceScript,
    datasetSha256,
    status,
    repairAttempts,
    metrics,
  };
}

function getColumnTypeVariant(colType: string): BadgeVariant {
  switch (colType) {
    case 'numeric':
      return 'info';
    case 'categorical':
      return 'accent';
    case 'id_like':
      return 'neutral';
    default:
      return 'neutral';
  }
}

function formatRecommendationColumns(rec: RecommendedAnalysis): string {
  const spec = rec.suggested_spec;
  if (!spec) return '';
  if (spec.x_col && spec.y_col) return `${spec.x_col} → ${spec.y_col}`;
  if (spec.group_col && spec.value_col) return `${spec.group_col} → ${spec.value_col}`;
  if (spec.y_true_col && spec.y_pred_col) return `${spec.y_true_col} vs ${spec.y_pred_col}`;
  if (Array.isArray(spec.columns) && spec.columns.length > 0) {
    if (spec.columns.length <= 2) return spec.columns.join(', ');
    return `${spec.columns[0]}, ${spec.columns[1]} +${spec.columns.length - 2}`;
  }
  return '';
}

export const SelfHealingReproPanel: React.FC<SelfHealingReproPanelProps> = ({
  projectId,
  hypotheses = [],
  onWritebackDone,
  className = '',
}) => {
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Step 1: file & profile state
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isProfiling, setIsProfiling] = useState(false);
  const [profile, setProfile] = useState<DataProfileResult | null>(null);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [shaCopied, setShaCopied] = useState(false);

  // Step 2: task configuration state
  const [taskType, setTaskType] = useState<ReproTaskType>('summary_stats');
  const [selectedCols, setSelectedCols] = useState<string[]>([]);
  const [groupCol, setGroupCol] = useState('');
  const [valueCol, setValueCol] = useState('');
  const [xCol, setXCol] = useState('');
  const [yCol, setYCol] = useState('');
  const [yTrueCol, setYTrueCol] = useState('');
  const [yPredCol, setYPredCol] = useState('');
  const [standardize, setStandardize] = useState(false);
  const [maxRepairs, setMaxRepairs] = useState(3);
  const [isRunning, setIsRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  // Step 3: auditable results state
  const [runResult, setRunResult] = useState<SelfHealingRunResult | null>(null);
  const [repairLogOpen, setRepairLogOpen] = useState(false);
  const [scriptOpen, setScriptOpen] = useState(false);
  const [scriptCopied, setScriptCopied] = useState(false);
  const [expandedStderr, setExpandedStderr] = useState<Record<number, boolean>>({});

  // Hypothesis writeback state
  const [selectedHypothesisId, setSelectedHypothesisId] = useState('');
  const [useThreshold, setUseThreshold] = useState(false);
  const [thresholdMetric, setThresholdMetric] = useState('');
  const [thresholdOp, setThresholdOp] = useState<ThresholdOp>('>=');
  const [thresholdTarget, setThresholdTarget] = useState('');
  const [thresholdTol, setThresholdTol] = useState('1e-4');
  const [isWritingBack, setIsWritingBack] = useState(false);
  const [writebackError, setWritebackError] = useState<string | null>(null);
  const [writebackResult, setWritebackResult] = useState<HypothesisWritebackResult | null>(null);

  const normalized = useMemo(() => normalizeRunResult(runResult), [runResult]);

  const effectiveProfile = profile ?? normalized.profile;
  const allColumns = useMemo<ProfiledColumn[]>(
    () => (Array.isArray(effectiveProfile?.columns) ? effectiveProfile.columns : []),
    [effectiveProfile],
  );
  const columnNames = useMemo<string[]>(
    () =>
      allColumns.length > 0
        ? allColumns.map((c) => c.column)
        : Array.isArray(effectiveProfile?.column_names)
          ? effectiveProfile.column_names
          : [],
    [allColumns, effectiveProfile],
  );
  const numericColumnNames = useMemo<string[]>(
    () => allColumns.filter((c) => c.type === 'numeric').map((c) => c.column),
    [allColumns],
  );
  const categoricalColumnNames = useMemo<string[]>(
    () => allColumns.filter((c) => c.type === 'categorical').map((c) => c.column),
    [allColumns],
  );

  // Sync default hypothesis selection when hypotheses prop updates
  useEffect(() => {
    if (!selectedHypothesisId && hypotheses.length > 0) {
      setSelectedHypothesisId(hypotheses[0].id);
    } else if (
      selectedHypothesisId &&
      hypotheses.length > 0 &&
      !hypotheses.some((h) => h.id === selectedHypothesisId)
    ) {
      setSelectedHypothesisId(hypotheses[0].id);
    }
  }, [hypotheses, selectedHypothesisId]);

  const applyDefaultColumnsFromProfile = useCallback((prof: DataProfileResult) => {
    const cols = Array.isArray(prof.columns) ? prof.columns : [];
    const nums = cols.filter((c) => c.type === 'numeric').map((c) => c.column);
    const cats = cols.filter((c) => c.type === 'categorical').map((c) => c.column);
    const fallbackAll = cols.length > 0 ? cols.map((c) => c.column) : (prof.column_names ?? []);

    setSelectedCols(nums.length > 0 ? nums.slice(0, 8) : fallbackAll.slice(0, 8));
    setGroupCol(cats[0] ?? fallbackAll[0] ?? '');
    setValueCol(nums[0] ?? fallbackAll[1] ?? fallbackAll[0] ?? '');
    setXCol(nums[0] ?? fallbackAll[0] ?? '');
    setYCol(nums[1] ?? nums[0] ?? fallbackAll[1] ?? fallbackAll[0] ?? '');
    setYTrueCol(fallbackAll[0] ?? '');
    setYPredCol(fallbackAll[1] ?? fallbackAll[0] ?? '');

    const firstRec = prof.recommended_analyses?.[0];
    if (firstRec?.suggested_spec) {
      const spec = firstRec.suggested_spec;
      if (spec.task_type && spec.task_type !== 'custom_script') {
        setTaskType(spec.task_type);
      }
      if (Array.isArray(spec.columns) && spec.columns.length > 0) setSelectedCols(spec.columns);
      if (spec.group_col) setGroupCol(spec.group_col);
      if (spec.value_col) setValueCol(spec.value_col);
      if (spec.x_col) setXCol(spec.x_col);
      if (spec.y_col) setYCol(spec.y_col);
      if (spec.y_true_col) setYTrueCol(spec.y_true_col);
      if (spec.y_pred_col) setYPredCol(spec.y_pred_col);
    }
  }, []);

  const handleFileSelect = useCallback(
    async (file: File | null) => {
      if (!file) return;
      setSelectedFile(file);
      setProfileError(null);
      setRunError(null);
      setRunResult(null);
      setWritebackResult(null);
      setWritebackError(null);
      setIsProfiling(true);
      try {
        const res = await apiResearchR5.profileCsv(file);
        setProfile(res);
        applyDefaultColumnsFromProfile(res);
      } catch (err) {
        setProfile(null);
        setProfileError(err instanceof Error ? err.message : '数据剖析失败，请检查文件格式。');
      } finally {
        setIsProfiling(false);
      }
    },
    [applyDefaultColumnsFromProfile],
  );

  const handleApplyRecommendation = useCallback((rec: RecommendedAnalysis) => {
    const spec = rec.suggested_spec;
    const nextTask = (spec?.task_type || rec.repro_task_type || 'summary_stats') as ReproTaskType;
    if (nextTask !== 'custom_script') {
      setTaskType(nextTask);
    }
    if (Array.isArray(spec?.columns) && spec.columns.length > 0) setSelectedCols(spec.columns);
    if (spec?.group_col) setGroupCol(spec.group_col);
    if (spec?.value_col) setValueCol(spec.value_col);
    if (spec?.x_col) setXCol(spec.x_col);
    if (spec?.y_col) setYCol(spec.y_col);
    if (spec?.y_true_col) setYTrueCol(spec.y_true_col);
    if (spec?.y_pred_col) setYPredCol(spec.y_pred_col);
    if (typeof spec?.standardize === 'boolean') setStandardize(spec.standardize);
  }, []);

  const toggleMultiCol = useCallback((col: string) => {
    setSelectedCols((prev) =>
      prev.includes(col) ? prev.filter((c) => c !== col) : [...prev, col],
    );
  }, []);

  const buildTaskSpec = useCallback((): { spec: ReproTaskSpec | null; error?: string } => {
    if (taskType === 'summary_stats') {
      if (selectedCols.length === 0) return { spec: null, error: '请至少选择 1 个数值列。' };
      return { spec: { task_type: taskType, columns: selectedCols } };
    }
    if (taskType === 'pca_variance') {
      if (selectedCols.length < 2) return { spec: null, error: '主成分方差分析至少需要 2 个数值列。' };
      return { spec: { task_type: taskType, columns: selectedCols, standardize } };
    }
    if (taskType === 'group_diff') {
      if (!groupCol || !valueCol) return { spec: null, error: '请选择分组列与数值列。' };
      return { spec: { task_type: taskType, group_col: groupCol, value_col: valueCol } };
    }
    if (taskType === 'correlation' || taskType === 'linear_regression') {
      if (!xCol || !yCol) return { spec: null, error: '请选择自变量 X 列与因变量 Y 列。' };
      return { spec: { task_type: taskType, x_col: xCol, y_col: yCol } };
    }
    if (taskType === 'classification_eval' || taskType === 'regression_eval') {
      if (!yTrueCol || !yPredCol) return { spec: null, error: '请选择真实值列与预测值列。' };
      return { spec: { task_type: taskType, y_true_col: yTrueCol, y_pred_col: yPredCol } };
    }
    return { spec: { task_type: taskType } };
  }, [groupCol, selectedCols, standardize, taskType, valueCol, xCol, yCol, yPredCol, yTrueCol]);

  const handleRunRepro = useCallback(async () => {
    if (!selectedFile) {
      setRunError('请先上传 CSV 或 TSV 数据文件。');
      return;
    }
    const { spec, error } = buildTaskSpec();
    if (!spec) {
      setRunError(error ?? '任务参数不完整。');
      return;
    }
    setRunError(null);
    setWritebackResult(null);
    setWritebackError(null);
    setIsRunning(true);
    try {
      const res = await apiResearchR5.runSelfHealingRepro({
        file: selectedFile,
        task_spec: spec,
        max_repairs: maxRepairs,
        project_id: projectId,
      });
      setRunResult(res);
      const norm = normalizeRunResult(res);
      if (norm.repairLog.length > 0 && norm.status !== 'passed') {
        setRepairLogOpen(true);
      } else {
        setRepairLogOpen(false);
      }
      const metricKeys = Object.keys(norm.metrics);
      if (metricKeys.length > 0) {
        setThresholdMetric(metricKeys[0]);
      } else if (norm.dualVerify?.metrics_comparison?.[0]?.metric) {
        setThresholdMetric(norm.dualVerify.metrics_comparison[0].metric);
      }
    } catch (err) {
      setRunError(err instanceof Error ? err.message : '双算法复算执行失败。');
    } finally {
      setIsRunning(false);
    }
  }, [buildTaskSpec, maxRepairs, projectId, selectedFile]);

  const handleCopyText = useCallback(async (text: string, onCopied: (flag: boolean) => void) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      onCopied(true);
      window.setTimeout(() => onCopied(false), 1800);
    } catch {
      // Clipboard API may be unavailable in restricted contexts.
    }
  }, []);

  const metricRows = useMemo<DualVerifyMetricComparison[]>(() => {
    if (normalized.dualVerify?.metrics_comparison?.length) {
      return normalized.dualVerify.metrics_comparison;
    }
    return Object.entries(normalized.metrics).map(([metric, val]) => ({
      metric,
      primary: val,
      secondary: null,
      abs_diff: null,
      rel_diff: null,
      status: 'unverified',
    }));
  }, [normalized.dualVerify, normalized.metrics]);

  const metricOptions = useMemo(() => {
    const set = new Set<string>(Object.keys(normalized.metrics));
    for (const row of metricRows) {
      if (row.metric) set.add(row.metric);
    }
    return Array.from(set);
  }, [metricRows, normalized.metrics]);

  const mustDowngradeToInconclusive = useMemo(() => {
    if (!runResult) return false;
    const passed = normalized.status === 'passed' || normalized.status === 'repaired_and_passed';
    if (!passed) return true;
    if (normalized.dualVerify?.verdict === 'mismatch') return true;
    return false;
  }, [normalized.dualVerify?.verdict, normalized.status, runResult]);

  const handleWriteback = useCallback(async () => {
    if (!runResult) return;
    if (!selectedHypothesisId) {
      setWritebackError('请选择要回写的项目假说卡。');
      return;
    }
    let thresholdRule: FalsificationThresholdRule | null = null;
    if (useThreshold) {
      const m = thresholdMetric.trim();
      const t = Number(thresholdTarget);
      if (!m || !Number.isFinite(t) || thresholdTarget.trim() === '') {
        setWritebackError('启用定量证伪阈值时，请填写有效的指标名与目标数值。');
        return;
      }
      thresholdRule = { metric: m, op: thresholdOp, target: t };
      if (thresholdOp === '==' || thresholdOp === 'abs_diff_le') {
        const tol = Number(thresholdTol);
        if (Number.isFinite(tol) && tol >= 0) {
          thresholdRule.tol = tol;
        }
      }
    }

    setWritebackError(null);
    setWritebackResult(null);
    setIsWritingBack(true);
    try {
      const payloadReport = normalized.execution
        ? {
            ...normalized.execution,
            dual_verify: normalized.dualVerify,
            dual_verification: normalized.dualVerify,
            dataset_sha256: normalized.datasetSha256,
            repair_log: normalized.repairLog,
          }
        : runResult;

      const res = await apiResearchR5.writebackReproToHypothesis({
        project_id: projectId,
        hypothesis_id: selectedHypothesisId,
        repro_report: payloadReport,
        threshold_rule: thresholdRule,
      });
      setWritebackResult(res);
      onWritebackDone?.(selectedHypothesisId, res.verdict);
    } catch (err) {
      setWritebackError(err instanceof Error ? err.message : '回写假说卡失败。');
    } finally {
      setIsWritingBack(false);
    }
  }, [
    normalized.datasetSha256,
    normalized.dualVerify,
    normalized.execution,
    normalized.repairLog,
    onWritebackDone,
    projectId,
    runResult,
    selectedHypothesisId,
    thresholdMetric,
    thresholdOp,
    thresholdTarget,
    thresholdTol,
    useThreshold,
  ]);

  const execStatusMeta = getExecutionStatusMeta(normalized.status, normalized.repairAttempts);
  const dualMeta = getDualVerifyMeta(normalized.dualVerify?.verdict);
  const qualityWarnings = effectiveProfile?.quality_warnings ?? [];
  const recommendations = useMemo(() => {
    const raw = effectiveProfile?.recommended_analyses ?? [];
    const seen = new Map<string, number>();
    const out: RecommendedAnalysis[] = [];
    const rank = (c?: string) => (c === 'high' ? 3 : c === 'medium' ? 2 : 1);
    for (const rec of raw) {
      const taskKey = rec.suggested_spec?.task_type || rec.repro_task_type || rec.task_type;
      const colHint = formatRecommendationColumns(rec);
      const dedupeKey = `${taskKey}::${colHint}`;
      const existingIdx = seen.get(dedupeKey);
      if (existingIdx !== undefined) {
        if (rank(rec.confidence) > rank(out[existingIdx].confidence)) {
          out[existingIdx] = rec;
        }
        continue;
      }
      seen.set(dedupeKey, out.length);
      out.push(rec);
    }
    return out;
  }, [effectiveProfile?.recommended_analyses]);
  const commentCount = effectiveProfile?.comment_lines?.length ?? 0;

  return (
    <section
      className={`flex flex-col gap-4 rounded-xl border p-4 ${className}`}
      style={{
        backgroundColor: 'var(--dl-bg)',
        borderColor: 'var(--dl-border)',
        color: 'var(--dl-text)',
      }}
    >
      {/* Header */}
      <div
        className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b"
        style={{ borderColor: 'var(--dl-border-soft)' }}
      >
        <div className="flex items-center gap-2 min-w-0">
          <div
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border"
            style={{
              backgroundColor: 'var(--dl-subtle)',
              borderColor: 'var(--dl-border)',
              color: 'var(--dl-text)',
            }}
          >
            <GitCompare className="h-3.5 w-3.5" />
          </div>
          <div className="min-w-0">
            <h3 className="text-[13.5px] font-semibold leading-tight truncate">
              通用数据剖析与双算法自修复复现
            </h3>
            <p className="text-[12px] leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
              自动识别编码与物理单位 · 独立双算法交叉验算 · 闭环回写假说证伪状态
            </p>
          </div>
        </div>
        {effectiveProfile?.sha256 && (
          <Badge variant="neutral" mono title={effectiveProfile.sha256}>
            SHA-256 {effectiveProfile.sha256.slice(0, 12)}
          </Badge>
        )}
      </div>

      {/* Step 1: CSV/TSV Upload & Data Profiling */}
      <div className="flex flex-col gap-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <span
              className="inline-flex h-5 w-5 items-center justify-center rounded-[5px] border text-[11.5px] font-semibold dl-tabular"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            >
              1
            </span>
            <span className="text-[12.5px] font-semibold">数据文件与自动剖析</span>
          </div>
          {selectedFile && (
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="dl-interactive inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[12px] font-medium cursor-pointer"
              style={{
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text-secondary)',
                backgroundColor: 'var(--dl-bg)',
              }}
            >
              <Upload className="h-3 w-3" />
              更换文件
            </button>
          )}
        </div>

        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,.tsv,.txt,.dat,text/csv,text/tab-separated-values"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0] ?? null;
            void handleFileSelect(f);
            e.target.value = '';
          }}
        />

        {!selectedFile && (
          <div
            role="button"
            tabIndex={0}
            onClick={() => fileInputRef.current?.click()}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setIsDragging(false);
              const f = e.dataTransfer.files?.[0] ?? null;
              void handleFileSelect(f);
            }}
            className="flex flex-col items-center justify-center gap-1.5 rounded-lg border border-dashed px-4 py-6 text-center cursor-pointer transition-colors"
            style={{
              borderColor: isDragging ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
              backgroundColor: isDragging ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
            }}
          >
            <FileSpreadsheet className="h-5 w-5" style={{ color: 'var(--dl-text-muted)' }} />
            <div className="text-[12.5px] font-medium">
              拖拽或点击选择本地 <span className="font-mono">.csv</span> /{' '}
              <span className="font-mono">.tsv</span> 实验数据表
            </div>
            <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              自动剥离仪器注释头，支持 UTF-8 / GBK / GB18030 与括号/方括号/斜杠物理单位提取
            </div>
          </div>
        )}

        {isProfiling && (
          <div
            className="flex items-center gap-2 rounded-lg border px-3 py-2.5 text-[12.5px]"
            style={{
              backgroundColor: 'var(--dl-subtle)',
              borderColor: 'var(--dl-border)',
              color: 'var(--dl-text-secondary)',
            }}
          >
            <Loader2 className="h-4 w-4 animate-spin shrink-0" />
            <span>正在剖析 {selectedFile?.name ?? '数据文件'}…</span>
          </div>
        )}

        {profileError && (
          <StatusBanner variant="error" title="数据剖析失败">
            {profileError}
          </StatusBanner>
        )}

        {effectiveProfile && !isProfiling && (
          <div
            className="flex flex-col gap-3 rounded-lg border p-3"
            style={{
              backgroundColor: 'var(--dl-card)',
              borderColor: 'var(--dl-border)',
            }}
          >
            {/* Compact Dataset Metadata Bar */}
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[12px]">
              <div className="flex items-center gap-1.5 min-w-0 font-medium">
                <Database className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                <span className="truncate">{effectiveProfile.file_name}</span>
                {effectiveProfile.file_size_bytes ? (
                  <span style={{ color: 'var(--dl-text-muted)' }}>
                    ({formatBytes(effectiveProfile.file_size_bytes)})
                  </span>
                ) : null}
              </div>
              <span className="dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
                编码 <strong className="font-mono font-medium">{effectiveProfile.encoding}</strong>
              </span>
              <span style={{ color: 'var(--dl-text-secondary)' }}>
                分隔符{' '}
                <strong className="font-medium">
                  {DELIMITER_LABELS[effectiveProfile.delimiter] ?? effectiveProfile.delimiter}
                </strong>
              </span>
              <span className="dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
                维度{' '}
                <strong className="font-mono font-medium">
                  {effectiveProfile.n_rows} × {effectiveProfile.n_cols}
                </strong>
              </span>
              {commentCount > 0 && (
                <Badge variant="neutral">已剥离 {commentCount} 行注释</Badge>
              )}
              {(effectiveProfile.duplicate_row_count ?? 0) > 0 && (
                <Badge variant="warn">重复行 {effectiveProfile.duplicate_row_count}</Badge>
              )}
              <button
                type="button"
                onClick={() => void handleCopyText(effectiveProfile.sha256, setShaCopied)}
                className="dl-interactive ml-auto inline-flex items-center gap-1 rounded-[5px] border px-1.5 py-0.5 font-mono text-[11.5px] cursor-pointer"
                style={{
                  borderColor: 'var(--dl-border)',
                  backgroundColor: 'var(--dl-subtle)',
                  color: 'var(--dl-text-secondary)',
                }}
                title={`复制完整 SHA-256：${effectiveProfile.sha256}`}
              >
                {shaCopied ? (
                  <>
                    <Check className="h-3 w-3" style={{ color: 'var(--dl-status-ok)' }} />
                    <span>已复制指纹</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" />
                    <span>{effectiveProfile.sha256.slice(0, 12)}</span>
                  </>
                )}
              </button>
            </div>

            {/* Column Manifest Table */}
            {allColumns.length > 0 && (
              <div
                className="overflow-x-auto rounded-md border"
                style={{ borderColor: 'var(--dl-border-soft)' }}
              >
                <table className="w-full border-collapse text-left text-[12px]">
                  <thead>
                    <tr
                      className="border-b"
                      style={{
                        backgroundColor: 'var(--dl-subtle)',
                        borderColor: 'var(--dl-border-soft)',
                        color: 'var(--dl-text-secondary)',
                      }}
                    >
                      <th className="py-1.5 px-2.5 font-medium">列名 / 单位</th>
                      <th className="py-1.5 px-2 font-medium whitespace-nowrap">类型</th>
                      <th className="py-1.5 px-2 font-medium text-right whitespace-nowrap">缺失</th>
                      <th className="py-1.5 px-2 font-medium text-right whitespace-nowrap">离群 / 脏值</th>
                      <th className="py-1.5 px-2.5 font-medium text-right whitespace-nowrap">摘要</th>
                    </tr>
                  </thead>
                  <tbody>
                    {allColumns.map((col, idx) => {
                      const hasDirty = (col.dirty_value_count ?? 0) > 0;
                      const hasOutliers = (col.outlier_count ?? 0) > 0;
                      return (
                        <tr
                          key={col.column}
                          className={idx < allColumns.length - 1 ? 'border-b' : ''}
                          style={{ borderColor: 'var(--dl-border-soft)' }}
                        >
                          <td className="py-1.5 px-2.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-mono font-medium">{col.name || col.column}</span>
                              {col.unit && (
                                <Badge variant="neutral" mono>
                                  {col.unit}
                                </Badge>
                              )}
                            </div>
                          </td>
                          <td className="py-1.5 px-2">
                            <Badge variant={getColumnTypeVariant(col.type)}>
                              {COL_TYPE_LABELS[col.type] ?? col.type}
                            </Badge>
                          </td>
                          <td
                            className="py-1.5 px-2 text-right font-mono dl-tabular whitespace-nowrap"
                            style={{
                              color:
                                col.missing_count > 0
                                  ? 'var(--dl-status-warn)'
                                  : 'var(--dl-text-muted)',
                            }}
                          >
                            {col.missing_count > 0
                              ? `${col.missing_count} (${formatPercent(col.missing_rate)})`
                              : '0'}
                          </td>
                          <td className="py-1.5 px-2 text-right whitespace-nowrap">
                            <div className="inline-flex items-center justify-end gap-1">
                              {hasOutliers && (
                                <Badge variant="info" mono>
                                  离群 {col.outlier_count}
                                </Badge>
                              )}
                              {hasDirty && (
                                <Badge
                                  variant="warn"
                                  mono
                                  title={(col.dirty_values ?? []).join(', ')}
                                >
                                  脏值 {col.dirty_value_count}
                                </Badge>
                              )}
                              {!hasOutliers && !hasDirty && (
                                <span style={{ color: 'var(--dl-text-muted)' }}>—</span>
                              )}
                            </div>
                          </td>
                          <td
                            className="py-1.5 px-2.5 text-right font-mono dl-tabular whitespace-nowrap"
                            style={{ color: 'var(--dl-text-secondary)' }}
                          >
                            {col.type === 'numeric'
                              ? `均值 ${formatNumber(col.mean, 4)} · [${formatNumber(col.min, 3)}, ${formatNumber(col.max, 3)}]`
                              : `唯一值 ${col.unique_count}`}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {/* Quality Warnings */}
            {qualityWarnings.length > 0 && (
              <div className="flex flex-col gap-1.5">
                {qualityWarnings.slice(0, 6).map((w, idx) => (
                  <StatusBanner
                    key={`${w.code}-${w.column ?? 'all'}-${idx}`}
                    appearance="inline"
                    variant={w.severity === 'error' ? 'error' : w.severity === 'info' ? 'info' : 'warning'}
                  >
                    {w.message}
                  </StatusBanner>
                ))}
                {qualityWarnings.length > 6 && (
                  <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    其余 {qualityWarnings.length - 6} 条提示已折叠。
                  </div>
                )}
              </div>
            )}

            {/* Recommended Analyses Quick Chips */}
            {recommendations.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                  推荐分析：
                </span>
                {recommendations.map((rec, idx) => {
                  const taskLabel =
                    TASK_OPTIONS.find((t) => t.value === (rec.suggested_spec?.task_type || rec.repro_task_type))
                      ?.label ?? rec.task_type;
                  const colHint = formatRecommendationColumns(rec);
                  return (
                    <button
                      key={`${rec.task_type}-${colHint || idx}-${idx}`}
                      type="button"
                      onClick={() => handleApplyRecommendation(rec)}
                      title={rec.reason}
                      className="dl-interactive inline-flex items-center gap-1 rounded-[5px] border px-2 py-0.5 text-[12px] font-medium cursor-pointer"
                      style={{
                        backgroundColor: 'var(--dl-subtle)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    >
                      <span>{taskLabel}</span>
                      {colHint && (
                        <span
                          className="font-mono text-[11.5px] font-normal"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          · {colHint}
                        </span>
                      )}
                      {rec.confidence === 'high' && (
                        <span
                          className="h-[5px] w-[5px] rounded-full shrink-0"
                          style={{ backgroundColor: 'var(--dl-status-ok)' }}
                          aria-hidden="true"
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Step 2: Task Configuration & Execution */}
      <div
        className="flex flex-col gap-2.5 pt-3 border-t"
        style={{ borderColor: 'var(--dl-border-soft)' }}
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <span
              className="inline-flex h-5 w-5 items-center justify-center rounded-[5px] border text-[11.5px] font-semibold dl-tabular"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            >
              2
            </span>
            <span className="text-[12.5px] font-semibold">复算任务配置与自修复执行</span>
          </div>
          <label className="inline-flex items-center gap-1.5 text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
            <span>自修复上限</span>
            <select
              value={maxRepairs}
              onChange={(e) => setMaxRepairs(Number(e.target.value))}
              className="rounded-md border px-1.5 py-0.5 text-[12px] dl-tabular"
              style={{
                backgroundColor: 'var(--dl-bg)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            >
              {[0, 1, 2, 3, 5].map((n) => (
                <option key={n} value={n}>
                  {n} 轮
                </option>
              ))}
            </select>
          </label>
        </div>

        {/* Task Selector Grid */}
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-1.5">
          {TASK_OPTIONS.map((opt) => {
            const active = taskType === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                onClick={() => setTaskType(opt.value)}
                title={opt.desc}
                className="dl-interactive rounded-md border px-2 py-1.5 text-[12px] font-medium text-center cursor-pointer truncate"
                style={{
                  backgroundColor: active ? 'var(--dl-accent)' : 'var(--dl-subtle)',
                  borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                  color: active ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                }}
              >
                {opt.label}
              </button>
            );
          })}
        </div>

        {/* Dynamic Column Pickers */}
        {columnNames.length > 0 && (
          <div
            className="flex flex-col gap-2.5 rounded-lg border p-3"
            style={{
              backgroundColor: 'var(--dl-subtle)',
              borderColor: 'var(--dl-border-soft)',
            }}
          >
            {(taskType === 'summary_stats' || taskType === 'pca_variance') && (
              <div className="flex flex-col gap-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                    目标数值列（已选 {selectedCols.length}）
                  </span>
                  {taskType === 'pca_variance' && (
                    <ToggleSwitch
                      checked={standardize}
                      onChange={setStandardize}
                      label="Z-score 标准化"
                    />
                  )}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {(numericColumnNames.length > 0 ? numericColumnNames : columnNames).map((col) => {
                    const checked = selectedCols.includes(col);
                    return (
                      <button
                        key={col}
                        type="button"
                        onClick={() => toggleMultiCol(col)}
                        className="dl-interactive inline-flex items-center gap-1 rounded-[5px] border px-2 py-1 font-mono text-[11.5px] cursor-pointer"
                        style={{
                          backgroundColor: checked ? 'var(--dl-bg)' : 'transparent',
                          borderColor: checked ? 'var(--dl-accent-border)' : 'var(--dl-border)',
                          color: checked ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                        }}
                      >
                        {checked && <Check className="h-3 w-3 shrink-0" />}
                        <span>{col}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {taskType === 'group_diff' && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <label className="flex flex-col gap-1 text-[12px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>分组列 (group_col)</span>
                  <select
                    value={groupCol}
                    onChange={(e) => setGroupCol(e.target.value)}
                    className="rounded-md border px-2.5 py-1.5 font-mono text-[12px]"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    <option value="">请选择列…</option>
                    {(categoricalColumnNames.length > 0 ? [...categoricalColumnNames, ...columnNames.filter((c) => !categoricalColumnNames.includes(c))] : columnNames).map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-[12px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>观测数值列 (value_col)</span>
                  <select
                    value={valueCol}
                    onChange={(e) => setValueCol(e.target.value)}
                    className="rounded-md border px-2.5 py-1.5 font-mono text-[12px]"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    <option value="">请选择列…</option>
                    {(numericColumnNames.length > 0 ? numericColumnNames : columnNames).map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}

            {(taskType === 'correlation' || taskType === 'linear_regression') && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <label className="flex flex-col gap-1 text-[12px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>自变量 / X 列 (x_col)</span>
                  <select
                    value={xCol}
                    onChange={(e) => setXCol(e.target.value)}
                    className="rounded-md border px-2.5 py-1.5 font-mono text-[12px]"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    <option value="">请选择列…</option>
                    {(numericColumnNames.length > 0 ? numericColumnNames : columnNames).map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-[12px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>因变量 / Y 列 (y_col)</span>
                  <select
                    value={yCol}
                    onChange={(e) => setYCol(e.target.value)}
                    className="rounded-md border px-2.5 py-1.5 font-mono text-[12px]"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    <option value="">请选择列…</option>
                    {(numericColumnNames.length > 0 ? numericColumnNames : columnNames).map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}

            {(taskType === 'classification_eval' || taskType === 'regression_eval') && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <label className="flex flex-col gap-1 text-[12px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>真实值列 (y_true_col)</span>
                  <select
                    value={yTrueCol}
                    onChange={(e) => setYTrueCol(e.target.value)}
                    className="rounded-md border px-2.5 py-1.5 font-mono text-[12px]"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    <option value="">请选择列…</option>
                    {columnNames.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-[12px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>预测值列 (y_pred_col)</span>
                  <select
                    value={yPredCol}
                    onChange={(e) => setYPredCol(e.target.value)}
                    className="rounded-md border px-2.5 py-1.5 font-mono text-[12px]"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    <option value="">请选择列…</option>
                    {columnNames.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={!selectedFile || isProfiling || isRunning}
            onClick={() => void handleRunRepro()}
            className="dl-interactive inline-flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-[12.5px] font-medium cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
            style={{
              backgroundColor: 'var(--dl-accent)',
              color: 'var(--dl-accent-fg)',
            }}
          >
            {isRunning ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            <span>{isRunning ? '正在沙箱复算与交叉核验…' : '运行双算法复算与自修复'}</span>
          </button>
          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
            {TASK_OPTIONS.find((t) => t.value === taskType)?.desc}
          </span>
        </div>

        {runError && (
          <StatusBanner variant="error" title="执行失败">
            {runError}
          </StatusBanner>
        )}
      </div>

      {/* Step 3: Auditable Result Workbench */}
      {runResult && (
        <div
          className="flex flex-col gap-3 pt-3 border-t"
          style={{ borderColor: 'var(--dl-border-soft)' }}
        >
          <div className="flex items-center gap-1.5">
            <span
              className="inline-flex h-5 w-5 items-center justify-center rounded-[5px] border text-[11.5px] font-semibold dl-tabular"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            >
              3
            </span>
            <span className="text-[12.5px] font-semibold">可审计复现结果</span>
          </div>

          {/* Single Verdict Strip */}
          <div
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2.5"
            style={{
              backgroundColor: 'var(--dl-card)',
              borderColor: 'var(--dl-border)',
            }}
          >
            <div className="flex flex-wrap items-center gap-2">
              <Badge
                variant={execStatusMeta.variant}
                size="md"
                icon={
                  execStatusMeta.variant === 'ok' ? (
                    <CheckCircle2 className="h-3.5 w-3.5" />
                  ) : (
                    <XCircle className="h-3.5 w-3.5" />
                  )
                }
              >
                {execStatusMeta.label}
              </Badge>
              <Badge
                variant={dualMeta.variant}
                size="md"
                icon={
                  dualMeta.variant === 'ok' ? (
                    <ShieldCheck className="h-3.5 w-3.5" />
                  ) : dualMeta.variant === 'err' ? (
                    <ShieldAlert className="h-3.5 w-3.5" />
                  ) : (
                    <AlertTriangle className="h-3.5 w-3.5" />
                  )
                }
              >
                {dualMeta.label}
              </Badge>
              {normalized.dualVerify && (
                <span className="text-[12px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                  {normalized.dualVerify.primary_algorithm} ↔ {normalized.dualVerify.secondary_algorithm}
                </span>
              )}
            </div>
            <div
              className="flex flex-wrap items-center gap-3 text-[12px] dl-tabular"
              style={{ color: 'var(--dl-text-secondary)' }}
            >
              {normalized.execution?.results?.n_rows_used !== undefined && (
                <span>
                  有效样本 {normalized.execution.results.n_rows_used}/
                  {normalized.execution.results.n_rows_total ?? '?'}
                </span>
              )}
              {typeof normalized.execution?.final_duration_ms === 'number' && (
                <span>耗时 {normalized.execution.final_duration_ms.toFixed(0)} ms</span>
              )}
              {normalized.dualVerify && !normalized.dualVerify.sha256_matched && (
                <Badge variant="err">SHA-256 不一致</Badge>
              )}
            </div>
          </div>

          {/* Failure Diagnostics */}
          {normalized.execution?.diagnostics && (
            <StatusBanner
              variant="error"
              title={
                ERROR_CLASS_LABELS[normalized.execution.diagnostics.error_class] ??
                normalized.execution.diagnostics.error_class
              }
            >
              <div>{normalized.execution.diagnostics.root_cause}</div>
              {normalized.execution.diagnostics.actionable_hint && (
                <div className="mt-1 text-[12px] opacity-90">
                  {normalized.execution.diagnostics.actionable_hint}
                </div>
              )}
            </StatusBanner>
          )}

          {/* Core Metrics & Dual-Algorithm Comparison Table */}
          {metricRows.length > 0 && (
            <div
              className="overflow-x-auto rounded-lg border"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <table className="w-full border-collapse text-left text-[12px]">
                <thead>
                  <tr
                    className="border-b"
                    style={{
                      backgroundColor: 'var(--dl-subtle)',
                      borderColor: 'var(--dl-border-soft)',
                      color: 'var(--dl-text-secondary)',
                    }}
                  >
                    <th className="py-2 px-3 font-medium">指标</th>
                    <th className="py-2 px-2.5 font-medium text-right whitespace-nowrap">主算法值</th>
                    <th className="py-2 px-2.5 font-medium text-right whitespace-nowrap">独立第二算法值</th>
                    <th className="py-2 px-2.5 font-medium text-right whitespace-nowrap">绝对误差</th>
                    <th className="py-2 px-2.5 font-medium text-right whitespace-nowrap">相对误差</th>
                    <th className="py-2 px-3 font-medium text-right whitespace-nowrap">核验状态</th>
                  </tr>
                </thead>
                <tbody>
                  {metricRows.map((row, idx) => {
                    const rowMeta = getDualVerifyMeta(
                      row.status === 'unverified' ? null : row.status,
                    );
                    return (
                      <tr
                        key={row.metric}
                        className={idx < metricRows.length - 1 ? 'border-b' : ''}
                        style={{ borderColor: 'var(--dl-border-soft)' }}
                      >
                        <td className="py-1.5 px-3 font-mono font-medium">
                          {row.metric}
                          {row.note && (
                            <div className="text-[11.5px] font-sans font-normal" style={{ color: 'var(--dl-status-err)' }}>
                              {row.note}
                            </div>
                          )}
                        </td>
                        <td className="py-1.5 px-2.5 text-right font-mono dl-tabular whitespace-nowrap">
                          {formatNumber(row.primary, 6)}
                        </td>
                        <td className="py-1.5 px-2.5 text-right font-mono dl-tabular whitespace-nowrap">
                          {formatNumber(row.secondary, 6)}
                        </td>
                        <td
                          className="py-1.5 px-2.5 text-right font-mono dl-tabular whitespace-nowrap"
                          style={{ color: 'var(--dl-text-secondary)' }}
                        >
                          {formatDiff(row.abs_diff)}
                        </td>
                        <td
                          className="py-1.5 px-2.5 text-right font-mono dl-tabular whitespace-nowrap"
                          style={{ color: 'var(--dl-text-secondary)' }}
                        >
                          {row.rel_diff === null || row.rel_diff === undefined
                            ? '—'
                            : formatDiff(row.rel_diff)}
                        </td>
                        <td className="py-1.5 px-3 text-right whitespace-nowrap">
                          <Badge variant={rowMeta.variant}>{rowMeta.label}</Badge>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* Collapsible Self-Healing Repair Audit Trace */}
          <div
            className="rounded-lg border overflow-hidden"
            style={{ borderColor: 'var(--dl-border)' }}
          >
            <button
              type="button"
              onClick={() => setRepairLogOpen((v) => !v)}
              className="dl-interactive w-full flex items-center justify-between gap-2 px-3 py-2 text-left text-[12.5px] font-medium cursor-pointer"
              style={{
                backgroundColor: 'var(--dl-subtle)',
                color: 'var(--dl-text)',
              }}
            >
              <span className="inline-flex items-center gap-1.5">
                <Wrench className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-muted)' }} />
                <span>Self-Healing 修复审计轨迹</span>
                <Badge variant={normalized.repairLog.length > 0 ? 'warn' : 'neutral'} mono>
                  {normalized.repairLog.length} 条记录
                </Badge>
              </span>
              {repairLogOpen ? (
                <ChevronDown className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
              ) : (
                <ChevronRight className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
              )}
            </button>
            {repairLogOpen && (
              <div
                className="p-3 flex flex-col gap-2.5 border-t"
                style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-bg)' }}
              >
                {normalized.repairLog.length === 0 ? (
                  <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                    首轮直接执行成功，未触发脚本自修复。
                  </div>
                ) : (
                  normalized.repairLog.map((entry) => {
                    const errLabel = ERROR_CLASS_LABELS[entry.error_class] ?? entry.error_class;
                    const showStderr = Boolean(expandedStderr[entry.attempt]);
                    return (
                      <div
                        key={entry.attempt}
                        className="rounded-md border p-2.5 flex flex-col gap-1.5"
                        style={{
                          borderColor: 'var(--dl-border-soft)',
                          backgroundColor: 'var(--dl-card)',
                        }}
                      >
                        <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
                          <Badge variant="neutral" mono>
                            第 {entry.attempt} 轮
                          </Badge>
                          <Badge variant="warn">{errLabel}</Badge>
                          {entry.repair_source && entry.repair_source !== 'none' && (
                            <Badge variant="info">
                              {entry.repair_source === 'deterministic' ? '确定性补丁' : '受控模型补丁'}
                            </Badge>
                          )}
                          {typeof entry.duration_ms === 'number' && (
                            <span
                              className="ml-auto font-mono text-[11.5px] dl-tabular"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              {entry.duration_ms.toFixed(0)} ms
                            </span>
                          )}
                        </div>
                        <div className="text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                          <strong style={{ color: 'var(--dl-text)' }}>根因：</strong>
                          {entry.root_cause}
                        </div>
                        <div className="text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                          <strong style={{ color: 'var(--dl-text)' }}>修复动作：</strong>
                          {entry.patch_summary}
                        </div>
                        {entry.code_diff && (
                          <pre
                            className="overflow-x-auto rounded-md border p-2 font-mono text-[11.5px] leading-relaxed"
                            style={{
                              backgroundColor: 'var(--dl-code-surface)',
                              borderColor: 'var(--dl-border-soft)',
                            }}
                          >
                            {entry.code_diff.split('\n').map((line, i) => {
                              const color = line.startsWith('+') && !line.startsWith('+++')
                                ? 'var(--dl-status-ok)'
                                : line.startsWith('-') && !line.startsWith('---')
                                  ? 'var(--dl-status-err)'
                                  : line.startsWith('@@')
                                    ? 'var(--dl-status-info)'
                                    : 'var(--dl-text-secondary)';
                              return (
                                <div key={i} style={{ color }}>
                                  {line || ' '}
                                </div>
                              );
                            })}
                          </pre>
                        )}
                        {entry.stderr_tail && (
                          <div>
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedStderr((prev) => ({
                                  ...prev,
                                  [entry.attempt]: !prev[entry.attempt],
                                }))
                              }
                              className="text-[11.5px] font-medium cursor-pointer hover:underline"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              {showStderr ? '收起 stderr 摘要' : '查看 stderr 摘要'}
                            </button>
                            {showStderr && (
                              <pre
                                className="mt-1 overflow-x-auto rounded-md border p-2 font-mono text-[11.5px] leading-snug"
                                style={{
                                  backgroundColor: 'var(--dl-code-surface)',
                                  borderColor: 'var(--dl-border-soft)',
                                  color: 'var(--dl-text-secondary)',
                                }}
                              >
                                {entry.stderr_tail}
                              </pre>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            )}
          </div>

          {/* Collapsible reproduce.py Source Preview */}
          {normalized.reproduceScript && (
            <div
              className="rounded-lg border overflow-hidden"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div
                className="flex items-center justify-between gap-2 px-3 py-2"
                style={{ backgroundColor: 'var(--dl-subtle)' }}
              >
                <button
                  type="button"
                  onClick={() => setScriptOpen((v) => !v)}
                  className="dl-interactive flex-1 flex items-center gap-1.5 text-left text-[12.5px] font-medium cursor-pointer"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <Code2 className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-muted)' }} />
                  <span className="font-mono">reproduce.py</span>
                  <span className="text-[11.5px] font-normal" style={{ color: 'var(--dl-text-muted)' }}>
                    ({normalized.reproduceScript.split('\n').length} 行)
                  </span>
                  {scriptOpen ? (
                    <ChevronDown className="h-4 w-4 ml-1" style={{ color: 'var(--dl-text-muted)' }} />
                  ) : (
                    <ChevronRight className="h-4 w-4 ml-1" style={{ color: 'var(--dl-text-muted)' }} />
                  )}
                </button>
                <button
                  type="button"
                  onClick={() => void handleCopyText(normalized.reproduceScript, setScriptCopied)}
                  className="dl-interactive inline-flex items-center gap-1 rounded-[5px] border px-2 py-0.5 text-[12px] font-medium cursor-pointer"
                  style={{
                    backgroundColor: 'var(--dl-bg)',
                    borderColor: 'var(--dl-border)',
                    color: 'var(--dl-text-secondary)',
                  }}
                >
                  {scriptCopied ? (
                    <>
                      <Check className="h-3 w-3" style={{ color: 'var(--dl-status-ok)' }} />
                      <span>已复制</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      <span>复制源码</span>
                    </>
                  )}
                </button>
              </div>
              {scriptOpen && (
                <pre
                  className="max-h-72 overflow-auto p-3 font-mono text-[11.5px] leading-relaxed border-t"
                  style={{
                    backgroundColor: 'var(--dl-code-surface)',
                    borderColor: 'var(--dl-border-soft)',
                    color: 'var(--dl-text)',
                  }}
                >
                  {normalized.reproduceScript}
                </pre>
              )}
            </div>
          )}

          {/* Writeback to Project Hypothesis Card */}
          <div
            className="flex flex-col gap-2.5 rounded-lg border p-3"
            style={{
              backgroundColor: 'var(--dl-card)',
              borderColor: 'var(--dl-border)',
            }}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[12.5px] font-semibold">
                <FlaskConical className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-muted)' }} />
                <span>一键回写项目假说卡</span>
              </div>
              <ToggleSwitch
                checked={useThreshold}
                onChange={setUseThreshold}
                label="启用定量证伪阈值"
              />
            </div>

            {mustDowngradeToInconclusive && (
              <StatusBanner appearance="inline" variant="warning">
                当前复现未通过或双算法存在偏差，后端强制保护机制将仅允许记为「证据不足 (inconclusive)」。
              </StatusBanner>
            )}

            {hypotheses.length === 0 ? (
              <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                当前项目暂无可关联的假说卡。请在假说工作台创建假说后即可回写实证证据。
              </div>
            ) : (
              <>
                <div className="flex flex-col sm:flex-row gap-2">
                  <select
                    value={selectedHypothesisId}
                    onChange={(e) => setSelectedHypothesisId(e.target.value)}
                    className="flex-1 min-w-0 rounded-md border px-2.5 py-1.5 text-[12.5px]"
                    style={{
                      backgroundColor: 'var(--dl-bg)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    {hypotheses.map((h) => (
                      <option key={h.id} value={h.id}>
                        {h.title}
                        {h.status ? ` [${h.status}]` : ''}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={isWritingBack || !selectedHypothesisId}
                    onClick={() => void handleWriteback()}
                    className="dl-interactive inline-flex items-center justify-center gap-1.5 rounded-md border px-3 py-1.5 text-[12.5px] font-medium whitespace-nowrap cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
                    style={{
                      backgroundColor: 'var(--dl-accent)',
                      borderColor: 'var(--dl-accent)',
                      color: 'var(--dl-accent-fg)',
                    }}
                  >
                    {isWritingBack ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <ClipboardCheck className="h-3.5 w-3.5" />
                    )}
                    <span>回写实证证据</span>
                  </button>
                </div>

                {useThreshold && (
                  <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
                    <div className="flex flex-col gap-1 text-[12px]">
                      <span style={{ color: 'var(--dl-text-secondary)' }}>指标名</span>
                      <input
                        list={`r5-metric-list-${projectId}`}
                        value={thresholdMetric}
                        onChange={(e) => setThresholdMetric(e.target.value)}
                        placeholder="如 r2 / accuracy"
                        className="rounded-md border px-2 py-1 font-mono text-[12px]"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                      <datalist id={`r5-metric-list-${projectId}`}>
                        {metricOptions.map((m) => (
                          <option key={m} value={m} />
                        ))}
                      </datalist>
                    </div>
                    <label className="flex flex-col gap-1 text-[12px]">
                      <span style={{ color: 'var(--dl-text-secondary)' }}>比较符</span>
                      <select
                        value={thresholdOp}
                        onChange={(e) => setThresholdOp(e.target.value as ThresholdOp)}
                        className="rounded-md border px-2 py-1 font-mono text-[12px]"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        {THRESHOLD_OPS.map((op) => (
                          <option key={op.value} value={op.value}>
                            {op.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="flex flex-col gap-1 text-[12px]">
                      <span style={{ color: 'var(--dl-text-secondary)' }}>目标值</span>
                      <input
                        type="number"
                        step="any"
                        value={thresholdTarget}
                        onChange={(e) => setThresholdTarget(e.target.value)}
                        placeholder="如 0.90"
                        className="rounded-md border px-2 py-1 font-mono text-[12px] dl-tabular"
                        style={{
                          backgroundColor: 'var(--dl-bg)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      />
                    </label>
                    {(thresholdOp === '==' || thresholdOp === 'abs_diff_le') && (
                      <label className="flex flex-col gap-1 text-[12px]">
                        <span style={{ color: 'var(--dl-text-secondary)' }}>容差 tol</span>
                        <input
                          type="number"
                          step="any"
                          value={thresholdTol}
                          onChange={(e) => setThresholdTol(e.target.value)}
                          placeholder="1e-4"
                          className="rounded-md border px-2 py-1 font-mono text-[12px] dl-tabular"
                          style={{
                            backgroundColor: 'var(--dl-bg)',
                            borderColor: 'var(--dl-border)',
                            color: 'var(--dl-text)',
                          }}
                        />
                      </label>
                    )}
                  </div>
                )}

                {writebackError && (
                  <StatusBanner appearance="inline" variant="error">
                    {writebackError}
                  </StatusBanner>
                )}

                {writebackResult && (() => {
                  const vMeta =
                    HYPOTHESIS_VERDICT_LABELS[writebackResult.verdict] ?? {
                      label: writebackResult.verdict,
                      variant: 'neutral' as BadgeVariant,
                    };
                  return (
                    <StatusBanner
                      appearance="inline"
                      variant={
                        writebackResult.verdict === 'validated'
                          ? 'success'
                          : writebackResult.verdict === 'falsified'
                            ? 'error'
                            : 'warning'
                      }
                      title="已写入假说实证记录"
                    >
                      <span className="inline-flex flex-wrap items-center gap-1.5">
                        <Badge variant={vMeta.variant}>{vMeta.label}</Badge>
                        {writebackResult.forced_downgrade && (
                          <Badge variant="warn">已触发安全降级</Badge>
                        )}
                        {writebackResult.threshold_evaluation
                          ?.map((t) => t.expression || t.reason)
                          .filter(Boolean)
                          .join(' · ')}
                      </span>
                    </StatusBanner>
                  );
                })()}
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
};
