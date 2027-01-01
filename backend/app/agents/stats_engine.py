"""Pure-numpy scientific statistics and characterization-fitting engine.

Inputs are finite observations. Two-sided tests are used throughout. Undefined
statistics serialize as None. Fits use unweighted residuals unless stated.
"""
from __future__ import annotations

import inspect
import itertools
import math
from collections import Counter
from functools import lru_cache
from typing import Any, Dict, List, Sequence

import numpy as np

__all__ = [
    "betai", "gammp", "gammq", "norm_cdf", "norm_ppf",
    "t_cdf", "t_ppf", "f_cdf", "f_ppf", "chi2_cdf", "chi2_ppf",
    "studentized_range_cdf", "studentized_range_ppf",
    "run_statistical_test",
    "ttest_independent", "ttest_paired", "ttest_one_sample", "anova_one_way",
    "mann_whitney_u", "wilcoxon_signed_rank", "kruskal_wallis",
    "chi2_independence", "fisher_exact_2x2", "normality_diagnostics",
    "adjust_pvalues", "correlation_analysis", "ols_regression",
    "fit_scientific_model",
    "spectrum_deconvolution", "eis_nyquist",
]

_SQRT2 = math.sqrt(2.0)
_SQRT2PI = math.sqrt(2.0 * math.pi)


# --------------------------------------------------------------------------- #
# High-precision special functions (stdlib + numpy only)                       #
# --------------------------------------------------------------------------- #

def _lgamma(x: float) -> float:
    return math.lgamma(x)


