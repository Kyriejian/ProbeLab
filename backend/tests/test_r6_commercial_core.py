"""Round 6B offline verification suite: onboarding demo, portable `.probelab.zip` archive,
redacted diagnostics + offline version check, and pure-stdlib RFC 8032 Ed25519 / HMAC licensing."""
from __future__ import annotations

import csv
import getpass
import io
import json
import os
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config, storage
from app.agents import (
    diagnostics_update,
    infra,
    licensing,
    onboarding_demo,
    project_archive,
)


@pytest.fixture
def commercial_env(tmp_path, monkeypatch):
    """Isolate PROBELAB_DATA_DIR and mount the 4 Round 6B APIRouters on a fresh local FastAPI app."""
    data_dir = (tmp_path / "probelab_r6_data").resolve()
    runtime_dir = data_dir / "runtime"
    workspaces_dir = data_dir / "workspaces"
    monkeypatch.setenv("PROBELAB_DATA_DIR", str(data_dir))
    monkeypatch.delenv("PROBELAB_UPDATE_MANIFEST_URL", raising=False)
    monkeypatch.delenv("PROBELAB_LICENSE_ED25519_PUBKEYS", raising=False)
    monkeypatch.delenv("PROBELAB_LICENSE_HMAC_SECRET", raising=False)
    monkeypatch.delenv("PROBELAB_LICENSE_HMAC_SECRETS", raising=False)
    monkeypatch.delenv("PROBELAB_LOG_DIR", raising=False)

    monkeypatch.setattr(config, "DATA_ROOT", data_dir)
    monkeypatch.setattr(config, "RUNTIME_DIR", runtime_dir)
    monkeypatch.setattr(config, "CONFIG_PATH", runtime_dir / "config.json")
    monkeypatch.setattr(config, "WORKSPACES_DIR", workspaces_dir)
    monkeypatch.setattr(config, "IMAGE_HISTORY_DIR", runtime_dir / "images")
    monkeypatch.setattr(storage, "DB_PATH", runtime_dir / "r6_tests.sqlite3")
    monkeypatch.setattr(storage, "WORKSPACES_DIR", workspaces_dir)

    config.save_config(config.AppConfig(default_workspace=str(workspaces_dir / "default")))
    storage.init_db()

    test_app = FastAPI(title="ProbeLab R6 Commercial Core Test")
    test_app.include_router(onboarding_demo.router)
    test_app.include_router(project_archive.router)
    test_app.include_router(diagnostics_update.router)
    test_app.include_router(licensing.router)

    return {
        "data_dir": data_dir,
        "runtime_dir": runtime_dir,
        "workspaces_dir": workspaces_dir,
        "client": TestClient(test_app),
    }


# =============================================================================
# 1. Onboarding & Built-in Synthetic Sample Dataset
# =============================================================================


def test_01_onboarding_status_empty_workspace(commercial_env):
    client = commercial_env["client"]
    resp = client.get("/api/onboarding/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_empty_workspace"] is True
    assert body["has_configured_model"] is False
    assert body["has_demo_project"] is False
    assert body["demo_project_id"] is None
    assert isinstance(body["offline_ready_features"], list)
    assert "local_library_bm25_cjk_search" in body["offline_ready_features"]


def test_02_onboarding_seed_demo_created_and_strictly_idempotent(commercial_env):
    client = commercial_env["client"]

    first = client.post("/api/onboarding/seed-demo")
    assert first.status_code == 200
    f_data = first.json()
    assert f_data["ok"] is True
    assert f_data["created"] is True
    assert f_data["project_id"]
    assert f_data["counts"]["papers"] == 3
    assert f_data["counts"]["chunks"] >= 10
    assert f_data["counts"]["hypotheses"] == 2
    assert f_data["counts"]["cards"] == 2
    assert f_data["counts"]["papers_draft"] == 1
    assert f_data["counts"]["data_files"] >= 1

    # Second call MUST be strictly idempotent: same project_id, created=False, zero duplicates
    second = client.post("/api/onboarding/seed-demo")
    assert second.status_code == 200
    s_data = second.json()
    assert s_data["ok"] is True
    assert s_data["created"] is False
    assert s_data["project_id"] == f_data["project_id"]
    assert s_data["counts"] == f_data["counts"]

    # Status now reflects non-empty workspace and existing demo project
    status = client.get("/api/onboarding/status").json()
    assert status["is_empty_workspace"] is False
    assert status["has_demo_project"] is True
    assert status["demo_project_id"] == f_data["project_id"]


