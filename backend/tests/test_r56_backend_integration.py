"""Round 5 + Round 6 end-to-end offline backend integration tests.

Validates full-app FastAPI wiring across:
- /api/meta R5+R6 capability advertisement
- R6 commercial routers (onboarding demo seeding, portable .probelab.zip archive,
  redacted diagnostics bundle, offline version check, offline Ed25519 licensing)
- R5 scientific REST endpoints (/api/stats/*, /api/figures/*, /api/repro/*,
  /api/papers/{paper_id}/audit-citations)
- Next-gen research Agent ToolExecutor tools + pre-truncation human summaries
- Layout-aware fulltext.extract() integration with pdf_struct and safe fallback
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import config, storage
from app.agents import fulltext, pdf_struct, runtime
from app.agents.tools import ToolExecutor, tool_definitions
from app.main import app


def _make_two_column_pdf_with_hf() -> bytes:
    """Create a 3-page two-column PDF with repeated running header and footer."""

    def _esc(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    def _line(x: float, y: float, size: float, text: str) -> str:
        return f"BT /F1 {size:.1f} Tf {x:.1f} {y:.1f} Td ({_esc(text)}) Tj ET\n"

    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    }
    page_ids: list[int] = []
    next_id = 4

    for page_num in range(1, 4):
        lines = [
            _line(180, 765, 9, "Journal of Catalysis Demo Running Header"),
            _line(290, 28, 9, f"{page_num}"),
            # Deliberately interleave left and right columns in PDF stream order (narrow enough to keep a clean central gutter)
            _line(45, 680, 10, f"P{page_num} LEFT_COL_ALPHA_1 kinetics."),
            _line(335, 680, 10, f"P{page_num} RIGHT_COL_OMEGA_1 Raman."),
            _line(45, 650, 10, f"P{page_num} LEFT_COL_ALPHA_2 Arrhenius."),
            _line(335, 650, 10, f"P{page_num} RIGHT_COL_OMEGA_2 singlet."),
            _line(45, 620, 10, f"P{page_num} LEFT_COL_ALPHA_3 decay."),
            _line(335, 620, 10, f"P{page_num} RIGHT_COL_OMEGA_3 salinity."),
        ]
        stream = "".join(lines).encode("latin-1")
        pid = next_id
        cid = next_id + 1
        next_id += 2
        page_ids.append(pid)
        objects[pid] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>"
        ).encode("ascii")
        objects[cid] = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream"

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    body = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for oid in range(1, next_id):
        offsets.append(len(body))
        body.extend(f"{oid} 0 obj\n".encode("ascii"))
        body.extend(objects[oid])
        body.extend(b"\nendobj\n")
    xref_off = len(body)
    body.extend(f"xref\n0 {next_id}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        body.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    body.extend(
        f"trailer\n<< /Size {next_id} /Root 1 0 R >>\nstartxref\n{xref_off}\n%%EOF\n".encode("ascii")
    )
    return bytes(body)


def _sample_scatter_spec() -> dict[str, Any]:
    return {
        "figure_type": "scatter_fit",
        "preset": "nature_single",
        "palette": "okabe_ito",
        "title": "Fe-SAC Kinetics",
        "x_label": "Time (min)",
        "y_label": "TOC Removal (%)",
        "data": {
            "x": [0, 5, 10, 20, 30, 60],
            "y": [0.0, 27.8, 48.6, 72.9, 81.5, 88.4],
            "fit_x": [0, 10, 20, 30, 45, 60],
            "fit_y": [0.5, 48.1, 72.0, 81.8, 86.2, 88.5],
            "r2": 0.998,
            "rmse": 0.65,
        },
    }


def test_01_api_meta_exposes_all_r56_capabilities() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/meta")
        assert resp.status_code == 200
        caps = resp.json()["capabilities"]
        for flag in (
            "literature_library",
            "hypothesis_engine",
            "precedent_check",
            "stats_engine",
            "pub_figure",
            "self_healing_repro",
            "claim_entailment",
            "commercial_onboarding",
            "project_archive",
            "offline_licensing",
        ):
            assert caps.get(flag) is True, f"Missing capability flag: {flag}"


def test_02_onboarding_seed_demo_to_repro_and_hypothesis_writeback() -> None:
    with TestClient(app) as client:
        st_before = client.get("/api/onboarding/status")
        assert st_before.status_code == 200
        assert st_before.json()["has_demo_project"] is False

        seed = client.post("/api/onboarding/seed-demo")
        assert seed.status_code == 200
        seed_body = seed.json()
        assert seed_body["ok"] is True
        assert seed_body["created"] is True
        pid = seed_body["project_id"]
        assert seed_body["counts"]["data_files"] >= 1

        # 1. Profile seeded fe_sac_pms_kinetics.csv via JSON route
        prof_resp = client.post(
            "/api/repro/profile-csv",
            json={"project_id": pid, "file_path": "data/fe_sac_pms_kinetics.csv"},
        )
        assert prof_resp.status_code == 200
        prof = prof_resp.json()
        assert prof["n_rows"] == 24
        assert prof["n_cols"] == 10
        assert "Temp (K)" in prof["column_names"]
        assert len(prof["sha256"]) == 64

        # 2. Self-healing replication + dual-algorithm verification on real demo CSV
        repro_resp = client.post(
            "/api/repro/self-healing-run",
            json={
                "project_id": pid,
                "file_path": "data/fe_sac_pms_kinetics.csv",
                "task_spec": {
                    "task_type": "correlation",
                    "x_col": "Temp (K)",
                    "y_col": "k_obs (min^-1)",
                },
                "max_repairs": 3,
            },
        )
        assert repro_resp.status_code == 200
        repro = repro_resp.json()
        assert repro["passed"] is True
        assert repro["status"] in {"passed", "repaired_and_passed"}
        assert repro["dual_verify"] is not None
        assert repro["dual_verify"]["verdict"] == "verified_match"
        assert repro["dual_verify"]["sha256_matched"] is True
        assert isinstance(repro["reproduce_script"], str) and len(repro["reproduce_script"]) > 50
        assert repro["profile"]["n_rows"] == 24
        assert repro["metrics"]["pearson_r"] > 0.9

        # 3. Writeback to seeded draft hypothesis card
        hyps = storage.list_research_hypotheses(pid)
        draft_hyp = next(h for h in hyps if h["status"] == "draft")
        wb_resp = client.post(
            "/api/repro/writeback-hypothesis",
            json={
                "project_id": pid,
                "hypothesis_id": draft_hyp["id"],
                "repro_report": repro,
                "threshold_rule": {"metric": "pearson_r", "op": ">=", "target": 0.9},
            },
        )
        assert wb_resp.status_code == 200
        wb = wb_resp.json()
        assert wb["ok"] is True
        assert wb["verdict"] == "validated"
        assert wb["forced_downgrade"] is False
        persisted = storage.get_research_hypothesis(pid, draft_hyp["id"])
        assert persisted is not None
        assert persisted["status"] == "validated"
        assert len(persisted["review_history"]) >= 1


def test_03_repro_multipart_upload_self_healing_and_path_traversal_block() -> None:
    dirty_csv = (
        "# Synthetic instrument export with dirty cells\n"
        "temp,rate\n"
        "288,0.094\n"
        "298,0.142\n"
        "308,N/A\n"
        "318,0.289\n"
        "328,0.394\n"
    ).encode("utf-8")

    with TestClient(app) as client:
        prof = client.post(
            "/api/repro/profile-csv",
            files={"file": ("dirty_kinetics.csv", dirty_csv, "text/csv")},
        )
        assert prof.status_code == 200
        prof_data = prof.json()
        assert prof_data["file_name"] == "dirty_kinetics.csv"
        assert prof_data["n_rows"] == 5

        run = client.post(
            "/api/repro/self-healing-run",
            files={"file": ("dirty_kinetics.csv", dirty_csv, "text/csv")},
            data={
                "task_spec": json.dumps(
                    {
                        "task_type": "linear_regression",
                        "x_col": "temp",
                        "y_col": "rate",
                        "strict_numeric": True,
                    }
                ),
                "max_repairs": "3",
            },
        )
        assert run.status_code == 200
        run_data = run.json()
        assert run_data["passed"] is True
        assert run_data["dual_verify"]["verdict"] == "verified_match"
        assert run_data["reproduce_script"]

        proj = storage.create_project("Security Guard Project")
        blocked = client.post(
            "/api/repro/profile-csv",
            json={"project_id": proj["id"], "file_path": "../../outside_secret.csv"},
        )
        assert blocked.status_code == 400


def test_04_stats_run_welch_ttest_and_one_way_anova() -> None:
    with TestClient(app) as client:
        t_resp = client.post(
            "/api/stats/run",
            json={
                "test_type": "ttest_independent",
                "data": {
                    "a": [0.140, 0.145, 0.139, 0.144, 0.142],
                    "b": [0.017, 0.019, 0.018, 0.016, 0.020],
                },
                "options": {"equal_var": False},
            },
        )
        assert t_resp.status_code == 200
        t_data = t_resp.json()
        assert t_data["welch"]["p"] < 1e-5
        assert t_data["p_value"] < 1e-5
        assert t_data["cohens_d"] > 10.0
        assert t_data["report_snippet_zh"]

        a_resp = client.post(
            "/api/stats/run",
            json={
                "test_type": "anova_one_way",
                "data": {
                    "groups": [
                        [10.1, 10.4, 9.8, 10.2],
                        [15.2, 14.9, 15.5, 15.1],
                        [22.0, 21.6, 22.3, 21.9],
                    ]
                },
            },
        )
        assert a_resp.status_code == 200
        a_data = a_resp.json()
        assert a_data["p"] < 1e-6
        assert a_data["p_value"] < 1e-6
        assert a_data["eta2"] > 0.95
        assert len(a_data["posthoc_tukey"]) == 3


def test_05_stats_fit_pfo_arrhenius_and_xps_deconvolution() -> None:
    t = np.array([0.0, 2.0, 5.0, 10.0, 15.0, 20.0, 30.0, 45.0, 60.0])
    q_e_true, k1_true = 88.5, 0.142
    y_pfo = q_e_true * (1.0 - np.exp(-k1_true * t))

    temps_k = [288.0, 298.0, 308.0, 318.0, 328.0]
    k_vals = [0.094, 0.142, 0.205, 0.289, 0.394]

    be = np.linspace(705.0, 720.0, 151)
    g1 = 1200.0 * np.exp(-math.log(2.0) * (2.0 * (be - 710.8) / 1.8) ** 2)
    g2 = 650.0 * np.exp(-math.log(2.0) * (2.0 * (be - 714.2) / 2.2) ** 2)
    xps_y = 100.0 + 2.0 * (be - 705.0) + g1 + g2

    with TestClient(app) as client:
        pfo = client.post(
            "/api/stats/fit",
            json={"model_type": "pseudo_first_order", "x": t.tolist(), "y": y_pfo.tolist()},
        )
        assert pfo.status_code == 200
        pfo_d = pfo.json()
        assert pfo_d["converged"] is True
        assert pfo_d["r2"] > 0.9999
        assert abs(pfo_d["params"]["q_e"] - q_e_true) < 0.05
        assert abs(pfo_d["params"]["k1"] - k1_true) < 1e-3

        arr = client.post(
            "/api/stats/fit",
            json={"model_type": "arrhenius", "x": temps_k, "y": k_vals},
        )
        assert arr.status_code == 200
        arr_d = arr.json()
        assert arr_d["converged"] is True
        assert arr_d["r2"] > 0.995
        assert 26.5 <= arr_d["params"]["Ea_kJmol"] <= 30.5

        xps = client.post(
            "/api/stats/fit",
            json={
                "model_type": "spectrum_deconvolution",
                "x": be.tolist(),
                "y": xps_y.tolist(),
                "options": {"peak_shape": "gaussian", "baseline": "linear", "n_peaks": 2},
            },
        )
        assert xps.status_code == 200
        xps_d = xps.json()
        assert xps_d["converged"] is True
        assert len(xps_d["peaks"]) == 2
        centers = sorted(pk["center"] for pk in xps_d["peaks"])
        assert abs(centers[0] - 710.8) < 0.15
        assert abs(centers[1] - 714.2) < 0.15
        assert abs(sum(pk["area_pct"] for pk in xps_d["peaks"]) - 100.0) < 1e-3


def test_06_figures_render_svg_and_export_300dpi_png() -> None:
    spec = _sample_scatter_spec()
    with TestClient(app) as client:
        r1 = client.post("/api/figures/render", json={"spec": spec, "include_png_base64": True})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["ok"] is True
        assert "<svg" in d1["svg"]
        raw_png = base64.b64decode(d1["png_base64"])
        assert raw_png.startswith(b"\x89PNG\r\n\x1a\n")

        r2 = client.post("/api/figures/render", json={"spec": spec, "include_png_base64": False})
        assert r2.status_code == 200
        assert "png_base64" not in r2.json()

        exp = client.post("/api/figures/export-png", json={"spec": spec, "dpi": 300})
        assert exp.status_code == 200
        assert exp.headers["content-type"] == "image/png"
        assert exp.content.startswith(b"\x89PNG\r\n\x1a\n")
        with Image.open(io.BytesIO(exp.content)) as im:
            assert im.width >= 900 and im.height >= 600


def test_07_figures_save_to_paper_persists_files_and_db_record() -> None:
    with TestClient(app) as client:
        seed = client.post("/api/onboarding/seed-demo").json()
        pid = seed["project_id"]
        papers = storage.list_paper_projects(pid)
        assert papers
        paper = papers[0]

        save = client.post(
            "/api/figures/save-to-paper",
            json={
                "paper_id": paper["id"],
                "spec": _sample_scatter_spec(),
                "label": "fig:kinetics_toc",
                "caption": "TOC mineralization kinetics over Fe-N4/C at 298 K.",
            },
        )
        assert save.status_code == 200
        body = save.json()
        assert body["ok"] is True
        assert body["figure"]["label"] == "fig:kinetics_toc"
        assert r"\includegraphics" in body["latex_snippet"]
        assert "fig:kinetics_toc" in body["latex_snippet"]

        cwd = Path(paper["cwd"]).resolve()
        for kind in ("png", "svg", "csv"):
            rel = body["files"][kind]
            disk = cwd / rel
            assert disk.is_file(), f"Missing saved figure file: {disk}"
            assert disk.stat().st_size > 0
        assert (cwd / body["files"]["png"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert "<svg" in (cwd / body["files"]["svg"]).read_text(encoding="utf-8")

        db_figs = storage.list_paper_figures(paper["id"])
        matched = [f for f in db_figs if f["id"] == body["figure"]["id"]]
        assert len(matched) == 1
        assert matched[0]["data_file_path"] == body["files"]["csv"]


def test_08_audit_paper_citations_detects_supported_and_contradicted_line_no() -> None:
    with TestClient(app) as client:
        seed = client.post("/api/onboarding/seed-demo").json()
        pid = seed["project_id"]
        paper = storage.list_paper_projects(pid)[0]

        # Inject one directly supported claim and one clear numeric contradiction citing chen2025fesac
        orig_tex = str(paper["manuscript_tex"] or "")
        supported_line = (
            "Temperature-dependent Arrhenius regression across 288 K to 328 K yields "
            "apparent activation energy Ea = 28.4 kJ/mol for Fe-N4/C~\\cite{chen2025fesac}."
        )
        contradicted_line = (
            "In sharp contrast, prior kinetics reported an activation energy of "
            "Ea = 92.5 kJ/mol for Fe-N4/C activation~\\cite{chen2025fesac}."
        )
        updated_tex = orig_tex.replace(
            r"\bibliographystyle{plain}",
            supported_line + "\n" + contradicted_line + "\n\n" + r"\bibliographystyle{plain}",
        )
        expected_line_no = next(
            idx for idx, ln in enumerate(updated_tex.splitlines(), 1) if "92.5 kJ/mol" in ln
        )
        storage.update_paper_project(paper["id"], manuscript_tex=updated_tex)

        resp = client.post(
            f"/api/papers/{paper['id']}/audit-citations",
            json={"use_llm": False},
        )
        assert resp.status_code == 200
        report = resp.json()
        assert report["mode"] == "deterministic_local"
        assert report["privacy_blocked_llm"] is False
        assert report["summary"]["total_claims"] >= 2
        assert report["summary"]["supported"] >= 1
        assert report["summary"]["contradicted"] >= 1

        contradicted = [c for c in report["claims"] if c["verdict"] == "contradicted"]
        assert any(c["line_no"] == expected_line_no for c in contradicted)
        assert any(
            any(m.get("type") == "numeric_conflict" for m in c["mismatch_details"])
            for c in contradicted
        )


def test_09_audit_paper_citations_local_only_blocks_llm() -> None:
    with TestClient(app) as client:
        seed = client.post("/api/onboarding/seed-demo").json()
        pid = seed["project_id"]
        paper = storage.list_paper_projects(pid)[0]

        cfg = config.load_config()
        cfg.privacy.mode = "local_only"
        cfg.chat.api_key = "sk-test-should-never-be-called"
        cfg.chat.base_url = "https://api.openai.com/v1"
        config.save_config(cfg)

        resp = client.post(
            f"/api/papers/{paper['id']}/audit-citations",
            json={"use_llm": True},
        )
        assert resp.status_code == 200
        report = resp.json()
        assert report["mode"] == "deterministic_local"
        assert report["privacy_blocked_llm"] is True
        assert report["summary"]["total_claims"] >= 1


def test_10_project_archive_export_and_import_roundtrip_via_main_app() -> None:
    with TestClient(app) as client:
        seed = client.post("/api/onboarding/seed-demo").json()
        pid = seed["project_id"]

        exp = client.get(f"/api/projects/{pid}/archive/export")
        assert exp.status_code == 200
        assert exp.content.startswith(b"PK\x03\x04")

        imp = client.post(
            "/api/projects/archive/import",
            files={"file": ("demo.probelab.zip", exp.content, "application/zip")},
        )
        assert imp.status_code == 200
        imp_data = imp.json()
        assert imp_data["ok"] is True
        new_pid = imp_data["project_id"]
        assert new_pid != pid
        assert imp_data["imported_counts"]["project_papers"] == seed["counts"]["papers"]
        assert imp_data["imported_counts"]["research_hypotheses"] == seed["counts"]["hypotheses"]
        assert imp_data["verified_files"] >= 1

        new_proj = storage.get_project(new_pid)
        assert new_proj is not None
        assert (Path(new_proj["cwd"]) / "data" / "fe_sac_pms_kinetics.csv").is_file()


def test_11_diagnostics_version_check_and_license_status_via_main_app() -> None:
    with TestClient(app) as client:
        diag = client.get("/api/diagnostics/bundle")
        assert diag.status_code == 200
        assert diag.content.startswith(b"PK\x03\x04")
        with zipfile.ZipFile(io.BytesIO(diag.content), "r") as zf:
            names = set(zf.namelist())
            assert "system_info.json" in names
            assert "config_redacted.json" in names
            assert "db_summary.json" in names
            assert "recent_logs_redacted.txt" in names

        ver = client.get("/api/system/version-check?allow_network=false")
        assert ver.status_code == 200
        ver_data = ver.json()
        assert ver_data["status"] == "offline_skipped"
        assert ver_data["network_used"] is False

        lic = client.get("/api/license/status")
        assert lic.status_code == 200
        lic_data = lic.json()
        assert lic_data["edition"] == "community"
        assert lic_data["entitlements"]["can_export_archive"] is True
        assert lic_data["entitlements"]["can_run_offline_stats"] is True


def test_12_agent_tools_stats_fit_and_publication_figure_artifacts(tmp_path: Path) -> None:
    names = {t["function"]["name"] for t in tool_definitions()}
    for expected in (
        "run_statistical_test",
        "fit_scientific_model",
        "render_publication_figure",
        "run_self_healing_analysis",
        "audit_manuscript_citations",
    ):
        assert expected in names

    executor = ToolExecutor(tmp_path / "agent_ws")

    # 1. run_statistical_test
    stat_out, stat_err, _ = asyncio.run(
        executor.execute(
            "run_statistical_test",
            {
                "test_type": "ttest_independent",
                "data": {"a": [1.0, 1.1, 0.9, 1.05], "b": [2.5, 2.6, 2.4, 2.55]},
            },
        )
    )
    assert not stat_err
    stat_json = json.loads(stat_out)
    assert stat_json["welch"]["p"] < 1e-4
    assert executor.last_summary
    assert runtime._extract_tool_summary("run_statistical_test", executor, stat_out) == executor.last_summary

    # 2. fit_scientific_model
    fit_out, fit_err, _ = asyncio.run(
        executor.execute(
            "fit_scientific_model",
            {
                "model_type": "arrhenius",
                "x": [288.0, 298.0, 308.0, 318.0, 328.0],
                "y": [0.094, 0.142, 0.205, 0.289, 0.394],
            },
        )
    )
    assert not fit_err
    fit_json = json.loads(fit_out)
    assert fit_json["converged"] is True
    assert fit_json["r2"] > 0.995
    assert executor.last_summary

    # 3. render_publication_figure (writes real SVG+PNG, compact JSON, zero base64 bloat)
    fig_out, fig_err, new_artifacts = asyncio.run(
        executor.execute(
            "render_publication_figure",
            {"spec": _sample_scatter_spec(), "filename": "fe_sac_curve"},
        )
    )
    assert not fig_err
    assert len(fig_out) < 3500
    assert "png_base64" not in fig_out
    assert "<svg" not in fig_out
    fig_json = json.loads(fig_out)
    assert fig_json["ok"] is True
    assert fig_json["svg_path"] == "figures/fe_sac_curve.svg"
    assert fig_json["png_path"] == "figures/fe_sac_curve.png"
    assert (executor.workspace_root / fig_json["svg_path"]).is_file()
    assert (executor.workspace_root / fig_json["png_path"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    art_paths = {a["path"] for a in new_artifacts}
    assert {"figures/fe_sac_curve.svg", "figures/fe_sac_curve.png"} <= art_paths
    assert "figures/fe_sac_curve.svg" in executor.last_summary


def test_13_agent_tools_self_healing_analysis_and_citation_audit() -> None:
    with TestClient(app) as client:
        seed = client.post("/api/onboarding/seed-demo").json()
    pid = seed["project_id"]
    proj = storage.get_project(pid)
    assert proj is not None
    paper = storage.list_paper_projects(pid)[0]

    executor = ToolExecutor(proj["cwd"], project_id=pid)

    repro_out, repro_err, _ = asyncio.run(
        executor.execute(
            "run_self_healing_analysis",
            {
                "file_path": "data/fe_sac_pms_kinetics.csv",
                "task_spec": {
                    "task_type": "correlation",
                    "x_col": "Temp (K)",
                    "y_col": "k_obs (min^-1)",
                },
                "max_repairs": 2,
            },
        )
    )
    assert not repro_err
    repro_json = json.loads(repro_out)
    assert repro_json["passed"] is True
    assert repro_json["dual_verify"]["verdict"] == "verified_match"
    assert "verified_match" in executor.last_summary

    # Add one supported claim and one contradicted claim so audit_manuscript_citations verifies both
    orig_tex = str(paper["manuscript_tex"] or "")
    extra = (
        "Temperature-dependent Arrhenius regression across 288 K to 328 K yields "
        "apparent activation energy Ea = 28.4 kJ/mol for Fe-N4/C~\\cite{chen2025fesac}.\n"
        "A conflicting claim states Ea = 92.5 kJ/mol for Fe-N4/C~\\cite{chen2025fesac}.\n\n"
    )
    storage.update_paper_project(
        paper["id"],
        manuscript_tex=orig_tex.replace(r"\bibliographystyle{plain}", extra + r"\bibliographystyle{plain}"),
    )

    audit_out, audit_err, _ = asyncio.run(
        executor.execute(
            "audit_manuscript_citations",
            {"paper_id": paper["id"], "use_llm": False},
        )
    )
    assert not audit_err
    audit_json = json.loads(audit_out)
    assert audit_json["ok"] is True
    assert audit_json["summary"]["total_claims"] >= 2
    assert audit_json["summary"]["supported"] >= 1
    assert audit_json["summary"]["contradicted"] >= 1
    assert len(audit_json["contradicted_claims"]) >= 1
    assert "引文句级核查" in executor.last_summary


def test_14_fulltext_extract_reconstructs_two_column_order_and_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    pdf_bytes = _make_two_column_pdf_with_hf()
    pages = fulltext.extract(pdf_bytes)
    assert len(pages) == 3
    p1 = pages[0]
    assert p1["page"] == 1
    assert p1["chars"] == len(p1["text"])
    assert p1.get("is_two_column") is True
    # Running header should be stripped
    assert "Running Header" not in p1["text"]
    # All left-column lines must appear BEFORE right-column lines
    assert p1["text"].index("LEFT_COL_ALPHA_3") < p1["text"].index("RIGHT_COL_OMEGA_1")

    # Verify graceful fallback to pypdf linear extraction if pdf_struct fails
    def _boom(_raw: Any) -> dict[str, Any]:
        raise RuntimeError("simulated structured parser failure")

    monkeypatch.setattr(pdf_struct, "parse_pdf_structured", _boom)
    fallback_pages = fulltext.extract(pdf_bytes)
    assert len(fallback_pages) == 3
    assert "LEFT_COL_ALPHA_1" in fallback_pages[0]["text"]
    assert "RIGHT_COL_OMEGA_1" in fallback_pages[0]["text"]
