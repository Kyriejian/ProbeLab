"""Batch D regression & acceptance tests:
Literature replication traceability, real dual-path recalculation on verified
offline cache (Horst 2022 + palmerpenguins), custom PCA/Pearson, same-project
run comparison, strict audit-pack allowlist/integrity, cross-project isolation,
and legacy pre-Batch-D compatibility.
"""
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, main, storage
from app.agents import doi_review, fulltext, replication
from _clean_checkout_fixtures import has_real_round6_sample
from test_replication import paper as make_synthetic_pdf
from test_research import start as start_conv, wait as wait_conv

ROUND6_SOURCE = Path(__file__).resolve().parents[2] / "runtime" / "round6-source"


def _isolated_client(tmp_path, monkeypatch):
    cfg = config.load_config()
    cfg.chat.api_key = ""
    config.save_config(cfg)
    monkeypatch.setattr(doi_review, "available", lambda: False)
    return TestClient(main.app), tmp_path


def test_offline_verified_cache_status_and_fail_stop(tmp_path, monkeypatch):
    client, _ = _isolated_client(tmp_path, monkeypatch)

    # Forbid any network download across the entire test
    async def _forbid_download(*args, **kwargs):
        raise AssertionError("Offline mode must never touch the network")

    monkeypatch.setattr(fulltext, "download", _forbid_download)

    with client:
        orig_sample_dir = replication._cache_dir()
        # 1. Real verified round6-source cache reports ready without leaking absolute host path
        st = client.get("/api/replication/cache-status")
        assert st.status_code == 200, st.text
        body = st.json()
        assert body["available"] is True
        assert body["state"] == "ready"
        assert body["pdf_sha256_expected"] == fulltext.PDF_HASH
        assert body["csv_sha256_expected"] == fulltext.CSV_HASH
        serialized = json.dumps(body, ensure_ascii=False)
        assert str(ROUND6_SOURCE) not in serialized
        assert "D:\\" not in serialized and "C:\\" not in serialized

        proj = storage.create_project("离线缓存异常验证项目")

        # 2. Inapplicable method or cloud=True with offline_cache=True is explicitly refused
        r_bad_method = client.post(
            f"/api/projects/{proj['id']}/replications/run",
            json={"method": "pca", "offline_cache": True},
        )
        assert r_bad_method.status_code == 400
        r_bad_cloud = client.post(
            f"/api/projects/{proj['id']}/replications/run",
            json={"method": "example", "offline_cache": True, "cloud": True},
        )
        assert r_bad_cloud.status_code == 400

        # 3. Missing cache -> clear status + fail-stop without network or canned output
        empty_cache = tmp_path / "missing_cache"
        empty_cache.mkdir()
        monkeypatch.setattr(replication, "_cache_dir", lambda: empty_cache)
        st_missing = client.get("/api/replication/cache-status").json()
        assert st_missing["available"] is False
        assert st_missing["state"] == "missing"

        r_miss = client.post(
            f"/api/projects/{proj['id']}/replications/run",
            json={"method": "example", "offline_cache": True},
        )
        assert r_miss.status_code == 400
        assert "缓存" in r_miss.text or "缺失" in r_miss.text

        # 4. Corrupted cache (tampered CSV hash) -> clear status + fail-stop without network
        corrupt_cache = tmp_path / "corrupt_cache"
        corrupt_cache.mkdir()
        (corrupt_cache / "paper.pdf").write_bytes((orig_sample_dir / "paper.pdf").read_bytes())
        (corrupt_cache / "penguins.csv").write_bytes((orig_sample_dir / "penguins.csv").read_bytes() + b"\n#tampered")
        monkeypatch.setattr(replication, "_cache_dir", lambda: corrupt_cache)

        st_corrupt = client.get("/api/replication/cache-status").json()
        assert st_corrupt["available"] is False
        assert st_corrupt["state"] == "corrupted"

        r_corrupt = client.post(
            f"/api/projects/{proj['id']}/replications/run",
            json={"method": "example", "offline_cache": True},
        )
        assert r_corrupt.status_code == 400
        assert "校验" in r_corrupt.text or "损坏" in r_corrupt.text or "不一致" in r_corrupt.text


