"""Offline end-to-end tests for Round 5 Track 5B:
Universal Data Profiler + Self-Healing Autonomous Replication +
Dual-Algorithm Cross-Verification + Hypothesis Evidence Writeback.
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from app import storage
from app.agents.data_profiler import (
    compute_file_sha256,
    load_clean_table,
    parse_column_header_unit,
    profile_tabular_file,
)
from app.agents.self_healing_repro import (
    classify_execution_error,
    dual_algorithm_verify,
    generate_reproduce_script,
    run_and_verify_repro,
    run_self_healing_repro,
    writeback_repro_to_hypothesis,
)


# ---------------------------------------------------------------------------
# 1. Universal Data Profiler Tests
# ---------------------------------------------------------------------------

def test_profile_gbk_semicolon_comments_and_unit_extraction(tmp_path: Path):
    csv_text = "\n".join(
        [
            "# 催化剂降解动力学实验原始导出",
            "Metadata: Instrument=UV-Vis-2600; Operator=LabA",
            "Time (min);Conc / mg·L-1;2theta [deg];Catalyst",
            "0;50.0;25.3;TiO2",
            "10;38.5;25.4;TiO2",
            "20;29.1;25.3;TiO2",
            "30;21.8;25.5;TiO2",
            "40;16.2;25.4;TiO2",
            "50;12.0;25.3;TiO2",
        ]
    )
    ds = tmp_path / "kinetics_gbk.csv"
    ds.write_bytes(csv_text.encode("gbk"))

    profile = profile_tabular_file(ds)
    assert profile["encoding"] == "gbk"
    assert profile["delimiter"] == ";"
    assert len(profile["comment_lines"]) == 2
    assert profile["n_rows"] == 6
    assert profile["n_cols"] == 4
    assert profile["sha256"] == compute_file_sha256(ds)

    cols = {c["column"]: c for c in profile["columns"]}
    assert cols["Time (min)"]["name"] == "Time"
    assert cols["Time (min)"]["unit"] == "min"
    assert cols["Time (min)"]["type"] == "numeric"
    assert cols["Conc / mg·L-1"]["name"] == "Conc"
    assert cols["Conc / mg·L-1"]["unit"] == "mg·L-1"
    assert cols["2theta [deg]"]["name"] == "2theta"
    assert cols["2theta [deg]"]["unit"] == "deg"
    assert cols["Catalyst"]["type"] == "categorical"

    # Unit helper direct checks
    assert parse_column_header_unit("Time (min)") == {"raw": "Time (min)", "name": "Time", "unit": "min"}
    assert parse_column_header_unit("2theta [deg]") == {"raw": "2theta [deg]", "name": "2theta", "unit": "deg"}
    assert parse_column_header_unit("Conc / mg·L-1") == {"raw": "Conc / mg·L-1", "name": "Conc", "unit": "mg·L-1"}

    rec_types = {r["task_type"] for r in profile["recommended_analyses"]}
    assert "kinetics_decay" in rec_types
    assert "correlation_regression" in rec_types


def test_profile_dirty_values_iqr_outliers_warnings_and_sha256(tmp_path: Path):
    rows = [
        "sample_id,Yield (%),Notes,EmptyCol",
        "S01,71.2,batchA,",
        "S02,72.5,batchA,",
        "S03,70.8,batchA,",
        "S04,73.1,batchA,",
        "S05,71.9,batchA,",
        "S06,N/D,batchB,",
        "S07,<LOD,batchB,",
        "S08,NA,batchB,",
        "S09,Inf,batchB,",
        "S10,210.5,batchB,",  # extreme IQR outlier at row index 9
        "S01,71.2,batchA,",   # exact duplicate of row 0 at row index 10
    ]
    ds = tmp_path / "dirty_yield.csv"
    ds.write_text("\n".join(rows), encoding="utf-8-sig")

    p1 = profile_tabular_file(ds)
    p2 = profile_tabular_file(ds)
    assert p1["encoding"] == "utf-8-sig"
    assert p1["sha256"] == p2["sha256"] == compute_file_sha256(ds)

    cols = {c["column"]: c for c in p1["columns"]}
    assert cols["sample_id"]["type"] in {"id_like", "categorical"}
    yield_col = cols["Yield (%)"]
    assert yield_col["type"] == "numeric"
    assert yield_col["dirty_value_count"] == 4
    assert "N/D" in yield_col["dirty_values"]
    assert "<LOD" in yield_col["dirty_values"]
    assert yield_col["inf_count"] == 1
    assert 9 in yield_col["outlier_indices"]
    assert p1["duplicate_row_count"] == 1
    assert 10 in p1["duplicate_row_indices"]

    warn_codes = {w["code"] for w in p1["quality_warnings"]}
    assert {"empty_column", "dirty_numeric_values", "non_finite_values", "iqr_outliers", "duplicate_rows"}.issubset(
        warn_codes
    )

    # Modifying a single byte changes the SHA-256 fingerprint
    ds.write_text("\n".join(rows) + "\n", encoding="utf-8-sig")
    p3 = profile_tabular_file(ds)
    assert p3["sha256"] != p1["sha256"]


def test_profile_whitespace_delimiter_and_task_recommendations(tmp_path: Path):
    ws_text = "\n".join(
        [
            "# Whitespace-delimited ML evaluation table",
            "id group y_true y_pred feat1 feat2 feat3",
            "ID01 ctrl 0 0 1.1 2.2 0.5",
            "ID02 ctrl 0 0 1.3 2.0 0.7",
            "ID03 ctrl 1 1 2.5 3.1 1.2",
            "ID04 ctrl 1 0 2.2 2.9 1.1",
            "ID05 treat 0 0 1.0 2.1 0.4",
            "ID06 treat 1 1 3.0 3.8 1.9",
            "ID07 treat 1 1 3.2 4.0 2.1",
            "ID08 treat 0 1 1.5 2.4 0.8",
            "ID09 treat 1 1 2.9 3.6 1.7",
            "ID10 ctrl 0 0 1.2 2.3 0.6",
        ]
    )
    ds = tmp_path / "ml_eval.txt"
    ds.write_text(ws_text, encoding="utf-8")

    table = load_clean_table(ds)
    assert table["delimiter"] == "whitespace"
    assert table["n_rows"] == 10

    profile = profile_tabular_file(ds)
    cols = {c["column"]: c for c in profile["columns"]}
    assert cols["id"]["type"] == "id_like"
    assert cols["group"]["type"] == "categorical"
    assert cols["feat1"]["type"] == "numeric"

    rec_types = {r["task_type"] for r in profile["recommended_analyses"]}
    assert "classification_metrics" in rec_types
    assert "group_comparison" in rec_types
    assert "pca_summary" in rec_types


# ---------------------------------------------------------------------------
# 2. Standalone Script Generation & First-Pass Execution
# ---------------------------------------------------------------------------

def test_generate_and_run_clean_custom_csv_first_pass_and_standalone(tmp_path: Path):
    ds = tmp_path / "catalysis_clean.csv"
    ds.write_text(
        "\n".join(
            [
                "Temp (K),Rate (mol/s)",
                "300,1.2",
                "320,1.6",
                "340,2.0",
                "360,2.4",
                "380,2.8",
            ]
        ),
        encoding="utf-8",
    )
    work = tmp_path / "repro_run"
    spec = {"task_type": "linear_regression", "x_col": "Temp (K)", "y_col": "Rate (mol/s)"}

    report = run_self_healing_repro(ds, spec, work_dir=work)
    assert report["status"] == "passed"
    assert report["passed"] is True
    assert report["repair_attempts"] == 0
    assert report["repair_log"] == []
    assert abs(report["metrics"]["slope"] - 0.02) < 1e-12
    assert abs(report["metrics"]["intercept"] - (-4.8)) < 1e-12
    assert abs(report["metrics"]["r2"] - 1.0) < 1e-12

    # Generated reproduce.py must be independently executable on the CLI
    script_path = Path(report["script_path"])
    assert script_path.is_file()
    alt_out = tmp_path / "standalone_out.json"
    proc = subprocess.run(
        [sys.executable, str(script_path), str(ds), str(alt_out)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.returncode == 0
    standalone_payload = json.loads(alt_out.read_text(encoding="utf-8"))
    assert abs(standalone_payload["metrics"]["slope"] - report["metrics"]["slope"]) < 1e-12
    assert standalone_payload["dataset_sha256"] == compute_file_sha256(ds)


# ---------------------------------------------------------------------------
# 3. Self-Healing Autonomous Repair Real-Execution Tests
# ---------------------------------------------------------------------------

def test_self_healing_column_name_mismatch_single_round(tmp_path: Path):
    ds = tmp_path / "catalyst_headers.csv"
    ds.write_text(
        "\n".join(
            [
                "Time (min),Conc / mg·L-1",
                "0,100.0",
                "10,80.0",
                "20,60.0",
                "30,40.0",
                "40,20.0",
            ]
        ),
        encoding="utf-8",
    )
    # Wrong casing & missing unit suffixes intentionally passed
    spec = {"task_type": "linear_regression", "x_col": "time", "y_col": "conc"}
    report = run_self_healing_repro(ds, spec, max_repairs=3)

    assert report["status"] == "repaired_and_passed"
    assert report["passed"] is True
    assert report["repair_attempts"] == 1
    assert len(report["repair_log"]) == 1

    entry = report["repair_log"][0]
    assert entry["attempt"] == 1
    assert entry["error_class"] == "column_name_mismatch"
    assert entry["root_cause"]
    assert entry["patch_summary"]
    assert "Time (min)" in entry["code_diff"]
    assert "Conc / mg·L-1" in entry["code_diff"]
    assert entry["returncode"] != 0
    assert entry["duration_ms"] >= 0

    assert abs(report["metrics"]["slope"] - (-2.0)) < 1e-12
    assert abs(report["metrics"]["intercept"] - 100.0) < 1e-12


def test_self_healing_dirty_numeric_nd_reports_dropped_rows(tmp_path: Path):
    ds = tmp_path / "dirty_kinetics.csv"
    ds.write_text(
        "\n".join(
            [
                "Dose (mg),Response (a.u.)",
                "1,3.0",
                "2,5.0",
                "3,N/D",
                "4,9.0",
                "5,<LOD",
                "6,13.0",
            ]
        ),
        encoding="utf-8",
    )
    spec = {"task_type": "linear_regression", "x_col": "Dose (mg)", "y_col": "Response (a.u.)"}
    report = run_self_healing_repro(ds, spec, max_repairs=3)

    assert report["status"] == "repaired_and_passed"
    assert report["repair_attempts"] == 1
    assert report["repair_log"][0]["error_class"] == "nan_inf_or_dirty_numeric"
    assert "STRICT_NUMERIC = False" in report["repair_log"][0]["code_diff"]

    # Honest dropped row accounting: rows 2 ("N/D") and 4 ("<LOD") filtered, 4 clean rows kept
    res = report["results"]
    assert res["n_rows_total"] == 6
    assert res["n_rows_used"] == 4
    assert res["dropped_rows"] == 2
    assert res["dropped_row_indices"] == [2, 4]
    # Exact y = 2x + 1 on clean rows (1,3), (2,5), (4,9), (6,13)
    assert abs(report["metrics"]["slope"] - 2.0) < 1e-12
    assert abs(report["metrics"]["intercept"] - 1.0) < 1e-12


def test_self_healing_missing_scipy_package_falls_back_to_numpy(tmp_path: Path):
    ds = tmp_path / "bio_cohort.csv"
    ds.write_text(
        "\n".join(
            [
                "biomarker,score",
                "1.0,2.1",
                "2.0,3.9",
                "3.0,6.2",
                "4.0,7.8",
                "5.0,10.1",
                "6.0,11.9",
            ]
        ),
        encoding="utf-8",
    )
    custom_script = """