def test_03_onboarding_demo_fts_bilingual_and_physical_csv_valid(commercial_env):
    client = commercial_env["client"]
    seeded = client.post("/api/onboarding/seed-demo").json()
    pid = seeded["project_id"]

    # Bilingual FTS + CJK BM25 hits
    zh_hits = storage.search_paper_chunks(pid, "原位拉曼")
    en_hits = storage.search_paper_chunks(pid, "Arrhenius")
    species_hits = storage.search_paper_chunks(pid, "peroxymonosulfate")
    assert len(zh_hits) >= 1 and any("842" in h["text"] or "拉曼" in h["text"] for h in zh_hits)
    assert len(en_hits) >= 1 and any("28.4" in h["text"] for h in en_hits)
    assert len(species_hits) >= 1

    # Hypotheses include 1 empirical evidence record
    hyps = storage.list_research_hypotheses(pid)
    assert len(hyps) == 2
    empirical = [
        rec
        for h in hyps
        for rec in (h.get("review_history") or [])
        if rec.get("kind") == "empirical_evidence"
    ]
    assert len(empirical) == 1
    assert empirical[0]["verdict"] == "validated"

    # CSV exists, has required physical columns, and fits Arrhenius law cleanly
    project = storage.get_project(pid)
    csv_path = Path(project["cwd"]) / "data" / "fe_sac_pms_kinetics.csv"
    assert csv_path.is_file()
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) >= 15
    for col in ("Time (min)", "C/C0_FeSAC", "C/C0_NC", "Temp (K)", "k_obs (min^-1)"):
        assert col in rows[0]

    # Arrhenius regression at pH 6.8: ln(k_obs) vs 1/T
    temp_k_map: dict[float, float] = {}
    for row in rows:
        if float(row["pH"]) == pytest.approx(6.8):
            temp_k_map[float(row["Temp (K)"])] = float(row["k_obs (min^-1)"])
    temps = np.array(sorted(temp_k_map.keys()), dtype=float)
    ks = np.array([temp_k_map[t] for t in temps], dtype=float)
    inv_t = 1.0 / temps
    ln_k = np.log(ks)
    slope, intercept = np.polyfit(inv_t, ln_k, 1)
    ea_kj_mol = -slope * 8.314462618 / 1000.0
    r2 = float(np.corrcoef(inv_t, ln_k)[0, 1] ** 2)
    assert 26.0 <= ea_kj_mol <= 31.0
    assert r2 > 0.995


def test_04_sample_data_budget_under_150kb():
    sample_dir = onboarding_demo._sample_data_dir()
    total_bytes = sum(p.stat().st_size for p in sample_dir.rglob("*") if p.is_file())
    assert 1000 < total_bytes < 150 * 1024


# =============================================================================
# 2. Portable `.probelab.zip` Project Archive Export & Import + Security
# =============================================================================