def test_real_double_recalculation_traceable_record_and_audit_pack(tmp_path, monkeypatch):
    client, data_dir = _isolated_client(tmp_path, monkeypatch)

    async def _forbid_download(*args, **kwargs):
        raise AssertionError("Offline recalculation must never access network")

    monkeypatch.setattr(fulltext, "download", _forbid_download)

    with client:
        proj = storage.create_project("Horst 2022 离线双次复算项目")
        pid = proj["id"]

        # Execute real offline recalculation TWICE in isolated workspaces
        r1 = client.post(
            f"/api/projects/{pid}/replications/run",
            json={"method": "example", "offline_cache": True},
        )
        assert r1.status_code == 200, r1.text
        run1 = r1.json()["run"]

        r2 = client.post(
            f"/api/projects/{pid}/replications/run",
            json={"method": "example", "offline_cache": True},
        )
        assert r2.status_code == 200, r2.text
        run2 = r2.json()["run"]

        assert run1["id"] != run2["id"]
        assert run1["conversation_id"] != run2["conversation_id"]

        # Verify full structured traceability for run1
        rec = run1["record"]
        meta = rec["run_meta"]
        target = rec["paper_target"]
        inp = rec["inputs_and_method"]
        prim = rec["primary_calculation"]
        chk = rec["independent_check"]
        comp = rec["comparison_summary"]
        extra = rec["extra_analyses"]
        env = rec["environment"]

        assert meta["project_id"] == pid
        assert meta["offline_cache"] is True
        assert meta["model_participation"] == "none"
        assert meta["evidence_locator"] == "deterministic_text_search"
        # Must NOT hide rounding discrepancy under plain exact-match pass!
        assert meta["verdict_status"] == "discrepancy_rounding_explained"

        # Paper target & bounded excerpts
        assert target["paper_sha256"] == fulltext.PDF_HASH
        assert target["pages_total"] == 11
        assert target["target_value"] == "88.15"
        assert target["precision_digits"] == 2
        assert target["anchored"] is True
        assert 3 in target["anchor_pages"] and 5 in target["anchor_pages"]
        assert 1 <= len(target["evidence_excerpts"]) <= 6
        assert all(len(ex["snippet"]) <= 340 for ex in target["evidence_excerpts"])

        # Inputs, columns, missing handling, effective N
        assert inp["data_sha256"] == fulltext.CSV_HASH
        assert inp["effective_method"] == "pca"
        assert inp["columns"] == replication.MEASUREMENTS
        assert inp["input_summary"]["rows_total"] == 344
        assert inp["input_summary"]["used_rows"] == 342
        assert inp["input_summary"]["cells_total"] == 2752
        assert inp["input_summary"]["missing_cells"] == 19

        # Real dual-path numbers (SVD vs correlation matrix eigvalsh)
        assert prim["value"] == pytest.approx(88.15679694372629, abs=1e-9)
        assert prim["components"][0] == pytest.approx(68.84387809732921, abs=1e-9)
        assert prim["components"][1] == pytest.approx(19.312918846397086, abs=1e-9)
        assert chk["value"] == pytest.approx(88.1567969437263, abs=1e-9)
        assert chk["methods_agree"] is True
        assert chk["method_difference"] < 1e-12
        assert chk["precision_audit"]["direct"] == ["88.16", "88.16"]
        assert chk["precision_audit"]["by_parts"] == ["88.15", "88.15"]
        assert chk["row_audit"]["n"] == 333
        assert chk["row_audit"]["consistent"] is True

        # Discrepancy explicitly surfaced & explained
        assert comp["matches_printed_direct"] is False
        assert comp["separate_rounding_matches"] is True
        assert comp["delta_unrounded"] == pytest.approx(0.006796943726286, abs=1e-9)
        assert comp["discrepancy_explanation"]
        assert len(comp["remaining_gaps"]) >= 2

        # Extra analyses strictly separated from main target
        if has_real_round6_sample():
            assert extra["grouped_correlations"]["overall_r"] == pytest.approx(-0.2350528703555328, abs=1e-9)
        else:
            assert -1.0 < extra["grouped_correlations"]["overall_r"] < 0.0
        assert extra["grouped_correlations"]["sign_reversal"] is True
        assert len(extra["grouped_correlations"]["groups"]) == 3
        assert extra["sensitivity_all_complete"]["n"] == 333
        assert extra["sensitivity_all_complete"]["value"] == pytest.approx(88.08682242049919, abs=1e-9)
        assert env["python_version"] and env["numpy_version"]
        assert len(rec["limitations"]) >= 2

        # Same-project comparison between Run 1 and Run 2 -> comparable & numerically identical
        cmp_res = client.post(
            f"/api/projects/{pid}/replications/compare",
            json={"run_id_a": run1["id"], "run_id_b": run2["id"]},
        )
        assert cmp_res.status_code == 200, cmp_res.text
        cmp_body = cmp_res.json()
        assert cmp_body["comparable"] is True
        assert cmp_body["identical_reproduction"] is True
        assert abs(cmp_body["numeric_comparison"]["primary_diff"]) < 1e-12
        assert abs(cmp_body["numeric_comparison"]["check_diff"]) < 1e-12
        assert cmp_body["numeric_comparison"]["used_rows_diff"] == 0

        # Export Offline Audit Pack (.zip) and inspect every entry & security boundary
        pack_res = client.get(f"/api/projects/{pid}/replications/{run1['id']}/audit-pack")
        assert pack_res.status_code == 200, pack_res.text
        assert "application/zip" in (pack_res.headers.get("content-type") or "")

        zf = zipfile.ZipFile(io.BytesIO(pack_res.content))
        names = set(zf.namelist())
        required_files = {
            "manifest.json",
            "audit_record.json",
            "audit_report.md",
            "OFFLINE_VERIFY.md",
            "experiment.json",
            "results.json",
            "diagnostics.json",
            "results_summary.csv",
            "comparison.svg",
            "reproduce.py",
            "checksums.json",
            "checksums.sha256",
        }
        assert required_files.issubset(names)

        # Strict allowlist exclusions: NO raw PDF, raw CSV, fulltext dump, secrets, or absolute paths
        for forbidden in ("paper.pdf", "data.csv", "penguins.csv", "pages.json", "fulltext.md", "messages.json"):
            assert not any(n.endswith(forbidden) for n in names), f"Forbidden file leaked into audit pack: {names}"

        checksums = json.loads(zf.read("checksums.json").decode("utf-8"))
        for fname, expected_sha in checksums["files"].items():
            assert fname in names
            actual_sha = hashlib.sha256(zf.read(fname)).hexdigest()
            assert actual_sha == expected_sha, f"Checksum mismatch inside zip for {fname}"

        for fname in names:
            if fname.endswith((".json", ".md", ".csv", ".txt", ".sha256", ".svg", ".py")):
                txt = zf.read(fname).decode("utf-8", errors="ignore")
                assert str(data_dir) not in txt, f"PROBELAB_DATA_DIR leaked in {fname}"
                assert str(ROUND6_SOURCE) not in txt, f"Host source path leaked in {fname}"

        # Independent offline replay of exported reproduce.py + experiment.json with researcher's read-only CSV
        replay_dir = tmp_path / "offline_replay"
        replay_dir.mkdir()
        (replay_dir / "reproduce.py").write_bytes(zf.read("reproduce.py"))
        (replay_dir / "experiment.json").write_bytes(zf.read("experiment.json"))
        proc = subprocess.run(
            [sys.executable, str(replay_dir / "reproduce.py"), str(replay_dir / "experiment.json"), str(replication._cache_dir() / "penguins.csv")],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        replayed = json.loads(proc.stdout)
        exported_results = json.loads(zf.read("results.json").decode("utf-8"))
        assert replayed["primary"]["value"] == pytest.approx(exported_results["primary"]["value"], abs=1e-12)
        assert replayed["check"]["value"] == pytest.approx(exported_results["check"]["value"], abs=1e-12)


def test_custom_pca_and_pearson_and_incomparable_checks(tmp_path, monkeypatch):
    client, _ = _isolated_client(tmp_path, monkeypatch)

    with client:
        # Run 1: Custom Pearson exact match via normal conversation replication flow
        route_p1, cwd_p1 = start_conv(client)
        (cwd_p1 / "paper.pdf").write_bytes(make_synthetic_pdf())
        (cwd_p1 / "obs.csv").write_bytes(b"x,y\n1,3\n2,2\n3,1\n4,0\n")
        res1 = client.post(
            route_p1 + "/messages",
            json={
                "text": "自定义 Pearson 复算",
                "attachments": ["paper.pdf", "obs.csv"],
                "mode_params": {
                    "replication": {
                        "method": "pearson",
                        "paper": "paper.pdf",
                        "data": "obs.csv",
                        "columns": ["x", "y"],
                        "query": "Association",
                        "target": "-1.00",
                        "page": 31,
                        "ocr": "off",
                    }
                },
            },
        )
        assert res1.is_success, res1.text
        wait_conv(client, route_p1)

        # Run 2: Custom Pearson with DIFFERENT data version (different CSV SHA-256)
        route_p2, cwd_p2 = start_conv(client)
        (cwd_p2 / "paper.pdf").write_bytes(make_synthetic_pdf())
        (cwd_p2 / "obs_v2.csv").write_bytes(b"x,y\n1,5\n2,4\n3,3\n4,2\n5,1\n")
        res2 = client.post(
            route_p2 + "/messages",
            json={
                "text": "自定义 Pearson 新数据版本复算",
                "attachments": ["paper.pdf", "obs_v2.csv"],
                "mode_params": {
                    "replication": {
                        "method": "pearson",
                        "paper": "paper.pdf",
                        "data": "obs_v2.csv",
                        "columns": ["x", "y"],
                        "query": "Association",
                        "target": "-1.00",
                        "page": 31,
                        "ocr": "off",
                    }
                },
            },
        )
        assert res2.is_success, res2.text
        wait_conv(client, route_p2)

        # Run 3: Custom PCA exact match on 3 numeric columns
        pca_csv = b"a,b,c\n1,2,3\n2,4,5\n3,5,8\n4,8,10\n5,9,13\n"
        # Compute real target first via replicate_stats (never guess)
        from app.agents import replicate_stats as stats

        pca_plan_tmp = dict(
            method="pca",
            columns=["a", "b", "c"],
            delimiter=",",
            target="0.00",
            digits=2,
            sensitivity=False,
            data_sha256=fulltext.checksum(pca_csv),
        )
        pca_val = round(stats.compute(pca_csv, pca_plan_tmp)["value"], 2)
        pca_target_str = f"{pca_val:.2f}"
        monkeypatch.setattr(
            fulltext,
            "extract",
            lambda raw, *a: [{"page": 1, "text": f"PCA variance explained {pca_target_str}% on three features.", "chars": 60}],
        )
        route_pca, cwd_pca = start_conv(client)
        (cwd_pca / "pca.pdf").write_bytes(make_synthetic_pdf())
        (cwd_pca / "pca.csv").write_bytes(pca_csv)
        res3 = client.post(
            route_pca + "/messages",
            json={
                "text": "自定义 PCA 复算",
                "attachments": ["pca.pdf", "pca.csv"],
                "mode_params": {
                    "replication": {
                        "method": "pca",
                        "paper": "pca.pdf",
                        "data": "pca.csv",
                        "columns": ["a", "b", "c"],
                        "query": "PCA variance explained",
                        "target": pca_target_str,
                        "page": 1,
                        "ocr": "off",
                    }
                },
            },
        )
        assert res3.is_success, res3.text
        wait_conv(client, route_pca)

        # Run 4: Missing evidence (unanchored target) -> must be blocked, NOT passed!
        route_blk, cwd_blk = start_conv(client)
        (cwd_blk / "pca.pdf").write_bytes(make_synthetic_pdf())
        (cwd_blk / "pca.csv").write_bytes(pca_csv)
        res4 = client.post(
            route_blk + "/messages",
            json={
                "text": "无证据测试",
                "attachments": ["pca.pdf", "pca.csv"],
                "mode_params": {
                    "replication": {
                        "method": "pca",
                        "paper": "pca.pdf",
                        "data": "pca.csv",
                        "columns": ["a", "b", "c"],
                        "query": "Absent phrase not in pdf",
                        "target": pca_target_str,
                        "page": 1,
                        "ocr": "off",
                    }
                },
            },
        )
        assert res4.is_success, res4.text
        wait_conv(client, route_blk)

        runs = client.get("/api/projects/default/replications").json()["runs"]
        assert len(runs) == 4
        by_method = {
            "pearson_v1": next(r for r in runs if r["data_ref"] == "obs.csv"),
            "pearson_v2": next(r for r in runs if r["data_ref"] == "obs_v2.csv"),
            "pca_ok": next(r for r in runs if r["effective_method"] == "pca" and r["status"] == "passed_exact"),
            "pca_blk": next(r for r in runs if r["effective_method"] == "pca" and r["status"] == "blocked"),
        }
        assert by_method["pearson_v1"]["status"] == "passed_exact"
        assert by_method["pca_blk"]["record"]["paper_target"]["anchored"] is False

        # Incomparable: different data version (SHA-256)
        cmp_data = client.post(
            "/api/projects/default/replications/compare",
            json={"run_id_a": by_method["pearson_v1"]["id"], "run_id_b": by_method["pearson_v2"]["id"]},
        ).json()
        assert cmp_data["comparable"] is False
        assert any("数据版本" in reason or "SHA-256" in reason for reason in cmp_data["incomparable_reasons"])

        # Incomparable: different method / metric definition (Pearson vs PCA)
        cmp_method = client.post(
            "/api/projects/default/replications/compare",
            json={"run_id_a": by_method["pearson_v1"]["id"], "run_id_b": by_method["pca_ok"]["id"]},
        ).json()
        assert cmp_method["comparable"] is False
        assert any("方法" in reason or "指标" in reason for reason in cmp_method["incomparable_reasons"])


def test_cross_project_isolation_and_tamper_rejection(tmp_path, monkeypatch):
    client, _ = _isolated_client(tmp_path, monkeypatch)

    with client:
        proj_a = storage.create_project("隔离项目 A")
        proj_b = storage.create_project("隔离项目 B")

        r1 = client.post(
            f"/api/projects/{proj_a['id']}/replications/run",
            json={"method": "example", "offline_cache": True},
        )
        assert r1.status_code == 200, r1.text
        run1 = r1.json()["run"]

        r2 = client.post(
            f"/api/projects/{proj_a['id']}/replications/run",
            json={"method": "example", "offline_cache": True},
        )
        assert r2.status_code == 200, r2.text
        run2 = r2.json()["run"]

        # Cross-project isolation: Project B sees zero runs and gets 404 on get / compare / audit-pack
        assert client.get(f"/api/projects/{proj_b['id']}/replications").json()["runs"] == []
        assert client.get(f"/api/projects/{proj_b['id']}/replications/{run1['id']}").status_code == 404
        assert client.get(f"/api/projects/{proj_b['id']}/replications/{run1['id']}/audit-pack").status_code == 404
        assert (
            client.post(
                f"/api/projects/{proj_b['id']}/replications/compare",
                json={"run_id_a": run1["id"], "run_id_b": run2["id"]},
            ).status_code
            == 404
        )

        # File tampering on disk -> audit-pack refuses export with HTTP 409 (no fake green success!)
        conv1 = storage.get_conversation(run1["conversation_id"])
        results_file = Path(conv1["cwd"]) / run1["folder"] / "results.json"
        results_file.write_text(results_file.read_text(encoding="utf-8") + "\n ", encoding="utf-8")
        tamper_res = client.get(f"/api/projects/{proj_a['id']}/replications/{run1['id']}/audit-pack")
        assert tamper_res.status_code == 409
        assert "修改" in tamper_res.text or "校验" in tamper_res.text or "变更" in tamper_res.text

        # Missing required file on disk -> audit-pack refuses export with HTTP 409
        conv2 = storage.get_conversation(run2["conversation_id"])
        (Path(conv2["cwd"]) / run2["folder"] / "reproduce.py").unlink()
        missing_res = client.get(f"/api/projects/{proj_a['id']}/replications/{run2['id']}/audit-pack")
        assert missing_res.status_code == 409
        assert "缺失" in missing_res.text or "不存在" in missing_res.text


def test_legacy_pre_batch_d_runs_compatibility(tmp_path, monkeypatch):
    client, _ = _isolated_client(tmp_path, monkeypatch)

    with client:
        proj = storage.create_project("旧版复算兼容项目")
        conv = storage.create_conversation(project_id=proj["id"], title="旧版复算记录")
        legacy_progress = {
            "type": "research_progress",
            "id": "research_progress",
            "run_id": "legacy_run_01",
            "mode": "discovery",
            "phase": "done",
            "status": "completed",
            "outcome": "passed",
            "round": 2,
            "max_rounds": 2,
            "calls": 0,
            "max_calls": 1,
            "activity": "指定指标复核完成，存在舍入差异",
            "replication": {"method": "example"},
            "document": {
                "folder": "replications/old123",
                "source": fulltext.PAPER,
                "data_source": fulltext.DATA,
                "pages": 11,
                "characters": 30241,
                "anchored": True,
                "pdf_sha256": fulltext.PDF_HASH,
                "data_sha256": fulltext.CSV_HASH,
                "anchors": {"variance": 5, "groups": 5, "missing": 3},
                "windows": [{"page": 5, "offset": 0, "score": 1000, "text": "88.15% explained variance"}],
            },
            "experiment": {
                "method": "pca",
                "example": True,
                "columns": replication.MEASUREMENTS,
                "target": "88.15",
                "digits": 2,
            },
            "primary": {"rows": 344, "used": 342, "cells": 2752, "missing": 19, "value": 88.156797},
            "check": {"rows": 344, "used": 342, "cells": 2752, "missing": 19, "value": 88.156797},
            "comparison": {
                "accepted": True,
                "methods_agree": True,
                "method_difference": 0.0,
                "percent": True,
                "target": 88.15,
                "observed": 88.156797,
                "rounded": 88.16,
                "separate_rounding": 88.15,
                "matches_printed": False,
                "delta": 0.006797,
            },
        }
        storage.add_message(
            conv["id"],
            "assistant",
            "旧版复算结果",
            parts=[legacy_progress],
            metadata={"status": "completed"},
        )

        res = client.get(f"/api/projects/{proj['id']}/replications")
        assert res.status_code == 200, res.text
        runs = res.json()["runs"]
        assert len(runs) == 1
        old = runs[0]
        assert old["legacy"] is True
        assert old["status"] == "discrepancy_rounding_explained"
        assert old["record"]["comparison_summary"]["matches_printed_direct"] is False
        # Legacy run without audited allowlist files refuses fake audit-pack export cleanly (409)
        pack = client.get(f"/api/projects/{proj['id']}/replications/{old['id']}/audit-pack")
        assert pack.status_code == 409
