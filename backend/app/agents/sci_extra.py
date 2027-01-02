"""Advanced scientific statistics engine (pure numpy + Python stdlib).

Extends ``stats_engine`` with five publication-grade methods while maintaining
zero external dependencies beyond NumPy and the Python standard library:

- Dunnett post-hoc many-to-one comparisons (exact Gauss-Legendre quadrature)
- Correlation matrix (Pearson / Spearman) with multiple-testing FDR correction
- Principal component analysis (SVD, scree data, scores, loadings, contributions)
- Kaplan-Meier survival curves (Greenwood 95% CI) + Mantel-Cox log-rank test
- Four-parameter logistic (4PL / Hill) dose-response nonlinear fit

Every public function validates inputs strictly, raises ``ValueError`` with clear
Chinese messages for malformed/constant/dimension-mismatched/non-finite data,
and returns self-contained ``reproduce_python``, ``reproduce_r``, and a
read-only ``figure_hint`` compatible with ``pub_figure``.
"""
from __future__ import annotations

import inspect
import json
import math
from functools import lru_cache
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

from . import stats_engine as _se

__all__ = [
    "ADVANCED_METHODS",
    "run_dunnett_test",
    "run_correlation_matrix",
    "run_pca_analysis",
    "run_survival_km",
    "run_dose_response_4pl",
    "run_advanced_analysis",
]

_SQRT2 = math.sqrt(2.0)
_SQRT2PI = math.sqrt(2.0 * math.pi)

ADVANCED_METHODS = (
    "dunnett",
    "correlation_matrix",
    "pca",
    "survival_km",
    "dose_response_4pl",
)


# --------------------------------------------------------------------------- #
# Validation & formatting helpers                                              #
# --------------------------------------------------------------------------- #

def _check_alpha(alpha: Any) -> float:
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
        raise ValueError("显著性水平 alpha 必须是 (0, 1) 内的实数。")
    val = float(alpha)
    if not math.isfinite(val) or not (0.0 < val < 1.0):
        raise ValueError("显著性水平 alpha 必须严格介于 0 与 1 之间。")
    return val


def _to_1d_float(values: Any, name: str, *, minimum: int = 1) -> np.ndarray:
    if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple, np.ndarray)):
        raise ValueError(f"输入 {name} 必须是一维数值数组。")
    try:
        raw = np.asarray(values)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"输入 {name} 无法解析为一维数值数组：{exc}") from exc
    if raw.ndim != 1 or len(raw) < minimum:
        raise ValueError(f"输入 {name} 必须为一维数组且至少包含 {minimum} 个观测值。")
    if raw.dtype == np.bool_:
        raise ValueError(f"输入 {name} 不能为布尔数组。")
    if raw.dtype == object:
        for item in raw:
            if isinstance(item, bool) or not isinstance(item, (int, float, np.integer, np.floating)):
                raise ValueError(f"输入 {name} 包含非数值元素。")
    try:
        arr = raw.astype(float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"输入 {name} 包含无法转换为浮点数的元素。") from exc
    if not np.isfinite(arr).all():
        raise ValueError(f"输入 {name} 包含 NaN 或 Inf，已拒绝计算。")
    return arr


def _to_2d_float(matrix: Any, name: str, *, min_rows: int = 2, min_cols: int = 2) -> np.ndarray:
    if isinstance(matrix, (str, bytes)) or not isinstance(matrix, (list, tuple, np.ndarray)):
        raise ValueError(f"输入 {name} 必须是二维数值矩阵。")
    try:
        raw = np.asarray(matrix)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"输入 {name} 无法解析为规则的二维矩阵：{exc}") from exc
    if raw.ndim != 2:
        raise ValueError(f"输入 {name} 必须是二维矩阵（当前维度：{raw.ndim}）。")
    if raw.shape[0] < min_rows or raw.shape[1] < min_cols:
        raise ValueError(f"输入 {name} 至少需要 {min_rows} 行与 {min_cols} 列（当前：{raw.shape[0]}×{raw.shape[1]}）。")
    if raw.dtype == np.bool_:
        raise ValueError(f"输入 {name} 不能为布尔矩阵。")
    if raw.dtype == object:
        for item in raw.flat:
            if isinstance(item, bool) or not isinstance(item, (int, float, np.integer, np.floating)):
                raise ValueError(f"输入 {name} 包含非数值元素。")
    try:
        arr = raw.astype(float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"输入 {name} 包含无法转换为浮点数的元素。") from exc
    if not np.isfinite(arr).all():
        raise ValueError(f"输入 {name} 包含 NaN 或 Inf，已拒绝计算。")
    return arr


def _to_label_list(labels: Any, expected_len: int, prefix: str, name: str) -> List[str]:
    if labels is None:
        return [f"{prefix}{i + 1}" for i in range(expected_len)]
    if isinstance(labels, (str, bytes)) or not isinstance(labels, (list, tuple, np.ndarray)):
        raise ValueError(f"{name} 必须是字符串或标签数组。")
    out = [str(v).strip() for v in labels]
    if len(out) != expected_len:
        raise ValueError(f"{name} 长度（{len(out)}）与预期（{expected_len}）不一致。")
    if any(not s for s in out):
        raise ValueError(f"{name} 包含空标签。")
    return out


def _fmt(x: Any, sig: int = 4) -> str:
    return _se._fmt(x, sig)


def _plain(obj: Any) -> Any:
    return _se._plain(obj)


def _r_str(text: str) -> str:
    """Safely quote an arbitrary Python string as an R double-quoted string literal."""
    s = str(text)
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    return f'"{s}"'


def _r_num_vec(values: Sequence[float]) -> str:
    return "c(" + ", ".join(repr(float(v)) for v in values) + ")"


def _r_int_vec(values: Sequence[int]) -> str:
    return "c(" + ", ".join(f"{int(v)}L" for v in values) + ")"


def _r_str_vec(values: Sequence[str]) -> str:
    return "c(" + ", ".join(_r_str(v) for v in values) + ")"


def _wrap_extra(
    result: Dict[str, Any],
    *,
    method: str,
    en: str,
    zh: str,
    assumptions: List[str],
    repro_python: str,
    repro_r: str,
    figure_hint: Dict[str, Any],
) -> Dict[str, Any]:
    result["method"] = method
    result["report_snippet_en"] = en
    result["report_snippet_zh"] = zh
    result["assumptions"] = list(assumptions)
    result["reproduce_python"] = repro_python
    result["reproduce_r"] = repro_r
    result["figure_hint"] = _plain(figure_hint)
    return _plain(result)


# --------------------------------------------------------------------------- #
# Standalone Python reproduction script builder (zero app.* imports)           #
# --------------------------------------------------------------------------- #

_SE_NEEDED = (
    "_lgamma", "_betacf", "betai", "_gser", "_gcf", "gammp", "gammq",
    "norm_cdf", "_norm_pdf", "norm_ppf", "_bisect_inv", "t_cdf", "t_ppf",
    "chi2_cdf", "chi2_ppf",
    "_fmt", "_rankdata", "_plain", "_sample", "_variable", "_small",
    "adjust_pvalues", "_jacobian", "_solve",
)

_EXTRA_SKIP = {"_repro_extra", "_standalone_extra", "_wrap_extra"}


@lru_cache(maxsize=16)
def _standalone_extra(entry_func: str) -> str:
    """Inline required ``stats_engine`` + ``sci_extra`` helpers with zero app imports."""
    se_seen: set[str] = set()
    se_sources: List[str] = []
    ex_seen: set[str] = set(_EXTRA_SKIP)
    ex_sources: List[str] = []

    def _walk_code(code: Any, cb) -> None:
        for ref in code.co_names:
            cb(ref)
        for const in code.co_consts:
            if inspect.iscode(const):
                _walk_code(const, cb)

    def include_se(name: str) -> None:
        if name in se_seen or name not in _SE_NEEDED:
            return
        fn = inspect.unwrap(getattr(_se, name, None))
        if not inspect.isfunction(fn):
            return
        se_seen.add(name)
        _walk_code(fn.__code__, include_se)
        se_sources.append(inspect.getsource(fn))

    def include_extra(name: str) -> None:
        if name in ex_seen:
            return
        fn = globals().get(name)
        if fn is None:
            return
        unwrapped = inspect.unwrap(fn)
        if not inspect.isfunction(unwrapped) or unwrapped.__module__ != __name__:
            return
        ex_seen.add(name)
        _walk_code(unwrapped.__code__, _include_any)
        ex_sources.append(inspect.getsource(unwrapped))

    def _include_any(name: str) -> None:
        if name in _SE_NEEDED:
            include_se(name)
        include_extra(name)

    # Always include _plain for _wrap_extra stub; all other helpers are tree-shaken.
    include_se("_plain")
    include_extra(entry_func)

    header = [
        "from __future__ import annotations",
        "import json",
        "import math",
        "from collections import Counter",
        "from functools import lru_cache",
        "from typing import Any, Dict, List, Sequence, Tuple",
        "import numpy as np",
        "",
        "_SQRT2 = math.sqrt(2.0)",
        "_SQRT2PI = math.sqrt(2.0 * math.pi)",
        "",
        "class _StatsEngineShim:",
        "    pass",
        "",
        "# --- Numerical foundation (inline, zero external app imports) ---",
    ]
    shim_bind = ["_se = _StatsEngineShim()"]
    for name in _SE_NEEDED:
        if name in se_seen:
            shim_bind.append(f"_se.{name} = {name}")

    stubs = [
        "",
        "def _repro_extra(*args, **kwargs) -> str:",
        "    return ''",
        "",
        "def _wrap_extra(result, *, method, en, zh, assumptions, repro_python, repro_r, figure_hint):",
        "    result['method'] = method",
        "    result['report_snippet_en'] = en",
        "    result['report_snippet_zh'] = zh",
        "    result['assumptions'] = list(assumptions)",
        "    result['reproduce_python'] = repro_python",
        "    result['reproduce_r'] = repro_r",
        "    result['figure_hint'] = _plain(figure_hint)",
        "    return _plain(result)",
        "",
    ]
    return "\n".join(header + se_sources + [""] + shim_bind + stubs + ex_sources)