def _betacf(a: float, b: float, x: float) -> float:
    """Lentz continued fraction used by the incomplete beta function."""
    maxit = 500
    eps = 1e-14
    fpmin = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, maxit + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betai(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta I_x(a, b) in [0, 1]."""
    if not (0 <= x <= 1 and a > 0 and b > 0):
        raise ValueError("invalid incomplete beta arguments")
    if x == 0:
        return 0.0
    if x == 1:
        return 1.0
    if a <= 0.0 or b <= 0.0:
        raise ValueError("a and b must be positive")
    bt = math.exp(_lgamma(a + b) - _lgamma(a) - _lgamma(b)
                  + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _gser(a: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    ap = a
    total = 1.0 / a
    delta = total
    for _ in range(1, 5000):
        ap += 1.0
        delta *= x / ap
        total += delta
        if abs(delta) < abs(total) * 1e-15:
            break
    return total * math.exp(-x + a * math.log(x) - _lgamma(a))


def _gcf(a: float, x: float) -> float:
    fpmin = 1e-300
    eps = 1e-14
    b = x + 1.0 - a
    c = 1.0 / fpmin
    d = 1.0 / b
    h = d
    for i in range(1, 5000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fpmin:
            d = fpmin
        c = b + an / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return math.exp(-x + a * math.log(x) - _lgamma(a)) * h


def gammp(a: float, x: float) -> float:
    """Regularized lower incomplete gamma P(a, x)."""
    if x < 0.0 or a <= 0.0:
        raise ValueError("a>0 and x>=0 required")
    if x == 0.0:
        return 0.0
    if x < a + 1.0:
        return _gser(a, x)
    return 1.0 - _gcf(a, x)


def gammq(a: float, x: float) -> float:
    """Regularized upper incomplete gamma Q(a, x)."""
    if x < 0.0 or a <= 0.0:
        raise ValueError("a>0 and x>=0 required")
    if x == 0.0:
        return 1.0
    if x < a + 1.0:
        return 1.0 - _gser(a, x)
    return _gcf(a, x)


def norm_cdf(x: float) -> float:
    return 0.5 * math.erfc(-x / _SQRT2)


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / _SQRT2PI


def norm_ppf(p: float) -> float:
    """Inverse normal CDF (Acklam's approximation + Newton refinement)."""
    if p <= 0.0 or p >= 1.0:
        raise ValueError("p must be in (0, 1)")
    if p > 0.5:
        return -norm_ppf(1 - p)
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    elif p <= phigh:
        q = p - 0.5
        r = q * q
        x = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
            (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    else:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    for _ in range(4):
        x -= (norm_cdf(x) - p) / _norm_pdf(x)
    return x


def _bisect_inv(f, p: float, lo: float, hi: float, tol: float = 1e-14) -> float:
    flo, fhi = f(lo), f(hi)
    for _ in range(300):
        mid = 0.5 * (lo + hi)
        fm = f(mid)
        if fm < p:
            lo, flo = mid, fm
        else:
            hi, fhi = mid, fm
        if hi - lo < tol * max(1.0, abs(mid)):
            break
    return 0.5 * (lo + hi)


def t_cdf(t: float, df: float) -> float:
    if df <= 0.0:
        raise ValueError("df must be positive")
    if abs(t) < 0.5:
        return 0.5 + math.copysign(0.5 * betai(0.5, df / 2, t*t / (df + t*t)), t)
    x = df / (df + t * t)
    ib = betai(df / 2.0, 0.5, x)
    return 1.0 - 0.5 * ib if t >= 0.0 else 0.5 * ib


def t_ppf(p: float, df: float) -> float:
    if p <= 0.0 or p >= 1.0:
        raise ValueError("p must be in (0, 1)")
    if p == 0.5:
        return 0.0
    tail = min(p, 1 - p)
    hi = 1.0
    while t_cdf(-hi, df) > tail:
        hi *= 2.0
    value = _bisect_inv(lambda v: t_cdf(v, df), tail, -hi, 0.0)
    return value if p < 0.5 else -value


def _f_sf(x, d1, d2):
    return betai(d2 / 2, d1 / 2, d2 / (d2 + d1 * x))


def f_cdf(x: float, d1: float, d2: float) -> float:
    if x <= 0.0:
        return 0.0
    return betai(d1 / 2.0, d2 / 2.0, d1 * x / (d1 * x + d2))


def f_ppf(p: float, d1: float, d2: float) -> float:
    if p <= 0.0 or p >= 1.0:
        raise ValueError("p must be in (0, 1)")
    hi = 1.0
    while f_cdf(hi, d1, d2) < p:
        hi *= 2.0
    return _bisect_inv(lambda v: f_cdf(v, d1, d2), p, 0.0, hi)


def chi2_cdf(x: float, k: float) -> float:
    if x <= 0.0:
        return 0.0
    return gammp(k / 2.0, x / 2.0)


def chi2_ppf(p: float, k: float) -> float:
    if p <= 0.0 or p >= 1.0:
        raise ValueError("p must be in (0, 1)")
    hi = 1.0
    while chi2_cdf(hi, k) < p:
        hi *= 2.0
    return _bisect_inv(lambda v: chi2_cdf(v, k), p, 0.0, hi)


@lru_cache(maxsize=32)
def _range_nodes(nu):
    # Bound the chi density around its mode to resolve even large residual df.
    nodes, weights = np.polynomial.legendre.leggauss(96)
    lo, hi = max(0, 1 - 10 / math.sqrt(nu)), 1 + 10 / math.sqrt(nu)
    w = lo + (hi - lo) * (nodes + 1) / 2
    density = weights * np.exp((nu - 1) * np.log(w) - nu * (w*w - 1) / 2)
    x = nodes * 9
    phi = weights * np.exp(-x*x/2) * 9 / _SQRT2PI
    return x, phi, np.array([norm_cdf(t) for t in x]), w, density / density.sum()


def studentized_range_cdf(q: float, k: int, nu: float) -> float:
    """Condition on the independent residual SD, then integrate the normal range."""
    if nu < 1 or k < 2:
        raise ValueError("need >= 2 groups and residual df >= 1")
    if q <= 0:
        return 0.0
    if k == 2:
        return 1 - 2*t_cdf(-q/_SQRT2, nu)
    x, phi, cdf, w, density = _range_nodes(nu)
    z = (x[None, :] - q*w[:, None]) / -_SQRT2
    lower = np.fromiter(map(math.erfc, z.flat), float, z.size).reshape(z.shape) / 2
    return min(1.0, max(0.0, float(k * (density @ ((cdf - lower)**(k - 1)) @ phi))))


@lru_cache(maxsize=128)
def studentized_range_ppf(p: float, k: int, nu: float) -> float:
    if not 0 < p < 1:
        raise ValueError("p must be in (0, 1)")
    hi = 1.0
    while studentized_range_cdf(hi, k, nu) < p:
        hi *= 2
        if hi > 1e6:
            raise ArithmeticError("studentized range quantile cannot be resolved")
    return _bisect_inv(lambda v: studentized_range_cdf(v, k, nu), p, 0, hi)


# --------------------------------------------------------------------------- #
# Shared helpers                                                               #
# --------------------------------------------------------------------------- #

def _fmt(x: Any, sig: int = 4) -> str:
    if x is None:
        return "nan"
    if isinstance(x, (bool, np.bool_)):
        return str(x)
    if isinstance(x, (int, np.integer)):
        return str(int(x))
    fx = float(x)
    if math.isnan(fx) or math.isinf(fx):
        return "nan" if math.isnan(fx) else "inf"
    ax = abs(fx)
    if ax != 0.0 and (ax >= 1e5 or ax < 1e-3):
        return f"{fx:.{max(sig - 1, 1)}e}"
    return f"{fx:.{sig}g}"


def _rankdata(a: Sequence[float]) -> np.ndarray:
    a = np.asarray(a, dtype=float)
    n = len(a)
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(n, dtype=float)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and a[order[j + 1]] == a[order[i]]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def _tie_correction(values: np.ndarray) -> float:
    cnt = Counter(float(v) for v in values)
    return float(sum(c ** 3 - c for c in cnt.values() if c > 1))


def _wrap(result: Dict[str, Any], en: str, zh: str, assumptions: List[str],
          repro: str) -> Dict[str, Any]:
    result["report_snippet_en"] = en
    result["report_snippet_zh"] = zh
    result["assumptions"] = list(assumptions)
    result["reproduce_python"] = repro
    return _plain(result)


def _plain(obj):
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, np.ndarray)):
        return [_plain(v) for v in obj]
    if isinstance(obj, np.generic):
        obj = obj.item()
    return None if isinstance(obj, float) and not math.isfinite(obj) else obj


def _sample(values, minimum=1):
    x = np.asarray(values, dtype=float)
    if x.ndim != 1 or len(x) < minimum or not np.isfinite(x).all():
        raise ValueError(f"expected at least {minimum} finite observations in one dimension")
    return x


def _variable(x):
    if np.ptp(x) == 0:
        raise ValueError("constant sample: statistic is undefined")
    return x


def _small(n):
    return ["small sample size; check assumptions before inference"] if n < 10 else []


@lru_cache(maxsize=32)
def _standalone(func):
    # Inline the implementation dependencies of this call only. This also lets a
    # reviewer inspect the exact numerical method without installing the app.
    lines = ["from __future__ import annotations", "import math, itertools",
             "from collections import Counter", "from functools import lru_cache",
             "import numpy as np", "_SQRT2 = math.sqrt(2)", "_SQRT2PI = math.sqrt(2*math.pi)",
             "def _repro(*args): return ''"]
    seen = {"_repro"}

    def include(name):
        fn = inspect.unwrap(globals().get(name))
        if name in seen or not inspect.isfunction(fn) or fn.__module__ != __name__:
            return
        seen.add(name)
        def walk(code):
            for ref in code.co_names:
                include(ref)
            for child in code.co_consts:
                if inspect.iscode(child):
                    walk(child)
        walk(fn.__code__)
        lines.append(inspect.getsource(fn))
    include(func)
    return "\n".join(lines)


def _repro(func: str, call: str, data: str = "") -> str:
    try:
        source = _standalone(func)
    except (OSError, TypeError):  # frozen installations may lack source files
        source = f"from app.agents.stats_engine import {func}"
    return f"{source}\n{data}\nresult = {call}\nprint(result)"


def _levene(groups: List[np.ndarray]) -> tuple:
    gs = [np.asarray(g, dtype=float) for g in groups]
    means = [g.mean() for g in gs]
    z = np.concatenate([np.abs(g - m) for g, m in zip(gs, means)])
    labels = np.concatenate([np.full(len(g), i) for i, g in enumerate(gs)])
    k, N = len(gs), len(z)
    grand = z.mean()
    ssb = sum(len(g) * (z[labels == i].mean() - grand) ** 2 for i, g in enumerate(gs))
    ssw = sum(float(((z[labels == i] - z[labels == i].mean()) ** 2).sum()) for i in range(k))
    if ssw == 0:
        return None, None
    W = (ssb / (k - 1)) / (ssw / (N - k))
    p = _f_sf(W, k - 1, N - k)
    return W, p


# --------------------------------------------------------------------------- #
# Hypothesis tests                                                             #
# --------------------------------------------------------------------------- #

def ttest_independent(a, b, options: Dict[str, Any] | None = None) -> Dict[str, Any]:
    a = _sample(a)
    b = _sample(b)
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        raise ValueError("each group needs >= 2 observations")
    ma, mb = float(a.mean()), float(b.mean())
    va, vb = float(a.var(ddof=1)), float(b.var(ddof=1))
    diff = ma - mb
    sp2 = ((na - 1) * va + (nb - 1) * vb) / (na + nb - 2)
    se_pooled = math.sqrt(sp2 * (1.0 / na + 1.0 / nb))
    if sp2 == 0:
        raise ValueError("both groups have zero variance")
    t_pooled = diff / se_pooled
    df_pooled = na + nb - 2
    p_pooled = 2.0 * t_cdf(-abs(t_pooled), df_pooled)
    se_welch = math.sqrt(va / na + vb / nb)
    t_welch = diff / se_welch
    df_welch = (va / na + vb / nb) ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1))
    p_welch = 2.0 * t_cdf(-abs(t_welch), df_welch)
    tcrit = t_ppf(0.975, df_welch)
    ci = (diff - tcrit * se_welch, diff + tcrit * se_welch)
    W, p_levene = _levene([a, b])
    sd_pooled = math.sqrt(sp2)
    cohens_d = diff / sd_pooled
    # Exact small-sample correction J(df) from the inverse chi expectation.
    half_df = df_pooled/2
    hedges_g = cohens_d * math.exp(math.lgamma(half_df) - math.lgamma(half_df-.5)
                                   - .5*math.log(half_df))
    assumptions = ['Independent sampling is required. Levene test centered on group means.']
    if p_levene is None:
        assumptions.append('Levene statistic undefined; use Welch')
    elif p_levene < .05:
        assumptions.append('variances unequal (Levene p<0.05); recommend Welch')
    if min(na, nb) < 15:
        assumptions.append('small sample size; verify normality assumption')
    width = t_ppf(.975, df_pooled) * se_pooled
    student = dict(t=t_pooled, df=df_pooled, p=p_pooled, ci95=[diff-width, diff+width])
    welch = dict(t=t_welch, df=df_welch, p=p_welch, ci95=ci)
    opts = options if isinstance(options, dict) else {}
    equal_var = opts.get('equal_var')
    if isinstance(equal_var, bool):
        use_welch = not equal_var
    else:
        use_welch = p_levene is None or p_levene < .05 or na != nb
    recommended = 'Welch' if use_welch else 'Student'
    selected = welch if use_welch else student
    ci = selected['ci95']
    statistic = f"{recommended} t({_fmt(selected['df'])})={_fmt(selected['t'])}, p={_fmt(selected['p'])}"
    en = (f"Groups (n={na} vs n={nb}) had means {_fmt(ma)} vs {_fmt(mb)}. "
          f"{statistic}, 95% CI for the difference [{_fmt(ci[0])}, {_fmt(ci[1])}], "
          f"Hedges' g={_fmt(hedges_g)}.")
    zh = (f"两组（n={na} vs n={nb}）均值分别为 {_fmt(ma)} 与 {_fmt(mb)}。"
          f"{statistic}，均值差的 95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]，Hedges' g={_fmt(hedges_g)}。")
    repro_call = f'ttest_independent(a, b, {_plain(opts)!r})' if isinstance(equal_var, bool) else 'ttest_independent(a, b)'
    repro = _repro('ttest_independent', repro_call,
                   f'a = {a.tolist()}\nb = {b.tolist()}')
    return _wrap({
        'test': 'independent_samples', 'recommended': recommended,
        'student': student, 'welch': welch, 'levene': {'W': W, 'p': p_levene},
        'mean_diff': diff, 'ci95': ci, 'cohens_d': cohens_d, 'hedges_g': hedges_g,
    }, en, zh, assumptions, repro)


