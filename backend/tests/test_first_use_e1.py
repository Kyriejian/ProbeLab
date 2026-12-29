"""Batch E1 tests: First-use verified public sample cache import (no overwrite,
SHA-256 validation, writes strictly inside PROBELAB_DATA_DIR/runtime, dev cache fallback,
no network calls, and real offline recalculation from imported cache).
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app import config, main, storage
from app.agents import doi_review, fulltext, replication

ROUND6_SOURCE = Path(__file__).resolve().parents[2] / "runtime" / "round6-source"


def test_verified_sample_import_validation_isolation_and_no_overwrite(tmp_path, monkeypatch):
    monkeypatch.setenv("PROBELAB_DISABLE_DEV_SAMPLE_CACHE", "1")
    monkeypatch.setattr(doi_review, "available", lambda: False)

    async def _forbid_download(*args, **kwargs):
        raise AssertionError("E1 offline sample import & run must never touch the network")

    monkeypatch.setattr(fulltext, "download", _forbid_download)

    sample_dir = replication._cache_dir()
    pdf_bytes = (sample_dir / "paper.pdf").read_bytes()
    csv_bytes = (sample_dir / "penguins.csv").read_bytes()

    with TestClient(main.app) as client:
        # 1. Fresh data dir without dev cache -> missing, official links exposed, no host paths leaked
        st0 = client.get("/api/replication/cache-status")
        assert st0.status_code == 200, st0.text
        b0 = st0.json()
        assert b0["available"] is False
        assert b0["state"] == "missing"
        assert b0["paper_official_url"] == "https://journal.r-project.org/articles/RJ-2022-020/"
        assert b0["data_official_url"] == "https://allisonhorst.github.io/palmerpenguins/"
        assert str(config.RUNTIME_DIR) not in json.dumps(b0, ensure_ascii=False)

        # 2. Wrong CSV or swapped files -> rejected with HTTP 400 and NOTHING written to user cache dir
        bad_csv = client.post(
            "/api/replication/cache/import",
            files={
                "paper_pdf": ("paper.pdf", pdf_bytes, "application/pdf"),
                "penguins_csv": ("penguins.csv", b"not,the,right,csv\n1,2,3,4\n", "text/csv"),
            },
        )
        assert bad_csv.status_code == 400
        assert "penguins.csv" in bad_csv.text and "SHA-256" in bad_csv.text
        user_cache = config.RUNTIME_DIR / "verified-samples" / "horst-2022"
        assert not (user_cache / "paper.pdf").exists()
        assert not (user_cache / "penguins.csv").exists()

        bad_swapped = client.post(
            "/api/replication/cache/import",
            files={
                "paper_pdf": ("wrong.pdf", csv_bytes, "application/pdf"),
                "penguins_csv": ("wrong.csv", pdf_bytes, "text/csv"),
            },
        )
        assert bad_swapped.status_code == 400
        assert "paper.pdf" in bad_swapped.text

        # 3. Valid verified files -> stored strictly inside isolated config.RUNTIME_DIR (not APP_ROOT!)
        ok_imp = client.post(
            "/api/replication/cache/import",
            files={
                "paper_pdf": ("any_user_filename.pdf", pdf_bytes, "application/pdf"),
                "penguins_csv": ("../attempt_traversal.csv", csv_bytes, "text/csv"),
            },
        )
        assert ok_imp.status_code == 200, ok_imp.text
        imp_body = ok_imp.json()
        assert imp_body["available"] is True
        assert imp_body["state"] == "ready"
        assert imp_body["cache_origin"] == "user_data_dir"
        assert (user_cache / "paper.pdf").is_file()
        assert (user_cache / "penguins.csv").is_file()
        assert not (config.RUNTIME_DIR / "attempt_traversal.csv").exists()

        # 4. Re-importing when a valid cache already exists -> HTTP 409 (never overwrites!)
        dup_imp = client.post(
            "/api/replication/cache/import",
            files={
                "paper_pdf": ("paper.pdf", pdf_bytes, "application/pdf"),
                "penguins_csv": ("penguins.csv", csv_bytes, "text/csv"),
            },
        )
        assert dup_imp.status_code == 409
        assert "覆盖" in dup_imp.text or "已存在" in dup_imp.text

        # 5. Real offline recalculation succeeds directly from the imported user cache!
        proj = storage.create_project("E1 首次导入离线复算项目")
        run_res = client.post(
            f"/api/projects/{proj['id']}/replications/run",
            json={"method": "example", "offline_cache": True},
        )
        assert run_res.status_code == 200, run_res.text
        run = run_res.json()["run"]
        assert run["status"] == "discrepancy_rounding_explained"
        assert run["record"]["inputs_and_method"]["input_summary"]["used_rows"] == 342
        assert abs(run["record"]["primary_calculation"]["value"] - 88.15679694372629) < 1e-9


def test_dev_readonly_cache_compatibility_preserved(monkeypatch):
    monkeypatch.delenv("PROBELAB_DISABLE_DEV_SAMPLE_CACHE", raising=False)
    with TestClient(main.app) as client:
        st = client.get("/api/replication/cache-status")
        assert st.status_code == 200
        body = st.json()
        assert body["available"] is True
        assert body["cache_origin"] == "dev_readonly"
        # Import must still refuse to overwrite an already-valid cache (even dev readonly)
        sample_dir = replication._cache_dir()
        pdf_bytes = (sample_dir / "paper.pdf").read_bytes()
        csv_bytes = (sample_dir / "penguins.csv").read_bytes()
        res = client.post(
            "/api/replication/cache/import",
            files={
                "paper_pdf": ("paper.pdf", pdf_bytes, "application/pdf"),
                "penguins_csv": ("penguins.csv", csv_bytes, "text/csv"),
            },
        )
        assert res.status_code == 409
