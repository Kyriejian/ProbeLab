import type {
  AuditableLibraryMatrix,
  BooktabsAlign,
  BooktabsTableSpec,
  MatrixPreset,
  ScientificUnitChip,
} from '../types/r7Matrix';

export const FALLBACK_MATRIX_PRESETS: MatrixPreset[] = [
  {
    id: 'general',
    label: '通用实证',
    discipline: 'general',
    description: '适用于跨学科实证论文的研究对象、方法、数据集、指标与局限对比',
    columns: ['研究体系/对象', '核心方法/模型', '表征/数据集', '关键性能指标', '主要局限性'],
  },
  {
    id: 'materials',
    label: '材料与催化',
    discipline: 'materials',
    description: '聚焦催化剂体系、合成策略、原位表征、活性/选择性与循环稳定性',
    columns: ['催化剂体系', '合成/修饰策略', '原位表征', '活性/选择性指标', '稳定性/循环次数', '机理与局限'],
  },
  {
    id: 'ai_benchmark',
    label: 'AI 基准',
    discipline: 'ai',
    description: '聚焦基准数据集、架构设计、算力成本、核心指标与消融分析',
    columns: ['任务与数据集', '模型架构', '训练/推理成本', '核心指标对比', '消融结论', '主要局限性'],
  },
  {
    id: 'bio_clinical',
    label: '生物临床',
    discipline: 'bio',
    description: '聚焦样本队列、干预设计、主要终点、统计效应量与安全性偏倚',
    columns: ['队列/样本量', '干预/实验设计', '主要终点指标', '统计效应与 p 值', '安全性/不良事件', '偏倚与局限'],
  },
];

export const SCIENTIFIC_UNIT_CHIPS: ScientificUnitChip[] = [
  { label: 'cm⁻¹', value: 'cm⁻¹', hint: '波数 (FTIR / Raman)' },
  { label: 'min⁻¹', value: 'min⁻¹', hint: '表观速率常数 k_obs' },
  { label: 'mA·cm⁻²', value: 'mA·cm⁻²', hint: '电流密度' },
  { label: 'kJ·mol⁻¹', value: 'kJ·mol⁻¹', hint: '活化能 / 焓变' },
  { label: 'μmol·g⁻¹·h⁻¹', value: 'μmol·g⁻¹·h⁻¹', hint: '产氢 / 催化产率' },
];

/**
 * Escape arbitrary text for safe inclusion inside LaTeX table cells while
 * turning common scientific Unicode symbols into clean math-mode tokens.
 */