def _repro_extra(entry_func: str, data_block: str, call_expr: str) -> str:
    try:
        src = _standalone_extra(entry_func)
    except (OSError, TypeError):
        return (
            "# Standalone source extraction unavailable in this runtime.\n"
            "import json\n"
            f"{data_block}\n"
            f"result = {{'note': 'run {entry_func} with installed scientific backend'}}\n"
            "print(json.dumps(result, ensure_ascii=False, indent=2))\n"
        )
    return (
        f"{src}\n\n"
        f"# --- Input data & execution ---\n"
        f"{data_block}\n"
        f"result = {call_expr}\n"
        "print(json.dumps(result, ensure_ascii=False, indent=2))\n"
    )


# --------------------------------------------------------------------------- #
# 1. Dunnett post-hoc test (many-to-one control vs treatments)                 #
# --------------------------------------------------------------------------- #

@lru_cache(maxsize=32)
def _dunnett_quad_nodes(nu: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build Gauss-Legendre quadrature nodes for (u0, w = chi_nu / sqrt(nu)).

    Splits the w domain around its mode (~1) so small residual degrees of freedom
    (nu = 1..20) remain highly accurate without truncating skewness.
    """
    n_u = 96
    u_raw, u_w_raw = np.polynomial.legendre.leggauss(n_u)
    u_nodes = u_raw * 9.0
    phi_w = u_w_raw * np.exp(-0.5 * u_nodes * u_nodes) * (9.0 / _SQRT2PI)
    phi_w = phi_w / np.sum(phi_w)

    if nu <= 30:
        w_lo = 1e-6 if nu <= 2 else max(1e-6, math.sqrt(_se.chi2_ppf(1e-10, nu) / nu))
        w_hi = math.sqrt(_se.chi2_ppf(1.0 - 1e-10, nu) / nu)
        w_mid = min(max(1.0, w_lo * 2.0), w_hi * 0.5)
        n_seg = 64
        g_x, g_w = np.polynomial.legendre.leggauss(n_seg)
        w1 = 0.5 * (w_mid - w_lo) * (g_x + 1.0) + w_lo
        dw1 = 0.5 * (w_mid - w_lo) * g_w
        w2 = 0.5 * (w_hi - w_mid) * (g_x + 1.0) + w_mid
        dw2 = 0.5 * (w_hi - w_mid) * g_w
        w_nodes = np.concatenate([w1, w2])
        dw = np.concatenate([dw1, dw2])
    else:
        spread = 10.0 / math.sqrt(nu)
        w_lo = max(1e-6, 1.0 - spread)
        w_hi = 1.0 + spread
        g_x, g_w = np.polynomial.legendre.leggauss(96)
        w_nodes = 0.5 * (w_hi - w_lo) * (g_x + 1.0) + w_lo
        dw = 0.5 * (w_hi - w_lo) * g_w

    # Log-density of W = chi_nu / sqrt(nu) up to additive constant
    log_d = (nu - 1.0) * np.log(w_nodes) - 0.5 * nu * (w_nodes * w_nodes - 1.0)
    log_d -= float(np.max(log_d))
    density = dw * np.exp(log_d)
    density = density / float(np.sum(density))
    return u_nodes, phi_w, w_nodes, density


def _dunnett_tail_prob(
    q: float,
    lambdas: np.ndarray,
    nu: int,
    *,
    two_sided: bool,
) -> float:
    """Compute exact P(max_j |T_j| > q) or P(max_j T_j > q) via cancellation-free sum.

    Uses ``1 - prod_j (1 - q_j) = -expm1(sum_j log1p(-q_j))`` so very small
    p-values retain full floating-point precision instead of collapsing to 0.
    """
    m = len(lambdas)
    if m == 1:
        p1 = _se.t_cdf(-q, nu)
        return float(min(1.0, max(0.0, 2.0 * p1 if two_sided else p1)))
    if q <= 0.0 and two_sided:
        return 1.0
    if q == 0.0 and not two_sided:
        return _dunnett_tail_prob_raw(0.0, lambdas, nu, two_sided=False)
    return _dunnett_tail_prob_raw(q, lambdas, nu, two_sided=two_sided)


def _dunnett_tail_prob_raw(
    q: float,
    lambdas: np.ndarray,
    nu: int,
    *,
    two_sided: bool,
) -> float:
    u_nodes, phi_w, w_nodes, density = _dunnett_quad_nodes(nu)
    inv_s = 1.0 / np.sqrt(1.0 - lambdas * lambdas)
    log_stay = np.zeros((len(w_nodes), len(u_nodes)), dtype=float)
    blocked = np.zeros_like(log_stay, dtype=bool)
    erfc = math.erfc
    inv_sqrt2 = 1.0 / _SQRT2

    qw = q * w_nodes[:, None]
    for j in range(len(lambdas)):
        lam = float(lambdas[j])
        scale = float(inv_s[j])
        lu = lam * u_nodes[None, :]
        z_hi = (qw + lu) * (scale * inv_sqrt2)
        q_hi = np.fromiter(map(erfc, z_hi.flat), dtype=float, count=z_hi.size).reshape(z_hi.shape) * 0.5
        if two_sided:
            z_lo = (qw - lu) * (scale * inv_sqrt2)
            q_lo = np.fromiter(map(erfc, z_lo.flat), dtype=float, count=z_lo.size).reshape(z_lo.shape) * 0.5
            qj = q_hi + q_lo
        else:
            qj = q_hi
        hit = qj >= 1.0
        blocked |= hit
        safe_q = np.where(hit, 0.0, np.clip(qj, 0.0, 1.0 - 1e-16))
        log_stay += np.log1p(-safe_q)

    fail_prob = np.where(blocked, 1.0, -np.expm1(log_stay))
    tail = float(density @ fail_prob @ phi_w)
    return min(1.0, max(0.0, tail))


def _dunnett_critical_value(
    alpha: float,
    lambdas: np.ndarray,
    nu: int,
    *,
    two_sided: bool,
) -> float:
    if len(lambdas) == 1:
        p = 1.0 - alpha / 2.0 if two_sided else 1.0 - alpha
        return float(_se.t_ppf(p, nu))
    lo = 0.0
    hi = 2.0
    while _dunnett_tail_prob(hi, lambdas, nu, two_sided=two_sided) > alpha:
        hi *= 2.0
        if hi > 1e5:
            raise ArithmeticError("无法收敛求解 Dunnett 临界值。")
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _dunnett_tail_prob(mid, lambdas, nu, two_sided=two_sided) > alpha:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-9 * max(1.0, mid):
            break
    return 0.5 * (lo + hi)


def run_dunnett_test(
    control: Any,
    treatments: Any,
    *,
    treatment_labels: Sequence[str] | None = None,
    control_label: str = "Control",
    alternative: str = "two-sided",
    alpha: float = 0.05,
) -> Dict[str, Any]:
    """Dunnett's many-to-one post-hoc comparisons of treatment groups vs one control."""
    alpha_f = _check_alpha(alpha)
    alt = str(alternative or "two-sided").strip().lower().replace("_", "-")
    if alt not in ("two-sided", "greater", "less"):
        raise ValueError("alternative 仅支持 'two-sided'、'greater' 或 'less'。")
    ctrl_name = str(control_label or "Control").strip() or "Control"
    ctrl = _to_1d_float(control, "control", minimum=2)

    if isinstance(treatments, dict):
        if not treatments:
            raise ValueError("treatments 不能为空字典。")
        t_labels = [str(k).strip() for k in treatments.keys()]
        if any(not lbl for lbl in t_labels):
            raise ValueError("treatments 分组标签不能为空。")
        t_groups = [_to_1d_float(v, f"treatments[{k}]", minimum=2) for k, v in treatments.items()]
    else:
        if isinstance(treatments, (str, bytes)) or not isinstance(treatments, (list, tuple)):
            raise ValueError("treatments 必须为分组数组列表或 {组名: 数组} 字典。")
        if len(treatments) < 1:
            raise ValueError("至少需要 1 个实验组与对照组比较。")
        t_groups = [_to_1d_float(g, f"treatments[{i}]", minimum=2) for i, g in enumerate(treatments)]
        t_labels = _to_label_list(treatment_labels, len(t_groups), "Treatment_", "treatment_labels")

    m = len(t_groups)
    all_groups = [ctrl, *t_groups]
    ns = [len(g) for g in all_groups]
    n0 = ns[0]
    df_error = sum(ns) - (m + 1)
    if df_error < 1:
        raise ValueError("残差自由度不足（至少需要一组样本量大于 1）。")

    ssw = sum(float(np.sum((g - float(np.mean(g))) ** 2)) for g in all_groups)
    if ssw <= 0.0:
        raise ValueError("所有组内方差均为零（常量样本），无法计算 Dunnett 统计量。")
    msw = ssw / df_error
    sp = math.sqrt(msw)
    mean0 = float(np.mean(ctrl))
    sd0 = float(np.std(ctrl, ddof=1))

    lambdas = np.array([math.sqrt(nj / (nj + n0)) for nj in ns[1:]], dtype=float)
    two_sided = alt == "two-sided"
    crit = _dunnett_critical_value(alpha_f, lambdas, df_error, two_sided=two_sided)

    comparisons: List[Dict[str, Any]] = []
    for lbl, g, nj in zip(t_labels, t_groups, ns[1:]):
        mj = float(np.mean(g))
        sdj = float(np.std(g, ddof=1))
        diff = mj - mean0
        se = sp * math.sqrt(1.0 / nj + 1.0 / n0)
        t_stat = diff / se
        if alt == "two-sided":
            pval = _dunnett_tail_prob(abs(t_stat), lambdas, df_error, two_sided=True)
            ci_low: float | None = diff - crit * se
            ci_high: float | None = diff + crit * se
        elif alt == "greater":
            pval = _dunnett_tail_prob(t_stat, lambdas, df_error, two_sided=False)
            ci_low = diff - crit * se
            ci_high = None
        else:
            pval = _dunnett_tail_prob(-t_stat, lambdas, df_error, two_sided=False)
            ci_low = None
            ci_high = diff + crit * se

        comparisons.append({
            "treatment": lbl,
            "control": ctrl_name,
            "n_treatment": int(nj),
            "n_control": int(n0),
            "mean_treatment": mj,
            "mean_control": mean0,
            "sd_treatment": sdj,
            "sd_control": sd0,
            "mean_diff": diff,
            "se": se,
            "t_stat": t_stat,
            "p_value": pval,
            "ci_low": ci_low,
            "ci_high": ci_high,
            "ci_level": 1.0 - alpha_f,
            "significant": bool(pval < alpha_f),
        })

    n_sig = sum(1 for c in comparisons if c["significant"])
    assumptions = [
        "Assumes independent observations, approximate normality within groups, and homoscedasticity (pooled MSE).",
        f"Exact Dunnett multivariate-t distribution evaluated via Gauss-Legendre quadrature (df={df_error}, m={m}).",
    ]
    if min(ns) < 5:
        assumptions.append("存在样本量小于 5 的组别，请谨慎解释正态性与方差齐性假设。")
    if len(set(ns[1:])) > 1:
        assumptions.append("Unbalanced treatment sample sizes handled via exact unequal-correlation structure rho_jl = lambda_j * lambda_l.")
    if alt != "two-sided":
        assumptions.append(f"One-sided test ({alt}); open confidence interval bound is serialized as None.")

    en = (
        f"Dunnett's post-hoc test ({alt}, alpha={_fmt(alpha_f)}, df={df_error}, "
        f"critical |t|={_fmt(crit)}): {n_sig}/{m} treatments differed significantly from {ctrl_name}."
    )
    zh = (
        f"Dunnett 事后检验（{alt}，α={_fmt(alpha_f)}，自由度 df={df_error}，"
        f"临界值={_fmt(crit)}）：共 {m} 个实验组对比 {ctrl_name}，其中 {n_sig} 组达到显著性。"
    )

    ctrl_list = ctrl.tolist()
    tr_lists = [g.tolist() for g in t_groups]
    repro_py = _repro_extra(
        "run_dunnett_test",
        f"control = {ctrl_list!r}\ntreatments = {tr_lists!r}\ntreatment_labels = {t_labels!r}",
        f"run_dunnett_test(control, treatments, treatment_labels=treatment_labels, "
        f"control_label={ctrl_name!r}, alternative={alt!r}, alpha={alpha_f!r})",
    )

    all_vals = ctrl_list + [v for g in tr_lists for v in g]
    all_grps = [ctrl_name] * n0 + [lbl for lbl, g in zip(t_labels, tr_lists) for _ in g]
    r_alt_map = {"two-sided": "two.sided", "greater": "greater", "less": "less"}
    repro_r = "\n".join([
        "# Reproducible R script for Dunnett's post-hoc test",
        "# Requires: install.packages('multcomp')",
        "library(multcomp)",
        f"value <- {_r_num_vec(all_vals)}",
        f"group <- factor({_r_str_vec(all_grps)}, levels = {_r_str_vec([ctrl_name, *t_labels])})",
        "df <- data.frame(group = group, value = value)",
        "fit <- aov(value ~ group, data = df)",
        f"dunnett_res <- glht(fit, linfct = mcp(group = 'Dunnett'), alternative = {_r_str(r_alt_map[alt])})",
        f"print(summary(dunnett_res))",
        f"print(confint(dunnett_res, level = {1.0 - alpha_f!r}))",
    ])

    fig_hint = {
        "figure_type": "group_comparison",
        "note_zh": "可直接使用 group_comparison 渲染均值±SD 柱状图与对照组 Dunnett 显著性括号。",
        "note_en": "Render group means with SD bars and Dunnett significance brackets against the control group.",
        "recommended_spec": {
            "figure_type": "group_comparison",
            "title": f"Dunnett Comparisons vs {ctrl_name}",
            "y_label": "Response",
            "data": {
                "error": "sd",
                "groups": [
                    {"label": ctrl_name, "values": ctrl_list},
                    *[{"label": lbl, "values": g} for lbl, g in zip(t_labels, tr_lists)],
                ],
                "stat_annotations": [
                    {"pair": [0, idx + 1], "p": comp["p_value"]}
                    for idx, comp in enumerate(comparisons)
                ],
            },
        },
    }

    return _wrap_extra(
        {
            "test": "dunnett",
            "control_label": ctrl_name,
            "alternative": alt,
            "alpha": alpha_f,
            "n_control": int(n0),
            "n_treatments": int(m),
            "df_error": int(df_error),
            "msw": msw,
            "pooled_sd": sp,
            "critical_value": crit,
            "correlations": (np.outer(lambdas, lambdas) + np.diag(1.0 - lambdas * lambdas)).tolist(),
            "comparisons": comparisons,
            "n_significant": int(n_sig),
            "groups": [
                {"label": ctrl_name, "role": "control", "n": int(n0), "mean": mean0, "sd": sd0},
                *[
                    {
                        "label": comp["treatment"],
                        "role": "treatment",
                        "n": comp["n_treatment"],
                        "mean": comp["mean_treatment"],
                        "sd": comp["sd_treatment"],
                    }
                    for comp in comparisons
                ],
            ],
        },
        method="dunnett",
        en=en,
        zh=zh,
        assumptions=assumptions,
        repro_python=repro_py,
        repro_r=repro_r,
        figure_hint=fig_hint,
    )


# --------------------------------------------------------------------------- #
# 2. Correlation matrix with Benjamini-Hochberg / Holm / Bonferroni correction #
# --------------------------------------------------------------------------- #

def run_correlation_matrix(
    data: Any,
    *,
    feature_names: Sequence[str] | None = None,
    method: str = "pearson",
    adjust_method: str = "bh_fdr",
    alpha: float = 0.05,
) -> Dict[str, Any]:
    """Compute full correlation matrix, raw p-values, FDR-adjusted q-values, and significant pairs."""
    alpha_f = _check_alpha(alpha)
    corr_method = str(method or "pearson").strip().lower()
    if corr_method not in ("pearson", "spearman"):
        raise ValueError("method 仅支持 'pearson' 或 'spearman'。")
    adj_method = str(adjust_method or "bh_fdr").strip().lower()
    if adj_method not in ("bh_fdr", "fdr", "bh", "holm", "bonferroni"):
        raise ValueError("adjust_method 仅支持 'bh_fdr'、'holm' 或 'bonferroni'。")

    if isinstance(data, dict):
        if len(data) < 2:
            raise ValueError("相关矩阵至少需要 2 个变量列。")
        names = [str(k).strip() for k in data.keys()]
        if any(not nm for nm in names):
            raise ValueError("变量列名不能为空。")
        cols = [_to_1d_float(v, f"data[{k}]", minimum=3) for k, v in data.items()]
        lengths = {len(c) for c in cols}
        if len(lengths) != 1:
            raise ValueError("相关矩阵各变量列的样本数必须完全一致。")
        X = np.column_stack(cols)
    else:
        X = _to_2d_float(data, "data", min_rows=3, min_cols=2)
        names = _to_label_list(feature_names, X.shape[1], "Var_", "feature_names")

    n, k = X.shape
    for j in range(k):
        if float(np.ptp(X[:, j])) == 0.0:
            raise ValueError(f"变量列 '{names[j]}' 为常量列，相关系数无定义。")

    if corr_method == "spearman":
        work = np.column_stack([_se._rankdata(X[:, j]) for j in range(k)])
        p_mode = "t-approximation"
    else:
        work = X
        p_mode = "exact-t"

    centered = work - work.mean(axis=0, keepdims=True)
    norms = np.linalg.norm(centered, axis=0, keepdims=True)
    if np.any(norms <= 0.0):
        raise ValueError("存在零方差列，无法计算相关矩阵。")
    z = centered / norms
    r_mat = np.clip(z.T @ z, -1.0, 1.0)
    r_mat = 0.5 * (r_mat + r_mat.T)
    np.fill_diagonal(r_mat, 1.0)

    p_mat = np.zeros((k, k), dtype=float)
    upper_indices: List[Tuple[int, int]] = []
    upper_p: List[float] = []
    for i in range(k):
        for j in range(i + 1, k):
            rv = float(r_mat[i, j])
            if abs(rv) >= 1.0 - 1e-15:
                pv = 0.0
            else:
                pv = float(_se.betai(0.5 * (n - 2), 0.5, max(0.0, 1.0 - rv * rv)))
            p_mat[i, j] = pv
            p_mat[j, i] = pv
            upper_indices.append((i, j))
            upper_p.append(pv)

    upper_q = _se.adjust_pvalues(upper_p, adj_method).tolist()
    q_mat = np.zeros((k, k), dtype=float)
    pairs: List[Dict[str, Any]] = []
    for (i, j), pv, qv in zip(upper_indices, upper_p, upper_q):
        q_mat[i, j] = qv
        q_mat[j, i] = qv
        rv = float(r_mat[i, j])
        pairs.append({
            "var_x": names[i],
            "var_y": names[j],
            "i": int(i),
            "j": int(j),
            "r": rv,
            "p_value": float(pv),
            "q_value": float(qv),
            "n": int(n),
            "significant": bool(qv < alpha_f),
        })

    sig_pairs = sorted(
        [p for p in pairs if p["significant"]],
        key=lambda item: (item["q_value"], -abs(item["r"])),
    )
    strongest = max(pairs, key=lambda item: abs(item["r"]))
    n_mat = [[int(n)] * k for _ in range(k)]

    assumptions = [
        f"Complete-case analysis on n={n} finite observations across k={k} variables.",
        f"Multiple-testing correction applied to all m={len(upper_p)} unique off-diagonal pairs using {adj_method}.",
    ]
    if corr_method == "spearman":
        assumptions.append("Spearman rank correlation p-values use the t-approximation (consistent with R/SciPy large-sample default).")
    if n < 10:
        assumptions.append("样本量较小（n < 10），相关系数置信度有限。")

    en = (
        f"{corr_method.capitalize()} correlation matrix ({k} variables, n={n}, {adj_method}): "
        f"{len(sig_pairs)}/{len(pairs)} pairs significant at q<{_fmt(alpha_f)} "
        f"(strongest: {strongest['var_x']} vs {strongest['var_y']}, r={_fmt(strongest['r'])}, q={_fmt(strongest['q_value'])})."
    )
    zh = (
        f"{corr_method.capitalize()} 相关矩阵（{k} 个变量，n={n}，校正方法 {adj_method}）："
        f"{len(pairs)} 对变量中有 {len(sig_pairs)} 对满足 q<{_fmt(alpha_f)} "
        f"（最强相关：{strongest['var_x']} vs {strongest['var_y']}，r={_fmt(strongest['r'])}，q={_fmt(strongest['q_value'])}）。"
    )

    x_list = X.tolist()
    repro_py = _repro_extra(
        "run_correlation_matrix",
        f"data = {x_list!r}\nfeature_names = {names!r}",
        f"run_correlation_matrix(data, feature_names=feature_names, method={corr_method!r}, "
        f"adjust_method={adj_method!r}, alpha={alpha_f!r})",
    )

    r_padj_map = {"bh_fdr": "BH", "fdr": "BH", "bh": "BH", "holm": "holm", "bonferroni": "bonferroni"}
    col_defs = [f"  {_r_str(nm)} = {_r_num_vec(X[:, j].tolist())}" for j, nm in enumerate(names)]
    repro_r = "\n".join([
        "# Reproducible R script for correlation matrix with multiple-testing correction",
        "df <- data.frame(",
        ",\n".join(col_defs) + ",",
        "  check.names = FALSE",
        ")",
        f"r_mat <- cor(df, method = {_r_str(corr_method)})",
        "k <- ncol(df); n <- nrow(df)",
        "p_mat <- matrix(0, k, k, dimnames = dimnames(r_mat))",
        "for (i in seq_len(k - 1)) {",
        "  for (j in (i + 1):k) {",
        "    r_val <- r_mat[i, j]",
        "    if (abs(r_val) >= 1) { p_val <- 0 } else {",
        "      t_val <- abs(r_val) * sqrt((n - 2) / (1 - r_val^2))",
        "      p_val <- 2 * pt(-t_val, df = n - 2)",
        "    }",
        "    p_mat[i, j] <- p_mat[j, i] <- p_val",
        "  }",
        "}",
        "ut <- upper.tri(p_mat)",
        "q_mat <- matrix(0, k, k, dimnames = dimnames(r_mat))",
        f"q_vec <- p.adjust(p_mat[ut], method = {_r_str(r_padj_map[adj_method])})",
        "q_mat[ut] <- q_vec; q_mat[lower.tri(q_mat)] <- t(q_mat)[lower.tri(q_mat)]",
        "print(r_mat); print(p_mat); print(q_mat)",
    ])

    si, sj = strongest["i"], strongest["j"]
    fig_hint = {
        "figure_type": "kinetics_isotherm",
        "note_zh": "pub_figure 当前暂无独立热图原语；下方 recommended_spec 展示最强相关变量对的真实散点分布，完整热图可使用 r_matrix/q_matrix 绘制。",
        "note_en": "pub_figure does not yet ship a dedicated heatmap renderer; recommended_spec plots the strongest observed pair, while full matrices are provided in r_matrix/q_matrix.",
        "recommended_spec": {
            "figure_type": "kinetics_isotherm",
            "title": f"{strongest['var_x']} vs {strongest['var_y']}",
            "x_label": strongest["var_x"],
            "y_label": strongest["var_y"],
            "data": {
                "series": [
                    {
                        "label": f"r={_fmt(strongest['r'])}, q={_fmt(strongest['q_value'])}",
                        "x": X[:, si].tolist(),
                        "y": X[:, sj].tolist(),
                    }
                ]
            },
        },
    }

    return _wrap_extra(
        {
            "test": "correlation_matrix",
            "correlation_method": corr_method,
            "adjust_method": adj_method,
            "p_method": p_mode,
            "alpha": alpha_f,
            "feature_names": names,
            "n": int(n),
            "n_matrix": n_mat,
            "r_matrix": r_mat.tolist(),
            "p_matrix": p_mat.tolist(),
            "q_matrix": q_mat.tolist(),
            "n_tests": len(upper_p),
            "n_significant": len(sig_pairs),
            "significant_pairs": sig_pairs,
            "all_pairs": pairs,
        },
        method="correlation_matrix",
        en=en,
        zh=zh,
        assumptions=assumptions,
        repro_python=repro_py,
        repro_r=repro_r,
        figure_hint=fig_hint,
    )


# --------------------------------------------------------------------------- #
# 3. Principal Component Analysis (SVD)                                        #
# --------------------------------------------------------------------------- #

def run_pca_analysis(
    data: Any,
    *,
    feature_names: Sequence[str] | None = None,
    sample_labels: Sequence[str] | None = None,
    groups: Sequence[str] | None = None,
    center: bool = True,
    scale: bool = True,
    n_components: int | None = None,
) -> Dict[str, Any]:
    """Run SVD-based Principal Component Analysis with scree, scores, loadings, and contributions."""
    if not isinstance(center, bool) or not isinstance(scale, bool):
        raise ValueError("center 与 scale 必须是布尔值。")
    X = _to_2d_float(data, "data", min_rows=2, min_cols=2)
    n, p = X.shape
    f_names = _to_label_list(feature_names, p, "F", "feature_names")
    s_labels = _to_label_list(sample_labels, n, "S", "sample_labels")
    grp_labels = _to_label_list(groups, n, "G", "groups") if groups is not None else None

    max_comp = min(n, p)
    if n_components is None:
        k_out = max_comp
    else:
        if isinstance(n_components, bool) or not isinstance(n_components, int):
            raise ValueError("n_components 必须是正整数。")
        if not (1 <= n_components <= max_comp):
            raise ValueError(f"n_components 必须介于 1 与 {max_comp} 之间。")
        k_out = n_components

    means = X.mean(axis=0)
    stds = X.std(axis=0, ddof=1)
    if scale:
        for j in range(p):
            if float(stds[j]) == 0.0:
                raise ValueError(f"特征列 '{f_names[j]}' 为常量列（标准差为 0），无法执行标准化 PCA。")

    X_work = X - means if center else X.copy()
    if scale:
        X_work = X_work / stds

    if float(np.linalg.norm(X_work)) == 0.0:
        raise ValueError("预处理后的矩阵全为零（样本完全相同），PCA 无定义。")

    U, S, Vt = np.linalg.svd(X_work, full_matrices=False)
    # Deterministic sign convention: largest absolute loading in each PC is positive
    for idx in range(Vt.shape[0]):
        pivot = int(np.argmax(np.abs(Vt[idx, :])))
        if Vt[idx, pivot] < 0.0:
            Vt[idx, :] = -Vt[idx, :]
            U[:, idx] = -U[:, idx]

    denom = float(n - 1) if center else float(n)
    eigenvalues = (S * S) / denom
    total_var = float(np.sum(eigenvalues))
    if total_var <= 0.0:
        raise ValueError("总方差为零，无法计算解释方差比。")

    evr = eigenvalues / total_var
    cum_evr = np.cumsum(evr)
    scores = U * S
    loadings = Vt.T  # shape (p, max_comp), columns are unit eigenvectors

    # Feature contributions (%): squared loading * 100 (columns sum to 100%)
    feat_contrib = (loadings ** 2) * 100.0
    # Sample contributions (%): score_ik^2 / sum_i(score_ik^2) * 100
    ss_scores = np.sum(scores ** 2, axis=0)
    samp_contrib = np.zeros_like(scores)
    for j in range(scores.shape[1]):
        if ss_scores[j] > 0.0:
            samp_contrib[:, j] = (scores[:, j] ** 2) / ss_scores[j] * 100.0

    pc_names = [f"PC{i + 1}" for i in range(k_out)]
    scree_data = [
        {
            "component": f"PC{i + 1}",
            "index": i + 1,
            "singular_value": float(S[i]),
            "eigenvalue": float(eigenvalues[i]),
            "explained_variance_ratio": float(evr[i]),
            "cumulative_variance_ratio": float(cum_evr[i]),
        }
        for i in range(max_comp)
    ]

    assumptions = [
        f"SVD executed with center={center}, scale={scale} (sample SD ddof=1, matching R prcomp).",
        "Deterministic sign flip applied so the maximum-magnitude loading of each PC is positive.",
    ]
    if n < p:
        assumptions.append("样本数小于特征数（n < p），高阶主成分可能反映过拟合噪声。")
    if not scale:
        assumptions.append("未启用标准化（scale=False），高量纲特征将主导主成分方向。")

    pc1_pct = float(evr[0] * 100.0)
    pc2_pct = float(evr[1] * 100.0) if max_comp >= 2 else 0.0
    cum2_pct = float(cum_evr[min(1, max_comp - 1)] * 100.0)
    en = (
        f"PCA ({n} samples x {p} features, center={center}, scale={scale}): "
        f"PC1 explains {_fmt(pc1_pct)}%, PC2 explains {_fmt(pc2_pct)}% (cumulative {_fmt(cum2_pct)}%)."
    )
    zh = (
        f"主成分分析 PCA（{n} 样本 × {p} 特征，center={center}，scale={scale}）："
        f"PC1 解释方差 {_fmt(pc1_pct)}%，PC2 解释方差 {_fmt(pc2_pct)}%（累计 {_fmt(cum2_pct)}%）。"
    )

    x_list = X.tolist()
    repro_call_args = [
        f"feature_names={f_names!r}",
        f"sample_labels={s_labels!r}",
        f"center={center!r}",
        f"scale={scale!r}",
        f"n_components={k_out!r}",
    ]
    data_lines = [f"data = {x_list!r}"]
    if grp_labels is not None:
        data_lines.append(f"groups = {grp_labels!r}")
        repro_call_args.append("groups=groups")
    repro_py = _repro_extra(
        "run_pca_analysis",
        "\n".join(data_lines),
        f"run_pca_analysis(data, {', '.join(repro_call_args)})",
    )

    r_cols = [f"  {_r_str(nm)} = {_r_num_vec(X[:, j].tolist())}" for j, nm in enumerate(f_names)]
    repro_r_lines = [
        "# Reproducible R script for PCA via prcomp",
        "df <- data.frame(",
        ",\n".join(r_cols) + ",",
        f"  row.names = {_r_str_vec(s_labels)},",
        "  check.names = FALSE",
        ")",
        f"pca_fit <- prcomp(df, center = {'TRUE' if center else 'FALSE'}, scale. = {'TRUE' if scale else 'FALSE'})",
        "print(summary(pca_fit))",
        f"print(pca_fit$rotation[, 1:{k_out}, drop = FALSE])",
        f"print(pca_fit$x[, 1:{k_out}, drop = FALSE])",
    ]
    if grp_labels is not None:
        repro_r_lines.append(f"groups <- factor({_r_str_vec(grp_labels)})")
    repro_r = "\n".join(repro_r_lines)

    # Build valid scatter series using real PC1 vs PC2 scores (grouped if supplied)
    if max_comp >= 2:
        if grp_labels is not None:
            uniq_grps = list(dict.fromkeys(grp_labels))
            series = [
                {
                    "label": g,
                    "x": [float(scores[i, 0]) for i in range(n) if grp_labels[i] == g],
                    "y": [float(scores[i, 1]) for i in range(n) if grp_labels[i] == g],
                }
                for g in uniq_grps
            ]
        else:
            series = [{"label": "Samples", "x": scores[:, 0].tolist(), "y": scores[:, 1].tolist()}]
        fig_hint = {
            "figure_type": "kinetics_isotherm",
            "note_zh": "使用 PC1/PC2 得分坐标绘制二维主成分散点投影（不含拟合曲线）。",
            "note_en": "2D PCA score scatter projection (PC1 vs PC2) with no regression curve.",
            "recommended_spec": {
                "figure_type": "kinetics_isotherm",
                "title": "PCA Score Plot (PC1 vs PC2)",
                "x_label": f"PC1 ({pc1_pct:.1f}%)",
                "y_label": f"PC2 ({pc2_pct:.1f}%)",
                "data": {"series": series},
            },
        }
    else:
        fig_hint = {
            "figure_type": "group_comparison",
            "note_zh": "仅含 1 个有效主成分。",
            "note_en": "Only one principal component is available.",
            "recommended_spec": None,
        }

    return _wrap_extra(
        {
            "test": "pca",
            "n_samples": int(n),
            "n_features": int(p),
            "n_components": int(k_out),
            "center": center,
            "scale": scale,
            "component_names": pc_names,
            "feature_names": f_names,
            "sample_labels": s_labels,
            "groups": grp_labels,
            "feature_means": means.tolist(),
            "feature_stds": stds.tolist(),
            "singular_values": S[:k_out].tolist(),
            "eigenvalues": eigenvalues[:k_out].tolist(),
            "explained_variance_ratio": evr[:k_out].tolist(),
            "cumulative_variance_ratio": cum_evr[:k_out].tolist(),
            "scree_data": scree_data,
            "scores": scores[:, :k_out].tolist(),
            "loadings": loadings[:, :k_out].tolist(),
            "feature_contributions_pct": feat_contrib[:, :k_out].tolist(),
            "sample_contributions_pct": samp_contrib[:, :k_out].tolist(),
        },
        method="pca",
        en=en,
        zh=zh,
        assumptions=assumptions,
        repro_python=repro_py,
        repro_r=repro_r,
        figure_hint=fig_hint,
    )


# --------------------------------------------------------------------------- #
# 4. Kaplan-Meier survival analysis + Mantel-Cox log-rank test                 #
# --------------------------------------------------------------------------- #

def _parse_events(events: Any, expected_len: int) -> np.ndarray:
    arr = _to_1d_float(events, "events", minimum=expected_len)
    if len(arr) != expected_len:
        raise ValueError(f"events 长度（{len(arr)}）必须与 times 长度（{expected_len}）一致。")
    for val in arr:
        if val not in (0.0, 1.0):
            raise ValueError("events 必须仅包含 0（右删失）或 1（事件发生）。")
    return arr.astype(int)


def run_survival_km(
    times: Any,
    events: Any,
    groups: Any = None,
    *,
    alpha: float = 0.05,
) -> Dict[str, Any]:
    """Kaplan-Meier survival curves with Greenwood CI and Mantel-Cox log-rank test."""
    alpha_f = _check_alpha(alpha)
    t_arr = _to_1d_float(times, "times", minimum=2)
    if np.any(t_arr < 0.0):
        raise ValueError("生存时间 times 不能包含负数。")
    e_arr = _parse_events(events, len(t_arr))
    if int(np.sum(e_arr)) == 0:
        raise ValueError("所有观测均处于删失状态（事件总数为 0），无法执行生存事件分析。")

    n_total = len(t_arr)
    if groups is None:
        g_list = ["All"] * n_total
    else:
        g_list = _to_label_list(groups, n_total, "Group_", "groups")
    uniq_groups = list(dict.fromkeys(g_list))
    g_arr = np.asarray(g_list, dtype=object)

    z_crit = float(_se.norm_ppf(1.0 - alpha_f / 2.0))
    curves: Dict[str, Dict[str, Any]] = {}
    fig_series: List[Dict[str, Any]] = []

    for g_name in uniq_groups:
        mask = g_arr == g_name
        gt = t_arr[mask]
        ge = e_arr[mask]
        n_g = int(len(gt))
        n_ev = int(np.sum(ge))
        n_cens = n_g - n_ev

        uniq_times = sorted(float(v) for v in np.unique(gt))
        surv = 1.0
        gw_sum = 0.0
        points: List[Dict[str, Any]] = []
        censored_pts: List[Dict[str, Any]] = []
        if uniq_times[0] > 0.0:
            points.append({
                "time": 0.0,
                "n_risk": n_g,
                "n_event": 0,
                "n_censored": 0,
                "survival": 1.0,
                "se": 0.0,
                "ci_low": 1.0,
                "ci_high": 1.0,
            })
        median_surv: float | None = None

        for tv in uniq_times:
            at_risk = int(np.sum(gt >= tv))
            d_i = int(np.sum((gt == tv) & (ge == 1)))
            c_i = int(np.sum((gt == tv) & (ge == 0)))
            if d_i > 0:
                surv *= (1.0 - d_i / at_risk)
                if at_risk > d_i:
                    gw_sum += d_i / (at_risk * (at_risk - d_i))
                    se = surv * math.sqrt(gw_sum)
                else:
                    se = 0.0
                ci_lo = max(0.0, surv - z_crit * se)
                ci_hi = min(1.0, surv + z_crit * se)
                points.append({
                    "time": tv,
                    "n_risk": at_risk,
                    "n_event": d_i,
                    "n_censored": c_i,
                    "survival": float(surv),
                    "se": float(se),
                    "ci_low": float(ci_lo),
                    "ci_high": float(ci_hi),
                })
                if median_surv is None and surv <= 0.5 + 1e-12:
                    median_surv = tv
            if c_i > 0:
                censored_pts.append({
                    "time": tv,
                    "n_censored": c_i,
                    "survival": float(surv),
                })

        # Step-function coordinates for publication figure hint
        step_x: List[float] = [points[0]["time"]]
        step_y: List[float] = [points[0]["survival"]]
        for pt in points[1:]:
            step_x.append(pt["time"])
            step_y.append(step_y[-1])
            step_x.append(pt["time"])
            step_y.append(pt["survival"])
        max_gt = float(np.max(gt))
        if max_gt > step_x[-1]:
            step_x.append(max_gt)
            step_y.append(step_y[-1])
        fig_series.append({"label": g_name, "x": step_x, "y": step_y})

        curves[g_name] = {
            "group": g_name,
            "n": n_g,
            "events": n_ev,
            "censored": n_cens,
            "median_survival": median_surv,
            "points": points,
            "censored_points": censored_pts,
        }

    # Mantel-Cox Log-Rank test when >= 2 groups
    logrank: Dict[str, Any] | None = None
    if len(uniq_groups) >= 2:
        k = len(uniq_groups)
        obs = np.zeros(k, dtype=float)
        exp = np.zeros(k, dtype=float)
        cov = np.zeros((k, k), dtype=float)
        event_times = sorted(float(v) for v in np.unique(t_arr[e_arr == 1]))
        for tv in event_times:
            n_gk = np.array([float(np.sum((g_arr == g) & (t_arr >= tv))) for g in uniq_groups])
            d_gk = np.array([float(np.sum((g_arr == g) & (t_arr == tv) & (e_arr == 1))) for g in uniq_groups])
            n_k = float(np.sum(n_gk))
            d_k = float(np.sum(d_gk))
            if n_k <= 0.0 or d_k <= 0.0:
                continue
            obs += d_gk
            exp += n_gk * (d_k / n_k)
            if n_k > 1.0:
                factor = d_k * (n_k - d_k) / (n_k - 1.0)
                probs = n_gk / n_k
                cov += factor * (np.diag(probs) - np.outer(probs, probs))

        diff = obs - exp
        diff_sub = diff[:-1]
        cov_sub = cov[:-1, :-1]
        rank = int(np.linalg.matrix_rank(cov_sub))
        if rank == 0:
            chi2_stat: float | None = None
            df_lr = 0
            p_lr: float | None = None
        else:
            chi2_stat = max(0.0, float(diff_sub @ np.linalg.pinv(cov_sub) @ diff_sub))
            df_lr = rank
            p_lr = float(_se.gammq(0.5 * df_lr, 0.5 * chi2_stat))

        logrank = {
            "chi2": chi2_stat,
            "df": df_lr,
            "p_value": p_lr,
            "significant": bool(p_lr is not None and p_lr < alpha_f),
            "groups": [
                {
                    "group": g_name,
                    "n": curves[g_name]["n"],
                    "observed": float(obs[i]),
                    "expected": float(exp[i]),
                }
                for i, g_name in enumerate(uniq_groups)
            ],
        }

    assumptions = [
        "Assumes non-informative (independent) right-censoring.",
        f"Greenwood {int(round((1.0 - alpha_f) * 100))}% confidence intervals use linear (plain) scale clamped to [0, 1] (matches R survfit conf.type='plain').",
        "Events occurring at the same timestamp are processed prior to censorings at that timestamp.",
    ]
    if any(curves[g]["median_survival"] is None for g in uniq_groups):
        assumptions.append("部分分组末期生存率高于 0.5，中位生存时间记为 None（未达中位）。")
    if logrank is None:
        assumptions.append("仅提供单一分组，未执行组间 Log-Rank 检验。")
    elif logrank["p_value"] is None:
        assumptions.append("风险集协方差矩阵秩为 0，Log-Rank 统计量无定义。")

    if logrank is not None and logrank["p_value"] is not None:
        en = (
            f"Kaplan-Meier survival analysis ({len(uniq_groups)} groups, N={n_total}): "
            f"Mantel-Cox log-rank chi2({logrank['df']})={_fmt(logrank['chi2'])}, p={_fmt(logrank['p_value'])}."
        )
        zh = (
            f"Kaplan-Meier 生存分析（{len(uniq_groups)} 组，N={n_total}）："
            f"Mantel-Cox Log-Rank χ²({logrank['df']})={_fmt(logrank['chi2'])}，p={_fmt(logrank['p_value'])}。"
        )
    else:
        en = f"Kaplan-Meier survival analysis ({len(uniq_groups)} group(s), N={n_total}, total events={int(np.sum(e_arr))})."
        zh = f"Kaplan-Meier 生存分析（{len(uniq_groups)} 组，N={n_total}，事件总数={int(np.sum(e_arr))}）。"

    t_list = t_arr.tolist()
    e_list = e_arr.tolist()
    data_lines = [f"times = {t_list!r}", f"events = {e_list!r}"]
    if groups is not None:
        data_lines.append(f"groups = {g_list!r}")
        call_expr = f"run_survival_km(times, events, groups, alpha={alpha_f!r})"
    else:
        call_expr = f"run_survival_km(times, events, alpha={alpha_f!r})"
    repro_py = _repro_extra("run_survival_km", "\n".join(data_lines), call_expr)

    r_lines = [
        "# Reproducible R script for Kaplan-Meier survival curve + Mantel-Cox log-rank test",
        "# Requires: install.packages('survival')",
        "library(survival)",
        f"time <- {_r_num_vec(t_list)}",
        f"event <- {_r_int_vec(e_list)}",
        f"group <- factor({_r_str_vec(g_list)}, levels = {_r_str_vec(uniq_groups)})",
        "df <- data.frame(time = time, event = event, group = group)",
        f"fit <- survfit(Surv(time, event) ~ group, data = df, conf.type = 'plain', conf.int = {1.0 - alpha_f!r})",
        "print(summary(fit))",
    ]
    if len(uniq_groups) >= 2:
        r_lines.extend([
            "lr <- survdiff(Surv(time, event) ~ group, data = df)",
            "print(lr)",
        ])
    repro_r = "\n".join(r_lines)

    fig_hint = {
        "figure_type": "kinetics_isotherm",
        "note_zh": "以阶梯折线坐标呈现各组 Kaplan-Meier 生存曲线；删失点位置见 curves[group].censored_points。",
        "note_en": "Step-function coordinates represent each group's Kaplan-Meier curve; censor timestamps are stored in curves[group].censored_points.",
        "recommended_spec": {
            "figure_type": "kinetics_isotherm",
            "title": "Kaplan-Meier Survival Curves",
            "x_label": "Time",
            "y_label": "Survival probability",
            "data": {"series": fig_series},
        },
    }

    return _wrap_extra(
        {
            "test": "survival_km",
            "alpha": alpha_f,
            "n_total": int(n_total),
            "n_events_total": int(np.sum(e_arr)),
            "n_censored_total": int(n_total - np.sum(e_arr)),
            "group_order": uniq_groups,
            "curves": curves,
            "logrank": logrank,
        },
        method="survival_km",
        en=en,
        zh=zh,
        assumptions=assumptions,
        repro_python=repro_py,
        repro_r=repro_r,
        figure_hint=fig_hint,
    )


# --------------------------------------------------------------------------- #
# 5. Four-parameter logistic / Hill dose-response nonlinear fit                #
# --------------------------------------------------------------------------- #

def _hill_4pl_eval(x: np.ndarray, a: float, b: float, log_c: float, d: float) -> np.ndarray:
    """Evaluate y = d + (a - d) / (1 + (x / c)^b) stably in log-concentration space."""
    out = np.empty_like(x, dtype=float)
    zero_mask = x == 0.0
    if np.any(zero_mask):
        if b > 0.0:
            out[zero_mask] = a
        elif b < 0.0:
            out[zero_mask] = d
        else:
            out[zero_mask] = 0.5 * (a + d)
    pos_mask = ~zero_mask
    if np.any(pos_mask):
        z = b * (np.log(x[pos_mask]) - log_c)
        frac = np.empty_like(z)
        hi = z >= 0.0
        if np.any(hi):
            ez = np.exp(-np.minimum(z[hi], 700.0))
            frac[hi] = ez / (1.0 + ez)
        lo = ~hi
        if np.any(lo):
            ez = np.exp(np.maximum(z[lo], -700.0))
            frac[lo] = 1.0 / (1.0 + ez)
        out[pos_mask] = d + (a - d) * frac
    return out


def run_dose_response_4pl(
    x: Any,
    y: Any,
    *,
    max_iter: int = 500,
    alpha: float = 0.05,
) -> Dict[str, Any]:
    """Fit 4PL / Hill model: y = d + (a - d) / (1 + (x / c)^b) via damped LM."""
    alpha_f = _check_alpha(alpha)
    if isinstance(max_iter, bool) or not isinstance(max_iter, int) or not (1 <= max_iter <= 10000):
        raise ValueError("max_iter 必须是 1 至 10000 之间的整数。")

    x_arr = _to_1d_float(x, "x", minimum=5)
    y_arr = _to_1d_float(y, "y", minimum=5)
    if len(x_arr) != len(y_arr):
        raise ValueError("x（剂量/浓度）与 y（响应）长度必须一致。")
    if np.any(x_arr < 0.0):
        raise ValueError("剂量/浓度 x 不能包含负数。")
    pos_x = x_arr[x_arr > 0.0]
    if len(np.unique(pos_x)) < 3 or len(np.unique(x_arr)) < 4:
        raise ValueError("四参数 4PL 拟合至少需要 4 个不同的浓度水平（且至少 3 个正浓度）。")
    if float(np.ptp(y_arr)) == 0.0:
        raise ValueError("响应值 y 为常量列，无法拟合四参数 4PL 曲线。")

    n = len(x_arr)
    y_min = float(np.min(y_arr))
    y_max = float(np.max(y_arr))
    y_span = y_max - y_min

    # Estimate monotonicity using endpoint means (handles replicates cleanly)
    order = np.argsort(x_arr)
    xs_ord = x_arr[order]
    ys_ord = y_arr[order]
    edge = max(1, n // 5)
    decreasing = float(np.mean(ys_ord[:edge])) >= float(np.mean(ys_ord[-edge:]))

    log_pos = np.log(pos_x)
    log_c_min = float(np.min(log_pos)) - math.log(1e4)
    log_c_max = float(np.max(log_pos)) + math.log(1e4)
    c_seeds = [
        float(np.mean(log_pos)),
        float(np.median(log_pos)),
        float(np.percentile(log_pos, 25)),
        float(np.percentile(log_pos, 75)),
    ]

    # Parameter vector: [a (top), b (Hill_slope), log_c (ln(EC50/IC50)), d (bottom)]
    # Enforce a >= d by restricting sign of b depending on curve direction:
    # - decreasing: b > 0 (y(0)=a, y(inf)=d)
    # - increasing: b < 0 (y(0)=d, y(inf)=a)
    a_lo, a_hi = y_min - 5.0 * y_span, y_max + 5.0 * y_span
    d_lo, d_hi = y_min - 5.0 * y_span, y_max + 5.0 * y_span
    b_signs = [1.0, -1.0] if decreasing else [-1.0, 1.0]
    lower = np.array([a_lo, -30.0, log_c_min, d_lo], dtype=float)
    upper = np.array([a_hi, 30.0, log_c_max, d_hi], dtype=float)

    starts: List[List[float]] = []
    for sign in b_signs:
        for b_mag in (0.7, 1.2, 2.5):
            for lc in c_seeds[:2]:
                starts.append([y_max, sign * b_mag, lc, y_min])

    def _predict(p_vec: np.ndarray) -> np.ndarray:
        return _hill_4pl_eval(x_arr, float(p_vec[0]), float(p_vec[1]), float(p_vec[2]), float(p_vec[3]))

    p_opt, resid, jac, converged = _se._solve(
        _predict,
        y_arr,
        starts,
        lower,
        upper,
        {"max_iter": max_iter},
    )

    a_hat, b_hat, log_c_hat, d_hat = [float(v) for v in p_opt]
    # Canonicalize so a >= d (exact mathematical identity: swap (a, d) and negate b)
    swapped = False
    if a_hat < d_hat:
        a_hat, d_hat, b_hat = d_hat, a_hat, -b_hat
        swapped = True
    c_hat = math.exp(log_c_hat)
    if swapped:
        p_canon = np.array([a_hat, b_hat, log_c_hat, d_hat], dtype=float)
        resid = y_arr - _predict(p_canon)
        jac = _se._jacobian(_predict, p_canon)

    df = n - 4
    rss = float(resid @ resid)
    s2 = rss / df
    rmse = math.sqrt(rss / n)
    sst = float(np.sum((y_arr - float(np.mean(y_arr))) ** 2))
    r2 = 1.0 - rss / sst
    r2_adj = 1.0 - (1.0 - r2) * (n - 1) / df

    if np.linalg.matrix_rank(jac) < 4:
        converged = False

    # Build dense smooth curve grid (log-spaced across positive range, include 0 if present)
    min_pos = float(np.min(pos_x))
    max_pos = float(np.max(pos_x))
    if max_pos / min_pos > 10.0:
        xf = np.geomspace(min_pos, max_pos, 200)
        if np.any(x_arr == 0.0):
            xf = np.concatenate([[0.0], xf])
    else:
        xf = np.linspace(float(np.min(x_arr)), max_pos, 201)
    yf = _hill_4pl_eval(xf, a_hat, b_hat, log_c_hat, d_hat)

    names = ["top", "Hill_slope", "ec50_ic50", "bottom"]
    param_se: Dict[str, float | None] = {k: None for k in names}
    param_ci95: Dict[str, List[float] | None] = {k: None for k in names}
    ci_lo_curve: List[float] | None = None
    ci_hi_curve: List[float] | None = None

    if converged:
        inv_j = np.linalg.pinv(jac)
        cov = s2 * (inv_j @ inv_j.T)
        crit = float(_se.t_ppf(1.0 - alpha_f / 2.0, df))
        se_vec = np.sqrt(np.maximum(0.0, np.diag(cov)))
        param_se["top"] = float(se_vec[0])
        param_se["Hill_slope"] = float(se_vec[1])
        param_se["ec50_ic50"] = float(c_hat * se_vec[2])
        param_se["bottom"] = float(se_vec[3])

        param_ci95["top"] = [a_hat - crit * float(se_vec[0]), a_hat + crit * float(se_vec[0])]
        param_ci95["Hill_slope"] = [b_hat - crit * float(se_vec[1]), b_hat + crit * float(se_vec[1])]
        lo_lc = max(-700.0, log_c_hat - crit * float(se_vec[2]))
        hi_lc = min(700.0, log_c_hat + crit * float(se_vec[2]))
        param_ci95["ec50_ic50"] = [math.exp(lo_lc), math.exp(hi_lc)]
        param_ci95["bottom"] = [d_hat - crit * float(se_vec[3]), d_hat + crit * float(se_vec[3])]

        curve_jac = _se._jacobian(
            lambda pv: _hill_4pl_eval(xf, float(pv[0]), float(pv[1]), float(pv[2]), float(pv[3])),
            np.array([a_hat, b_hat, log_c_hat, d_hat], dtype=float),
        )
        width = crit * np.sqrt(np.maximum(0.0, np.sum((curve_jac @ cov) * curve_jac, axis=1)))
        ci_lo_curve = (yf - width).tolist()
        ci_hi_curve = (yf + width).tolist()

    direction = "decreasing_ic50" if b_hat > 0.0 else "increasing_ec50" if b_hat < 0.0 else "flat"
    assumptions = [
        "Model: y = d + (a - d) / (1 + (x / c)^b), canonicalized with a (top) >= d (bottom).",
        "b > 0 corresponds to decreasing dose-response (IC50-like); b < 0 corresponds to increasing response (EC50-like).",
        "Nonlinear least squares solved via damped Levenberg-Marquardt in log(c) parameterization with unweighted residuals.",
    ]
    if not converged:
        assumptions.append("拟合未收敛（或 Jacobian 秩亏），参数估计仅供参考，已诚实扣留置信区间。")
    if n < 8:
        assumptions.append("样本点较少（n < 8），渐近置信区间可能偏窄。")
    if rss == 0.0:
        assumptions.append("残差平方和为 0，AIC/BIC 无有限值。")

    en = (
        f"{'Unreliable fit. ' if not converged else ''}4PL/Hill fit (n={n}, converged={converged}): "
        f"top(a)={_fmt(a_hat)}, bottom(d)={_fmt(d_hat)}, EC50/IC50(c)={_fmt(c_hat)}, "
        f"Hill_slope(b)={_fmt(b_hat)}, R2={_fmt(r2)}, RMSE={_fmt(rmse)}."
    )
    zh = (
        f"{'拟合未收敛。' if not converged else ''}四参数 4PL/Hill 拟合（n={n}，converged={converged}）："
        f"top(a)={_fmt(a_hat)}，bottom(d)={_fmt(d_hat)}，EC50/IC50(c)={_fmt(c_hat)}，"
        f"Hill_slope(b)={_fmt(b_hat)}，R²={_fmt(r2)}，RMSE={_fmt(rmse)}。"
    )

    x_list = x_arr.tolist()
    y_list = y_arr.tolist()
    repro_py = _repro_extra(
        "run_dose_response_4pl",
        f"x = {x_list!r}\ny = {y_list!r}",
        f"run_dose_response_4pl(x, y, max_iter={max_iter!r}, alpha={alpha_f!r})",
    )

    repro_r = "\n".join([
        "# Reproducible R script for 4PL / Hill fit: y = d + (a - d) / (1 + (x / c)^b)",
        f"x <- {_r_num_vec(x_list)}",
        f"y <- {_r_num_vec(y_list)}",
        "df <- data.frame(x = x, y = y)",
        "pos <- x > 0",
        "fit <- nls(",
        "  y ~ d + (a - d) / (1 + (x / exp(log_c))^b),",
        "  data = df,",
        f"  start = list(a = {a_hat!r}, b = {b_hat!r}, log_c = {log_c_hat!r}, d = {d_hat!r}),",
        f"  control = nls.control(maxiter = {max_iter!r}, warnOnly = TRUE)",
        ")",
        "print(summary(fit))",
        "co <- coef(fit)",
        "cat('EC50/IC50 =', exp(co[['log_c']]), '\\n')",
    ])

    spec_data: Dict[str, Any] = {
        "x": x_list,
        "y": y_list,
        "fit_x": xf.tolist(),
        "fit_y": yf.tolist(),
        "r2": r2,
        "rmse": rmse,
        "params": {
            "top": a_hat,
            "bottom": d_hat,
            "EC50_IC50": c_hat,
            "Hill_slope": b_hat,
        },
        "converged": bool(converged),
    }
    if ci_lo_curve is not None and ci_hi_curve is not None:
        spec_data["ci_lo"] = ci_lo_curve
        spec_data["ci_hi"] = ci_hi_curve

    fig_hint = {
        "figure_type": "scatter_fit",
        "note_zh": (
            "可直接传入 pub_figure 渲染剂量-效应拟合曲线与 95% 置信带。"
            if converged
            else "当前拟合未收敛，pub_figure 将拒绝渲染未收敛拟合曲线；请检查数据范围或增加 max_iter。"
        ),
        "note_en": (
            "Pass recommended_spec directly to pub_figure for scatter + 4PL curve + 95% confidence band."
            if converged
            else "Fit did not converge; pub_figure withholds plotting non-converged fits."
        ),
        "recommended_spec": {
            "figure_type": "scatter_fit",
            "title": "4PL / Hill Dose-Response Fit",
            "x_label": "Dose / Concentration",
            "y_label": "Response",
            "data": spec_data,
        } if converged else None,
    }

    return _wrap_extra(
        {
            "test": "dose_response_4pl",
            "model": "dose_response_4pl",
            "formula": "y = d + (a - d) / (1 + (x / c)^b)",
            "direction": direction,
            "converged": bool(converged),
            "bottom": d_hat,
            "top": a_hat,
            "ec50_ic50": c_hat,
            "hill_slope": b_hat,
            "params": {
                "a": a_hat,
                "b": b_hat,
                "c": c_hat,
                "d": d_hat,
                "top": a_hat,
                "Hill_slope": b_hat,
                "EC50_IC50": c_hat,
                "bottom": d_hat,
            },
            "param_se": param_se,
            "param_ci95": param_ci95,
            "r2": r2,
            "r2_adj": r2_adj,
            "rmse": rmse,
            "aic": n * math.log(rss / n) + 8.0 if rss > 0.0 else None,
            "bic": n * math.log(rss / n) + 4.0 * math.log(n) if rss > 0.0 else None,
            "residuals": resid.tolist(),
            "x_fit": xf.tolist(),
            "y_fit": yf.tolist(),
            "ci_lo": ci_lo_curve,
            "ci_hi": ci_hi_curve,
        },
        method="dose_response_4pl",
        en=en,
        zh=zh,
        assumptions=assumptions,
        repro_python=repro_py,
        repro_r=repro_r,
        figure_hint=fig_hint,
    )


# --------------------------------------------------------------------------- #
# Unified dispatcher                                                           #
# --------------------------------------------------------------------------- #

def _canonical_method(method: str) -> str:
    key = str(method or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "dunnett": "dunnett",
        "dunnett_test": "dunnett",
        "dunnett_posthoc": "dunnett",
        "correlation_matrix": "correlation_matrix",
        "corr_matrix": "correlation_matrix",
        "pca": "pca",
        "pca_analysis": "pca",
        "survival_km": "survival_km",
        "kaplan_meier": "survival_km",
        "km": "survival_km",
        "km_survival": "survival_km",
        "survival": "survival_km",
        "dose_response_4pl": "dose_response_4pl",
        "4pl": "dose_response_4pl",
        "hill": "dose_response_4pl",
        "dose_response": "dose_response_4pl",
        "four_parameter_logistic": "dose_response_4pl",
    }
    if key not in aliases:
        raise ValueError(
            f"不支持的高级统计方法：{method!r}，可选：{', '.join(ADVANCED_METHODS)}。"
        )
    return aliases[key]


def run_advanced_analysis(
    method: str,
    data: Any,
    options: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Dispatch any of the 5 advanced scientific statistical methods."""
    canonical = _canonical_method(method)
    if not isinstance(data, dict):
        raise ValueError("参数 data 必须是 JSON 对象。")
    if options is None:
        opts: Dict[str, Any] = {}
    elif isinstance(options, dict):
        opts = options
    else:
        raise ValueError("参数 options 必须是 JSON 对象。")

    if canonical == "dunnett":
        if "control" not in data or "treatments" not in data:
            raise ValueError("Dunnett 检验需要 data.control 与 data.treatments。")
        return run_dunnett_test(
            data["control"],
            data["treatments"],
            treatment_labels=opts.get("treatment_labels", data.get("treatment_labels")),
            control_label=str(opts.get("control_label", data.get("control_label", "Control"))),
            alternative=str(opts.get("alternative", "two-sided")),
            alpha=opts.get("alpha", 0.05),
        )

    if canonical == "correlation_matrix":
        mat = data.get("matrix") if "matrix" in data else data.get("data") if "data" in data else data.get("columns")
        if mat is None:
            raise ValueError("相关矩阵需要 data.matrix（或 data.data / data.columns）。")
        return run_correlation_matrix(
            mat,
            feature_names=opts.get("feature_names", data.get("feature_names")),
            method=str(opts.get("method", "pearson")),
            adjust_method=str(opts.get("adjust_method", "bh_fdr")),
            alpha=opts.get("alpha", 0.05),
        )

    if canonical == "pca":
        mat = data.get("matrix") if "matrix" in data else data.get("data") if "data" in data else data.get("X")
        if mat is None:
            raise ValueError("PCA 分析需要 data.matrix（或 data.data / data.X）。")
        return run_pca_analysis(
            mat,
            feature_names=opts.get("feature_names", data.get("feature_names")),
            sample_labels=opts.get("sample_labels", data.get("sample_labels")),
            groups=opts.get("groups", data.get("groups")),
            center=opts.get("center", True),
            scale=opts.get("scale", True),
            n_components=opts.get("n_components"),
        )

    if canonical == "survival_km":
        if "times" not in data or "events" not in data:
            raise ValueError("Kaplan-Meier 生存分析需要 data.times 与 data.events。")
        return run_survival_km(
            data["times"],
            data["events"],
            groups=data.get("groups", opts.get("groups")),
            alpha=opts.get("alpha", 0.05),
        )

    if canonical == "dose_response_4pl":
        if "x" not in data or "y" not in data:
            raise ValueError("4PL/Hill 剂量-效应拟合需要 data.x 与 data.y。")
        return run_dose_response_4pl(
            data["x"],
            data["y"],
            max_iter=opts.get("max_iter", 500),
            alpha=opts.get("alpha", 0.05),
        )

    raise ValueError(f"未实现的高级统计方法：{canonical}")