def ttest_paired(a, b) -> Dict[str, Any]:
    a = _sample(a)
    b = _sample(b)
    if len(a) != len(b):
        raise ValueError("paired samples must be equal length")
    d = _variable(a - b)
    n = len(d)
    if n < 2:
        raise ValueError("need >= 2 pairs")
    md = float(d.mean())
    sd = float(d.std(ddof=1))
    t = md / (sd / math.sqrt(n))
    df = n - 1
    p = 2.0 * t_cdf(-abs(t), df)
    tcrit = t_ppf(0.975, df)
    se = sd / math.sqrt(n)
    ci = (md - tcrit * se, md + tcrit * se)
    cohens_dz = md / sd
    assumptions = ["small sample; assumes differences are approximately normal"] if n < 30 else []
    en = f"Paired t({df})={_fmt(t)}, p={_fmt(p)}, 95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}], Cohen's dz={_fmt(cohens_dz)}."
    zh = f"配对 t({df})={_fmt(t)}，p={_fmt(p)}，95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]，Cohen's dz={_fmt(cohens_dz)}。"
    repro = _repro("ttest_paired", "ttest_paired(a, b)", f"a = {a.tolist()}\nb = {b.tolist()}")
    return _wrap({"test": "paired", "t": t, "df": df, "p": p,
                  "mean_diff": md, "ci95": ci, "cohens_dz": cohens_dz},
                 en, zh, assumptions, repro)


def ttest_one_sample(a, mu: float = 0.0) -> Dict[str, Any]:
    a = _sample(a)
    n = len(a)
    if n < 2:
        raise ValueError("need >= 2 observations")
    _variable(a)
    if not math.isfinite(mu):
        raise ValueError("mu must be finite")
    m = float(a.mean())
    s = float(a.std(ddof=1))
    se = s / math.sqrt(n)
    t = (m - mu) / se
    df = n - 1
    p = 2.0 * t_cdf(-abs(t), df)
    tcrit = t_ppf(0.975, df)
    ci = (m - tcrit * se, m + tcrit * se)
    cohens_d = (m - mu) / s
    en = f"One-sample t({df})={_fmt(t)}, p={_fmt(p)} vs mu={_fmt(mu)}, 95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]."
    zh = f"单样本 t({df})={_fmt(t)}，p={_fmt(p)}（对比 μ={_fmt(mu)}），95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]。"
    repro = _repro("ttest_one_sample", f"ttest_one_sample(a, mu={mu})", f"a = {a.tolist()}")
    return _wrap({"test": "one_sample", "t": t, "df": df, "p": p, "mean": m,
                  "ci95": ci, "cohens_d": cohens_d, "cohens_dz": cohens_d}, en, zh, _small(n), repro)


def anova_one_way(*groups) -> Dict[str, Any]:
    gs = [_sample(g, 2) for g in groups]
    k = len(gs)
    if k < 2:
        raise ValueError("need >= 2 groups")
    ns = [len(g) for g in gs]
    N = sum(ns)
    means = [float(g.mean()) for g in gs]
    sds = [float(g.std(ddof=1)) for g in gs]
    sems = [s / math.sqrt(n) for s, n in zip(sds, ns)]
    grand = float(np.concatenate(gs).mean())
    ssb = sum(ns[i] * (means[i] - grand) ** 2 for i in range(k))
    ssw = sum(float(((g - g.mean()) ** 2).sum()) for g in gs)
    df1, df2 = k - 1, N - k
    msb, msw = ssb / df1, ssw / df2
    if msw == 0:
        raise ValueError("zero within-group variance")
    F = msb / msw
    p = _f_sf(F, df1, df2)
    sst = ssb + ssw
    eta2 = ssb / sst
    omega2 = (ssb - df1 * msw) / (sst + msw)

    # Holm-Bonferroni pairwise t-tests
    raw = []
    for i in range(k):
        for j in range(i + 1, k):
            se = math.sqrt(msw * (1.0 / ns[i] + 1.0 / ns[j]))
            t = (means[i] - means[j]) / se
            pv = 2.0 * t_cdf(-abs(t), df2)
            raw.append((i, j, pv, means[i] - means[j]))
    p_adj = adjust_pvalues([row[2] for row in raw], "holm")
    holm = []
    for r in range(len(raw)):
        i, j, pv, d = raw[r]
        holm.append({"pair": [i, j], "diff": d, "p_raw": pv, "p_holm": p_adj[r]})

    # Tukey-Kramer post-hoc
    q_crit = studentized_range_ppf(0.95, k, df2)
    tukey = []
    for i in range(k):
        for j in range(i + 1, k):
            se = math.sqrt(msw / 2.0 * (1.0 / ns[i] + 1.0 / ns[j]))
            qstat = abs(means[i] - means[j]) / se
            pv = 1.0 - studentized_range_cdf(qstat, k, df2)
            tukey.append({"pair": [i, j], "diff": means[i] - means[j],
                          "q": qstat, "p": pv, "hsd": q_crit * se,
                          "significant": bool(abs(means[i] - means[j]) > q_crit * se)})

    en = (f"One-way ANOVA: F({df1}, {df2})={_fmt(F)}, p={_fmt(p)}, "
          f"eta2={_fmt(eta2)}, omega2={_fmt(omega2)}.")
    zh = (f"单因素方差分析：F({df1}, {df2})={_fmt(F)}，p={_fmt(p)}，"
          f"η²={_fmt(eta2)}，ω²={_fmt(omega2)}。")
    repro = _repro("anova_one_way", "anova_one_way(*groups)",
                   "groups = [" + ", ".join(g.tolist().__repr__() for g in gs) + "]")
    warnings = _small(min(ns))
    W, lp = _levene(gs)
    if lp is None or lp < .05:
        warnings.append("Levene undefined or unequal variances; pooled comparisons may be unreliable")
    return _wrap({
        "levene": {"W": W, "p": lp}, "test": "anova_one_way", "F": F, "df1": df1, "df2": df2, "p": p,
        "eta2": eta2, "omega2": omega2,
        "groups": [{"n": ns[i], "mean": means[i], "sd": sds[i], "sem": sems[i]}
                   for i in range(k)],
        "posthoc_holm": holm, "posthoc_tukey": tukey,
    }, en, zh, warnings, repro)


def mann_whitney_u(x, y) -> Dict[str, Any]:
    x = _sample(x)
    y = _sample(y)
    nx, ny = len(x), len(y)
    N = nx + ny
    combined = np.concatenate([x, y])
    ranks = _rankdata(combined)
    rx = float(ranks[:nx].sum())
    U1 = rx - nx * (nx + 1) / 2.0
    U2 = nx * ny - U1
    U = min(U1, U2)
    tie = _tie_correction(combined)
    mu = nx * ny / 2.0
    sigma = math.sqrt(nx * ny * ((N + 1.0) - tie / (N * (N - 1.0))) / 12.0)
    _variable(combined)
    z = (U1 - mu) / sigma
    p = math.erfc(abs(z) / _SQRT2)
    r_rb = 2.0 * U1 / (nx * ny) - 1.0
    en = f"Mann-Whitney U={_fmt(U1)}, z={_fmt(z)}, p={_fmt(p)}, rank-biserial r={_fmt(r_rb)}."
    zh = f"Mann-Whitney U={_fmt(U1)}，z={_fmt(z)}，p={_fmt(p)}，秩双列相关 r={_fmt(r_rb)}。"
    repro = _repro("mann_whitney_u", "mann_whitney_u(x, y)", f"x = {x.tolist()}\ny = {y.tolist()}")
    return _wrap({"test": "mann_whitney_u", "U1": U1, "U2": U2, "U": U,
                  "z": z, "p": p, "r_rb": r_rb, "rank_biserial_r": r_rb, "tie_correction": tie},
                 en, zh, _small(min(nx, ny)) + ["tie-corrected normal approximation; positive r indicates x > y"], repro)