def test_05_archive_full_roundtrip_export_and_import_remapped(commercial_env):
    client = commercial_env["client"]
    seeded = client.post("/api/onboarding/seed-demo").json()
    orig_pid = seeded["project_id"]
    orig_proj = storage.get_project(orig_pid)
    orig_cwd = Path(orig_proj["cwd"])

    # Add conversation + message + attached dummy PDF + secret in vault + secret in config
    conv = storage.create_conversation(title="Fe-N4/C 动力学复算", project_id=orig_pid)
    storage.add_message(conv["id"], "user", "请复算 Arrhenius 活化能。")
    pdf_path = orig_cwd / "papers" / "demo_paper.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_path.write_bytes(b"%PDF-1.4\n% ProbeLab synthetic test PDF\n%%EOF\n")
    papers = storage.list_project_papers(orig_pid)
    storage.update_project_paper(orig_pid, papers[0]["id"], local_pdf_path=str(pdf_path))

    infra.save_secret(name="OPENAI_TEST_SECRET", value="sk-vault-supersecret-987654321", note="test")
    cfg = config.load_config()
    cfg.chat.api_key = "sk-config-secret-123456789"
    config.save_config(cfg)

    # Export
    exp_resp = client.get(f"/api/projects/{orig_pid}/archive/export")
    assert exp_resp.status_code == 200
    assert exp_resp.headers["content-type"] == "application/zip"
    assert ".probelab.zip" in exp_resp.headers["content-disposition"]
    archive_bytes = exp_resp.content

    # Inspect archive: manifest integrity, ZERO host paths, ZERO secrets
    home_str = str(Path.home().resolve())
    with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as zf:
        names = set(zf.namelist())
        assert "manifest.json" in names
        assert "db_snapshot.json" in names
        assert "workspace/data/fe_sac_pms_kinetics.csv" in names
        assert "workspace/papers/demo_paper.pdf" in names

        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["format"] == "probelab-project-archive"
        assert manifest["schema_version"] == 1
        assert "db_snapshot.json" in manifest["file_hashes"]

        for member in names:
            raw_text = zf.read(member).decode("utf-8", errors="ignore")
            assert str(orig_cwd) not in raw_text
            assert home_str not in raw_text
            assert "sk-vault-supersecret-987654321" not in raw_text
            assert "sk-config-secret-123456789" not in raw_text
            assert "secrets_vault" not in raw_text

    # Import into same DB -> must allocate brand-new project_id & remap all sub-IDs cleanly
    imp_resp = client.post(
        "/api/projects/archive/import",
        files={"file": ("demo.probelab.zip", archive_bytes, "application/zip")},
    )
    assert imp_resp.status_code == 200
    imp = imp_resp.json()
    assert imp["ok"] is True
    new_pid = imp["project_id"]
    assert new_pid != orig_pid
    assert imp["verified_files"] >= 4
    assert imp["imported_counts"]["project_papers"] == 3
    assert imp["imported_counts"]["research_hypotheses"] == 2
    assert imp["imported_counts"]["knowledge_cards"] == 2
    assert imp["imported_counts"]["paper_projects"] == 1
    assert imp["imported_counts"]["conversations"] == 1
    assert imp["imported_counts"]["messages"] == 1

    # Verify disk files and rebuilt FTS search on the imported project
    new_proj = storage.get_project(new_pid)
    new_cwd = Path(new_proj["cwd"])
    assert (new_cwd / "data" / "fe_sac_pms_kinetics.csv").is_file()
    assert (new_cwd / "papers" / "demo_paper.pdf").is_file()

    imported_papers = storage.list_project_papers(new_pid)
    assert len(imported_papers) == 3
    assert {p["id"] for p in imported_papers}.isdisjoint({p["id"] for p in papers})
    pdf_linked = [p for p in imported_papers if p.get("local_pdf_path")]
    assert len(pdf_linked) == 1
    assert Path(pdf_linked[0]["local_pdf_path"]).is_file()
    assert Path(pdf_linked[0]["local_pdf_path"]).resolve().is_relative_to(new_cwd.resolve())

    # FTS rebuilt for new project_id
    assert len(storage.search_paper_chunks(new_pid, "原位拉曼")) >= 1
    assert len(storage.search_paper_chunks(new_pid, "peroxymonosulfate")) >= 1


def test_06_archive_export_skips_bloat_and_sensitive_files(commercial_env):
    client = commercial_env["client"]
    proj = storage.create_project("Skip Filter Project")
    cwd = Path(proj["cwd"])
    (cwd / "notes.md").write_text("# Clean note\n", encoding="utf-8")
    for rel in (
        ".git/config",
        "node_modules/pkg/index.js",
        ".venv/pyvenv.cfg",
        "__pycache__/mod.pyc",
        ".vault.key",
        ".env",
    ):
        p = cwd / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("SHOULD_NOT_EXPORT", encoding="utf-8")

    resp = client.get(f"/api/projects/{proj['id']}/archive/export")
    assert resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
        names = set(zf.namelist())
        assert "workspace/notes.md" in names
        for forbidden in (".git", "node_modules", ".venv", "__pycache__", ".vault.key", ".env"):
            assert not any(forbidden in n for n in names)


def test_07_archive_export_missing_project_returns_404(commercial_env):
    resp = commercial_env["client"].get("/api/projects/nonexistent_id_999/archive/export")
    assert resp.status_code == 404


@pytest.mark.parametrize(
    "bad_member",
    [
        "../evil.txt",
        "/etc/passwd",
        r"C:\Windows\win.ini",
        "workspace/../../escape.txt",
        r"workspace\..\backslash_escape.txt",
    ],
)
def test_08_archive_rejects_zip_slip_variants(commercial_env, bad_member):
    client = commercial_env["client"]
    before_projects = len(storage.list_projects())

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(bad_member, "malicious")
    resp = client.post(
        "/api/projects/archive/import",
        files={"file": ("slip.probelab.zip", buf.getvalue(), "application/zip")},
    )
    assert resp.status_code == 400
    assert len(storage.list_projects()) == before_projects