import csv, json, sys
from pathlib import Path
from scipy import stats

ds_path = Path(sys.argv[1])
out_path = Path(sys.argv[2])
xs, ys = [], []
with ds_path.open("r", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        xs.append(float(row["biomarker"]))
        ys.append(float(row["score"]))

pr = stats.pearsonr(xs, ys)
sr = stats.spearmanr(xs, ys)
lr = stats.linregress(xs, ys)
payload = {
    "task_type": "custom_script",
    "metrics": {
        "pearson_r": float(pr.statistic),
        "spearman_rho": float(sr.statistic),
        "slope": float(lr.slope),
        "intercept": float(lr.intercept),
    },
}
out_path.write_text(json.dumps(payload), encoding="utf-8")
"""
    report = run_self_healing_repro(
        ds,
        {"task_type": "custom_script", "script": custom_script},
        max_repairs=3,
        allow_custom_script=True,
    )
    assert report["status"] == "repaired_and_passed"
    assert report["repair_attempts"] == 1
    assert report["repair_log"][0]["error_class"] == "missing_optional_package"
    assert "scipy" in report["repair_log"][0]["root_cause"]
    assert "Self-Healing Compatibility Shim" in report["repair_log"][0]["code_diff"]

    # Cross-check against direct numpy ground truth
    xs = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    ys = np.array([2.1, 3.9, 6.2, 7.8, 10.1, 11.9])
    expected_r = float(np.corrcoef(xs, ys)[0, 1])
    expected_slope, expected_intercept = np.polyfit(xs, ys, 1)
    assert abs(report["metrics"]["pearson_r"] - expected_r) < 1e-12
    assert abs(report["metrics"]["spearman_rho"] - 1.0) < 1e-12
    assert abs(report["metrics"]["slope"] - expected_slope) < 1e-12
    assert abs(report["metrics"]["intercept"] - expected_intercept) < 1e-12


def test_self_healing_encoding_delimiter_error_custom_script(tmp_path: Path):
    ds = tmp_path / "gbk_semi.csv"
    ds.write_bytes(
        "# 中文仪器表头\nx;y\n1;10\n2;20\n3;30\n".encode("gbk")
    )
    naive_script = """
import csv, json, sys
from pathlib import Path
ds_path = Path(sys.argv[1])
out_path = Path(sys.argv[2])
with open(ds_path, 'r', encoding='utf-8') as f:
    rows = list(csv.DictReader(f))
mean_y = sum(float(r['y']) for r in rows) / len(rows)
out_path.write_text(json.dumps({"metrics": {"mean_y": mean_y}}), encoding="utf-8")
"""
    report = run_self_healing_repro(
        ds,
        {"task_type": "custom_script", "script": naive_script},
        max_repairs=3,
        allow_custom_script=True,
    )
    assert report["status"] == "repaired_and_passed"
    assert report["repair_attempts"] >= 1
    assert report["repair_log"][0]["error_class"] == "encoding_delimiter_error"
    assert abs(report["metrics"]["mean_y"] - 20.0) < 1e-12


# ---------------------------------------------------------------------------
# 4. Honest Failure Boundary Tests
# ---------------------------------------------------------------------------

def test_honest_failure_infinite_loop_timeout(tmp_path: Path):
    ds = tmp_path / "dummy.csv"
    ds.write_text("x,y\n1,2\n2,4\n", encoding="utf-8")
    loop_script = "while True:\n    pass\n"

    report = run_self_healing_repro(
        ds,
        {"task_type": "custom_script", "script": loop_script},
        max_repairs=2,
        timeout_sec=1.0,
        allow_custom_script=True,
    )
    assert report["status"] == "failed"
    assert report["passed"] is False
    assert report["results"] is None
    assert report["metrics"] == {}
    assert report["diagnostics"]["error_class"] == "timeout_error"
    assert len(report["repair_log"]) == 1
    assert report["repair_log"][0]["error_class"] == "timeout_error"


def test_honest_failure_max_repairs_exhausted(tmp_path: Path):
    ds = tmp_path / "dummy2.csv"
    ds.write_text("x,y\n1,2\n2,4\n", encoding="utf-8")
    broken_script = "raise RuntimeError('fatal unrecoverable failure 0')\n"
    counter = {"n": 0}

    def bad_llm_repair(script: str, classification: dict, profile: dict) -> str:
        counter["n"] += 1
        return f"raise RuntimeError('fatal unrecoverable failure {counter['n']}')\n"

    report = run_self_healing_repro(
        ds,
        {"task_type": "custom_script", "script": broken_script},
        max_repairs=2,
        timeout_sec=5.0,
        llm_repair_fn=bad_llm_repair,
        allow_custom_script=True,
    )
    assert report["status"] == "failed"
    assert report["passed"] is False
    assert report["stop_reason"] == "max_repairs_exceeded"
    assert report["repair_attempts"] == 2
    assert len(report["repair_log"]) == 3  # 2 attempted patches + final budget-exhausted log
    assert report["results"] is None


def test_honest_failure_zero_variance_singular(tmp_path: Path):
    ds = tmp_path / "constant_x.csv"
    ds.write_text("x,y\n5.0,1.0\n5.0,2.0\n5.0,3.0\n5.0,4.0\n", encoding="utf-8")
    report = run_self_healing_repro(
        ds,
        {"task_type": "linear_regression", "x_col": "x", "y_col": "y"},
        max_repairs=2,
    )
    assert report["status"] == "failed"
    assert report["passed"] is False
    assert report["diagnostics"]["error_class"] == "zero_division_or_singular"
    assert report["results"] is None


def test_classify_execution_error_covers_all_seven_classes():
    prof = {"column_names": ["Time (min)", "Conc (mg/L)"], "encoding": "gbk", "delimiter": ";"}
    assert classify_execution_error("TimeoutExpired", "", -9, prof)["error_class"] == "timeout_error"
    assert classify_execution_error("ModuleNotFoundError: No module named 'scipy.stats'", "", 1, prof)["error_class"] == "missing_optional_package"
    assert classify_execution_error("UnicodeDecodeError: 'utf-8' codec can't decode", "", 1, prof)["error_class"] == "encoding_delimiter_error"
    c_mis = classify_execution_error("KeyError: 'time'", "", 1, prof)
    assert c_mis["error_class"] == "column_name_mismatch"
    assert c_mis["details"]["matched_column"] == "Time (min)"
    assert classify_execution_error("ValueError: could not convert string to float: 'N/D'", "", 1, prof)["error_class"] == "nan_inf_or_dirty_numeric"
    assert classify_execution_error("ZeroDivisionError: float division by zero", "", 1, prof)["error_class"] == "zero_division_or_singular"
    assert classify_execution_error("SyntaxError: invalid syntax", "", 1, prof)["error_class"] == "syntax_or_runtime_error"


# ---------------------------------------------------------------------------
# 5. Dual-Algorithm Cross-Verification Tests (All Core Families)
# ---------------------------------------------------------------------------

def test_dual_verify_summary_stats_and_group_diff(tmp_path: Path):
    ds = tmp_path / "groups.csv"
    ds.write_text(
        "\n".join(
            [
                "group,activity,selectivity",
                "ctrl,10.2,80.1",
                "ctrl,11.5,81.4",
                "ctrl,9.8,79.5",
                "ctrl,10.9,80.8",
                "doped,18.4,91.2",
                "doped,19.1,92.5",
                "doped,17.9,90.8",
                "doped,18.8,91.9",
            ]
        ),
        encoding="utf-8",
    )

    spec_sum = {"task_type": "summary_stats", "columns": ["activity", "selectivity"]}
    rep_sum = run_and_verify_repro(ds, spec_sum)
    assert rep_sum["status"] == "passed"
    dv_sum = rep_sum["dual_verification"]
    assert dv_sum["verdict"] == "verified_match"
    assert dv_sum["max_abs_diff"] < 1e-9
    assert dv_sum["dataset_sha256"] == compute_file_sha256(ds)
    assert dv_sum["secondary_algorithm"] == "welford_online_and_pure_quantiles"

    spec_grp = {"task_type": "group_diff", "group_col": "group", "value_col": "activity"}
    rep_grp = run_and_verify_repro(ds, spec_grp)
    assert rep_grp["status"] == "passed"
    dv_grp = rep_grp["dual_verification"]
    assert dv_grp["verdict"] == "verified_match"
    assert dv_grp["max_abs_diff"] < 1e-9
    assert any(item["metric"] == "welch_t" for item in dv_grp["metrics_comparison"])
    assert any(item["metric"] == "anova_f" for item in dv_grp["metrics_comparison"])


def test_dual_verify_linear_regression_and_correlation_with_ties(tmp_path: Path):
    # Include tied values in both x and y to rigorously exercise Spearman tie-averaging
    ds = tmp_path / "corr_reg.csv"
    ds.write_text(
        "\n".join(
            [
                "x,y",
                "1.0,2.5",
                "2.0,4.1",
                "2.0,4.3",
                "3.5,7.0",
                "4.0,7.0",
                "5.0,10.2",
                "6.0,12.1",
                "6.0,12.5",
                "8.0,16.4",
            ]
        ),
        encoding="utf-8",
    )

    rep_lr = run_and_verify_repro(ds, {"task_type": "linear_regression", "x_col": "x", "y_col": "y"})
    assert rep_lr["status"] == "passed"
    dv_lr = rep_lr["dual_verification"]
    assert dv_lr["verdict"] == "verified_match"
    assert dv_lr["primary_algorithm"] == "centered_analytical_ols"
    assert dv_lr["secondary_algorithm"] == "numpy_linalg_lstsq_svd"
    assert dv_lr["max_abs_diff"] < 1e-9
    assert dv_lr["max_rel_diff"] < 1e-9

    rep_corr = run_and_verify_repro(ds, {"task_type": "correlation", "x_col": "x", "y_col": "y"})
    assert rep_corr["status"] == "passed"
    dv_corr = rep_corr["dual_verification"]
    assert dv_corr["verdict"] == "verified_match"
    assert dv_corr["max_abs_diff"] < 1e-9
    checked_names = {c["metric"] for c in dv_corr["metrics_comparison"]}
    assert checked_names == {"pearson_r", "spearman_rho"}


def test_dual_verify_classification_and_regression_eval(tmp_path: Path):
    cls_ds = tmp_path / "cls.csv"
    cls_ds.write_text(
        "\n".join(
            [
                "y_true,y_pred",
                "cat,cat",
                "cat,dog",
                "dog,dog",
                "dog,dog",
                "bird,bird",
                "bird,cat",
                "cat,cat",
                "bird,bird",
                "dog,bird",
            ]
        ),
        encoding="utf-8",
    )
    rep_cls = run_and_verify_repro(
        cls_ds, {"task_type": "classification_eval", "y_true_col": "y_true", "y_pred_col": "y_pred"}
    )
    assert rep_cls["status"] == "passed"
    dv_cls = rep_cls["dual_verification"]
    assert dv_cls["verdict"] == "verified_match"
    assert dv_cls["max_abs_diff"] < 1e-9
    assert {c["metric"] for c in dv_cls["metrics_comparison"]} == {"accuracy", "macro_f1"}

    reg_ds = tmp_path / "reg.csv"
    reg_ds.write_text(
        "\n".join(
            [
                "observed,predicted",
                "10.0,10.4",
                "12.5,11.9",
                "15.2,15.0",
                "18.8,19.3",
                "22.1,21.5",
                "25.0,25.6",
            ]
        ),
        encoding="utf-8",
    )
    rep_reg = run_and_verify_repro(
        reg_ds, {"task_type": "regression_eval", "y_true_col": "observed", "y_pred_col": "predicted"}
    )
    assert rep_reg["status"] == "passed"
    dv_reg = rep_reg["dual_verification"]
    assert dv_reg["verdict"] == "verified_match"
    assert dv_reg["max_abs_diff"] < 1e-9
    assert {c["metric"] for c in dv_reg["metrics_comparison"]} == {"rmse", "mae", "mse", "r2"}


def test_dual_verify_pca_variance_eigh_vs_svd(tmp_path: Path):
    rng = np.random.default_rng(42)
    z1 = rng.normal(0.0, 3.0, size=30)
    z2 = rng.normal(0.0, 1.0, size=30)
    f1 = z1 + rng.normal(0.0, 0.2, size=30)
    f2 = 0.8 * z1 + z2 + rng.normal(0.0, 0.2, size=30)
    f3 = -0.5 * z1 + 0.6 * z2 + rng.normal(0.0, 0.3, size=30)
    f4 = rng.normal(0.0, 0.4, size=30)

    lines = ["f1,f2,f3,f4"]
    for row in zip(f1, f2, f3, f4):
        lines.append(",".join(f"{v:.8f}" for v in row))
    ds = tmp_path / "pca_data.csv"
    ds.write_text("\n".join(lines), encoding="utf-8")

    for standardize in (False, True):
        spec = {"task_type": "pca_variance", "columns": ["f1", "f2", "f3", "f4"], "standardize": standardize}
        rep = run_and_verify_repro(ds, spec)
        assert rep["status"] == "passed"
        dv = rep["dual_verification"]
        assert dv["verdict"] == "verified_match"
        assert dv["primary_algorithm"] == "covariance_matrix_eigh"
        assert dv["secondary_algorithm"] == "centered_matrix_svd"
        assert dv["max_abs_diff"] < 1e-9
        assert abs(sum(rep["results"]["details"]["explained_variance_ratio"]) - 1.0) < 1e-12


def test_dual_verify_detects_injected_mismatch_and_sha_tamper(tmp_path: Path):
    ds = tmp_path / "reg_tamper.csv"
    ds.write_text("x,y\n1,2\n2,4.1\n3,5.9\n4,8.2\n5,9.8\n", encoding="utf-8")
    spec = {"task_type": "linear_regression", "x_col": "x", "y_col": "y"}
    rep = run_self_healing_repro(ds, spec)

    # 1. Inject significant bias into primary results -> mismatch
    tampered = copy.deepcopy(rep)
    tampered["results"]["metrics"]["slope"] += 0.15
    dv_mis = dual_algorithm_verify(ds, spec, tampered)
    assert dv_mis["verdict"] == "mismatch"
    slope_row = next(c for c in dv_mis["metrics_comparison"] if c["metric"] == "slope")
    assert slope_row["status"] == "mismatch"
    assert abs(slope_row["abs_diff"] - 0.15) < 1e-9

    # 2. Inject subtle numerical drift -> minor_drift
    drifted = copy.deepcopy(rep)
    drifted["results"]["metrics"]["slope"] += 5e-6
    dv_drift = dual_algorithm_verify(ds, spec, drifted)
    assert dv_drift["verdict"] == "minor_drift"

    # 3. Tamper dataset_sha256 -> mismatch
    sha_tampered = copy.deepcopy(rep)
    sha_tampered["results"]["dataset_sha256"] = "0" * 64
    dv_sha = dual_algorithm_verify(ds, spec, sha_tampered)
    assert dv_sha["sha256_matched"] is False
    assert dv_sha["verdict"] == "mismatch"


# ---------------------------------------------------------------------------
# 6. End-to-End Hypothesis Evidence Writeback Closure (Real SQLite storage.py)
# ---------------------------------------------------------------------------

def test_writeback_hypothesis_validated_and_falsified_sqlite(tmp_path: Path):
    proj = storage.create_project("R5 Self-Healing Catalysis")
    pid = proj["id"]
    hyp = storage.create_research_hypothesis(
        pid,
        title="线性升温加速催化速率",
        hypothesis_statement="反应速率与温度呈强线性正相关 (R^2 >= 0.95 且 slope >= 0.015)。",
    )

    ds = tmp_path / "temp_rate.csv"
    ds.write_text("Temp (K),Rate\n300,1.2\n320,1.6\n340,2.0\n360,2.4\n380,2.8\n", encoding="utf-8")
    spec = {"task_type": "linear_regression", "x_col": "Temp (K)", "y_col": "Rate"}
    report = run_and_verify_repro(ds, spec)
    assert report["dual_verification"]["verdict"] == "verified_match"

    # Case 1: Passing quantitative threshold -> validated
    wb_pass = writeback_repro_to_hypothesis(
        pid,
        hyp["id"],
        report,
        threshold_rule={"rules": [{"metric": "r2", "op": ">=", "target": 0.95}, {"metric": "slope", "op": ">=", "target": 0.015}]},
    )
    assert wb_pass["ok"] is True
    assert wb_pass["verdict"] == "validated"
    assert wb_pass["forced_downgrade"] is False

    saved1 = storage.get_research_hypothesis(pid, hyp["id"])
    assert saved1 is not None
    assert saved1["status"] == "validated"
    assert saved1["falsification_test"]["latest_verdict"] == "validated"
    assert len(saved1["review_history"]) == 1
    rec1 = saved1["review_history"][0]
    assert rec1["kind"] == "empirical_evidence"
    assert rec1["verdict"] == "validated"
    assert rec1["dataset_sha256"] == compute_file_sha256(ds)
    assert rec1["dual_verify_verdict"] == "verified_match"
    assert rec1["repair_attempts"] == 0
    assert abs(rec1["metrics"]["slope"] - 0.02) < 1e-12

    # Case 2: Unmet quantitative threshold -> falsified
    wb_fail = writeback_repro_to_hypothesis(
        pid,
        hyp["id"],
        report,
        threshold_rule={"metric": "slope", "op": ">=", "target": 0.10},
    )
    assert wb_fail["verdict"] == "falsified"
    saved2 = storage.get_research_hypothesis(pid, hyp["id"])
    assert saved2 is not None
    assert saved2["status"] == "falsified"
    assert saved2["falsification_test"]["latest_verdict"] == "falsified"
    assert len(saved2["review_history"]) == 2
    assert saved2["review_history"][1]["kind"] == "empirical_evidence"
    assert saved2["review_history"][1]["verdict"] == "falsified"
    assert saved2["falsification_test"]["evidence_records"] == saved2["review_history"]


def test_writeback_forbids_validated_on_dual_mismatch_or_failed_repro(tmp_path: Path):
    proj = storage.create_project("R5 Safety Gate")
    pid = proj["id"]
    hyp_a = storage.create_research_hypothesis(pid, hypothesis_statement="假说A：双算法不一致保护测试")
    hyp_b = storage.create_research_hypothesis(pid, hypothesis_statement="假说B：复现失败保护测试")

    ds = tmp_path / "safety_gate.csv"
    ds.write_text("x,y\n1,2\n2,4\n3,6\n4,8\n", encoding="utf-8")
    spec = {"task_type": "linear_regression", "x_col": "x", "y_col": "y"}
    report = run_and_verify_repro(ds, spec)

    # Inject dual-algorithm mismatch while keeping primary r2=1.0 (which would otherwise pass threshold!)
    mismatch_report = copy.deepcopy(report)
    mismatch_report["dual_verification"]["verdict"] = "mismatch"
    wb_a = writeback_repro_to_hypothesis(
        pid,
        hyp_a["id"],
        mismatch_report,
        threshold_rule={"metric": "r2", "op": ">=", "target": 0.90},
    )
    assert wb_a["verdict"] == "inconclusive"
    assert wb_a["forced_downgrade"] is True
    assert any("mismatch" in w.lower() for w in wb_a["warnings"])
    saved_a = storage.get_research_hypothesis(pid, hyp_a["id"])
    assert saved_a is not None
    assert saved_a["status"] == "inconclusive"
    assert saved_a["review_history"][-1]["kind"] == "empirical_evidence"
    assert saved_a["review_history"][-1]["dual_verify_verdict"] == "mismatch"

    # Failed reproduction report -> strictly inconclusive, never validated
    failed_report = run_self_healing_repro(
        ds,
        {"task_type": "custom_script", "script": "raise RuntimeError('boom')"},
        max_repairs=1,
        allow_custom_script=True,
    )
    wb_b = writeback_repro_to_hypothesis(
        pid,
        hyp_b["id"],
        failed_report,
        threshold_rule={"metric": "r2", "op": ">=", "target": 0.0},
    )
    assert wb_b["verdict"] == "inconclusive"
    assert wb_b["forced_downgrade"] is True
    assert any("failed" in w.lower() for w in wb_b["warnings"])
    saved_b = storage.get_research_hypothesis(pid, hyp_b["id"])
    assert saved_b is not None
    assert saved_b["status"] == "inconclusive"
    assert saved_b["review_history"][-1]["kind"] == "empirical_evidence"
    assert saved_b["review_history"][-1]["repro_status"] == "failed"