def wilcoxon_signed_rank(x, y=None) -> Dict[str, Any]:
    if y is None:
        d = _sample(x)
    else:
        if len(x) != len(y):
            raise ValueError("unequal paired lengths")
        d = _sample(x) - _sample(y)
    d = d[d != 0.0]
    n = len(d)
    if n < 2:
        raise ValueError("need >= 2 non-zero differences")
    absd = np.abs(d)
    ranks = _rankdata(absd)
    W_plus = float(ranks[d > 0].sum())
    W_minus = float(ranks[d < 0].sum())
    tie = _tie_correction(absd)
    mu = n * (n + 1) / 4.0
    sigma = math.sqrt(n * (n + 1) * (2 * n + 1) / 24.0 - tie / 48.0)
    z = (W_plus - mu) / sigma
    p = math.erfc(abs(z) / _SQRT2)
    en = f"Wilcoxon signed-rank W+={_fmt(W_plus)}, z={_fmt(z)}, p={_fmt(p)}."
    zh = f"Wilcoxon 符号秩 W+={_fmt(W_plus)}，z={_fmt(z)}，p={_fmt(p)}。"
    repro = _repro("wilcoxon_signed_rank", "wilcoxon_signed_rank(x, y)",
                   f"x = {_sample(x).tolist()}\ny = {_sample(y).tolist() if y is not None else None}")
    return _wrap({"test": "wilcoxon_signed_rank", "W_plus": W_plus,
                  "W_minus": W_minus, "z": z, "p": p},
                 en, zh, _small(n) + ["normal approximation with tie correction"], repro)


def kruskal_wallis(*groups) -> Dict[str, Any]:
    gs = [_sample(g) for g in groups]
    ns = [len(g) for g in gs]
    N = sum(ns)
    if len(gs) < 2:
        raise ValueError("need >= 2 groups")
    combined = _variable(np.concatenate(gs))
    ranks = _rankdata(combined)
    rsums, idx = [], 0
    for ni in ns:
        rsums.append(float(ranks[idx:idx + ni].sum()))
        idx += ni
    H_unc = 12.0 / (N * (N + 1)) * sum(rs ** 2 / ni for rs, ni in zip(rsums, ns)) \
        - 3.0 * (N + 1)
    tie = _tie_correction(combined)
    H = H_unc / (1.0 - tie / (N ** 3 - N))
    df = len(gs) - 1
    p = gammq(df/2, max(0, H)/2)
    # Dunn post-hoc with Bonferroni
    dunn = []
    m = len(gs) * (len(gs) - 1) // 2
    for i in range(len(gs)):
        for j in range(i + 1, len(gs)):
            se = math.sqrt((N * (N + 1) / 12.0 - tie / (12.0 * (N - 1)))
                           * (1.0 / ns[i] + 1.0 / ns[j]))
            z = (rsums[i] / ns[i] - rsums[j] / ns[j]) / se
            pv = math.erfc(abs(z) / _SQRT2)
            dunn.append({"pair": [i, j], "z": z, "p_raw": pv,
                         "p_bonf": min(1.0, pv * m)})
    en = f"Kruskal-Wallis H={_fmt(H)}, df={df}, p={_fmt(p)} (tie-corrected)."
    zh = f"Kruskal-Wallis H={_fmt(H)}，df={df}，p={_fmt(p)}（已校正结值）。"
    repro = _repro("kruskal_wallis", "kruskal_wallis(*groups)",
                   "groups = [" + ", ".join(g.tolist().__repr__() for g in gs) + "]")
    return _wrap({"test": "kruskal_wallis", "H": H, "df": df, "p": p,
                  "H_uncorrected": H_unc, "tie_correction": tie,
                  "posthoc_dunn": dunn}, en, zh, _small(min(ns)), repro)


def _counts(table):
    obs = np.asarray(table, dtype=float)
    if (obs.ndim != 2 or min(obs.shape) < 2 or not np.isfinite(obs).all()
            or (obs < 0).any() or (obs != np.floor(obs)).any()
            or not obs.sum(0).all() or not obs.sum(1).all()):
        raise ValueError("counts must be nonnegative integers with positive margins")
    return obs


def chi2_independence(observed) -> Dict[str, Any]:
    obs = _counts(observed)
    if obs.ndim != 2:
        raise ValueError("observed must be a 2D contingency table")
    total = obs.sum()
    row_sum = obs.sum(axis=1, keepdims=True)
    col_sum = obs.sum(axis=0, keepdims=True)
    expected = row_sum @ col_sum / total
    chi2 = float(((obs - expected) ** 2 / expected).sum())
    df = (obs.shape[0] - 1) * (obs.shape[1] - 1)
    p = gammq(df/2, chi2/2)
    min_exp = float(expected.min())
    cramers_v = math.sqrt(chi2 / (total * (min(obs.shape) - 1))) if min(obs.shape) > 1 else 0.0
    assumptions = []
    if min_exp < 5.0:
        assumptions.append("expected frequency < 5 present; consider Fisher's exact test")
    en = f"Chi-square({df}, N={int(total)})={_fmt(chi2)}, p={_fmt(p)}, Cramer's V={_fmt(cramers_v)}."
    zh = f"卡方检验 χ²({df}, N={int(total)})={_fmt(chi2)}，p={_fmt(p)}，Cramér's V={_fmt(cramers_v)}。"
    repro = _repro("chi2_independence", "chi2_independence(observed)",
                   f"observed = {obs.tolist()}")
    return _wrap({"test": "chi2_independence", "chi2": chi2, "df": df, "p": p,
                  "expected": expected.tolist(), "cramers_v": cramers_v,
                  "min_expected": min_exp}, en, zh, assumptions, repro)


def fisher_exact_2x2(table) -> Dict[str, Any]:
    t = _counts(table).astype(int)
    if t.shape != (2, 2):
        raise ValueError("table must be 2x2")
    a, b = int(t[0, 0]), int(t[0, 1])
    c, d = int(t[1, 0]), int(t[1, 1])
    row1 = a + b
    row2 = c + d
    col1 = a + c
    n = row1 + row2

    def weight(aa):
        return math.comb(row1, aa) * math.comb(row2, col1 - aa)

    target = weight(a)
    weights = map(weight, range(max(0, col1 - row2), min(row1, col1) + 1))
    p_two = sum(w for w in weights if w <= target) / math.comb(n, col1)
    odds_ratio = (a * d) / (b * c) if b * c != 0 else float("inf")
    en = f"Fisher's exact test: p={_fmt(p_two)} (two-sided), odds ratio={_fmt(odds_ratio)}."
    zh = f"Fisher 精确检验：p={_fmt(p_two)}（双侧），比值比 OR={_fmt(odds_ratio)}。"
    repro = _repro("fisher_exact_2x2", "fisher_exact_2x2(table)", f"table = {t.tolist()}")
    return _wrap({"test": "fisher_exact_2x2", "p": p_two, "odds_ratio": odds_ratio},
                 en, zh, _small(n), repro)