export function escapeLatex(raw: string): string {
  const s = String(raw ?? '').replace(/\r?\n/g, ' ').trim();
  if (!s) return '---';

  // Use unique placeholder tokens for math substitutions so subsequent escaping won't break them.
  const placeholders: string[] = [];
  const stash = (tex: string): string => {
    const idx = placeholders.push(tex) - 1;
    return `@@MATH${idx}@@`;
  };

  let out = s
    .replace(/⁻¹/g, () => stash('$^{-1}$'))
    .replace(/⁻²/g, () => stash('$^{-2}$'))
    .replace(/⁻³/g, () => stash('$^{-3}$'))
    .replace(/²/g, () => stash('$^{2}$'))
    .replace(/³/g, () => stash('$^{3}$'))
    .replace(/μ/g, () => stash('$\\mu$'))
    .replace(/α/g, () => stash('$\\alpha$'))
    .replace(/β/g, () => stash('$\\beta$'))
    .replace(/χ/g, () => stash('$\\chi$'))
    .replace(/η/g, () => stash('$\\eta$'))
    .replace(/ω/g, () => stash('$\\omega$'))
    .replace(/ρ/g, () => stash('$\\rho$'))
    .replace(/λ/g, () => stash('$\\lambda$'))
    .replace(/θ/g, () => stash('$\\theta$'))
    .replace(/Ω/g, () => stash('$\\Omega$'))
    .replace(/±/g, () => stash('$\\pm$'))
    .replace(/·/g, () => stash('$\\cdot$'))
    .replace(/×/g, () => stash('$\\times$'))
    .replace(/≤/g, () => stash('$\\le$'))
    .replace(/≥/g, () => stash('$\\ge$'))
    .replace(/°/g, () => stash('$^{\\circ}$'));

  out = out
    .replace(/\\/g, '\\textbackslash{}')
    .replace(/&/g, '\\&')
    .replace(/%/g, '\\%')
    .replace(/\$/g, '\\$')
    .replace(/#/g, '\\#')
    .replace(/_/g, '\\_')
    .replace(/\{/g, '\\{')
    .replace(/\}/g, '\\}')
    .replace(/~/g, '\\textasciitilde{}')
    .replace(/\^/g, '\\textasciicircum{}');

  out = out.replace(/@@MATH(\d+)@@/g, (_m, idxStr: string) => placeholders[Number(idxStr)] ?? '');
  return out;
}

function sanitizeLabel(label: string): string {
  const cleaned = String(label || 'tab:export')
    .trim()
    .replace(/[^A-Za-z0-9:_-]+/g, '-')
    .replace(/^-+|-+$/g, '');
  return cleaned || 'tab:export';
}

function renderSingleBooktabsBlock(params: {
  caption: string;
  label: string;
  headers: string[];
  rows: string[][];
  alignments?: BooktabsAlign[];
  note?: string;
}): string {
  const { caption, label, headers, rows, alignments, note } = params;
  const colSpec = headers
    .map((_h, idx) => alignments?.[idx] ?? (idx === 0 ? 'l' : 'r'))
    .join('');
  const headerLine = headers.map((h) => `\\textbf{${escapeLatex(h)}}`).join(' & ');
  const bodyLines = rows.map(
    (row) => headers.map((_h, idx) => escapeLatex(row[idx] ?? '')).join(' & ') + ' \\\\',
  );

  const lines = [
    '% Requires \\usepackage{booktabs} (and \\usepackage{threeparttable} if using notes)',
    '\\begin{table}[htbp]',
    '  \\centering',
    `  \\caption{${escapeLatex(caption)}}`,
    `  \\label{${sanitizeLabel(label)}}`,
    `  \\begin{tabular}{${colSpec}}`,
    '    \\toprule',
    `    ${headerLine} \\\\`,
    '    \\midrule',
    ...bodyLines.map((ln) => `    ${ln}`),
    '    \\bottomrule',
    '  \\end{tabular}',
  ];

  if (note && note.trim()) {
    lines.push(`  \\par\\smallskip\\footnotesize\\textit{Note:} ${escapeLatex(note.trim())}`);
  }
  lines.push('\\end{table}');
  return lines.join('\n');
}

export function buildBooktabsLatex(spec: BooktabsTableSpec): string {
  const main = renderSingleBooktabsBlock({
    caption: spec.caption,
    label: spec.label,
    headers: spec.headers,
    rows: spec.rows,
    alignments: spec.alignments,
    note: spec.note,
  });

  if (!spec.sub_tables || spec.sub_tables.length === 0) {
    return main;
  }

  const extras = spec.sub_tables.map((st) =>
    renderSingleBooktabsBlock({
      caption: st.caption,
      label: st.label,
      headers: st.headers,
      rows: st.rows,
      alignments: st.alignments,
    }),
  );
  return [main, ...extras].join('\n\n');
}

export function buildMarkdownTable(spec: BooktabsTableSpec): string {
  const escapeMd = (v: string) =>
    String(v ?? '')
      .replace(/\r?\n/g, ' ')
      .replace(/\|/g, '\\|')
      .trim() || '—';

  const alignMark = (a?: BooktabsAlign, idx = 0) => {
    const mode = a ?? (idx === 0 ? 'l' : 'r');
    if (mode === 'c') return ':---:';
    if (mode === 'r') return '---:';
    return ':---';
  };

  const parts: string[] = [];
  if (spec.caption) {
    parts.push(`**${spec.caption}**`, '');
  }
  parts.push(`| ${spec.headers.map(escapeMd).join(' | ')} |`);
  parts.push(`| ${spec.headers.map((_h, idx) => alignMark(spec.alignments?.[idx], idx)).join(' | ')} |`);
  for (const row of spec.rows) {
    parts.push(`| ${spec.headers.map((_h, idx) => escapeMd(row[idx] ?? '')).join(' | ')} |`);
  }
  if (spec.note) {
    parts.push('', `*Note:* ${spec.note}`);
  }
  if (spec.sub_tables?.length) {
    for (const st of spec.sub_tables) {
      parts.push('', buildMarkdownTable({ ...st }));
    }
  }
  return parts.join('\n');
}

function csvCell(v: string): string {
  const s = String(v ?? '').replace(/\r?\n/g, ' ');
  if (/[",\n]/.test(s)) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

export function buildCsvTable(spec: BooktabsTableSpec): string {
  const lines = [
    spec.headers.map(csvCell).join(','),
    ...spec.rows.map((row) => spec.headers.map((_h, idx) => csvCell(row[idx] ?? '')).join(',')),
  ];
  return lines.join('\n');
}

export function downloadTextFile(content: string, filename: string, mime: string, withUtf8Bom = false): void {
  const payload = withUtf8Bom ? `\uFEFF${content}` : content;
  const blob = new Blob([payload], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function copyPlainText(text: string): Promise<boolean> {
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

export function matrixToBooktabsSpec(
  matrix: AuditableLibraryMatrix,
  activeColumns: string[],
): BooktabsTableSpec {
  const cols = matrix.columns?.length ? matrix.columns : activeColumns;
  const headers = ['文献 (年份)', ...cols];
  const rows = (matrix.rows || []).map((row) => {
    const yr = row.year ? ` (${row.year})` : '';
    const shortTitle = row.title.length > 48 ? `${row.title.slice(0, 48)}…` : row.title;
    const cells = cols.map((col) => {
      const cell = row.cells?.[col];
      if (!cell || !cell.value) return '—';
      const verifiedTag = cell.verified || cell.manual_verified ? ' [✓]' : cell.page_number ? ` (p.${cell.page_number})` : '';
      return `${cell.value}${verifiedTag}`;
    });
    return [`${shortTitle}${yr}`, ...cells];
  });
  return {
    caption: matrix.title || '多篇文献可审计对比矩阵',
    label: `tab:matrix-${(matrix.id || 'library').slice(0, 16)}`,
    headers,
    rows,
    alignments: headers.map(() => 'l'),
    note: '标注 [✓] 表示经人工逐格溯源核验；(p.N) 为原文物理页码定位。',
    source_label: 'literature_matrix',
  };
}

function fmtNum(v: unknown, digits = 4): string {
  const n = Number(v);
  if (v === null || v === undefined || !Number.isFinite(n)) return '—';
  const av = Math.abs(n);
  if (av === 0) return '0';
  if (av >= 1e5 || av < 1e-3) return n.toExponential(Math.max(1, digits - 1));
  return Number(n.toPrecision(digits)).toString();
}

function fmtP(v: unknown): string {
  const n = Number(v);
  if (v === null || v === undefined || !Number.isFinite(n)) return '—';
  if (n < 1e-4) return n.toExponential(2);
  return n.toFixed(4);
}

function fmtCi(ci: unknown): string {
  if (!Array.isArray(ci) || ci.length !== 2) return '—';
  return `[${fmtNum(ci[0], 4)}, ${fmtNum(ci[1], 4)}]`;
}

export function statResultToBooktabsSpec(
  statResult: Record<string, any>,
  testType: string,
  testLabel: string,
  groupLabels?: string[],
): BooktabsTableSpec {
  const testName = String(statResult.test || testType || 'stat_test');
  const noteParts: string[] = [];
  if (statResult.report_snippet_en) noteParts.push(String(statResult.report_snippet_en));

  // OLS regression coefficients table
  if (testName === 'ols' && Array.isArray(statResult.coefficients)) {
    const rows = statResult.coefficients.map((c: any, idx: number) => [
      String(c.name ?? `x${idx}`),
      fmtNum(c.coef, 4),
      fmtNum(c.se, 4),
      fmtNum(c.t, 4),
      fmtP(c.p),
      fmtCi(c.ci95),
      statResult.vif?.[idx] != null ? fmtNum(statResult.vif[idx], 3) : '—',
    ]);
    return {
      caption: `${testLabel} — 回归系数与共线性诊断`,
      label: 'tab:ols-regression',
      headers: ['变量', 'β', 'SE', 't', 'p', '95% CI', 'VIF'],
      rows,
      alignments: ['l', 'r', 'r', 'r', 'r', 'c', 'r'],
      note:
        noteParts.join(' ') ||
        `R² = ${fmtNum(statResult.r2, 4)}, adj. R² = ${fmtNum(statResult.r2_adj, 4)}, RMSE = ${fmtNum(statResult.rmse, 4)}.`,
      source_label: 'ols_regression',
    };
  }

  // Independent samples t-test (Student vs Welch)
  if (testName === 'independent_samples' && statResult.student && statResult.welch) {
    const rec = String(statResult.recommended || 'Welch');
    const rows = [
      [
        rec === 'Student' ? 'Student (推荐)' : 'Student',
        fmtNum(statResult.student.t, 4),
        fmtNum(statResult.student.df, 3),
        fmtP(statResult.student.p),
        fmtCi(statResult.student.ci95),
      ],
      [
        rec === 'Welch' ? 'Welch (推荐)' : 'Welch',
        fmtNum(statResult.welch.t, 4),
        fmtNum(statResult.welch.df, 3),
        fmtP(statResult.welch.p),
        fmtCi(statResult.welch.ci95),
      ],
    ];
    const effectNote = statResult.hedges_g != null ? `Hedges' g = ${fmtNum(statResult.hedges_g, 4)}.` : '';
    const leveneNote = statResult.levene
      ? ` Levene W = ${fmtNum(statResult.levene.W, 4)}, p = ${fmtP(statResult.levene.p)}.`
      : '';
    return {
      caption: `${testLabel} 结果汇总`,
      label: 'tab:ttest-independent',
      headers: ['检验变体', 't', 'df', 'p', '95% CI'],
      rows,
      alignments: ['l', 'r', 'r', 'r', 'c'],
      note: `${effectNote}${leveneNote}`.trim() || noteParts.join(' '),
      source_label: 'ttest_independent',
    };
  }

  // One-way ANOVA with group summary & Tukey post-hoc
  if (testName === 'anova_one_way' && Array.isArray(statResult.groups)) {
    const rows = statResult.groups.map((g: any, idx: number) => [
      groupLabels?.[idx] || `G${idx + 1}`,
      String(g.n ?? '—'),
      fmtNum(g.mean, 4),
      fmtNum(g.sd, 4),
      fmtNum(g.sem, 4),
    ]);
    const subTables: BooktabsTableSpec['sub_tables'] = [];
    if (Array.isArray(statResult.posthoc_tukey) && statResult.posthoc_tukey.length > 0) {
      subTables.push({
        caption: `${testLabel} — Tukey-Kramer 事后两两比较`,
        label: 'tab:anova-tukey',
        headers: ['对比组', '均值差', 'q', 'p (Tukey)', '显著性'],
        rows: statResult.posthoc_tukey.map((row: any) => {
          const a = groupLabels?.[row.pair?.[0]] || `G${(row.pair?.[0] ?? 0) + 1}`;
          const b = groupLabels?.[row.pair?.[1]] || `G${(row.pair?.[1] ?? 0) + 1}`;
          const p = Number(row.p);
          const star = p < 0.001 ? '***' : p < 0.01 ? '**' : p < 0.05 ? '*' : 'ns';
          return [`${a} vs ${b}`, fmtNum(row.diff, 4), fmtNum(row.q, 4), fmtP(row.p), star];
        }),
        alignments: ['l', 'r', 'r', 'r', 'c'],
      });
    }
    return {
      caption: `${testLabel} — 各组描述统计`,
      label: 'tab:anova-summary',
      headers: ['分组', 'n', 'Mean', 'SD', 'SEM'],
      rows,
      alignments: ['l', 'r', 'r', 'r', 'r'],
      note: `F(${fmtNum(statResult.df1, 2)}, ${fmtNum(statResult.df2, 2)}) = ${fmtNum(statResult.F, 4)}, p = ${fmtP(statResult.p)}, η² = ${fmtNum(statResult.eta2, 4)}.`,
      sub_tables: subTables,
      source_label: 'anova_one_way',
    };
  }

  // Generic key-value summary table for paired/one-sample/non-parametric/correlation/chi2/fisher
  const kvRows: string[][] = [];
  const pushIf = (label: string, val: string | null | undefined) => {
    if (val && val !== '—') kvRows.push([label, val]);
  };
  pushIf('检验统计量 t', statResult.t != null ? fmtNum(statResult.t, 4) : null);
  pushIf('检验统计量 F', statResult.F != null ? fmtNum(statResult.F, 4) : null);
  pushIf('检验统计量 H', statResult.H != null ? fmtNum(statResult.H, 4) : null);
  pushIf('检验统计量 U', statResult.U != null ? fmtNum(statResult.U, 4) : null);
  pushIf('检验统计量 χ²', statResult.chi2 != null ? fmtNum(statResult.chi2, 4) : null);
  pushIf('相关系数 r', statResult.r != null ? fmtNum(statResult.r, 4) : null);
  pushIf('秩相关系数 ρ', statResult.rho != null ? fmtNum(statResult.rho, 4) : null);
  pushIf('自由度 df', statResult.df != null ? fmtNum(statResult.df, 3) : null);
  pushIf('样本量 n', statResult.n != null ? String(statResult.n) : null);
  pushIf('精确 p 值（双侧）', fmtP(statResult.p ?? statResult.p_value));
  pushIf('95% CI', statResult.ci95 ? fmtCi(statResult.ci95) : statResult.ci95_fisherz ? fmtCi(statResult.ci95_fisherz) : null);
  pushIf("Cohen's d", statResult.cohens_d != null ? fmtNum(statResult.cohens_d, 4) : null);
  pushIf("Cohen's dz", statResult.cohens_dz != null ? fmtNum(statResult.cohens_dz, 4) : null);
  pushIf("Hedges' g", statResult.hedges_g != null ? fmtNum(statResult.hedges_g, 4) : null);
  pushIf("Cramér's V", statResult.cramers_v != null ? fmtNum(statResult.cramers_v, 4) : null);
  pushIf('Odds Ratio', statResult.odds_ratio != null ? fmtNum(statResult.odds_ratio, 4) : null);

  return {
    caption: `${testLabel} 统计结果汇总`,
    label: `tab:${sanitizeLabel(testName)}`,
    headers: ['统计指标', '数值'],
    rows: kvRows.length ? kvRows : [['检验方法', testLabel]],
    alignments: ['l', 'r'],
    note: noteParts.join(' ') || undefined,
    source_label: testName,
  };
}

export function fitResultToBooktabsSpec(
  fitResult: Record<string, any>,
  fitModel: string,
  fitLabel: string,
): BooktabsTableSpec {
  const params = fitResult.params || {};
  const rows: string[][] = Object.entries(params).map(([name, val]) => [
    name,
    fmtNum(val, 5),
    fmtNum(fitResult.param_se?.[name], 4),
    fmtCi(fitResult.param_ci95?.[name]),
  ]);

  const gofParts = [
    fitResult.r2 != null ? `R² = ${fmtNum(fitResult.r2, 5)}` : '',
    fitResult.r2_adj != null ? `adj. R² = ${fmtNum(fitResult.r2_adj, 5)}` : '',
    fitResult.rmse != null ? `RMSE = ${fmtNum(fitResult.rmse, 4)}` : '',
    fitResult.aic != null ? `AIC = ${fmtNum(fitResult.aic, 4)}` : '',
    fitResult.bic != null ? `BIC = ${fmtNum(fitResult.bic, 4)}` : '',
  ].filter(Boolean);

  const subTables: BooktabsTableSpec['sub_tables'] = [];
  if (Array.isArray(fitResult.peaks) && fitResult.peaks.length > 0) {
    const hasScherrer = fitResult.peaks.some((p: any) => p.scherrer_nm !== undefined);
    const headers = hasScherrer
      ? ['子峰', '中心位置', 'FWHM', '峰高', '面积占比 (%)', '晶粒尺寸 (nm)']
      : ['子峰', '中心位置', 'FWHM', '峰高', '面积占比 (%)'];
    subTables.push({
      caption: `${fitLabel} — 分峰子峰参数表`,
      label: `tab:deconv-${sanitizeLabel(fitModel)}`,
      headers,
      rows: fitResult.peaks.map((pk: any, idx: number) => {
        const base = [
          `Peak ${idx + 1}`,
          fmtNum(pk.center, 5),
          fmtNum(pk.fwhm, 4),
          fmtNum(pk.height, 4),
          `${fmtNum(pk.area_pct, 3)}%`,
        ];
        if (hasScherrer) base.push(fmtNum(pk.scherrer_nm, 4));
        return base;
      }),
      alignments: hasScherrer ? ['l', 'r', 'r', 'r', 'r', 'r'] : ['l', 'r', 'r', 'r', 'r'],
    });
  }

  return {
    caption: `${fitLabel} — 拟合参数与不确定度`,
    label: `tab:fit-${sanitizeLabel(fitModel)}`,
    headers: ['参数', '估值', 'SE', '95% CI'],
    rows: rows.length ? rows : [['模型', fitLabel, '—', '—']],
    alignments: ['l', 'r', 'r', 'c'],
    note: gofParts.join(', ') || undefined,
    sub_tables: subTables,
    source_label: fitModel,
  };
}

/**
 * Smartly append or replace a parenthesized scientific unit on an axis label.
 */
export function applyUnitChipToLabel(currentLabel: string, unit: string): string {
  const clean = currentLabel.trim();
  if (!clean) return `Value (${unit})`;
  const parenRe = /\([^()]*\)\s*$/;
  if (parenRe.test(clean)) {
    return clean.replace(parenRe, `(${unit})`);
  }
  return `${clean} (${unit})`;
}
