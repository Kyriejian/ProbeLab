"""Round 7: Publication-grade LaTeX booktabs / Markdown / CSV table formatter
for all 13 statistical tests and all 8 scientific model fits in `stats_engine.py`.
"""
from __future__ import annotations

import csv
import io
import math
import re
from typing import Any

_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "<": r"$<$",
    ">": r"$>$",
}


_CSV_NUMERIC_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$")
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _sanitize_csv_cell(val: Any) -> str:
    """Defend against CSV formula injection (CWE-1236) while preserving valid numeric literals."""
    s = str(val if val is not None else "")
    if not s:
        return s
    stripped = s.strip()
    if _CSV_NUMERIC_RE.fullmatch(stripped):
        return s
    if s[0] in _CSV_FORMULA_PREFIXES or (stripped and stripped[0] in _CSV_FORMULA_PREFIXES):
        return "'" + s
    return s


def escape_latex(value: Any) -> str:
    raw = str(value if value is not None else "")
    out: list[str] = []
    for ch in raw:
        if ch in _LATEX_ESCAPES:
            out.append(_LATEX_ESCAPES[ch])
        elif ch in ("\n", "\r"):
            out.append(" ")
        else:
            out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _fmt_num(val: Any, sig: int = 4) -> str:
    if val is None:
        return "--"
    if isinstance(val, bool):
        return "Yes" if val else "No"
    if isinstance(val, int):
        return str(val)
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return str(val)
    if not math.isfinite(fv):
        return "--"
    av = abs(fv)
    if av == 0.0:
        return "0"
    if av >= 1e5 or av < 1e-3:
        return f"{fv:.{max(sig - 1, 1)}e}"
    return f"{fv:.{sig}g}"


def _p_stars(p: Any) -> str:
    if p is None:
        return ""
    try:
        pv = float(p)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(pv):
        return ""
    if pv < 0.001:
        return "***"
    if pv < 0.01:
        return "**"
    if pv < 0.05:
        return "*"
    return "ns"


def _fmt_p(p: Any, *, with_stars: bool = True) -> str:
    if p is None:
        return "--"
    try:
        pv = float(p)
    except (TypeError, ValueError):
        return str(p)
    if not math.isfinite(pv):
        return "--"
    base = "< 0.001" if pv < 0.001 else f"{pv:.4f}"
    if not with_stars:
        return base
    stars = _p_stars(pv)
    return f"{base} ({stars})" if stars else base


def _fmt_ci(ci: Any) -> str:
    if not isinstance(ci, (list, tuple)) or len(ci) != 2:
        return "--"
    if ci[0] is None or ci[1] is None:
        return "--"
    return f"[{_fmt_num(ci[0])}, {_fmt_num(ci[1])}]"