def normality_diagnostics(x) -> Dict[str, Any]:
    x = _sample(x)
    n = len(x)
    if n < 4:
        raise ValueError("need >= 4 observations")
    _variable(x)
    m = float(x.mean())
    m2 = float(((x - m) ** 2).mean())
    m3 = float(((x - m) ** 3).mean())
    m4 = float(((x - m) ** 4).mean())
    g1 = math.sqrt(n * (n - 1)) / (n - 2) * m3 / m2 ** 1.5
    g2 = (n - 1) / ((n - 2) * (n - 3)) * ((n + 1) * m4 / m2 ** 2 - 3 * (n - 1))
    # The classical JB statistic uses raw standardized moments.
    jb = n / 6 * (m3**2 / m2**3 + (m4 / m2**2 - 3)**2 / 4)
    p = math.exp(-jb / 2)
    advice = "check design and residuals before parametric tests" if p >= .05 else "consider non-parametric tests"
    advice_zh = "采用参数检验前请检查设计与残差" if p >= .05 else "考虑非参数检验"
    en = f"Jarque-Bera={_fmt(jb)}, p={_fmt(p)}; skewness={_fmt(g1)}, excess kurtosis={_fmt(g2)} -> {advice}."
    zh = f"Jarque-Bera={_fmt(jb)}，p={_fmt(p)}；偏度={_fmt(g1)}，超峰度={_fmt(g2)} → {advice_zh}。"
    repro = _repro("normality_diagnostics", "normality_diagnostics(x)", f"x = {x.tolist()}")
    return _wrap({"test": "normality", "skewness": g1, "excess_kurtosis": g2,
                  "jarque_bera": jb, "p": p, "recommendation": advice},
                 en, zh, ["small sample; JB is asymptotic"] if n < 100 else [], repro)


def adjust_pvalues(pvalues, method: str = "bh_fdr") -> np.ndarray:
    p = _sample(pvalues)
    if ((p < 0) | (p > 1)).any():
        raise ValueError("p-values must be in [0, 1]")
    n = len(p)
    m = method.lower()
    if m in ("bh_fdr", "fdr", "bh"):
        order = np.argsort(p)
        adj = np.empty(n)
        prev = 1.0
        for rank in range(n - 1, -1, -1):
            idx = order[rank]
            val = min(1.0, p[idx] * n / (rank + 1))
            val = min(val, prev)
            adj[idx] = val
            prev = val
        return adj
    if m == "bonferroni":
        return np.minimum(p * n, 1.0)
    if m == "holm":
        order = np.argsort(p)
        adj = np.empty(n)
        prev = 0.0
        for rank, idx in enumerate(order):
            val = min(1.0, p[idx] * (n - rank))
            val = max(val, prev)
            adj[idx] = val
            prev = val
        return adj
    raise ValueError(f"unknown method: {method}")


def correlation_analysis(x, y, method: str = "pearson") -> Dict[str, Any]:
    x = _sample(x)
    y = _sample(y)
    if len(x) != len(y):
        raise ValueError("x and y must be equal length")
    n = len(x)
    if n < 3:
        raise ValueError("need >= 3 observations")
    _variable(x)
    _variable(y)
    warnings = _small(n)
    if method.lower() in ("pearson", "r"):
        r = float(np.clip(np.corrcoef(x, y)[0, 1], -1.0, 1.0))
        p = betai((n - 2)/2, .5, max(0.0, 1.0 - r*r))
        if n == 3:
            ci = [-1., 1.]
            warnings.append("Fisher-z interval uninformative for n=3")
        elif abs(r) >= 1.0:
            ci = [r, r]
        else:
            z, delta = math.atanh(r), norm_ppf(.975) / math.sqrt(n-3)
            ci = [math.tanh(z - delta), math.tanh(z + delta)]
        out = {"test": "pearson", "r": r, "p": p, "ci95_fisherz": ci, "n": n}
        en = f"Pearson r({n-2})={_fmt(r)}, p={_fmt(p)}, 95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]."
        zh = f"Pearson 相关 r({n-2})={_fmt(r)}，p={_fmt(p)}，95% CI [{_fmt(ci[0])}, {_fmt(ci[1])}]。"
    elif method.lower() in ("spearman", "rho"):
        rx, ry = _rankdata(x) - (n+1)/2, _rankdata(y) - (n+1)/2
        dot = abs(rx @ ry)
        rho = float(np.clip((rx @ ry) / math.sqrt((rx @ rx)*(ry @ ry)), -1, 1))
        if n <= 8:
            # Permute labelled observations, including tied observations.
            p = sum(abs(rx @ perm) >= dot for perm in itertools.permutations(ry)) / math.factorial(n)
            mode, mode_zh = "exact permutation", "精确置换"
        else:
            p = betai((n-2)/2, .5, 1-rho*rho)
            mode, mode_zh = "t-approximation", "t 近似"
        out = {"test": "spearman", "rho": rho, "p": p, "n": n, "p_method": mode}
        en = f"Spearman rho={_fmt(rho)}, p={_fmt(p)} ({mode})."
        zh = f"Spearman ρ={_fmt(rho)}，p={_fmt(p)}（{mode_zh}）。"
    else:
        raise ValueError(f"unknown method: {method}")
    repro = _repro("correlation_analysis", f"correlation_analysis(x, y, method={method!r})",
                   f"x = {x.tolist()}\ny = {y.tolist()}")
    return _wrap(out, en, zh, warnings, repro)


def ols_regression(X, y, feature_names=None) -> Dict[str, Any]:
    X = np.asarray(X, dtype=float)
    y = _sample(y)
    if X.ndim == 1:
        X = X.reshape(-1, 1)
    _variable(y)
    n, p0 = X.shape
    if n != len(y) or n <= p0+1 or not p0 or not np.isfinite(X).all():
        raise ValueError("invalid design matrix or no residual degrees of freedom")
    Xd = np.column_stack([np.ones(n), X])
    p = Xd.shape[1]
    if feature_names is None:
        feature_names = [f"x{i}" for i in range(p0)]
    beta, _, rank, _ = np.linalg.lstsq(Xd, y, rcond=None)
    if rank < p or len(feature_names) != p0:
        raise ValueError("rank-deficient design or invalid feature names")
    resid = y - Xd @ beta
    df = n - p
    s2 = float(resid @ resid) / df
    pinv = np.linalg.pinv(Xd)
    cov = s2 * (pinv @ pinv.T)
    se = np.sqrt(np.diag(cov))
    t = np.divide(beta, se, out=np.full(p, np.nan), where=se > 0)
    pvals = np.array([2.0 * t_cdf(-abs(ti), df) if math.isfinite(ti) else None for ti in t])
    tcrit = t_ppf(0.975, df)
    ci = [(beta[i] - tcrit * se[i], beta[i] + tcrit * se[i]) for i in range(p)]
    yhat = Xd @ beta
    ss_res = float(resid @ resid)
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1.0 - ss_res / ss_tot
    r2_adj = 1.0 - (1.0 - r2) * (n - 1) / (n - p)
    rmse = math.sqrt(ss_res / n)
    mae = float(np.abs(resid).mean())
    # VIF (skip intercept)
    vif = [None] + (np.diag(pinv @ pinv.T)[1:] * ((X-X.mean(0))**2).sum(0)).tolist()
    h = np.einsum('ij,ji->i', Xd, pinv)
    warnings = _small(n)
    if max(vif[1:]) >= 5:
        warnings.append("high VIF; check collinearity")
    if np.linalg.norm(resid) <= 10*np.finfo(float).eps*np.linalg.norm(y):
        warnings.append("perfect fit; t, p, Durbin-Watson and Cook's distance undefined")
        dw, cooks, t, pvals = None, np.full(n, np.nan), np.full(p, np.nan), [None]*p
    else:
        dw = float(np.sum(np.diff(resid)**2)) / ss_res
        cooks = np.divide(resid**2 * h, p*s2*(1-h)**2, out=np.full(n, np.nan), where=h < 1-1e-14)
    coefs = []
    names = ["intercept"] + list(feature_names)
    for i in range(p):
        coefs.append({"name": names[i], "coef": float(beta[i]), "se": float(se[i]),
                      "t": float(t[i]), "p": pvals[i], "ci95": ci[i]})
    en = f"OLS: R2={_fmt(r2)}, adj R2={_fmt(r2_adj)}, RMSE={_fmt(rmse)}, MAE={_fmt(mae)}."
    zh = f"多元 OLS：R²={_fmt(r2)}，调整 R²={_fmt(r2_adj)}，RMSE={_fmt(rmse)}，MAE={_fmt(mae)}。"
    repro = _repro("ols_regression", f"ols_regression(X, y, {_plain(list(feature_names))!r})",
                   f"X = {X.tolist()}\ny = {y.tolist()}")
    return _wrap({"test": "ols", "coefficients": coefs, "r2": r2, "r2_adj": r2_adj,
                  "rmse": rmse, "mae": mae, "vif": vif, "durbin_watson": dw,
                  "cooks_distance": cooks.tolist(), "leverage": h.tolist(),
                  "residuals": resid.tolist()}, en, zh, warnings, repro)


