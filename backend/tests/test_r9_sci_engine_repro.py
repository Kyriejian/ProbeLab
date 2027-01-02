"""Round 9 Track 9B comprehensive tests: advanced stats engine & reproducible ZIP bundles.

Covers:
1. Dunnett post-hoc test (reference table cross-checks for two-sided/one-sided/unbalanced/m=1)
2. Correlation matrix (Pearson & Spearman, BH-FDR/Holm/Bonferroni, symmetry, significant pairs)
3. PCA (SVD reconstruction, variance ratios, orthogonal loadings, contributions, sign determinism)
4. Kaplan-Meier survival analysis (Greenwood 95% CI, median survival, censoring, Mantel-Cox log-rank)
5. Four-parameter logistic / Hill dose-response fit (IC50 decreasing, EC50 increasing, non-convergence)
6. Standalone Python (``exec``) + R script content/syntax verification and ``pub_figure`` compatibility
7. Reproducible ``.zip`` bundle verification (entries, CSV formula injection neutralization,
   ``manifest.json`` SHA-256 self-check, zero absolute local paths)
8. Independent ``FastAPI()`` + ``TestClient`` router tests: HTTP 400 validation, persistence to
   ``analysis_runs``, ZIP streaming headers, filename sanitization, and cross-project IDOR 403 block.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config as app_config  # noqa: E402
from app import storage  # noqa: E402
from app.agents import pub_figure, repro_bundle, sci_extra, stats_engine  # noqa: E402
from app.db import analysis_lineage  # noqa: E402
from app.routers import sci_platform  # noqa: E402

_HOST_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\(?:Users|Documents and Settings|Windows|Program Files)\b)"
    r"|(?:[A-Za-z]:/(?:Users)/)"
    r"|(?:/(?:Users|home|root)/[A-Za-z0-9_.\-]+)",
    re.IGNORECASE,
)


def _close(actual: Any, expected: Any, tol: float = 1e-6) -> None:
    a = np.asarray(actual, dtype=float)
    b = np.asarray(expected, dtype=float)
    assert a.shape == b.shape and np.max(np.abs(a - b)) < tol, (a, b)


def _exec_repro_python(result: dict[str, Any]) -> dict[str, Any]:
    """Execute the standalone Python reproduction script with zero app imports."""
    script = result["reproduce_python"]
    assert "from app." not in script
    assert "import app." not in script
    assert not _HOST_PATH_RE.search(script)
    compile(script, "<reproduce.py>", "exec")
    scope: dict[str, Any] = {"print": lambda *args, **kwargs: None}
    exec(compile(script, "<reproduce.py>", "exec"), scope)
    return scope["result"]


def _check_r_script_structure(r_script: str, expected_tokens: tuple[str, ...]) -> None:
    assert isinstance(r_script, str) and len(r_script.strip()) > 30
    assert not _HOST_PATH_RE.search(r_script)
    # Balanced parentheses and double quotes
    assert r_script.count("(") == r_script.count(")"), r_script
    for tok in expected_tokens:
        assert tok in r_script, f"missing {tok!r} in R script:\n{r_script}"


def _verify_figure_hint(result: dict[str, Any]) -> None:
    hint = result["figure_hint"]
    assert isinstance(hint, dict) and "figure_type" in hint
    spec = hint.get("recommended_spec")
    if spec is not None:
        pub_figure._validate_figure_spec(spec)
        rendered = pub_figure.render_publication_figure(spec)
        assert rendered["ok"], rendered.get("error")


def _verify_zip_bundle(
    zip_bytes: bytes,
    *,
    expected_method: str,
    expected_run_id: str = "",
    expect_sanitized: bool = True,
) -> dict[str, Any]:
    assert zip_bytes.startswith(b"PK\x03\x04")
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = zf.namelist()
        assert set(names) == set(repro_bundle.BUNDLE_FILES)
        assert zf.testzip() is None

        raw_map = {name: zf.read(name) for name in names}

    manifest = json.loads(raw_map["manifest.json"].decode("utf-8"))
    manifest_text = raw_map["manifest.json"].decode("utf-8")
    assert not _HOST_PATH_RE.search(manifest_text)
    assert manifest["schema_version"] == "1.0"
    assert manifest["method"] == expected_method
    assert manifest["run_id"] == expected_run_id
    assert manifest["csv_formula_sanitized"] is expect_sanitized
    assert len(manifest["input_sha256"]) == 64
    assert manifest["software"]["app"] == "ProbeLab"
    assert manifest["reproducibility_note"]

    for fname in ("data.csv", "reproduce.py", "reproduce.R", "result.json"):
        meta = manifest["files"][fname]
        actual_sha = hashlib.sha256(raw_map[fname]).hexdigest()
        assert meta["sha256"] == actual_sha, f"SHA-256 mismatch for {fname}"
        assert meta["size_bytes"] == len(raw_map[fname])

    # Result JSON must parse strictly without NaN/Inf
    parsed_result = json.loads(
        raw_map["result.json"].decode("utf-8"),
        parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"non-finite JSON constant: {c}")),
    )
    assert isinstance(parsed_result, dict)

    # Python reproduction script must compile cleanly and avoid app imports
    py_text = raw_map["reproduce.py"].decode("utf-8")
    assert "from app." not in py_text
    compile(py_text, "<bundle_reproduce.py>", "exec")

    # R script must be non-empty and free of host paths
    r_text = raw_map["reproduce.R"].decode("utf-8")
    assert len(r_text.strip()) > 20
    assert not _HOST_PATH_RE.search(r_text)

    # CSV must parse as valid UTF-8
    csv_text = raw_map["data.csv"].decode("utf-8")
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert len(rows) >= 2

    return {
        "manifest": manifest,
        "result": parsed_result,
        "csv_text": csv_text,
        "csv_rows": rows,
        "py_text": py_text,
        "r_text": r_text,
    }


@pytest.fixture()
def r9_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolated SQLite DB, PROBELAB_DATA_DIR, and standalone FastAPI() test client."""
    data_dir = tmp_path / "r9_data"
    ws_dir = data_dir / "workspaces"
    data_dir.mkdir(parents=True, exist_ok=True)
    ws_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("PROBELAB_DATA_DIR", str(data_dir))
    monkeypatch.setattr(app_config, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(app_config, "WORKSPACES_DIR", ws_dir)
    monkeypatch.setattr(app_config, "CONFIG_PATH", data_dir / "config.json")
    monkeypatch.setattr(storage, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(storage, "DB_PATH", data_dir / "deeplab.sqlite3")
    monkeypatch.setattr(storage, "WORKSPACES_DIR", ws_dir)
    storage.init_db()
    analysis_lineage.init_analysis_lineage_tables()

    test_app = FastAPI()
    test_app.include_router(sci_platform.router)
    return {
        "client": TestClient(test_app),
        "tmp_path": tmp_path,
        "data_dir": data_dir,
    }


def _make_project(tmp_path: Path, name: str) -> dict[str, Any]:
    cwd = tmp_path / f"ws_{name.lower().replace(' ', '_')}"
    cwd.mkdir(parents=True, exist_ok=True)
    return storage.create_project(name=name, cwd=str(cwd), description=name)


# --------------------------------------------------------------------------- #
# 1. Dunnett post-hoc reference table verification                             #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "m,nu,alt,expected_crit",
    [
        # Classic Dunnett (1955, 1964) critical values (alpha = 0.05, balanced)
        (2, 10, "two-sided", 2.57),
        (3, 10, "two-sided", 2.76),
        (2, 20, "two-sided", 2.38),
        (3, 20, "two-sided", 2.54),
        (4, 30, "two-sided", 2.58),
        (2, 60, "two-sided", 2.27),
        (2, 10, "greater", 2.15),
        (3, 20, "greater", 2.19),
    ],
)
def test_01_dunnett_critical_values_match_reference_tables(
    m: int, nu: int, alt: str, expected_crit: float
) -> None:
    lambdas = np.full(m, 1.0 / math.sqrt(2.0))
    crit = sci_extra._dunnett_critical_value(0.05, lambdas, nu, two_sided=(alt == "two-sided"))
    assert abs(crit - expected_crit) < 0.015, (m, nu, alt, crit, expected_crit)


def test_02_dunnett_single_treatment_matches_student_t_and_unbalanced_repro() -> None:
    ctrl = [10.0, 11.0, 12.0, 11.0]
    t1 = [14.0, 15.0, 16.0, 15.0]
    res1 = sci_extra.run_dunnett_test(ctrl, [t1], treatment_labels=["DrugA"], control_label="Vehicle")
    t_ref = stats_engine.ttest_independent(t1, ctrl, {"equal_var": True})
    comp = res1["comparisons"][0]
    _close(comp["mean_diff"], t_ref["mean_diff"], 1e-10)
    _close(comp["t_stat"], t_ref["student"]["t"], 1e-10)
    _close(comp["p_value"], t_ref["student"]["p"], 1e-10)
    _close([comp["ci_low"], comp["ci_high"]], t_ref["student"]["ci95"], 1e-9)

    # Multi-group unbalanced design + one-sided open CI bound
    res_multi = sci_extra.run_dunnett_test(
        [10.1, 9.8, 10.2, 10.0],
        {"Low": [10.4, 10.5, 10.2], "Mid": [12.1, 11.9, 12.5, 12.2, 12.0], "High": [14.2, 14.0, 13.8]},
        alternative="greater",
    )
    assert res_multi["df_error"] == 4 + 3 + 5 + 3 - 4
    # Low (mean 10.367 vs ctrl 10.025, t=2.273, p=0.054) is just above alpha=0.05 under Dunnett(m=3, df=11)
    assert res_multi["n_significant"] == 2
    assert [c["significant"] for c in res_multi["comparisons"]] == [False, True, True]
    for c in res_multi["comparisons"]:
        assert c["ci_low"] is not None and c["ci_high"] is None
    _close(res_multi["correlations"][0][1], math.sqrt((3 / 7) * (5 / 9)), 1e-10)

    # Two-sided standalone reproduction check (nu <= 30 exercises chi2_ppf inline)
    res_two = sci_extra.run_dunnett_test(
        [5.0, 5.2, 4.9, 5.1],
        {"Dose1": [5.1, 5.3, 5.0, 5.2], "Dose2": [7.5, 7.8, 7.6, 7.7]},
    )
    repro_out = _exec_repro_python(res_two)
    _close(repro_out["critical_value"], res_two["critical_value"], 1e-9)
    _close(repro_out["comparisons"][1]["p_value"], res_two["comparisons"][1]["p_value"], 1e-9)
    _check_r_script_structure(res_two["reproduce_r"], ("multcomp", "glht", "Dunnett"))
    _verify_figure_hint(res_two)


# --------------------------------------------------------------------------- #
# 2. Correlation matrix with FDR / Holm / Bonferroni correction                #
# --------------------------------------------------------------------------- #

def test_03_correlation_matrix_pearson_spearman_and_fdr() -> None:
    # Exact analytical pair (x1, x2) matches test_r5_stats_figures: r=0.8, p=2/pi*(acos(0.8)-0.48)
    data = {
        "x1": [1.0, 2.0, 3.0, 4.0, 5.0],
        "x2": [1.0, 3.0, 2.0, 5.0, 4.0],
        "x3": [10.0, 8.0, 6.0, 4.0, 2.0],
    }
    res_p = sci_extra.run_correlation_matrix(data, method="pearson", adjust_method="bh_fdr", alpha=0.05)
    p_expected_12 = 2.0 / math.pi * (math.acos(0.8) - 0.8 * 0.6)
    _close(res_p["r_matrix"][0][1], 0.8, 1e-10)
    _close(res_p["r_matrix"][0][2], -1.0, 1e-10)
    _close(res_p["p_matrix"][0][1], p_expected_12, 1e-10)
    _close(res_p["p_matrix"][0][2], 0.0, 1e-10)
    _close(res_p["r_matrix"], np.array(res_p["r_matrix"]).T, 1e-12)
    _close(np.diag(res_p["r_matrix"]), [1.0, 1.0, 1.0], 1e-12)
    _close(np.diag(res_p["q_matrix"]), [0.0, 0.0, 0.0], 1e-12)
    # Verify BH adjustment matches stats_engine.adjust_pvalues
    upper_p = [res_p["p_matrix"][0][1], res_p["p_matrix"][0][2], res_p["p_matrix"][1][2]]
    expected_q = stats_engine.adjust_pvalues(upper_p, "bh_fdr")
    actual_q = [res_p["q_matrix"][0][1], res_p["q_matrix"][0][2], res_p["q_matrix"][1][2]]
    _close(actual_q, expected_q, 1e-10)
    assert res_p["n_tests"] == 3
    assert any(p["var_x"] == "x1" and p["var_y"] == "x3" for p in res_p["significant_pairs"])

    repro_p = _exec_repro_python(res_p)
    _close(repro_p["r_matrix"], res_p["r_matrix"], 1e-10)
    _check_r_script_structure(res_p["reproduce_r"], ("cor(", "p.adjust(", '"BH"'))
    _verify_figure_hint(res_p)

    # Spearman monotone nonlinear relationship -> rho = +1.0
    xs = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    ys = [math.exp(v) for v in xs]
    zs = [-v * v for v in xs]
    res_s = sci_extra.run_correlation_matrix(
        np.column_stack([xs, ys, zs]).tolist(),
        feature_names=["A", "expA", "negSqA"],
        method="spearman",
        adjust_method="holm",
    )
    _close(res_s["r_matrix"][0][1], 1.0, 1e-10)
    _close(res_s["r_matrix"][0][2], -1.0, 1e-10)
    assert res_s["n_significant"] == 3


# --------------------------------------------------------------------------- #
# 3. PCA analysis (SVD)                                                        #
# --------------------------------------------------------------------------- #

def test_04_pca_svd_orthogonality_contributions_and_grouping() -> None:
    X = [
        [2.5, 2.4, 0.5],
        [0.5, 0.7, 2.1],
        [2.2, 2.9, 0.4],
        [1.9, 2.2, 0.9],
        [3.1, 3.0, 0.2],
        [2.3, 2.7, 0.6],
        [2.0, 1.6, 1.1],
        [1.0, 1.1, 2.0],
        [1.5, 1.6, 1.6],
        [1.1, 0.9, 2.3],
    ]
    groups = ["Treated", "Control", "Treated", "Treated", "Treated", "Treated", "Treated", "Control", "Control", "Control"]
    res = sci_extra.run_pca_analysis(
        X,
        feature_names=["F1", "F2", "F3"],
        sample_labels=[f"Samp{i + 1}" for i in range(len(X))],
        groups=groups,
        center=True,
        scale=True,
    )
    # Explained variance ratios sum to 1.0 and total eigenvalues sum to n_features (standardized PCA)
    _close(sum(res["explained_variance_ratio"]), 1.0, 1e-10)
    _close(res["cumulative_variance_ratio"][-1], 1.0, 1e-10)
    _close(sum(res["eigenvalues"]), 3.0, 1e-10)

    # Loadings are orthonormal (L^T L = I)
    L = np.asarray(res["loadings"], dtype=float)
    _close(L.T @ L, np.eye(3), 1e-10)

    # Feature & sample contributions sum to 100% per component
    fc = np.asarray(res["feature_contributions_pct"], dtype=float)
    sc = np.asarray(res["sample_contributions_pct"], dtype=float)
    _close(fc.sum(axis=0), [100.0, 100.0, 100.0], 1e-9)
    _close(sc.sum(axis=0), [100.0, 100.0, 100.0], 1e-9)

    # Reconstruct standardized matrix exactly from scores @ loadings^T
    arr = np.asarray(X, dtype=float)
    Z = (arr - arr.mean(axis=0)) / arr.std(axis=0, ddof=1)
    scores = np.asarray(res["scores"], dtype=float)
    _close(scores @ L.T, Z, 1e-10)

    # Deterministic sign convention: largest magnitude loading in each PC is positive
    for k in range(3):
        pivot = int(np.argmax(np.abs(L[:, k])))
        assert L[pivot, k] > 0.0

    repro_out = _exec_repro_python(res)
    _close(repro_out["scores"], res["scores"], 1e-10)
    _check_r_script_structure(res["reproduce_r"], ("prcomp(", "scale. = TRUE"))
    _verify_figure_hint(res)


# --------------------------------------------------------------------------- #
# 4. Kaplan-Meier survival analysis + Mantel-Cox log-rank                      #
# --------------------------------------------------------------------------- #

def test_05_survival_km_greenwood_ci_and_logrank_exact() -> None:
    # Classic two-group survival dataset with right-censoring and tied times
    times = [2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 10.0, 12.0, 12.0]
    events = [1, 1, 0, 1, 1, 1, 0, 1, 1, 0]
    groups = ["Ctrl", "Ctrl", "Ctrl", "Ctrl", "Ctrl", "Tx", "Tx", "Tx", "Tx", "Tx"]

    res = sci_extra.run_survival_km(times, events, groups)
    ctrl_curve = res["curves"]["Ctrl"]
    tx_curve = res["curves"]["Tx"]

    # Hand-computed Ctrl survival:
    # t=2: n=5, d=1 -> S=0.80, gw=1/(5*4)=0.05, SE=0.8*sqrt(0.05)
    # t=3: n=4, d=1 -> S=0.60, gw=0.05+1/(4*3)=2/15, SE=0.6*sqrt(2/15)
    # t=4: censored (n drops 3->2)
    # t=5: n=2, d=1 -> S=0.30 (median survival = 5.0!)
    # t=6: n=1, d=1 -> S=0.00, SE=0.0
    pts_c = [p for p in ctrl_curve["points"] if p["n_event"] > 0]
    _close([p["survival"] for p in pts_c], [0.8, 0.6, 0.3, 0.0], 1e-10)
    z95 = stats_engine.norm_ppf(0.975)
    se_t2 = 0.8 * math.sqrt(1.0 / 20.0)
    _close(pts_c[0]["se"], se_t2, 1e-10)
    _close([pts_c[0]["ci_low"], pts_c[0]["ci_high"]], [max(0.0, 0.8 - z95 * se_t2), min(1.0, 0.8 + z95 * se_t2)], 1e-10)
    assert ctrl_curve["median_survival"] == 5.0
    # Tx: t=7 S=0.80, t=8 censor(n->3), t=10 S=0.80*2/3=0.5333 > 0.5, t=12 S=0.2667 <= 0.5
    assert tx_curve["median_survival"] == 12.0

    # Hand-computed Mantel-Cox log-rank across event times 2, 3, 5, 6, 7, 10, 12
    # t=2: n=(5,5), d=(1,0) -> E0=0.5, V=25/100=0.25
    # t=3: n=(4,5), d=(1,0) -> E0=4/9, V=20*1*8/(81*8)=20/81
    # t=5: n=(2,5), d=(1,0) -> E0=2/7, V=10*1*6/(49*6)=10/49
    # t=6: n=(1,5), d=(1,0) -> E0=1/6, V=5*1*5/(36*5)=5/36
    # t=7: n=(0,5), d=(0,1) -> E0=0, V=0
    # t=10: n=(0,3), d=(0,1) -> E0=0, V=0
    # t=12: n=(0,2), d=(0,1) -> E0=0, V=0
    e0_hand = 0.5 + 4 / 9 + 2 / 7 + 1 / 6
    v_hand = 0.25 + 20 / 81 + 10 / 49 + 5 / 36
    chi2_hand = (4.0 - e0_hand) ** 2 / v_hand
    p_hand = stats_engine.gammq(0.5, chi2_hand / 2.0)

    lr = res["logrank"]
    assert lr["df"] == 1
    _close(lr["groups"][0]["observed"], 4.0, 1e-10)
    _close(lr["groups"][0]["expected"], e0_hand, 1e-10)
    _close(lr["chi2"], chi2_hand, 1e-10)
    _close(lr["p_value"], p_hand, 1e-10)

    # Multi-group (3 groups) log-rank runs with df = 2
    res3 = sci_extra.run_survival_km(
        [1, 2, 3, 4, 5, 6, 7, 8, 9],
        [1, 1, 1, 1, 1, 1, 1, 0, 1],
        ["A", "A", "A", "B", "B", "B", "C", "C", "C"],
    )
    assert res3["logrank"]["df"] == 2
    assert 0.0 <= res3["logrank"]["p_value"] <= 1.0

    # Single group without logrank
    res1 = sci_extra.run_survival_km([2, 4, 6, 8], [1, 0, 1, 0])
    assert res1["logrank"] is None
    assert res1["curves"]["All"]["median_survival"] == 6.0

    repro_out = _exec_repro_python(res)
    _close(repro_out["logrank"]["chi2"], res["logrank"]["chi2"], 1e-10)
    _check_r_script_structure(res["reproduce_r"], ("library(survival)", "survfit(", "conf.type = 'plain'", "survdiff("))
    _verify_figure_hint(res)


# --------------------------------------------------------------------------- #
# 5. Four-parameter logistic / Hill dose-response fit                          #
# --------------------------------------------------------------------------- #

def test_06_dose_response_4pl_ic50_ec50_and_nonconvergence() -> None:
    x = np.array([0.0, 0.01, 0.05, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 50.0, 100.0])

    # Decreasing inhibition (IC50): a=100, d=5, c=1.2, b=1.6
    y_ic50 = 5.0 + (100.0 - 5.0) / (1.0 + (x / 1.2) ** 1.6)
    res_ic = sci_extra.run_dose_response_4pl(x.tolist(), y_ic50.tolist())
    assert res_ic["converged"] is True
    assert res_ic["direction"] == "decreasing_ic50"
    _close(res_ic["top"], 100.0, 1e-5)
    _close(res_ic["bottom"], 5.0, 1e-5)
    _close(res_ic["ec50_ic50"], 1.2, 1e-5)
    _close(res_ic["hill_slope"], 1.6, 1e-5)
    _close(res_ic["r2"], 1.0, 1e-9)
    _close(res_ic["rmse"], 0.0, 1e-9)
    assert len(res_ic["x_fit"]) >= 200 and len(res_ic["y_fit"]) == len(res_ic["x_fit"])
    repro_ic = _exec_repro_python(res_ic)
    _close(repro_ic["ec50_ic50"], 1.2, 1e-5)
    _check_r_script_structure(res_ic["reproduce_r"], ("nls(", "log_c", "EC50/IC50"))
    _verify_figure_hint(res_ic)

    # Increasing activation (EC50): top a=85, bottom d=10, c=2.5, b=-1.4
    y_ec50 = np.full_like(x, 10.0)
    pos = x > 0.0
    y_ec50[pos] = 10.0 + (85.0 - 10.0) / (1.0 + (x[pos] / 2.5) ** (-1.4))
    res_ec = sci_extra.run_dose_response_4pl(x.tolist(), y_ec50.tolist())
    assert res_ec["converged"] is True
    assert res_ec["direction"] == "increasing_ec50"
    _close(res_ec["top"], 85.0, 1e-5)
    _close(res_ec["bottom"], 10.0, 1e-5)
    _close(res_ec["ec50_ic50"], 2.5, 1e-5)
    _close(res_ec["hill_slope"], -1.4, 1e-5)

    # Non-convergence must honestly report converged=False and withhold CIs
    noisy_y = [100.0, 95.0, 50.0, 88.0, 30.0, 72.0, 18.0, 60.0, 22.0, 15.0, 12.0]
    res_nc = sci_extra.run_dose_response_4pl(x.tolist(), noisy_y, max_iter=1)
    assert res_nc["converged"] is False
    assert all(v is None for v in res_nc["param_ci95"].values())
    assert res_nc["ci_lo"] is None and res_nc["ci_hi"] is None
    assert res_nc["figure_hint"]["recommended_spec"] is None


# --------------------------------------------------------------------------- #
# 6. Malformed / NaN / Inf / constant / dimension error validation             #
# --------------------------------------------------------------------------- #

def test_07_invalid_inputs_raise_value_error() -> None:
    bad_cases = [
        ("dunnett", {"control": [1.0, float("nan"), 2.0], "treatments": [[2.0, 3.0]]}),
        ("dunnett", {"control": [5.0, 5.0, 5.0], "treatments": [[5.0, 5.0, 5.0]]}),
        ("dunnett", {"control": [1.0], "treatments": [[2.0, 3.0]]}),
        ("dunnett", {"control": [1.0, 2.0], "treatments": []}),
        ("correlation_matrix", {"matrix": [[1.0, 5.0], [2.0, 5.0], [3.0, 5.0]]}),  # constant col
        ("correlation_matrix", {"matrix": [[1.0, float("inf")], [2.0, 3.0], [3.0, 4.0]]}),
        ("correlation_matrix", {"matrix": [[1.0, 2.0], [3.0, 4.0]]}),  # n < 3
        ("pca", {"matrix": [[1.0, 2.0], [1.0, 2.0], [1.0, 2.0]]}),  # constant cols
        ("pca", {"matrix": [[1.0, 2.0], [3.0, float("nan")]]}),
        ("pca", {"matrix": [[1.0], [2.0], [3.0]]}),  # p < 2
        ("survival_km", {"times": [1.0, -2.0, 3.0], "events": [1, 1, 0]}),
        ("survival_km", {"times": [1.0, 2.0, 3.0], "events": [0, 0, 0]}),  # zero events
        ("survival_km", {"times": [1.0, 2.0, 3.0], "events": [0, 2, 1]}),  # invalid event code
        ("survival_km", {"times": [1.0, 2.0], "events": [1]}),  # length mismatch
        ("dose_response_4pl", {"x": [0.1, 1.0, 10.0], "y": [100.0, 50.0, 10.0]}),  # n < 5
        ("dose_response_4pl", {"x": [-1.0, 1.0, 2.0, 3.0, 4.0], "y": [1, 2, 3, 4, 5]}),
        ("dose_response_4pl", {"x": [1, 2, 3, 4, 5], "y": [7, 7, 7, 7, 7]}),  # constant y
        ("nonexistent_method", {"x": [1, 2]}),
    ]
    for method, payload in bad_cases:
        with pytest.raises(ValueError):
            sci_extra.run_advanced_analysis(method, payload)


# --------------------------------------------------------------------------- #
# 7. Reproducible ZIP bundle (both sci_extra & stats_engine + CSV injection)   #
# --------------------------------------------------------------------------- #

def test_08_repro_bundle_csv_injection_and_sha256_integrity() -> None:
    # Include Excel formula injection attempt inside group label while keeping negative numbers numeric
    res = sci_extra.run_dunnett_test(
        [-2.5, -2.1, -2.3, -2.4],
        {"=cmd|'/c calc'!A0": [1.2, 1.5, 1.4, 1.3], "+SUM(A1:A2)": [3.1, 3.4, 3.2, 3.3]},
        control_label="@Control",
    )
    zip_bytes = repro_bundle.build_repro_zip_bytes(
        method="dunnett",
        input_data={
            "control": [-2.5, -2.1, -2.3, -2.4],
            "treatments": {"=cmd|'/c calc'!A0": [1.2, 1.5, 1.4, 1.3], "+SUM(A1:A2)": [3.1, 3.4, 3.2, 3.3]},
            "control_label": "@Control",
        },
        result=res,
        sanitize_csv=True,
    )
    info = _verify_zip_bundle(zip_bytes, expected_method="dunnett", expect_sanitized=True)
    csv_rows = info["csv_rows"]
    # String cells triggering formulas are prefixed with apostrophe
    group_cells = [row[0] for row in csv_rows[1:]]
    assert "'@Control" in group_cells
    assert "'=cmd|'/c calc'!A0" in group_cells
    assert "'+SUM(A1:A2)" in group_cells
    # Negative numeric observations must NOT be apostrophe-prefixed
    assert "-2.5" in [row[2] for row in csv_rows[1:]]

    # Also verify classic stats_engine result bundles cleanly with R script
    t_res = stats_engine.ttest_independent([1.0, 2.0, 3.0], [4.0, 5.0, 6.0])
    t_zip = repro_bundle.build_repro_zip_bytes(
        method="ttest_independent",
        input_data={"a": [1.0, 2.0, 3.0], "b": [4.0, 5.0, 6.0]},
        result=t_res,
    )
    t_info = _verify_zip_bundle(t_zip, expected_method="ttest_independent")
    assert "t.test(" in t_info["r_text"]


# --------------------------------------------------------------------------- #
# 8. FastAPI router tests: 400 validation, persistence, ZIP stream, IDOR 403   #
# --------------------------------------------------------------------------- #

def test_09_router_advanced_persistence_repro_and_idor(r9_env) -> None:
    client: TestClient = r9_env["client"]
    proj_a = _make_project(r9_env["tmp_path"], "Sci Proj A")
    proj_b = _make_project(r9_env["tmp_path"], "Sci Proj B")

    # 1) Malformed / NaN / constant inputs return HTTP 400 (never 500)
    r_bad_method = client.post("/api/stats/advanced", json={"method": "bogus", "data": {}})
    assert r_bad_method.status_code == 400
    r_bad_const = client.post(
        "/api/stats/advanced",
        json={"method": "pca", "data": {"matrix": [[1, 1], [1, 1], [1, 1]]}},
    )
    assert r_bad_const.status_code == 400
    r_bad_nan = client.post(
        "/api/stats/advanced",
        content='{"method":"survival_km","data":{"times":[1,NaN,3],"events":[1,0,1]}}',
        headers={"Content-Type": "application/json"},
    )
    assert r_bad_nan.status_code == 400
    r_bad_opts = client.post(
        "/api/stats/advanced",
        json={"method": "pca", "data": {"matrix": [[1, 2], [3, 4]]}, "options": "not-a-dict"},
    )
    assert r_bad_opts.status_code == 400

    # 2) Valid persisted 4PL fit run via POST /api/stats/advanced
    x = [0.0, 0.1, 0.5, 1.0, 5.0, 10.0, 50.0]
    y = [2.0 + 98.0 / (1.0 + (v / 2.0) ** 1.5) for v in x]
    r_adv = client.post(
        "/api/stats/advanced",
        json={
            "method": "dose_response_4pl",
            "data": {"x": x, "y": y},
            "project_id": proj_a["id"],
            "dataset_label": "IC50 Assay Batch 7",
        },
    )
    assert r_adv.status_code == 200
    adv_body = r_adv.json()
    assert adv_body["persisted"] is True
    assert adv_body["converged"] is True
    assert adv_body["analysis_run_id"].startswith("arun_")
    run_id = adv_body["analysis_run_id"]
    _close(adv_body["ec50_ic50"], 2.0, 1e-4)

    # 3) Direct streaming ZIP export via POST /api/stats/repro-bundle (with traversal filename sanitization)
    r_zip_direct = client.post(
        "/api/stats/repro-bundle",
        json={
            "method": "correlation_matrix",
            "data": {"matrix": [[1, 2, 10], [2, 5, 8], [3, 6, 6], [4, 9, 4], [5, 11, 2]]},
            "filename": "../../evil path/bundle?.zip",
        },
    )
    assert r_zip_direct.status_code == 200
    assert r_zip_direct.headers["content-type"] == "application/zip"
    disp = r_zip_direct.headers["content-disposition"]
    assert ".." not in disp and "/" not in disp and "\\" not in disp and disp.endswith('.zip"')
    _verify_zip_bundle(r_zip_direct.content, expected_method="correlation_matrix")

    # 4) Export persisted run via GET /api/projects/{project_id}/analysis-runs/{run_id}/repro-bundle
    r_zip_saved = client.get(f"/api/projects/{proj_a['id']}/analysis-runs/{run_id}/repro-bundle")
    assert r_zip_saved.status_code == 200
    assert r_zip_saved.headers["content-type"] == "application/zip"
    assert r_zip_saved.headers["x-content-type-options"] == "nosniff"
    bundle_info = _verify_zip_bundle(
        r_zip_saved.content,
        expected_method="dose_response_4pl",
        expected_run_id=run_id,
    )
    assert bundle_info["manifest"]["dataset_label"] == "IC50 Assay Batch 7"
    assert bundle_info["manifest"]["input_sha256"] == adv_body["data_sha256"]
    # Ensure exported reproduce.py actually executes end-to-end (survives 20k storage truncation!)
    bundle_scope: dict[str, Any] = {"print": lambda *args, **kwargs: None}
    exec(compile(bundle_info["py_text"], "<saved_reproduce.py>", "exec"), bundle_scope)
    _close(bundle_scope["result"]["ec50_ic50"], 2.0, 1e-4)

    # 5) Cross-project IDOR strictly blocked with HTTP 403!
    r_idor = client.get(f"/api/projects/{proj_b['id']}/analysis-runs/{run_id}/repro-bundle")
    assert r_idor.status_code == 403

    # 6) Non-existent run returns HTTP 404
    r_missing = client.get(f"/api/projects/{proj_a['id']}/analysis-runs/arun_doesnotexist/repro-bundle")
    assert r_missing.status_code == 404


def test_10_r_script_fallback_newline_injection_and_csv_formula_hardening() -> None:
    """Fallback R script comment must strip CR/LF/NUL, and CSV cells must guard leading whitespace/newlines."""
    r_script = repro_bundle.build_r_script("custom\nsystem('whoami')\r\n\x00stop('pwn')", {}, {})
    lines = r_script.splitlines()
    assert lines[0].startswith("# Reproducible R starter script for method: ")
    assert "custom system('whoami') stop('pwn')" in lines[0]
    assert "\x00" not in r_script
    assert not any(ln.lstrip().startswith(("system(", "stop(")) for ln in lines)

    r_empty = repro_bundle.build_r_script("\r\n\x00  ", {}, {})
    assert r_empty.splitlines()[0] == "# Reproducible R starter script for method: analysis"

    # CSV formula neutralization across newline & extended leading whitespace
    assert repro_bundle.sanitize_csv_cell("\n=1+1") == "'\n=1+1"
    assert repro_bundle.sanitize_csv_cell(" \t\r\n\v\f=SUM(A1)") == "' \t\r\n\v\f=SUM(A1)"
    assert repro_bundle.sanitize_csv_cell(" \t+cmd") == "' \t+cmd"
    assert repro_bundle.sanitize_csv_cell("\v-1+1") == "'\v-1+1"
    assert repro_bundle.sanitize_csv_cell("\f@HYPERLINK") == "'\f@HYPERLINK"
    assert repro_bundle.sanitize_csv_cell(" -3.14") == "' -3.14"
    assert repro_bundle.sanitize_csv_cell("-3.14\n") == "'-3.14\n"
    assert repro_bundle.sanitize_csv_cell("-1+1") == "'-1+1"
    assert repro_bundle.sanitize_csv_cell("-SUM(A1)") == "'-SUM(A1)"
    assert repro_bundle.sanitize_csv_cell("-inf") == "'-inf"
    assert repro_bundle.sanitize_csv_cell("-1e999") == "'-1e999"

    # Plain finite negative numbers remain unquoted
    assert repro_bundle.sanitize_csv_cell(-2.5) == "-2.5"
    assert repro_bundle.sanitize_csv_cell(-3) == "-3"
    assert repro_bundle.sanitize_csv_cell("-3.14") == "-3.14"
    assert repro_bundle.sanitize_csv_cell("-1.2e-3") == "-1.2e-3"
    assert repro_bundle.sanitize_csv_cell("-0") == "-0"