def _build_table_spec(result: dict[str, Any]) -> tuple[str, str, list[str], list[list[str]], list[str]]:
    """Convert any stats_engine result dict into (kind, default_title, headers, rows, footnotes)."""
    test_name = str(result.get("test") or "").strip().lower()
    model_name = str(result.get("model") or result.get("model_type") or "").strip().lower()
    footnotes: list[str] = [
        "Significance codes: *** p < 0.001, ** p < 0.01, * p < 0.05, ns: not significant."
    ]

    # ---- 13 Statistical Tests ----
    if test_name == "independent_samples":
        rec = str(result.get("recommended") or "Welch")
        st_d = result.get("student") or {}
        we_d = result.get("welch") or {}
        lev = result.get("levene") or {}
        headers = ["Method", "t", "df", "p-value", "95% CI (Diff)", "Effect Size"]
        rows = [
            [
                f"Student's t{' (Rec.)' if rec == 'Student' else ''}",
                _fmt_num(st_d.get("t")),
                _fmt_num(st_d.get("df")),
                _fmt_p(st_d.get("p")),
                _fmt_ci(st_d.get("ci95")),
                f"Cohen's d = {_fmt_num(result.get('cohens_d'))}",
            ],
            [
                f"Welch's t{' (Rec.)' if rec == 'Welch' else ''}",
                _fmt_num(we_d.get("t")),
                _fmt_num(we_d.get("df")),
                _fmt_p(we_d.get("p")),
                _fmt_ci(we_d.get("ci95")),
                f"Hedges' g = {_fmt_num(result.get('hedges_g'))}",
            ],
            [
                "Levene's variance test",
                f"W = {_fmt_num(lev.get('W'))}",
                "--",
                _fmt_p(lev.get("p")),
                "--",
                f"Mean diff = {_fmt_num(result.get('mean_diff'))}",
            ],
        ]
        return "independent_samples", "Independent-Samples t-Test Summary", headers, rows, footnotes

    if test_name == "paired":
        headers = ["Statistic", "Value"]
        rows = [
            ["Paired t", _fmt_num(result.get("t"))],
            ["df", _fmt_num(result.get("df"))],
            ["p-value", _fmt_p(result.get("p"))],
            ["Mean difference", _fmt_num(result.get("mean_diff"))],
            ["95% CI", _fmt_ci(result.get("ci95"))],
            ["Cohen's dz", _fmt_num(result.get("cohens_dz"))],
        ]
        return "paired", "Paired-Samples t-Test Summary", headers, rows, footnotes

    if test_name == "one_sample":
        headers = ["Statistic", "Value"]
        rows = [
            ["One-sample t", _fmt_num(result.get("t"))],
            ["df", _fmt_num(result.get("df"))],
            ["p-value", _fmt_p(result.get("p"))],
            ["Sample mean", _fmt_num(result.get("mean"))],
            ["95% CI", _fmt_ci(result.get("ci95"))],
            ["Cohen's d", _fmt_num(result.get("cohens_d"))],
        ]
        return "one_sample", "One-Sample t-Test Summary", headers, rows, footnotes

    if test_name == "anova_one_way":
        headers = ["Group / Contrast", "n / Diff", "Mean / q", "SD / HSD", "SEM / p-value"]
        rows: list[list[str]] = []
        for idx, g in enumerate(result.get("groups") or []):
            rows.append(
                [
                    f"Group {idx + 1}",
                    str(g.get("n", "--")),
                    _fmt_num(g.get("mean")),
                    _fmt_num(g.get("sd")),
                    _fmt_num(g.get("sem")),
                ]
            )
        for tk in result.get("posthoc_tukey") or []:
            pair = tk.get("pair") or [0, 1]
            rows.append(
                [
                    f"Tukey G{pair[0] + 1} vs G{pair[1] + 1}",
                    _fmt_num(tk.get("diff")),
                    _fmt_num(tk.get("q")),
                    _fmt_num(tk.get("hsd")),
                    _fmt_p(tk.get("p")),
                ]
            )
        footnotes.insert(
            0,
            f"Omnibus ANOVA: F({result.get('df1')}, {result.get('df2')}) = {_fmt_num(result.get('F'))}, "
            f"p = {_fmt_p(result.get('p'))}, eta^2 = {_fmt_num(result.get('eta2'))}, "
            f"omega^2 = {_fmt_num(result.get('omega2'))}.",
        )
        return "anova_one_way", "One-Way ANOVA and Tukey-Kramer Post-Hoc Comparison", headers, rows, footnotes

    if test_name == "mann_whitney_u":
        headers = ["Statistic", "Value"]
        rows = [
            ["Mann-Whitney U1 / U2", f"{_fmt_num(result.get('U1'))} / {_fmt_num(result.get('U2'))}"],
            ["U (min)", _fmt_num(result.get("U"))],
            ["z-score", _fmt_num(result.get("z"))],
            ["p-value", _fmt_p(result.get("p"))],
            ["Rank-biserial r", _fmt_num(result.get("r_rb"))],
            ["Tie correction", _fmt_num(result.get("tie_correction"))],
        ]
        return "mann_whitney_u", "Mann-Whitney U Test Summary", headers, rows, footnotes

    if test_name == "wilcoxon_signed_rank":
        headers = ["Statistic", "Value"]
        rows = [
            ["W+", _fmt_num(result.get("W_plus"))],
            ["W-", _fmt_num(result.get("W_minus"))],
            ["z-score", _fmt_num(result.get("z"))],
            ["p-value", _fmt_p(result.get("p"))],
        ]
        return "wilcoxon_signed_rank", "Wilcoxon Signed-Rank Test Summary", headers, rows, footnotes

    if test_name == "kruskal_wallis":
        headers = ["Comparison", "z-score", "p (raw)", "p (Bonferroni)"]
        rows = []
        for row in result.get("posthoc_dunn") or []:
            pair = row.get("pair") or [0, 1]
            rows.append(
                [
                    f"Dunn G{pair[0] + 1} vs G{pair[1] + 1}",
                    _fmt_num(row.get("z")),
                    _fmt_p(row.get("p_raw"), with_stars=False),
                    _fmt_p(row.get("p_bonf")),
                ]
            )
        if not rows:
            headers = ["Statistic", "Value"]
            rows = [
                ["Kruskal-Wallis H", _fmt_num(result.get("H"))],
                ["df", _fmt_num(result.get("df"))],
                ["p-value", _fmt_p(result.get("p"))],
            ]
        else:
            footnotes.insert(
                0,
                f"Omnibus Kruskal-Wallis H = {_fmt_num(result.get('H'))}, df = {result.get('df')}, "
                f"p = {_fmt_p(result.get('p'))}.",
            )
        return "kruskal_wallis", "Kruskal-Wallis Test and Dunn Post-Hoc Summary", headers, rows, footnotes

    if test_name == "chi2_independence":
        headers = ["Statistic", "Value"]
        rows = [
            ["Chi-square", _fmt_num(result.get("chi2"))],
            ["df", _fmt_num(result.get("df"))],
            ["p-value", _fmt_p(result.get("p"))],
            ["Cramer's V", _fmt_num(result.get("cramers_v"))],
            ["Min expected count", _fmt_num(result.get("min_expected"))],
        ]
        return "chi2_independence", "Chi-Square Test of Independence", headers, rows, footnotes

    if test_name == "fisher_exact_2x2":
        headers = ["Statistic", "Value"]
        rows = [
            ["Two-sided p-value", _fmt_p(result.get("p"))],
            ["Odds ratio (OR)", _fmt_num(result.get("odds_ratio"))],
        ]
        return "fisher_exact_2x2", "Fisher's Exact Test (2x2)", headers, rows, footnotes

    if test_name == "normality":
        headers = ["Diagnostic", "Value"]
        rows = [
            ["Jarque-Bera statistic", _fmt_num(result.get("jarque_bera"))],
            ["p-value", _fmt_p(result.get("p"))],
            ["Skewness", _fmt_num(result.get("skewness"))],
            ["Excess kurtosis", _fmt_num(result.get("excess_kurtosis"))],
            ["Recommendation", str(result.get("recommendation") or "--")],
        ]
        return "normality", "Normality Diagnostics Summary", headers, rows, footnotes

    if "adjusted" in result and isinstance(result.get("adjusted"), list):
        method = str(result.get("method") or "bh_fdr")
        headers = ["Hypothesis #", f"Adjusted p ({method})", "Significance"]
        rows = [
            [str(i), _fmt_p(pv, with_stars=False), _p_stars(pv)]
            for i, pv in enumerate(result["adjusted"], 1)
        ]
        return "adjust_pvalues", f"Multiple-Testing P-Value Adjustment ({method})", headers, rows, footnotes

    if test_name in ("pearson", "spearman"):
        headers = ["Metric", "Value"]
        if test_name == "pearson":
            rows = [
                ["Pearson r", _fmt_num(result.get("r"))],
                ["Sample size n", _fmt_num(result.get("n"))],
                ["p-value", _fmt_p(result.get("p"))],
                ["95% CI (Fisher z)", _fmt_ci(result.get("ci95_fisherz"))],
            ]
            return "pearson", "Pearson Correlation Analysis", headers, rows, footnotes
        rows = [
            ["Spearman rho", _fmt_num(result.get("rho"))],
            ["Sample size n", _fmt_num(result.get("n"))],
            ["p-value", _fmt_p(result.get("p"))],
            ["p-value method", str(result.get("p_method") or "--")],
        ]
        return "spearman", "Spearman Rank Correlation Analysis", headers, rows, footnotes

    if test_name == "ols":
        vifs = result.get("vif") or []
        headers = ["Term", "Coef.", "SE", "t", "p-value", "95% CI", "VIF"]
        rows = []
        for idx, c in enumerate(result.get("coefficients") or []):
            vif_val = vifs[idx] if idx < len(vifs) else None
            rows.append(
                [
                    str(c.get("name") or f"x{idx}"),
                    _fmt_num(c.get("coef")),
                    _fmt_num(c.get("se")),
                    _fmt_num(c.get("t")),
                    _fmt_p(c.get("p")),
                    _fmt_ci(c.get("ci95")),
                    _fmt_num(vif_val) if vif_val is not None else "--",
                ]
            )
        footnotes.insert(
            0,
            f"Model fit: R^2 = {_fmt_num(result.get('r2'))}, adj. R^2 = {_fmt_num(result.get('r2_adj'))}, "
            f"RMSE = {_fmt_num(result.get('rmse'))}, MAE = {_fmt_num(result.get('mae'))}, "
            f"Durbin-Watson = {_fmt_num(result.get('durbin_watson'))}.",
        )
        return "ols", "Ordinary Least Squares (OLS) Regression Summary", headers, rows, footnotes

    # ---- 8 Scientific Model Fits ----
    if model_name == "spectrum_deconvolution" or isinstance(result.get("peaks"), list):
        peaks = result.get("peaks") or []
        has_scherrer = any("scherrer_nm" in pk for pk in peaks if isinstance(pk, dict))
        headers = ["Peak", "Center", "FWHM", "Height", "Area", "Area (%)", "Lorentz frac."]
        if has_scherrer:
            headers.append("Scherrer (nm)")
        rows = []
        for idx, pk in enumerate(peaks, 1):
            if not isinstance(pk, dict):
                continue
            r_cells = [
                f"Peak {idx}",
                _fmt_num(pk.get("center"), 5),
                _fmt_num(pk.get("fwhm")),
                _fmt_num(pk.get("height")),
                _fmt_num(pk.get("area")),
                _fmt_num(pk.get("area_pct")),
                _fmt_num(pk.get("eta")),
            ]
            if has_scherrer:
                r_cells.append(_fmt_num(pk.get("scherrer_nm")))
            rows.append(r_cells)
        fit_notes = [
            f"Peak shape: {result.get('peak_shape', 'gaussian')}; "
            f"R^2 = {_fmt_num(result.get('r2'))}, RMSE = {_fmt_num(result.get('rmse'))}, "
            f"AIC = {_fmt_num(result.get('aic'))}, BIC = {_fmt_num(result.get('bic'))}."
        ]
        return "spectrum_deconvolution", "Spectral Deconvolution Peak Parameters", headers, rows, fit_notes

    if model_name or isinstance(result.get("params"), dict):
        params = result.get("params") or {}
        param_se = result.get("param_se") or {}
        param_ci = result.get("param_ci95") or {}
        headers = ["Parameter", "Estimate", "SE", "95% CI"]
        rows = []
        for k, v in params.items():
            rows.append(
                [
                    str(k),
                    _fmt_num(v),
                    _fmt_num(param_se.get(k)),
                    _fmt_ci(param_ci.get(k)),
                ]
            )
        if model_name == "langmuir" and result.get("R_L") is not None:
            rows.append(["R_L (separation factor)", _fmt_num(result.get("R_L")), "--", f"C0 = {_fmt_num(result.get('C0'))}"])
        if model_name == "eis_nyquist":
            if result.get("depression_angle_deg") is not None:
                rows.append(["Depression angle (deg)", _fmt_num(result.get("depression_angle_deg")), "--", "--"])
            if result.get("radius") is not None:
                rows.append(["Arc radius", _fmt_num(result.get("radius")), "--", "--"])
        fit_notes = [
            f"Converged: {'Yes' if result.get('converged', True) else 'No'}; "
            f"R^2 = {_fmt_num(result.get('r2'))}, adj. R^2 = {_fmt_num(result.get('r2_adj'))}, "
            f"RMSE = {_fmt_num(result.get('rmse'))}, AIC = {_fmt_num(result.get('aic'))}, "
            f"BIC = {_fmt_num(result.get('bic'))}."
        ]
        nice_model = (model_name or "scientific_model").replace("_", " ").title()
        return model_name or "model_fit", f"Nonlinear Fit Parameters ({nice_model})", headers, rows, fit_notes

    # Generic scalar fallback
    headers = ["Metric", "Value"]
    rows = []
    for k, v in result.items():
        if k in {"reproduce_python", "report_snippet_en", "report_snippet_zh", "assumptions"}:
            continue
        if isinstance(v, (int, float, str, bool)) or v is None:
            rows.append([str(k), _fmt_num(v) if isinstance(v, (int, float, bool)) else str(v or "--")])
    return "generic", "Statistical Analysis Summary", headers, rows or [["Result", "N/A"]], []