def run_statistical_test(test_type: str, data, options: Dict[str, Any] | None = None) -> Dict[str, Any]:
    options = options or {}
    t = test_type.lower().replace("-", "_").replace(" ", "_")
    if t in ("ttest_independent", "ttest_ind", "independent", "t_test_ind"):
        a = data["a"] if "a" in data else data["x"]
        b = data["b"] if "b" in data else data["y"]
        return ttest_independent(a, b, options)
    if t in ("ttest_paired", "paired"):
        a = data["a"] if "a" in data else data["x"]
        b = data["b"] if "b" in data else data["y"]
        return ttest_paired(a, b)
    if t in ("ttest_one_sample", "one_sample"):
        a = data["a"] if "a" in data else data["x"]
        mu = float(options.get("mu", data.get("mu", 0.0)))
        return ttest_one_sample(a, mu)
    if t in ("anova_one_way", "anova"):
        return anova_one_way(*data["groups"])
    if t in ("mann_whitney_u", "mwu"):
        a = data["a"] if "a" in data else data["x"]
        b = data["b"] if "b" in data else data["y"]
        return mann_whitney_u(a, b)
    if t in ("wilcoxon_signed_rank", "wilcoxon"):
        a = data["a"] if "a" in data else data["x"]
        b = data["b"] if "b" in data else data.get("y")
        return wilcoxon_signed_rank(a, b)
    if t in ("kruskal_wallis", "kw"):
        return kruskal_wallis(*data["groups"])
    if t in ("chi2_independence", "chi2", "chi_square"):
        obs = data["observed"] if "observed" in data else data["table"]
        return chi2_independence(obs)
    if t in ("fisher_exact_2x2", "fisher"):
        tbl = data["table"] if "table" in data else data["observed"]
        return fisher_exact_2x2(tbl)
    if t in ("normality", "normality_diagnostics", "jarque_bera"):
        x = data["x"] if "x" in data else data["a"]
        return normality_diagnostics(x)
    if t == "adjust_pvalues":
        raw_p = data["pvalues"] if "pvalues" in data else data["p_values"]
        values = _sample(raw_p).tolist()
        method = options.get("method", "bh_fdr")
        adjusted = adjust_pvalues(values, method).tolist()
        return _wrap({"adjusted": adjusted, "method": method}, f"Adjusted {len(values)} P values using {method}.",
                     f"采用 {method} 校正 {len(values)} 个 P 值。", [],
                     _repro("adjust_pvalues", f"adjust_pvalues({values}, {method!r})"))
    if t in ("correlation", "correlation_analysis", "pearson", "spearman"):
        return correlation_analysis(data["x"], data["y"],
                                    options.get("method", "spearman" if t == "spearman" else "pearson"))
    if t in ("ols", "ols_regression", "regression"):
        return ols_regression(data["X"], data["y"], options.get("feature_names"))
    raise ValueError(f"unknown test_type: {test_type}")


# --------------------------------------------------------------------------- #
# Nonlinear least squares (pure numpy Levenberg-Marquardt)                     #
# --------------------------------------------------------------------------- #

def _jacobian(predict, p):
    out = []
    for j, value in enumerate(p):
        h = np.cbrt(np.finfo(float).eps) * max(abs(value), 1e-6)
        step = np.zeros_like(p)
        step[j] = h
        out.append((predict(p + step) - predict(p - step)) / (2*h))
    return np.column_stack(out)


def _solve(predict, y, starts, lower, upper, options, *, residual_scale=None):
    """Damped, column-scaled least squares with projected box constraints."""
    budget = int(options.get('max_iter', 300))
    if not 1 <= budget <= 10000:
        raise ValueError('max_iter must be between 1 and 10000')
    # Radial distance errors have a zero target. Use the radius to establish
    # the roundoff floor there, and the observed RMS response elsewhere.
    energy = y @ y if residual_scale is None else len(y)*residual_scale**2
    floor = (16*np.finfo(float).eps)**2 * energy
    best = None
    for start in starts:
        p = np.clip(np.asarray(start, float), lower, upper)
        if len(y) <= len(p):
            raise ValueError('insufficient residual degrees of freedom')
        damping, converged = 1e-3, False
        residual = y - predict(p)
        rss = residual @ residual
        for _ in range(budget):
            jac = _jacobian(predict, p)
            scale = np.maximum(np.linalg.norm(jac, axis=0), 1e-30)
            scaled = jac / scale
            grad = scaled.T @ residual
            if rss <= floor or np.linalg.norm(grad, np.inf) <= 1e-11 * math.sqrt(rss):
                converged = True
                break
            try:
                delta = np.linalg.solve(scaled.T @ scaled + damping*np.eye(len(p)), grad)/scale
            except np.linalg.LinAlgError:
                damping *= 5
                if damping > 1e12:
                    break
                continue
            proposal = np.clip(p+delta, lower, upper)
            trial = y - predict(proposal)
            cost = trial @ trial
            if cost < rss:
                converged = rss-cost <= 1e-13*rss and damping < 1
                p, residual, rss = proposal, trial, cost
                damping = max(damping/3, 1e-12)
                if converged:
                    break
            else:
                damping *= 5
                if damping > 1e12:
                    break
        converged = converged or rss <= floor
        if math.isfinite(rss) and (best is None or rss < best[0]):
            best = rss, p, residual, converged
    if best is None:
        raise ValueError('no finite solution found')
    _, p, residual, converged = best
    return p, residual, _jacobian(predict, p), converged


def _fit_report(model, x, y, opts, names, p, residual, jac, converged, xf, yf,
                warnings, transform=None, curve_jac=None):
    """Local linear uncertainty. AIC/BIC omit common Gaussian constants."""
    n, m = jac.shape
    df = n-m
    rss = float(residual @ residual)
    s2 = rss/df
    rmse = math.sqrt(rss/n)
    response = np.log(y) if model == "arrhenius" else y
    r2 = 1 - rss/float(np.sum((response-response.mean())**2))
    warnings = warnings + _small(n)
    warnings.append('Unit variance assumed for reduced chi-square; without measurement errors this is residual mean square.')
    if not converged:
        warnings.append('Fit did not converge; estimates are provisional and intervals withheld.')
    if np.linalg.matrix_rank(jac) < m:
        warnings.append('Rank-deficient Jacobian; convergence not established, intervals withheld.')
        converged = False
    intervals = {key: None for key in names}
    errors = dict(intervals)
    band = {}
    if converged:
        inv = np.linalg.pinv(jac)
        cov = s2*(inv @ inv.T)
        if transform is not None:
            cov = transform @ cov @ transform.T
        crit = t_ppf(.975, df)
        for key, value, sd in zip(names,p,np.sqrt(np.maximum(0,np.diag(cov)))):
            errors[key] = sd
            intervals[key] = [value-crit*sd, value+crit*sd]
        if curve_jac is not None:
            width = crit*np.sqrt(np.maximum(0, np.sum((curve_jac @ cov)*curve_jac, axis=1)))
            band = {'ci_lo': yf-width, 'ci_hi': yf+width}
    params = dict(zip(names,p))
    result = dict(model=model, params=params, param_se=errors, param_ci95=intervals,
                  r2=r2, r2_adj=1-(1-r2)*(n-1)/df, rmse=rmse, chi2_red=s2,
                  aic=n*math.log(rss/n)+2*m if rss else None,
                  bic=n*math.log(rss/n)+m*math.log(n) if rss else None,
                  residuals=residual, x_fit=xf, y_fit=yf, converged=converged, **band)
    if not rss:
        warnings.append('Zero RSS; log-likelihood criteria have no finite values.')
    details = ', '.join(f'{key}={_fmt(value)}' for key,value in params.items())
    en = f'{model} fit (n={n}), {details}, R²={_fmt(r2)}, RMSE={_fmt(rmse)}.'
    zh = f'{model} 拟合（n={n}），{details}，R²={_fmt(r2)}，RMSE={_fmt(rmse)}。'
    if not converged:
        en, zh = 'Unreliable fit. '+en, '拟合结果不可靠。'+zh
    repro = _repro('fit_scientific_model', f'fit_scientific_model({model!r}, x, y, options)',
                   f'x = {x.tolist()}\ny = {y.tolist()}\noptions = {_plain(opts)!r}')
    return _wrap(result, en, zh, warnings, repro)


