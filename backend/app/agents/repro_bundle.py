"""One-click reproducible scientific archive builder (.zip).

Packages a statistical or curve-fitting run (from ``stats_engine``, ``sci_extra``,
or a persisted ``analysis_runs`` record) into a self-contained ZIP archive:

- ``data.csv``      — canonical UTF-8 raw input data (with optional CSV formula-injection neutralization)
- ``reproduce.py``  — standalone Python reproduction script (zero app imports)
- ``reproduce.R``   — corresponding standalone R reproduction script
- ``result.json``   — canonical formatted statistical result
- ``manifest.json`` — SHA-256 checksums, input fingerprint, software versions, and honesty note
"""
from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import math
import platform
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np

from ..db import analysis_lineage

__all__ = [
    "BUNDLE_FILES",
    "sanitize_csv_cell",
    "build_repro_filename",
    "build_data_csv",
    "build_r_script",
    "build_repro_zip_bytes",
]

BUNDLE_FILES = (
    "data.csv",
    "reproduce.py",
    "reproduce.R",
    "result.json",
    "manifest.json",
)

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
_PLAIN_NEG_NUMBER_RE = re.compile(r"^-(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_ABS_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\(?:Users|Documents and Settings|Windows|Program Files|[^\s\"',;<>|]+)\\[^\s\"',;<>|]*)"
    r"|(?:[A-Za-z]:/(?:Users|[^\s\"',;<>|]+)/[^\s\"',;<>|]*)"
    r"|(?:/(?:Users|home|root|var/folders|tmp)/[^\s\"',;<>|]+)",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------- #
# Sanitizers & formatting helpers                                              #
# --------------------------------------------------------------------------- #

def sanitize_csv_cell(value: Any, *, enabled: bool = True) -> str:
    """Serialize a CSV cell; prefix formula-triggering *string* cells with apostrophe."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        fv = float(value)
        if not math.isfinite(fv):
            return ""
        return repr(fv)
    text = str(value)
    if enabled and text:
        stripped = text.lstrip(" \t\r\n\v\f")
        is_plain_neg = (
            text[0] == "-"
            and bool(_PLAIN_NEG_NUMBER_RE.fullmatch(text))
            and math.isfinite(float(text))
        )
        if not is_plain_neg and (
            text[0] in _CSV_FORMULA_PREFIXES
            or stripped[:1] in ("=", "+", "-", "@")
        ):
            return "'" + text
    return text


def _scrub_abs_paths(text: str) -> str:
    return _ABS_PATH_RE.sub("<redacted-local-path>", str(text))


def _json_clean(obj: Any) -> Any:
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        fv = float(obj)
        return fv if math.isfinite(fv) else None
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.ndarray):
        return [_json_clean(v) for v in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): _json_clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_clean(v) for v in obj]
    return str(obj)


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def build_repro_filename(
    method: str = "",
    *,
    run_id: str = "",
    custom_name: str = "",
) -> str:
    """Build a safe ASCII ``.zip`` filename for HTTP Content-Disposition."""
    seed = str(custom_name or "").strip()
    if seed:
        # Take basename only to eliminate any traversal segments
        seed = Path(seed.replace("\\", "/")).name
        if seed.lower().endswith(".zip"):
            seed = seed[:-4]
    else:
        parts = ["repro", str(method or "analysis").strip()]
        if run_id:
            parts.append(str(run_id).strip())
        seed = "_".join(p for p in parts if p)
    safe = re.sub(r"[^A-Za-z0-9._\-]+", "_", seed).strip("._-")
    if not safe:
        safe = "repro_bundle"
    return f"{safe[:96]}.zip"


def _iso_utc_and_ziptime(created_at: Any) -> Tuple[str, Tuple[int, int, int, int, int, int]]:
    if isinstance(created_at, (int, float)) and math.isfinite(float(created_at)) and float(created_at) > 0:
        dt = datetime.fromtimestamp(float(created_at), tz=timezone.utc)
    elif isinstance(created_at, str) and created_at.strip():
        try:
            dt = datetime.fromisoformat(created_at.strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            else:
                dt = dt.astimezone(timezone.utc)
        except ValueError:
            dt = datetime.now(timezone.utc)
    else:
        dt = datetime.now(timezone.utc)
    iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    year = max(1980, min(2107, dt.year))
    ztime = (year, dt.month, dt.day, dt.hour, dt.minute, dt.second)
    return iso, ztime


def _r_str(text: str) -> str:
    s = str(text)
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    return f'"{s}"'


def _r_num_vec(values: Sequence[Any]) -> str:
    parts: List[str] = []
    for v in values:
        if v is None:
            parts.append("NA")
        elif isinstance(v, (int, float, np.integer, np.floating)) and math.isfinite(float(v)):
            parts.append(repr(float(v)))
        else:
            parts.append("NA")
    return "c(" + ", ".join(parts) + ")"


def _r_str_vec(values: Sequence[Any]) -> str:
    return "c(" + ", ".join(_r_str(str(v)) for v in values) + ")"


def _normalize_method_key(method: str) -> str:
    return str(method or "").strip().lower().replace("-", "_").replace(" ", "_")


# --------------------------------------------------------------------------- #
# Canonical raw data CSV serializer                                            #
# --------------------------------------------------------------------------- #

def build_data_csv(
    method: str,
    input_data: Any,
    options: Mapping[str, Any] | None = None,
    *,
    sanitize_csv: bool = True,
) -> str:
    """Serialize structured analysis input data into canonical UTF-8 CSV."""
    opts = dict(options or {})
    m = _normalize_method_key(method)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")

    def row(cells: Sequence[Any]) -> None:
        writer.writerow([sanitize_csv_cell(c, enabled=sanitize_csv) for c in cells])

    if not isinstance(input_data, dict):
        if isinstance(input_data, list):
            row(["index", "value"])
            for idx, v in enumerate(input_data):
                row([idx, json.dumps(_json_clean(v), ensure_ascii=False) if isinstance(v, (dict, list)) else v])
        else:
            row(["value"])
            row([input_data])
        return buf.getvalue()

    # 1. Dunnett (control + treatments)
    if "control" in input_data and "treatments" in input_data:
        ctrl_label = str(opts.get("control_label", input_data.get("control_label", "Control")))
        row(["group", "role", "value"])
        for val in input_data["control"]:
            row([ctrl_label, "control", val])
        tr = input_data["treatments"]
        if isinstance(tr, dict):
            for lbl, vals in tr.items():
                for val in vals:
                    row([lbl, "treatment", val])
        elif isinstance(tr, list):
            t_labels = opts.get("treatment_labels", input_data.get("treatment_labels"))
            for i, vals in enumerate(tr):
                lbl = t_labels[i] if isinstance(t_labels, list) and i < len(t_labels) else f"Treatment_{i + 1}"
                for val in vals:
                    row([lbl, "treatment", val])
        return buf.getvalue()

    # 2. Kaplan-Meier survival
    if "times" in input_data and "events" in input_data:
        times = input_data["times"]
        events = input_data["events"]
        groups = input_data.get("groups", opts.get("groups"))
        row(["sample_id", "group", "time", "event"])
        for i, (t, e) in enumerate(zip(times, events)):
            g = groups[i] if isinstance(groups, list) and i < len(groups) else "All"
            row([f"S{i + 1}", g, t, e])
        return buf.getvalue()

    # 3. Correlation matrix / PCA (matrix or column dict)
    if m in ("correlation_matrix", "corr_matrix", "pca", "pca_analysis"):
        raw_mat = (
            input_data.get("matrix")
            if "matrix" in input_data
            else input_data.get("data")
            if "data" in input_data
            else input_data.get("columns")
            if "columns" in input_data
            else input_data.get("X")
        )
        if isinstance(raw_mat, dict) and raw_mat:
            cols = list(raw_mat.keys())
            n_rows = max((len(v) for v in raw_mat.values() if isinstance(v, list)), default=0)
            row(["sample_id", *cols])
            for i in range(n_rows):
                row([f"S{i + 1}", *[raw_mat[c][i] if i < len(raw_mat[c]) else "" for c in cols]])
            return buf.getvalue()
        if isinstance(raw_mat, list) and raw_mat and isinstance(raw_mat[0], list):
            n_cols = len(raw_mat[0])
            f_names = opts.get("feature_names", input_data.get("feature_names"))
            cols = list(f_names) if isinstance(f_names, list) and len(f_names) == n_cols else [f"F{j + 1}" for j in range(n_cols)]
            s_labels = opts.get("sample_labels", input_data.get("sample_labels"))
            grps = opts.get("groups", input_data.get("groups"))
            header = ["sample_id"] + (["group"] if isinstance(grps, list) and len(grps) == len(raw_mat) else []) + cols
            row(header)
            for i, rvals in enumerate(raw_mat):
                sid = s_labels[i] if isinstance(s_labels, list) and i < len(s_labels) else f"S{i + 1}"
                prefix = [sid] + ([grps[i]] if len(header) == 2 + n_cols else [])
                row([*prefix, *rvals])
            return buf.getvalue()

    # 4. Two-group lists (a/b or x/y)
    if ("a" in input_data and "b" in input_data) and m not in ("ttest_paired", "paired"):
        row(["group", "value"])
        for val in input_data["a"]:
            row(["a", val])
        for val in input_data["b"]:
            row(["b", val])
        return buf.getvalue()

    # 5. Paired or XY (x/y)
    if "x" in input_data and "y" in input_data and isinstance(input_data["x"], list) and isinstance(input_data["y"], list):
        row(["index", "x", "y"])
        for i, (xv, yv) in enumerate(zip(input_data["x"], input_data["y"])):
            row([i, xv, yv])
        return buf.getvalue()
    if "a" in input_data and "b" in input_data:
        row(["index", "a", "b"])
        for i, (av, bv) in enumerate(zip(input_data["a"], input_data["b"])):
            row([i, av, bv])
        return buf.getvalue()

    # 6. Multi-group list (ANOVA / Kruskal-Wallis)
    if "groups" in input_data and isinstance(input_data["groups"], list):
        row(["group", "value"])
        for gi, gvals in enumerate(input_data["groups"]):
            if isinstance(gvals, list):
                for val in gvals:
                    row([f"Group_{gi + 1}", val])
            else:
                row([f"Group_{gi + 1}", gvals])
        return buf.getvalue()

    # 7. Contingency table (chi2 / fisher)
    if "observed" in input_data or "table" in input_data:
        tbl = input_data.get("observed") if "observed" in input_data else input_data.get("table")
        if isinstance(tbl, list) and tbl and isinstance(tbl[0], list):
            row(["row", *[f"col_{j + 1}" for j in range(len(tbl[0]))]])
            for i, rvals in enumerate(tbl):
                row([f"row_{i + 1}", *rvals])
            return buf.getvalue()

    # 8. OLS regression (X, y)
    if "X" in input_data and "y" in input_data and isinstance(input_data["X"], list):
        X = input_data["X"]
        y = input_data["y"]
        if X and isinstance(X[0], list):
            f_names = opts.get("feature_names")
            cols = list(f_names) if isinstance(f_names, list) and len(f_names) == len(X[0]) else [f"x{j}" for j in range(len(X[0]))]
            row(["index", "y", *cols])
            for i, (yv, rvals) in enumerate(zip(y, X)):
                row([i, yv, *rvals])
            return buf.getvalue()

    # 9. Single-vector inputs (one-sample t / normality / p-value adjust)
    for key in ("pvalues", "p_values", "a", "x"):
        if key in input_data and isinstance(input_data[key], list):
            row(["index", key])
            for i, v in enumerate(input_data[key]):
                row([i, v])
            return buf.getvalue()

    # Generic key/value fallback
    row(["key", "value_json"])
    for k, v in input_data.items():
        row([k, json.dumps(_json_clean(v), ensure_ascii=False)])
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# R script generator for stats_engine methods (sci_extra provides its own)     #
# --------------------------------------------------------------------------- #

def build_r_script(
    method: str,
    input_data: Any,
    options: Mapping[str, Any] | None = None,
    result: Mapping[str, Any] | None = None,
) -> str:
    """Return an idiomatic standalone R script matching ``method``."""
    if isinstance(result, Mapping):
        existing = str(result.get("reproduce_r") or "").strip()
        if existing:
            return existing + ("\n" if not existing.endswith("\n") else "")

    opts = dict(options or {})
    d = input_data if isinstance(input_data, dict) else {}
    m = _normalize_method_key(method)

    # Hypothesis tests
    if m in ("ttest_independent", "ttest_ind", "independent", "t_test_ind", "independent_samples"):
        a = d.get("a", d.get("x", []))
        b = d.get("b", d.get("y", []))
        eq = opts.get("equal_var")
        var_eq = "TRUE" if eq is True else "FALSE"
        return "\n".join([
            "# Reproducible R script: independent-samples t-test",
            f"a <- {_r_num_vec(a)}",
            f"b <- {_r_num_vec(b)}",
            f"res <- t.test(a, b, var.equal = {var_eq})",
            "print(res)",
            "",
        ])

    if m in ("ttest_paired", "paired"):
        a = d.get("a", d.get("x", []))
        b = d.get("b", d.get("y", []))
        return "\n".join([
            "# Reproducible R script: paired-samples t-test",
            f"a <- {_r_num_vec(a)}",
            f"b <- {_r_num_vec(b)}",
            "res <- t.test(a, b, paired = TRUE)",
            "print(res)",
            "",
        ])

    if m in ("ttest_one_sample", "one_sample"):
        a = d.get("a", d.get("x", []))
        mu = float(opts.get("mu", d.get("mu", 0.0)))
        return "\n".join([
            "# Reproducible R script: one-sample t-test",
            f"a <- {_r_num_vec(a)}",
            f"res <- t.test(a, mu = {mu!r})",
            "print(res)",
            "",
        ])

    if m in ("anova_one_way", "anova"):
        groups = d.get("groups", [])
        vals = [v for g in groups for v in g]
        lbls = [f"G{i + 1}" for i, g in enumerate(groups) for _ in g]
        return "\n".join([
            "# Reproducible R script: one-way ANOVA + Tukey HSD",
            f"value <- {_r_num_vec(vals)}",
            f"group <- factor({_r_str_vec(lbls)})",
            "fit <- aov(value ~ group)",
            "print(summary(fit))",
            "print(TukeyHSD(fit))",
            "",
        ])

    if m in ("mann_whitney_u", "mwu"):
        a = d.get("a", d.get("x", []))
        b = d.get("b", d.get("y", []))
        return "\n".join([
            "# Reproducible R script: Mann-Whitney U (Wilcoxon rank-sum) test",
            f"x <- {_r_num_vec(a)}",
            f"y <- {_r_num_vec(b)}",
            "print(wilcox.test(x, y, paired = FALSE, exact = FALSE, correct = FALSE))",
            "",
        ])

    if m in ("wilcoxon_signed_rank", "wilcoxon"):
        a = d.get("a", d.get("x", []))
        b = d.get("b", d.get("y"))
        if b is None:
            return "\n".join([
                "# Reproducible R script: Wilcoxon signed-rank test",
                f"x <- {_r_num_vec(a)}",
                "print(wilcox.test(x, exact = FALSE, correct = FALSE))",
                "",
            ])
        return "\n".join([
            "# Reproducible R script: Wilcoxon signed-rank paired test",
            f"x <- {_r_num_vec(a)}",
            f"y <- {_r_num_vec(b)}",
            "print(wilcox.test(x, y, paired = TRUE, exact = FALSE, correct = FALSE))",
            "",
        ])

    if m in ("kruskal_wallis", "kw"):
        groups = d.get("groups", [])
        vals = [v for g in groups for v in g]
        lbls = [f"G{i + 1}" for i, g in enumerate(groups) for _ in g]
        return "\n".join([
            "# Reproducible R script: Kruskal-Wallis rank-sum test",
            f"value <- {_r_num_vec(vals)}",
            f"group <- factor({_r_str_vec(lbls)})",
            "print(kruskal.test(value ~ group))",
            "",
        ])

    if m in ("chi2_independence", "chi2", "chi_square"):
        tbl = d.get("observed", d.get("table", []))
        flat = [v for r in tbl for v in r]
        nrow = len(tbl)
        return "\n".join([
            "# Reproducible R script: Pearson chi-square test of independence",
            f"tbl <- matrix({_r_num_vec(flat)}, nrow = {nrow}L, byrow = TRUE)",
            "print(chisq.test(tbl, correct = FALSE))",
            "",
        ])

    if m in ("fisher_exact_2x2", "fisher"):
        tbl = d.get("table", d.get("observed", []))
        flat = [v for r in tbl for v in r]
        return "\n".join([
            "# Reproducible R script: Fisher's exact test (2x2)",
            f"tbl <- matrix({_r_num_vec(flat)}, nrow = 2L, byrow = TRUE)",
            "print(fisher.test(tbl))",
            "",
        ])

    if m in ("normality", "normality_diagnostics", "jarque_bera"):
        x = d.get("x", d.get("a", []))
        return "\n".join([
            "# Reproducible R script: Jarque-Bera normality diagnostics",
            f"x <- {_r_num_vec(x)}",
            "n <- length(x); m <- mean(x)",
            "m2 <- mean((x - m)^2); m3 <- mean((x - m)^3); m4 <- mean((x - m)^4)",
            "jb <- n / 6 * (m3^2 / m2^3 + (m4 / m2^2 - 3)^2 / 4)",
            "p_val <- exp(-jb / 2)",
            "cat('JB =', jb, 'p =', p_val, '\\n')",
            "",
        ])

    if m == "adjust_pvalues":
        pvals = d.get("pvalues", d.get("p_values", []))
        adj = str(opts.get("method", "bh_fdr")).lower()
        r_adj = {"bh_fdr": "BH", "fdr": "BH", "bh": "BH", "holm": "holm", "bonferroni": "bonferroni"}.get(adj, "BH")
        return "\n".join([
            "# Reproducible R script: multiple-testing p-value adjustment",
            f"p_raw <- {_r_num_vec(pvals)}",
            f"p_adj <- p.adjust(p_raw, method = {_r_str(r_adj)})",
            "print(p_adj)",
            "",
        ])

    if m in ("correlation", "correlation_analysis", "pearson", "spearman"):
        x = d.get("x", [])
        y = d.get("y", [])
        cm = str(opts.get("method", "spearman" if m == "spearman" else "pearson")).lower()
        if cm not in ("pearson", "spearman"):
            cm = "pearson"
        return "\n".join([
            f"# Reproducible R script: {cm} correlation analysis",
            f"x <- {_r_num_vec(x)}",
            f"y <- {_r_num_vec(y)}",
            f"print(cor.test(x, y, method = {_r_str(cm)}))",
            "",
        ])

    if m in ("ols", "ols_regression", "regression"):
        X = d.get("X", [])
        y = d.get("y", [])
        n_cols = len(X[0]) if X and isinstance(X[0], list) else 0
        f_names = opts.get("feature_names") or [f"x{i}" for i in range(n_cols)]
        col_defs = [f"  {_r_str(f_names[j])} = {_r_num_vec([r[j] for r in X])}" for j in range(n_cols)]
        return "\n".join([
            "# Reproducible R script: multiple linear OLS regression",
            "df <- data.frame(",
            f"  y = {_r_num_vec(y)}" + (",\n" + ",\n".join(col_defs) if col_defs else ""),
            "  , check.names = FALSE",
            ")",
            "fit <- lm(y ~ ., data = df)",
            "print(summary(fit))",
            "print(confint(fit))",
            "",
        ])

    # Curve-fitting models
    if "x" in d and "y" in d and isinstance(d["x"], list) and isinstance(d["y"], list):
        params = result.get("params", {}) if isinstance(result, Mapping) else {}
        x_vec = _r_num_vec(d["x"])
        y_vec = _r_num_vec(d["y"])
        if m in ("langmuir",):
            qm = float(params.get("q_max", max(d["y"]) if d["y"] else 1.0))
            kl = float(params.get("K_L", 0.1))
            return "\n".join([
                "# Reproducible R script: Langmuir isotherm nonlinear fit",
                f"x <- {x_vec}",
                f"y <- {y_vec}",
                f"fit <- nls(y ~ q_max * K_L * x / (1 + K_L * x), start = list(q_max = {qm!r}, K_L = {kl!r}))",
                "print(summary(fit))",
                "",
            ])
        if m in ("freundlich",):
            kf = float(params.get("K_F", 1.0))
            nf = float(params.get("n", 2.0))
            return "\n".join([
                "# Reproducible R script: Freundlich isotherm nonlinear fit",
                f"x <- {x_vec}",
                f"y <- {y_vec}",
                f"fit <- nls(y ~ K_F * x^(1 / n), start = list(K_F = {kf!r}, n = {nf!r}))",
                "print(summary(fit))",
                "",
            ])
        if m in ("pseudo_first_order", "pfo"):
            qe = float(params.get("q_e", max(d["y"]) if d["y"] else 1.0))
            k1 = float(params.get("k1", 0.1))
            return "\n".join([
                "# Reproducible R script: pseudo-first-order kinetic fit",
                f"t <- {x_vec}",
                f"q <- {y_vec}",
                f"fit <- nls(q ~ q_e * (1 - exp(-k1 * t)), start = list(q_e = {qe!r}, k1 = {k1!r}))",
                "print(summary(fit))",
                "",
            ])
        if m in ("pseudo_second_order", "pso"):
            qe = float(params.get("q_e", max(d["y"]) if d["y"] else 1.0))
            k2 = float(params.get("k2", 0.1))
            return "\n".join([
                "# Reproducible R script: pseudo-second-order kinetic fit",
                f"t <- {x_vec}",
                f"q <- {y_vec}",
                f"fit <- nls(q ~ (k2 * q_e^2 * t) / (1 + k2 * q_e * t), start = list(q_e = {qe!r}, k2 = {k2!r}))",
                "print(summary(fit))",
                "",
            ])
        if m in ("first_order_decay", "decay"):
            k1 = float(params.get("k1", 0.1))
            return "\n".join([
                "# Reproducible R script: normalized first-order decay fit",
                f"t <- {x_vec}",
                f"y <- {y_vec}",
                f"fit <- nls(y ~ exp(-k1 * t), start = list(k1 = {k1!r}))",
                "print(summary(fit))",
                "",
            ])
        if m == "arrhenius":
            unit = str(opts.get("temperature_unit", "K")).upper().replace("°", "")
            offset = 273.15 if unit.startswith("C") else 0.0
            gas = float(opts.get("R_gas_kJmolK", 0.00831446261815324))
            return "\n".join([
                "# Reproducible R script: Arrhenius linear regression on ln(k)",
                f"temp <- {x_vec}",
                f"rate <- {y_vec}",
                f"tk <- temp + {offset!r}",
                f"fit <- lm(log(rate) ~ I(-1 / ({gas!r} * tk)))",
                "print(summary(fit))",
                "cat('Ea (kJ/mol) =', coef(fit)[2], 'ln_A =', coef(fit)[1], '\\n')",
                "",
            ])

    # Honest fallback reading data.csv without inventing unsupported model formulas
    safe_method = re.sub(r"[\r\n\x00]+", " ", str(method or "analysis")).strip() or "analysis"
    return "\n".join([
        f"# Reproducible R starter script for method: {safe_method}",
        "# Inspect data.csv and result.json for raw inputs and computed outputs.",
        "raw <- read.csv('data.csv', stringsAsFactors = FALSE, check.names = FALSE)",
        "print(str(raw))",
        "print(head(raw))",
        "",
    ])


def _is_valid_standalone_py(code: str) -> bool:
    if not code or "from app." in code or "import app." in code:
        return False
    try:
        ast.parse(code)
    except SyntaxError:
        return False
    return True


def _regenerate_python_script(
    method: str,
    input_data: Any,
    options: Mapping[str, Any] | None,
) -> str:
    """Regenerate a complete untruncated standalone Python script if stored code was truncated."""
    m = _normalize_method_key(method)
    opts = dict(options or {})
    if isinstance(input_data, dict):
        try:
            from . import sci_extra, stats_engine

            adv_set = {
                "dunnett", "dunnett_test", "dunnett_posthoc",
                "correlation_matrix", "corr_matrix",
                "pca", "pca_analysis",
                "survival_km", "kaplan_meier", "km", "km_survival", "survival",
                "dose_response_4pl", "4pl", "hill", "dose_response", "four_parameter_logistic",
            }
            fit_set = {
                "pseudo_first_order", "pfo",
                "first_order_decay", "decay",
                "pseudo_second_order", "pso",
                "langmuir", "freundlich", "arrhenius",
                "spectrum_deconvolution", "spectrum", "deconvolution",
                "eis_nyquist", "eis", "nyquist",
            }
            if m in adv_set:
                rebuilt = sci_extra.run_advanced_analysis(method, input_data, opts)
                return str(rebuilt.get("reproduce_python") or "")
            if m in fit_set and "x" in input_data and "y" in input_data:
                rebuilt = stats_engine.fit_scientific_model(method, input_data["x"], input_data["y"], opts)
                return str(rebuilt.get("reproduce_python") or "")
            rebuilt = stats_engine.run_statistical_test(method, input_data, opts)
            return str(rebuilt.get("reproduce_python") or "")
        except (ValueError, KeyError, TypeError, ZeroDivisionError, ArithmeticError, np.linalg.LinAlgError):
            return ""
    return ""


def _resolve_python_script(
    method: str,
    input_data: Any,
    options: Mapping[str, Any] | None,
    result: Mapping[str, Any],
    repro_code_override: str = "",
) -> str:
    # Prefer the full untruncated script on result, then override, then regeneration
    for candidate in (
        str(result.get("reproduce_python") or "").strip(),
        str(repro_code_override or "").strip(),
    ):
        if _is_valid_standalone_py(candidate):
            return _scrub_abs_paths(candidate) + "\n"

    regenerated = _regenerate_python_script(method, input_data, options).strip()
    if _is_valid_standalone_py(regenerated):
        return _scrub_abs_paths(regenerated) + "\n"

    payload = _json_clean({"method": method, "data": input_data, "options": dict(options or {})})
    return (
        "# Reproducible Python payload inspection script (standalone source unavailable)\n"
        "import json\n"
        f"payload = json.loads({json.dumps(payload, ensure_ascii=False, allow_nan=False)!r})\n"
        "with open('result.json', 'r', encoding='utf-8') as fh:\n"
        "    result = json.load(fh)\n"
        "print('method:', payload['method'])\n"
        "print('result_keys:', sorted(result.keys()))\n"
    )


# --------------------------------------------------------------------------- #
# Main ZIP builder                                                             #
# --------------------------------------------------------------------------- #

def build_repro_zip_bytes(
    *,
    analysis_run: Mapping[str, Any] | None = None,
    method: str = "",
    kind: str = "",
    input_data: Any = None,
    options: Mapping[str, Any] | None = None,
    result: Mapping[str, Any] | None = None,
    run_id: str = "",
    dataset_label: str = "",
    created_at: Any = None,
    sanitize_csv: bool = True,
) -> bytes:
    """Build a deterministic in-memory ZIP archive containing full reproduction artifacts."""
    if analysis_run is not None:
        if not isinstance(analysis_run, Mapping):
            raise ValueError("analysis_run 必须是对象。")
        snap = analysis_run.get("input_snapshot") if isinstance(analysis_run.get("input_snapshot"), Mapping) else {}
        eff_run_id = str(run_id or analysis_run.get("id") or "").strip()
        eff_kind = str(kind or analysis_run.get("kind") or "stats_test").strip()
        eff_method = str(
            method
            or analysis_run.get("test_type")
            or snap.get("method")
            or snap.get("test_type")
            or snap.get("model_type")
            or "analysis"
        ).strip()
        eff_label = str(dataset_label or analysis_run.get("dataset_label") or "").strip()
        eff_created = created_at if created_at is not None else analysis_run.get("created_at")
        eff_opts = dict(options if options is not None else (analysis_run.get("params") or snap.get("options") or {}))
        if input_data is not None:
            eff_data = input_data
        elif "data" in snap:
            eff_data = snap["data"]
        elif "x" in snap and "y" in snap:
            eff_data = {"x": snap["x"], "y": snap["y"]}
        else:
            eff_data = {k: v for k, v in snap.items() if k not in ("test_type", "model_type", "method", "options")}
        eff_result = dict(result if result is not None else (analysis_run.get("result") or {}))
        repro_override = str(analysis_run.get("repro_code") or "")
        stored_sha = str(analysis_run.get("data_sha256") or "").strip()
    else:
        if not isinstance(result, Mapping):
            raise ValueError("必须提供有效的 analysis_run 或 result 对象。")
        eff_run_id = str(run_id or "").strip()
        eff_method = str(method or result.get("method") or result.get("test") or result.get("model") or "analysis").strip()
        eff_kind = str(kind or ("curve_fit" if eff_method in ("dose_response_4pl", "langmuir", "freundlich", "arrhenius", "eis_nyquist", "pseudo_first_order", "pseudo_second_order", "first_order_decay", "spectrum_deconvolution") else "stats_test")).strip()
        eff_label = str(dataset_label or "").strip()
        eff_created = created_at
        eff_opts = dict(options or {})
        eff_data = input_data if input_data is not None else {}
        eff_result = dict(result)
        repro_override = ""
        stored_sha = ""

    created_iso, zip_time = _iso_utc_and_ziptime(eff_created)
    input_sha = stored_sha or analysis_lineage.compute_canonical_sha256(_json_clean(eff_data))

    csv_text = build_data_csv(eff_method, eff_data, eff_opts, sanitize_csv=sanitize_csv)
    py_text = _resolve_python_script(eff_method, eff_data, eff_opts, eff_result, repro_code_override=repro_override)
    r_text = _scrub_abs_paths(build_r_script(eff_method, eff_data, eff_opts, eff_result))
    result_clean = _json_clean(eff_result)
    result_text = json.dumps(result_clean, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    result_text = _scrub_abs_paths(result_text)

    artifact_payloads: Dict[str, Tuple[bytes, str]] = {
        "data.csv": (csv_text.encode("utf-8"), "text/csv; charset=utf-8"),
        "reproduce.py": (py_text.encode("utf-8"), "text/x-python; charset=utf-8"),
        "reproduce.R": (r_text.encode("utf-8"), "text/plain; charset=utf-8"),
        "result.json": (result_text.encode("utf-8"), "application/json; charset=utf-8"),
    }

    files_meta: Dict[str, Dict[str, Any]] = {}
    for fname, (raw_bytes, media_type) in artifact_payloads.items():
        files_meta[fname] = {
            "sha256": _sha256_bytes(raw_bytes),
            "size_bytes": len(raw_bytes),
            "media_type": media_type,
        }

    manifest = {
        "schema_version": "1.0",
        "run_id": eff_run_id,
        "persisted": bool(eff_run_id),
        "method": eff_method,
        "kind": eff_kind,
        "dataset_label": _scrub_abs_paths(eff_label),
        "created_at": created_iso,
        "input_sha256": input_sha,
        "csv_formula_sanitized": bool(sanitize_csv),
        "files": files_meta,
        "software": {
            "app": "ProbeLab",
            "python_version": platform.python_version(),
            "numpy_version": np.__version__,
        },
        "reproducibility_note": (
            "reproduce.py uses only NumPy and the Python standard library (zero application imports). "
            "reproduce.R provides the corresponding R workflow (some tests require CRAN packages noted at the top of the script). "
            "No local user paths are included in this archive. "
            "Review assumptions inside result.json before drawing scientific conclusions."
        ),
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    manifest_bytes = manifest_text.encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in ("data.csv", "reproduce.py", "reproduce.R", "result.json"):
            raw_bytes, _ = artifact_payloads[fname]
            info = zipfile.ZipInfo(filename=fname, date_time=zip_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, raw_bytes)
        minfo = zipfile.ZipInfo(filename="manifest.json", date_time=zip_time)
        minfo.compress_type = zipfile.ZIP_DEFLATED
        minfo.external_attr = 0o644 << 16
        zf.writestr(minfo, manifest_bytes)
    return buf.getvalue()