def test_09_archive_rejects_symlink_entry(commercial_env):
    client = commercial_env["client"]
    before_projects = len(storage.list_projects())

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("workspace/link.txt")
        info.create_system = 3  # Unix
        info.external_attr = (0o120777 << 16)  # POSIX S_IFLNK
        zf.writestr(info, "/etc/passwd")

    resp = client.post(
        "/api/projects/archive/import",
        files={"file": ("symlink.probelab.zip", buf.getvalue(), "application/zip")},
    )
    assert resp.status_code == 400
    assert "符号链接" in resp.json()["detail"]
    assert len(storage.list_projects()) == before_projects


def test_10_archive_rejects_sha256_tampering_with_zero_residue(commercial_env):
    client = commercial_env["client"]
    seeded = client.post("/api/onboarding/seed-demo").json()
    valid_zip = client.get(f"/api/projects/{seeded['project_id']}/archive/export").content

    # Tamper 1 byte in CSV inside zip without updating manifest.json
    tampered_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(valid_zip), "r") as zin, zipfile.ZipFile(
        tampered_buf, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "workspace/data/fe_sac_pms_kinetics.csv":
                data = data + b"\n# tampered\n"
            zout.writestr(item, data)

    before_projects = len(storage.list_projects())
    before_ws_dirs = set(Path(commercial_env["workspaces_dir"]).iterdir())

    resp = client.post(
        "/api/projects/archive/import",
        files={"file": ("tampered.probelab.zip", tampered_buf.getvalue(), "application/zip")},
    )
    assert resp.status_code == 400
    assert "SHA-256" in resp.json()["detail"]
    assert len(storage.list_projects()) == before_projects
    assert set(Path(commercial_env["workspaces_dir"]).iterdir()) == before_ws_dirs


def test_11_archive_rejects_zip_bomb_single_file_and_max_entries(commercial_env):
    client = commercial_env["client"]
    before_projects = len(storage.list_projects())

    # (a) Oversized single file (52 MB of zeros compresses to ~52 KB)
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("workspace/bomb.bin", b"\x00" * (52 * 1024 * 1024))
    resp_size = client.post(
        "/api/projects/archive/import",
        files={"file": ("bomb.probelab.zip", bomb_buf.getvalue(), "application/zip")},
    )
    assert resp_size.status_code == 400
    assert len(storage.list_projects()) == before_projects

    # (b) Too many entries (> MAX_ARCHIVE_ENTRIES = 2000)
    many_buf = io.BytesIO()
    with zipfile.ZipFile(many_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx in range(2005):
            zf.writestr(f"workspace/f_{idx:04d}.txt", "x")
    resp_entries = client.post(
        "/api/projects/archive/import",
        files={"file": ("many.probelab.zip", many_buf.getvalue(), "application/zip")},
    )
    assert resp_entries.status_code == 400
    assert "条目数" in resp_entries.json()["detail"]
    assert len(storage.list_projects()) == before_projects


# =============================================================================
# 3. Redacted Diagnostics Bundle & Offline Version Check
# =============================================================================


def test_12_diagnostics_bundle_strict_zero_plaintext_redaction(commercial_env):
    client = commercial_env["client"]
    runtime_dir = commercial_env["runtime_dir"]
    host_user = getpass.getuser()

    # Seed sensitive config values + custom privacy term + sensitive log lines
    cfg = config.load_config()
    cfg.chat.api_key = "sk-live-secret999999"
    cfg.model_pool.append(
        config.ModelProfile(
            id="pool-test",
            name="Test Pool",
            api_key="sk-pool-secret888888",
            model="gpt-4o",
        )
    )
    cfg.privacy.custom_terms.append(
        config.PrivacyTermRule(term="TOP_SECRET_CATALYST_X", category="compound")
    )
    config.save_config(cfg)

    log_dir = runtime_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "backend.log"
    log_file.write_text(
        "\n".join(
            [
                "2027-01-01 INFO boot ok",
                "2027-01-01 WARN failed key sk-live-secret999999 with Authorization: Bearer tok-xyz-secret99",
                f"2027-01-01 DEBUG loaded file C:\\Users\\{host_user}\\Documents\\TOP_SECRET_CATALYST_X.csv",
                "2027-01-01 INFO user researcher@example.edu connected from 192.168.10.42",
                "2027-01-01 INFO testing confidential catalyst TOP_SECRET_CATALYST_X batch 4",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    resp = client.get("/api/diagnostics/bundle")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    assert "probelab-diagnostics-" in resp.headers["content-disposition"]

    forbidden_substrings = [
        "sk-live-secret999999",
        "sk-pool-secret888888",
        "tok-xyz-secret99",
        "TOP_SECRET_CATALYST_X",
        "researcher@example.edu",
        "192.168.10.42",
        "api_key_preview",
        f"C:\\Users\\{host_user}",
        str(Path.home().resolve()),
    ]

    with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
        names = set(zf.namelist())
        assert {
            "system_info.json",
            "config_redacted.json",
            "db_summary.json",
            "recent_logs_redacted.txt",
        }.issubset(names)

        for member in names:
            content = zf.read(member).decode("utf-8")
            for forbidden in forbidden_substrings:
                assert forbidden not in content, f"Leaked {forbidden!r} inside {member}"

        cfg_dump = json.loads(zf.read("config_redacted.json").decode("utf-8"))
        assert cfg_dump["chat"]["has_api_key"] is True
        assert "api_key" not in cfg_dump["chat"]
        assert cfg_dump["privacy"]["custom_terms_count"] == 1
        assert "custom_terms" not in cfg_dump["privacy"]

        db_sum = json.loads(zf.read("db_summary.json").decode("utf-8"))
        assert db_sum["integrity_ok"] is True
        assert db_sum["integrity_check"] == "ok"
        assert "projects" in db_sum["table_row_counts"]


def test_13_version_check_strictly_offline_by_default_and_local_only(commercial_env, monkeypatch):
    client = commercial_env["client"]

    def _forbid_network(*args, **kwargs):
        raise AssertionError("Offline version check MUST NEVER perform outbound network requests!")

    monkeypatch.setattr(urllib.request, "urlopen", _forbid_network)

    # Default allow_network=False
    r1 = client.get("/api/system/version-check")
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["status"] == "offline_skipped"
    assert d1["network_used"] is False
    assert d1["current_version"] == diagnostics_update.APP_VERSION

    # Even with allow_network=True and a manifest URL configured, local_only MUST block network
    cfg = config.load_config()
    cfg.privacy.mode = "local_only"
    config.save_config(cfg)
    monkeypatch.setenv("PROBELAB_UPDATE_MANIFEST_URL", "https://updates.probelab.app/manifest.json")

    r2 = client.get("/api/system/version-check?allow_network=true")
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["status"] == "offline_skipped"
    assert d2["network_used"] is False


def test_14_version_check_manifest_semver_and_https_rejection():
    sha = "a" * 64
    same = diagnostics_update.evaluate_update_manifest(
        "1.1.0",
        {
            "latest_version": "1.1.0",
            "release_notes": "Current stable",
            "download_url": "https://downloads.probelab.app/probelab-1.1.0.exe",
            "sha256": sha,
        },
    )
    assert same["status"] == "up_to_date"
    assert same["update_available"] is False

    newer = diagnostics_update.evaluate_update_manifest(
        "1.1.0",
        {
            "latest_version": "1.2.0",
            "release_notes": "Added portable archive and offline licensing",
            "download_url": "https://downloads.probelab.app/probelab-1.2.0.exe",
            "sha256": sha,
        },
    )
    assert newer["status"] == "update_available"
    assert newer["update_available"] is True
    assert newer["latest_version"] == "1.2.0"
    assert newer["download_url"].startswith("https://")
    assert newer["sha256"] == sha

    # Prerelease < final release
    rc_cmp = diagnostics_update.evaluate_update_manifest("1.2.0-rc.1", {"latest_version": "1.2.0"})
    assert rc_cmp["status"] == "update_available"

    # Non-HTTPS http:// download URL MUST be rejected
    with pytest.raises(ValueError, match="https://"):
        diagnostics_update.evaluate_update_manifest(
            "1.1.0",
            {
                "latest_version": "1.2.0",
                "download_url": "http://insecure.example.com/probelab-1.2.0.exe",
            },
        )


# =============================================================================
# 4. Pure-Stdlib RFC 8032 Ed25519 & HMAC-SHA256 Licensing Engine
# =============================================================================


@pytest.mark.parametrize(
    ("seed_hex", "pub_hex", "msg_hex", "sig_hex"),
    [
        # RFC 8032 Section 7.1 TEST 1 (empty message)
        (
            "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
            "",
            (
                "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
                "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
            ),
        ),
        # RFC 8032 Section 7.1 TEST 2 (1-byte message 0x72)
        (
            "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
            "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
            "72",
            (
                "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
                "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"
            ),
        ),
        # RFC 8032 Section 7.1 TEST 3 (2-byte message 0xaf82)
        (
            "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
            "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
            "af82",
            (
                "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
                "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"
            ),
        ),
    ],
)
def test_15_ed25519_rfc8032_official_test_vectors(seed_hex, pub_hex, msg_hex, sig_hex):
    seed = bytes.fromhex(seed_hex)
    expected_pub = bytes.fromhex(pub_hex)
    msg = bytes.fromhex(msg_hex)
    expected_sig = bytes.fromhex(sig_hex)

    derived_pub = licensing.ed25519_public_key_from_seed(seed)
    assert derived_pub == expected_pub

    sig = licensing.ed25519_sign(seed, msg)
    assert sig == expected_sig
    assert licensing.ed25519_verify(expected_pub, msg, sig) is True

    # Single-bit flip in signature MUST fail verification
    bad_sig = bytearray(sig)
    bad_sig[-1] ^= 0x01
    assert licensing.ed25519_verify(expected_pub, msg, bytes(bad_sig)) is False

    # Mutated message MUST fail verification
    assert licensing.ed25519_verify(expected_pub, msg + b"\x00", sig) is False


def test_16_ed25519_license_activate_status_and_delete_lifecycle(commercial_env, monkeypatch):
    client = commercial_env["client"]
    seed = bytes.fromhex("11" * 32)
    pubkey_hex = licensing.ed25519_public_key_from_seed(seed).hex()
    monkeypatch.setenv(
        "PROBELAB_LICENSE_ED25519_PUBKEYS",
        json.dumps({"test-ed25519-k1": pubkey_hex}),
    )

    # Default status without license.json -> community_default
    st0 = client.get("/api/license/status").json()
    assert st0["status"] == "community_default"
    assert st0["edition"] == "community"
    assert st0["entitlements"]["can_read_local_data"] is True
    assert st0["entitlements"]["can_export_archive"] is True
    assert st0["entitlements"]["can_export_paper"] is True
    assert st0["entitlements"]["can_run_offline_stats"] is True
    assert st0["entitlements"]["multi_model_council"] is False

    # Issue and activate real Ed25519 Pro license
    token = licensing.issue_ed25519_license(
        seed=seed,
        edition="pro",
        licensee="Catalysis Research Group",
        seats=3,
        expires_at="2099-12-31T23:59:59Z",
        key_id="test-ed25519-k1",
    )
    act = client.post("/api/license/activate", json={"license_key": token})
    assert act.status_code == 200
    act_body = act.json()
    assert act_body["ok"] is True
    assert act_body["status"] == "active"
    assert act_body["edition"] == "pro"
    assert act_body["licensee"] == "Catalysis Research Group"
    assert act_body["seats"] == 3
    assert act_body["entitlements"]["multi_model_council"] is True
    assert act_body["entitlements"]["max_parallel_agents"] == 6

    # Persisted under PROBELAB_DATA_DIR/license.json
    lic_file = commercial_env["data_dir"] / "license.json"
    assert lic_file.is_file()

    # Subsequent GET reads and verifies offline
    st1 = client.get("/api/license/status").json()
    assert st1["status"] == "active"
    assert st1["edition"] == "pro"
    assert st1["offline_verified"] is True

    # DELETE reverts cleanly to community
    dl = client.delete("/api/license")
    assert dl.status_code == 200
    assert dl.json()["removed"] is True
    assert dl.json()["edition"] == "community"
    assert not lic_file.is_file()


def test_17_hmac_sha256_license_lab_entitlements(commercial_env, monkeypatch):
    client = commercial_env["client"]
    monkeypatch.setenv("PROBELAB_LICENSE_HMAC_SECRET", "enterprise-internal-hmac-secret-2027")

    token = licensing.issue_hmac_license(
        secret="enterprise-internal-hmac-secret-2027",
        edition="lab",
        licensee="State Key Lab of Catalysis",
        seats=12,
        expires_at="2099-06-30T00:00:00Z",
        key_id="default",
    )
    resp = client.post("/api/license/activate", json={"license_key": token})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "active"
    assert body["edition"] == "lab"
    assert body["alg"] == "hmac-sha256"
    assert body["entitlements"]["team_seat_management"] is True
    assert body["entitlements"]["max_parallel_agents"] == 16
    assert body["entitlements"]["can_read_local_data"] is True
    assert body["entitlements"]["can_export_archive"] is True


def test_18_license_single_byte_tamper_rejected_and_preserves_local_rights(commercial_env, monkeypatch):
    client = commercial_env["client"]
    seed = bytes.fromhex("22" * 32)
    pubkey_hex = licensing.ed25519_public_key_from_seed(seed).hex()
    monkeypatch.setenv(
        "PROBELAB_LICENSE_ED25519_PUBKEYS",
        json.dumps({"tamper-k1": pubkey_hex}),
    )

    valid_token = licensing.issue_ed25519_license(
        seed=seed,
        edition="pro",
        licensee="Honest Lab",
        seats=1,
        expires_at="2099-12-31T23:59:59Z",
        key_id="tamper-k1",
    )
    prefix, payload_b64, sig_b64 = valid_token.split(".")

    # Tamper 1 character in signature
    flipped_char = "A" if sig_b64[0] != "A" else "B"
    tampered_sig_token = f"{prefix}.{payload_b64}.{flipped_char}{sig_b64[1:]}"
    r1 = client.post("/api/license/activate", json={"license_key": tampered_sig_token})
    assert r1.status_code == 400
    assert "签名" in r1.json()["detail"]

    # Tamper payload (attempting privilege escalation from pro -> lab)
    payload_obj = json.loads(licensing._b64url_decode(payload_b64).decode("utf-8"))
    payload_obj["edition"] = "lab"
    forged_payload_b64 = licensing._b64url_encode(
        json.dumps(payload_obj, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    forged_token = f"{prefix}.{forged_payload_b64}.{sig_b64}"
    r2 = client.post("/api/license/activate", json={"license_key": forged_token})
    assert r2.status_code == 400

    # Even if a tampered license.json is placed on disk, status degrades gracefully & keeps ALL local rights
    lic_file = commercial_env["data_dir"] / "license.json"
    lic_file.write_text(json.dumps({"license_key": forged_token}), encoding="utf-8")
    st = client.get("/api/license/status").json()
    assert st["status"] == "invalid_signature"
    assert st["valid"] is False
    assert st["edition"] == "community"
    assert st["entitlements"]["can_read_local_data"] is True
    assert st["entitlements"]["can_export_archive"] is True
    assert st["entitlements"]["can_export_paper"] is True
    assert st["entitlements"]["can_run_offline_stats"] is True


def test_19_license_expired_degrades_to_community_without_data_lockout(commercial_env, monkeypatch):
    client = commercial_env["client"]
    seed = bytes.fromhex("33" * 32)
    pubkey_hex = licensing.ed25519_public_key_from_seed(seed).hex()
    monkeypatch.setenv(
        "PROBELAB_LICENSE_ED25519_PUBKEYS",
        json.dumps({"exp-k1": pubkey_hex}),
    )

    expired_token = licensing.issue_ed25519_license(
        seed=seed,
        edition="lab",
        licensee="Past Subscriber Lab",
        seats=5,
        issued_at="2020-01-01T00:00:00Z",
        expires_at="2021-01-01T00:00:00Z",
        key_id="exp-k1",
    )

    # Activating an already-expired token returns 400
    r_act = client.post("/api/license/activate", json={"license_key": expired_token})
    assert r_act.status_code == 400
    assert "过期" in r_act.json()["detail"]

    # An existing license.json that expires over time degrades gracefully to community while preserving ALL local rights
    lic_file = commercial_env["data_dir"] / "license.json"
    lic_file.write_text(json.dumps({"license_key": expired_token}), encoding="utf-8")
    st = client.get("/api/license/status").json()
    assert st["status"] == "expired"
    assert st["valid"] is False
    assert st["edition"] == "community"
    assert st["licensed_edition"] == "lab"
    assert st["entitlements"]["can_read_local_data"] is True
    assert st["entitlements"]["can_export_archive"] is True
    assert st["entitlements"]["can_export_paper"] is True
    assert st["entitlements"]["can_run_offline_stats"] is True
    assert st["entitlements"]["team_seat_management"] is False