def _kinetic(model, x, y, opts):
    if x.min() < 0 or y.max() <= 0 or np.unique(x[x>0]).size < 2:
        raise ValueError('need nonnegative times/concentrations, positive response and distinct positive x')
    q, rate = float(y.max()), 1/float(np.median(x[x>0]))
    warnings = []
    if model == 'first_order_decay':
        names = ['k1']
        def f(t, p):
            return np.exp(-p[0]*t)
        starts = [[rate*c] for c in (.1,1,10)]
        warnings.append('Input interpreted as normalized C/C0 with intercept fixed at 1.')
    elif model == 'pseudo_first_order':
        names = ['q_e','k1']
        def f(t, p):
            return -p[0]*np.expm1(-p[1]*t)
        starts = [[q,rate*c] for c in (.1,1,10)]
    elif model in ('pseudo_second_order','langmuir'):
        second = model == 'pseudo_second_order'
        names = ['q_e','k2'] if second else ['q_max','K_L']
        def f(t, p):
            z = p[1]*t*(p[0] if second else 1)
            return p[0]*z/(1+z)
        starts = [[q,rate*c/(q if second else 1)] for c in (.1,1,10)]
        ix = (x>0) & (y>0)
        if np.unique(x[ix]).size >= 2:
            slope, intercept = np.polyfit(x[ix], x[ix]/y[ix], 1)
            if slope > 0 and intercept > 0:
                starts.append([1/slope,slope**(2 if second else 1)/intercept])
    elif model == 'freundlich':
        names = ['K_F','n']
        def f(t, p):
            with np.errstate(over='ignore', invalid='ignore'):
                return p[0]*t**(1/p[1])
        starts = [[q/x.max()**(1/i), i] for i in (1,2,4)]
        ix = (x>0) & (y>0)
        if np.unique(x[ix]).size >= 2:
            slope, intercept = np.polyfit(np.log(x[ix]), np.log(y[ix]), 1)
            if slope > 0:
                starts.append([math.exp(intercept),1/slope])
    else:
        raise ValueError(f'unknown model: {model}')
    p, residual, jac, ok = _solve(lambda v: f(x,v),y,starts,1e-10,np.inf,opts)
    xf = np.linspace(x.min(),x.max(),301)
    result = _fit_report(model,x,y,opts,names,p,residual,jac,ok,xf,f(xf,p),warnings,
                         curve_jac=_jacobian(lambda v: f(xf,v),p))
    if model == 'langmuir':
        c0 = float(opts.get('C0',x.max()))
        if not math.isfinite(c0) or c0 < 0:
            raise ValueError('invalid C0')
        if 'C0' not in opts:
            result['assumptions'].append('R_L evaluated at max(x) for illustration; supply initial concentration C0 for interpretation.')
        result.update(R_L=float(1/(1+p[1]*c0)), C0=c0)
    return result


def _fit_arrhenius(x, y, opts):
    unit = str(opts.get('temperature_unit',opts.get('unit','K'))).upper().replace('°','')
    if unit not in ('K','C','KELVIN','CELSIUS'):
        raise ValueError('temperature_unit must be K or C')
    offset = 273.15 if unit.startswith('C') else 0.
    tk = x+offset
    gas = float(opts.get('R_gas_kJmolK',.00831446261815324))
    if not math.isfinite(gas) or gas <= 0 or tk.min() <= 0 or y.min() <= 0:
        raise ValueError('absolute temperatures, gas constant and rates must be positive')
    # Linear regression in ln(k), with equal weights on the log scale.
    design = np.column_stack([-1/(gas*tk),np.ones(len(tk))])
    logk = np.log(y)
    coef, _, rank, _ = np.linalg.lstsq(design,logk,rcond=None)
    if rank < 2:
        raise ValueError('temperature range too narrow')
    ea, loga = float(coef[0]), float(coef[1])
    try:
        factor = math.exp(loga)
        if not math.isfinite(factor):
            factor = float('nan')
    except OverflowError:
        factor = float('nan')
    factor_valid = math.isfinite(factor) and factor > 0.0
    xf = np.linspace(x.min(), x.max(), 301)
    log_yf = loga - ea / (gas * (xf + offset))
    with np.errstate(over='ignore', under='ignore', invalid='ignore'):
        yf = np.exp(log_yf)
    residual = logk - design @ coef
    notes = [f'Input unit {unit}. Residuals and fit statistics are on ln(k) scale. Ea in kJ/mol.']
    if not factor_valid:
        notes.append('Pre-exponential factor A overflowed or underflowed float64 range; inspect ln_A instead.')
    transform = np.diag([1., factor]) if factor_valid else None
    r = _fit_report('arrhenius', x, y, opts, ['Ea_kJmol', 'A'], [ea, factor], residual,
                    design, True, xf, yf, notes, transform=transform)
    r['params']['ln_A'] = loga
    r['ln_A'] = loga
    if not factor_valid:
        r['params']['A'] = None
        r['param_se']['A'] = None
        r['param_ci95']['A'] = None
    else:
        se_a = r['param_se'].get('A')
        if se_a is not None and math.isfinite(se_a):
            width = t_ppf(.975, len(x) - 2) * se_a / factor
            try:
                lo_a = math.exp(loga - width)
                hi_a = math.exp(loga + width)
                r['param_ci95']['A'] = [lo_a, hi_a] if (math.isfinite(lo_a) and math.isfinite(hi_a)) else None
            except OverflowError:
                r['param_ci95']['A'] = None
        else:
            r['param_ci95']['A'] = None
    r['report_snippet_en'] += ' Ea in kJ/mol. Statistics computed on ln(k).'
    r['report_snippet_zh'] += ' 活化能单位为 kJ/mol，统计量基于 ln(k) 计算。'
    r.update(T_K=tk.tolist(), R_gas_kJmolK=gas)
    return _plain(r)


def _xy(x, y, minimum=3):
    x, y = _sample(x, minimum), _sample(y, minimum)
    if len(x) != len(y):
        raise ValueError('x and y must be equal length')
    return _variable(x), _variable(y)


def _find_peaks(signal, threshold):
    # Topographic prominence relative to the higher of the two adjacent bases.
    candidates = []
    for i in range(1,len(signal)-1):
        height = signal[i]
        if not (height > signal[i-1] and height >= signal[i+1] and height >= threshold):
            continue
        left = right = i
        while left and signal[left-1] <= height:
            left -= 1
        while right+1 < len(signal) and signal[right+1] <= height:
            right += 1
        prominence = height-max(signal[left:i+1].min(),signal[i:right+1].min())
        if prominence >= threshold:
            candidates.append((prominence,i))
    return [i for _,i in sorted(candidates,reverse=True)]