def format_stats_booktabs(
    result: dict[str, Any],
    *,
    title: str | None = None,
    label: str | None = None,
    style: str = "nature",
) -> dict[str, Any]:
    """Generate publication-ready LaTeX `booktabs` + Markdown + CSV tables from any stats_engine output."""
    if not isinstance(result, dict) or not result:
        raise ValueError("result 必须是非空的统计或拟合结果对象。")

    clean_style = str(style or "nature").strip().lower()
    if clean_style not in {"nature", "acs", "science", "rsc", "ieee", "apa"}:
        clean_style = "nature"

    kind, default_title, headers, rows, footnotes = _build_table_spec(result)
    caption = str(title or "").strip() or default_title
    raw_lbl = str(label or "").strip()
    if raw_lbl:
        clean_lbl = re.sub(r"[^A-Za-z0-9_:\-]+", "_", raw_lbl).strip("_") or f"tab:{kind}"
        if not clean_lbl.startswith("tab:"):
            clean_lbl = f"tab:{clean_lbl}"
    else:
        clean_lbl = f"tab:{re.sub(r'[^A-Za-z0-9_]+', '_', kind).strip('_') or 'stats'}"

    # Alignment: first column left-aligned, remaining columns right-aligned for numbers
    col_spec = "l" + "r" * max(0, len(headers) - 1)
    tex_lines = [
        f"% ProbeLab {clean_style.upper()}-style booktabs table (requires \\usepackage{{booktabs}})",
        "\\begin{table}[htbp]",
        "  \\centering",
        f"  \\caption{{{escape_latex(caption)}}}",
        f"  \\label{{{clean_lbl}}}",
        f"  \\begin{{tabular}}{{{col_spec}}}",
        "    \\toprule",
        "    " + " & ".join(f"\\textbf{{{escape_latex(h)}}}" for h in headers) + r" \\",
        "    \\midrule",
    ]
    for row in rows:
        tex_lines.append("    " + " & ".join(escape_latex(cell) for cell in row) + r" \\")
    tex_lines.append("    \\bottomrule")
    tex_lines.append("  \\end{tabular}")
    if footnotes:
        joined_notes = " ".join(escape_latex(fn) for fn in footnotes if fn)
        if joined_notes:
            tex_lines.append(f"  \\par\\smallskip\\footnotesize{{{joined_notes}}}")
    tex_lines.append("\\end{table}")
    latex = "\n".join(tex_lines) + "\n"

    # Markdown table
    def _md_esc(cell: Any) -> str:
        return re.sub(r"\s+", " ", str(cell or "")).strip().replace("|", r"\|")

    md_lines = [
        f"### {caption}",
        "",
        "| " + " | ".join(_md_esc(h) for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        md_lines.append("| " + " | ".join(_md_esc(cell) for cell in row) + " |")
    if footnotes:
        md_lines.append("")
        for fn in footnotes:
            md_lines.append(f"*{fn}*")
    markdown = "\n".join(md_lines) + "\n"

    # CSV
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow([_sanitize_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([_sanitize_csv_cell(cell) for cell in row])
    csv_text = buf.getvalue()

    return {
        "ok": True,
        "kind": kind,
        "style": clean_style,
        "title": caption,
        "label": clean_lbl,
        "headers": headers,
        "rows": rows,
        "footnotes": footnotes,
        "latex": latex,
        "markdown": markdown,
        "csv": csv_text,
    }


def format_direct_booktabs(
    *,
    caption: str = "",
    label: str = "",
    headers: list[Any],
    rows: list[list[Any]],
    alignments: list[str] | None = None,
    note: str = "",
    source_label: str = "",
    style: str = "nature",
) -> dict[str, Any]:
    """Generate LaTeX booktabs / Markdown / CSV directly from tabular headers + rows (Track 7D contract)."""
    if not isinstance(headers, list) or not headers:
        raise ValueError("headers 必须是非空数组。")
    if not isinstance(rows, list):
        raise ValueError("rows 必须是二维数组。")

    clean_style = str(style or "nature").strip().lower()
    if clean_style not in {"nature", "acs", "science", "rsc", "ieee", "apa"}:
        clean_style = "nature"

    clean_headers = [str(h if h is not None else "") for h in headers]
    clean_rows = [
        [str(c if c is not None else "") for c in (r if isinstance(r, list) else [r])]
        for r in rows
    ]
    cap = str(caption or "").strip() or "Statistical Summary Table"
    raw_lbl = str(label or "").strip()
    if raw_lbl:
        clean_lbl = re.sub(r"[^A-Za-z0-9_:\-]+", "_", raw_lbl).strip("_") or "tab:summary"
        if not clean_lbl.startswith("tab:"):
            clean_lbl = f"tab:{clean_lbl}"
    else:
        clean_lbl = "tab:summary"

    align_chars: list[str] = []
    for idx in range(len(clean_headers)):
        raw_a = (
            str(alignments[idx]).strip().lower()
            if alignments and idx < len(alignments)
            else ("l" if idx == 0 else "r")
        )
        align_chars.append(raw_a if raw_a in {"l", "c", "r"} else ("l" if idx == 0 else "r"))
    col_spec = "".join(align_chars)

    footnotes = [x.strip() for x in (source_label, note) if x and str(x).strip()]
    tex_lines = [
        f"% ProbeLab {clean_style.upper()}-style booktabs table (requires \\usepackage{{booktabs}})",
        "\\begin{table}[htbp]",
        "  \\centering",
        f"  \\caption{{{escape_latex(cap)}}}",
        f"  \\label{{{clean_lbl}}}",
        f"  \\begin{{tabular}}{{{col_spec}}}",
        "    \\toprule",
        "    " + " & ".join(f"\\textbf{{{escape_latex(h)}}}" for h in clean_headers) + r" \\",
        "    \\midrule",
    ]
    for row in clean_rows:
        padded = row + [""] * max(0, len(clean_headers) - len(row))
        tex_lines.append("    " + " & ".join(escape_latex(cell) for cell in padded[: len(clean_headers)]) + r" \\")
    tex_lines.append("    \\bottomrule")
    tex_lines.append("  \\end{tabular}")
    if footnotes:
        tex_lines.append(f"  \\par\\smallskip\\footnotesize{{{' '.join(escape_latex(fn) for fn in footnotes)}}}")
    tex_lines.append("\\end{table}")
    latex = "\n".join(tex_lines) + "\n"

    def _md_esc(cell: Any) -> str:
        return re.sub(r"\s+", " ", str(cell or "")).strip().replace("|", r"\|")

    md_lines = [
        f"### {cap}",
        "",
        "| " + " | ".join(_md_esc(h) for h in clean_headers) + " |",
        "| " + " | ".join("---" for _ in clean_headers) + " |",
    ]
    for row in clean_rows:
        padded = row + [""] * max(0, len(clean_headers) - len(row))
        md_lines.append("| " + " | ".join(_md_esc(cell) for cell in padded[: len(clean_headers)]) + " |")
    if footnotes:
        md_lines.append("")
        for fn in footnotes:
            md_lines.append(f"*{fn}*")
    markdown = "\n".join(md_lines) + "\n"

    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow([_sanitize_csv_cell(h) for h in clean_headers])
    for row in clean_rows:
        padded = row + [""] * max(0, len(clean_headers) - len(row))
        writer.writerow([_sanitize_csv_cell(cell) for cell in padded[: len(clean_headers)]])
    csv_text = buf.getvalue()

    return {
        "ok": True,
        "kind": "direct_table",
        "style": clean_style,
        "title": cap,
        "label": clean_lbl,
        "headers": clean_headers,
        "rows": clean_rows,
        "footnotes": footnotes,
        "latex": latex,
        "markdown": markdown,
        "csv": csv_text,
    }