def spectrum_deconvolution(x, y, options=None) -> Dict[str, Any]:
    """Fit a common baseline and FWHM-parameterized peaks. Components include baseline."""
    opts = options or {}
    x, y = _xy(x,y,5)
    if not (np.all(np.diff(x)>0) or np.all(np.diff(x)<0)):
        raise ValueError('spectrum x must be strictly monotone')
    kind = opts.get('peak_shape','gaussian').lower().replace('-','_')
    if kind not in ('gaussian','lorentzian','pseudo_voigt'):
        raise ValueError('unknown peak shape')
    mode = opts.get('baseline','linear')
    if mode not in ('none','linear','iterative'):
        raise ValueError('unknown baseline')
    span, midpoint = np.ptp(x), (x[0]+x[-1])/2
    def coordinate(t):
        return (t-midpoint)/span
    u = coordinate(x)
    base = []
    if mode == 'linear':
        base = [(y[0]+y[-1])/2,(y[-1]-y[0])/(u[-1]-u[0])]
    elif mode == 'iterative':
        # Asymmetrically reweighted quadratic background for peak discovery.
        weights = np.ones_like(y)
        for _ in range(15):
            base = np.polynomial.polynomial.polyfit(u,y,2,w=weights).tolist()
            weights = np.where(y > np.polynomial.polynomial.polyval(u,base),.03,1.)
    b = len(base)
    def background(t,v):
        return np.polynomial.polynomial.polyval(coordinate(t),v[:b]) if b else np.zeros_like(t)
    signal = y-background(x,base)
    threshold = float(opts.get('prominence',.05))*np.ptp(signal)
    if threshold <= 0 or np.ptp(signal) <= 1e-13*np.ptp(y):
        raise ValueError('no significant peaks or invalid prominence')
    detected = _find_peaks(signal, threshold)
    count = int(opts.get('n_peaks',len(detected)))
    if count < 1 or count > len(detected):
        raise ValueError('insufficient significant peaks for requested fit')
    indices = sorted(detected[:count],key=lambda i:x[i])
    mixed = kind == 'pseudo_voigt'
    stride = 4 if mixed else 3
    names = ['baseline_offset','baseline_slope','baseline_quadratic'][:b]
    start, lo, hi = list(base), [-np.inf]*b, [np.inf]*b
    resolution = np.min(np.abs(np.diff(x)))
    for j,i in enumerate(indices,1):
        l = r = i
        while l and signal[l] > signal[i]/2:
            l -= 1
        while r+1 < len(x) and signal[r] > signal[i]/2:
            r += 1
        start.extend([x[i],abs(x[r]-x[l]),signal[i]])
        lo.extend([x.min(),resolution/2,0.])
        hi.extend([x.max(),span,np.inf])
        names.extend([f'center_{j}',f'fwhm_{j}',f'height_{j}'])
        if mixed:
            start.append(.5)
            lo.append(0.)
            hi.append(1.)
            names.append(f'eta_{j}')
    offsets = range(b,len(start),stride)
    def fraction(v,j):
        return v[j+3] if mixed else float(kind == 'lorentzian')
    def component(t,v,j):
        c,w,h = v[j:j+3]
        z = (2*(t-c)/w)**2
        eta = fraction(v,j)
        return h*((1-eta)*np.exp(-math.log(2)*z)+eta/(1+z))
    def predict(t,v):
        return background(t,v)+sum(component(t,v,j) for j in offsets)
    starts = []
    for scale in (1.,.55,1.6):
        v = np.array(start)
        v[b+1::stride] *= scale
        starts.append(v)
    p,res,jac,ok = _solve(lambda v: predict(x,v),y,starts,lo,hi,opts)
    bl = background(x,p)
    peaks, components = [], []
    for j in offsets:
        c,w,h = p[j:j+3]
        eta = fraction(p,j)
        area = h*w/2*((1-eta)*math.sqrt(math.pi/math.log(2))+eta*math.pi)
        peaks.append(dict(center=c,fwhm=w,height=h,area=area,eta=eta))
        components.append(bl+component(x,p,j))
    total = sum(pk['area'] for pk in peaks)
    if total <= 0:
        raise ValueError('zero integrated peak area')
    for pk in peaks:
        pk['area_pct'] = 100*pk['area']/total
    notes = ['Areas integrate each component over the full real line, excluding baseline.']
    if any(pk['fwhm'] < 2*resolution for pk in peaks):
        notes.append('Peak narrower than two sampling intervals; width poorly resolved.')
    if str(opts.get('spectrum_kind','')).lower() == 'xrd':
        wavelength = opts.get('wavelength_nm',opts.get('wavelength'))
        if wavelength is None:
            notes.append('No wavelength supplied; Scherrer sizes omitted.')
        else:
            lam, factor = float(wavelength), float(opts.get('scherrer_K',.9))
            if not (math.isfinite(lam*factor) and lam>0 and factor>0):
                raise ValueError('positive wavelength in nm and shape factor required')
            for pk in peaks:
                if not 0 < pk['center'] < 180:
                    raise ValueError('XRD requires 2-theta in degrees')
                beta = math.radians(pk['fwhm'])
                pk['scherrer_nm'] = factor*lam/(beta*math.cos(math.radians(pk['center']/2)))
            notes.append('Apparent Scherrer sizes assume 2θ in degrees; no instrumental or strain correction.')
    xf = np.linspace(x[0],x[-1],max(len(x),501))
    result = _fit_report('spectrum_deconvolution',x,y,opts,names,p,res,jac,ok,xf,predict(xf,p),notes)
    result.update(peak_shape=kind,n_peaks=count,baseline=bl,background_subtracted=y-bl,
                  envelope=predict(x,p),components=components,peaks=peaks)
    if 'scherrer_nm' in peaks[0]:
        result['scherrer'] = [pk['scherrer_nm'] for pk in peaks]
    return _plain(result)


def eis_nyquist(x, y, options=None) -> Dict[str, Any]:
    """Geometric circle fit to Z' and -Z''. Rs and Rs+Rct are real-axis crossings."""
    opts = options or {}
    x, y = _xy(x,y,4)
    a, b = x-x.mean(), y-y.mean()
    design = np.column_stack([2*a,2*b,np.ones_like(x)])
    (dx,dy,c), _, rank, _ = np.linalg.lstsq(design,a*a+b*b,rcond=None)
    if rank < 3:
        raise ValueError('collinear data cannot identify an arc')
    initial = [dx+x.mean(),dy+y.mean(),math.sqrt(c+dx*dx+dy*dy)]
    def radius_error(v):
        return np.hypot(x-v[0],y-v[1])-v[2]
    p,res,jac,ok = _solve(radius_error, np.zeros_like(y), [initial],
                          [-np.inf,-np.inf,0], np.inf, opts, residual_scale=initial[2])
    cx,cy,radius = p
    if radius <= abs(cy):
        raise ValueError('no distinct real-axis intersections')
    half = math.sqrt(radius**2-cy**2)
    rs, rct = cx-half, 2*half
    angle = math.degrees(math.asin(-cy/radius))
    theta = np.linspace(math.pi-math.radians(angle),math.radians(angle),301)
    xf,yf = cx+radius*np.cos(theta),cy+radius*np.sin(theta)
    transform = np.array([[1,cy/half,-radius/half],[0,-2*cy/half,2*radius/half],[0,1,0]])
    notes = ['Orthogonal radial residuals; R² uses the observed variance of -Z double prime as reference.']
    if rs < -1e-10 or cy > 1e-10:
        notes.append('Nonphysical intercept or elevated center; inspect the single-arc assumption.')
    result = _fit_report('eis_nyquist',x,y,opts,['Rs','Rct','center_y'],[rs,rct,cy],-res,
                         jac,ok,xf,yf,notes,transform=transform)
    result.update(Rs=rs,Rct=rct,center_x=cx,center_y=cy,radius=radius,depression_angle_deg=angle)
    return _plain(result)


def fit_scientific_model(model_type: str, x, y, options=None) -> Dict[str, Any]:
    """Use temperature_unit='C' for Celsius, C0 for Langmuir and wavelength_nm for XRD."""
    opts = options or {}
    x,y = _xy(x,y)
    key = model_type.lower().replace('-', '_').replace(' ', '_')
    if key in ('spectrum_deconvolution','spectrum','deconvolution'):
        return spectrum_deconvolution(x,y,opts)
    if key in ('eis_nyquist','eis','nyquist'):
        return eis_nyquist(x,y,opts)
    if key == 'arrhenius':
        return _fit_arrhenius(x,y,opts)
    aliases = {'pfo':'pseudo_first_order','pso':'pseudo_second_order','decay':'first_order_decay'}
    return _kinetic(aliases.get(key,key),x,y,opts)
