"""Round 5+6 pre-release security, frozen-mode, crypto, packaging, and scientific edge-case hardening tests."""
from __future__ import annotations

import asyncio
import datetime
import importlib.util
import io
import json
import math
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import config, storage
from app.agents import (
    claim_entailment,
    data_profiler,
    diagnostics_update,
    licensing,
    project_archive,
    pub_figure,
    runtime,
    self_healing_repro,
    stats_engine,
)
from app.agents.tools import ToolExecutor
from app.files.workspace_fs import resolve_safe_path
from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_script_module(rel_path: str, name: str):
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# P0-1 & P0-2: Sandbox, custom_script ban, frozen Python guard, single CSV parse
# ---------------------------------------------------------------------------


def test_01_frozen_mode_forbids_sys_executable_fallback_everywhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ds = tmp_path / "data.csv"
    ds.write_text("x,y\n1,2\n2,4\n3,6\n", encoding="utf-8")

    monkeypatch.setattr(config, "IS_FROZEN", True)
    monkeypatch.setattr(config, "resolve_external_python", lambda: None)

    with pytest.raises(RuntimeError, match="未检测到外部 Python 解释器"):
        self_healing_repro._resolve_python_executable()

    # REST endpoint must return 400 gracefully (never 500 or recursive spawn)
    with TestClient(app) as client:
        resp = client.post(
            "/api/repro/self-healing-run",
            files={"file": ("data.csv", ds.read_bytes(), "text/csv")},
            data={
                "task_spec": json.dumps({"task_type": "linear_regression", "x_col": "x", "y_col": "y"}),
                "max_repairs": "1",
            },
        )
    assert resp.status_code == 400
    assert "未检测到外部 Python 解释器" in resp.json()["detail"]

    # Agent tool must return structured failure JSON with is_error=True
    ws = tmp_path / "agent_ws"
    ws.mkdir()
    (ws / "data.csv").write_text("x,y\n1,2\n2,4\n3,6\n", encoding="utf-8")
    executor = ToolExecutor(ws)
    out, is_error, _ = asyncio.run(
        executor.execute(
            "run_self_healing_analysis",
            {
                "file_path": "data.csv",
                "task_spec": {"task_type": "linear_regression", "x_col": "x", "y_col": "y"},
            },
        )
    )
    assert is_error is True
    parsed = json.loads(out)
    assert parsed["ok"] is False
    assert parsed["status"] == "failed"
    assert "未检测到外部 Python 解释器" in parsed["error"]


def test_02_custom_script_blocked_on_rest_tool_and_default_generator(tmp_path: Path) -> None:
    ds = tmp_path / "sample.csv"
    ds.write_text("x,y\n1,2\n2,4\n", encoding="utf-8")
    malicious_spec = {"task_type": "custom_script", "script": "print('pwned')"}

    # Default generator forbids custom_script and alias "custom"
    with pytest.raises(ValueError, match="custom_script"):
        self_healing_repro.generate_reproduce_script(ds, malicious_spec)
    with pytest.raises(ValueError, match="custom_script"):
        self_healing_repro.generate_reproduce_script(ds, {"task_type": "custom", "script": "print(1)"})

    # Explicit opt-in for internal tests still works
    generated = self_healing_repro.generate_reproduce_script(ds, malicious_spec, allow_custom_script=True)
    assert "print('pwned')" in generated

    # REST endpoint rejects custom_script with HTTP 400
    with TestClient(app) as client:
        resp = client.post(
            "/api/repro/self-healing-run",
            files={"file": ("sample.csv", ds.read_bytes(), "text/csv")},
            data={"task_spec": json.dumps(malicious_spec)},
        )
    assert resp.status_code == 400
    assert "custom_script" in resp.json()["detail"]

    # Agent tool rejects custom_script
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "sample.csv").write_text("x,y\n1,2\n2,4\n", encoding="utf-8")
    executor = ToolExecutor(ws)
    out, is_error, _ = asyncio.run(
        executor.execute("run_self_healing_analysis", {"file_path": "sample.csv", "task_spec": malicious_spec})
    )
    assert is_error is True
    assert "custom_script" in out


def test_03_runtime_document_only_policy_covers_self_healing_analysis() -> None:
    assert "run_self_healing_analysis" in runtime._CODE_EXECUTION_TOOLS
    assert "run_python" in runtime._CODE_EXECUTION_TOOLS
    assert "run_shell" in runtime._CODE_EXECUTION_TOOLS


def test_04_sandbox_env_isolated_and_single_csv_parse_on_repro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ds = tmp_path / "kinetics.csv"
    ds.write_text("x,y\n1,3\n2,5\n3,7\n4,9\n", encoding="utf-8")
    exec_dir = tmp_path / "sandbox_exec"
    exec_dir.mkdir()

    env = self_healing_repro._sandbox_env(ds, exec_dir / "results.json", exec_dir=exec_dir)
    host_home = str(Path.home().resolve())
    assert Path(env["HOME"]).resolve().is_relative_to(exec_dir.resolve())
    assert Path(env["USERPROFILE"]).resolve().is_relative_to(exec_dir.resolve())
    assert Path(env["TEMP"]).resolve().is_relative_to(exec_dir.resolve())
    assert Path(env["TMP"]).resolve().is_relative_to(exec_dir.resolve())
    assert env["HOME"] != host_home

    # Count in-process load_clean_table calls during a full REST self-healing run
    call_count = {"n": 0}
    orig_load = data_profiler.load_clean_table

    def _counting_load(*args: Any, **kwargs: Any) -> dict[str, Any]:
        call_count["n"] += 1
        return orig_load(*args, **kwargs)

    monkeypatch.setattr(data_profiler, "load_clean_table", _counting_load)
    monkeypatch.setattr(self_healing_repro, "load_clean_table", _counting_load)

    with TestClient(app) as client:
        resp = client.post(
            "/api/repro/self-healing-run",
            files={"file": ("kinetics.csv", ds.read_bytes(), "text/csv")},
            data={
                "task_spec": json.dumps({"task_type": "linear_regression", "x_col": "x", "y_col": "y"}),
                "max_repairs": "2",
            },
        )
    assert resp.status_code == 200
    assert resp.json()["passed"] is True
    assert call_count["n"] == 1, f"Expected single in-process CSV parse, got {call_count['n']}"


def test_05_sandbox_timeout_terminates_process_tree(tmp_path: Path) -> None:
    ds = tmp_path / "dummy.csv"
    ds.write_text("x,y\n1,2\n2,4\n", encoding="utf-8")
    spawner = (
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "time.sleep(30)\n"
    )
    report = self_healing_repro.run_self_healing_repro(
        ds,
        {"task_type": "custom_script", "script": spawner},
        max_repairs=0,
        timeout_sec=0.8,
        allow_custom_script=True,
    )
    assert report["status"] == "failed"
    assert report["diagnostics"]["error_class"] == "timeout_error"


# ---------------------------------------------------------------------------
# P0-3: workspace_fs.py UNC / NTLM & drive-relative path rejection before resolve()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_path",
    [
        r"\\attacker.example\share\secret.txt",
        "//attacker.example/share/secret.txt",
        r"\\?\C:\Windows\System32\drivers\etc\hosts",
        r"\\.\pipe\evil",
        "C:relative_escape.txt",
        "D:../escape.txt",
        r"C:\Windows\win.ini",
        "/etc/passwd",
        "../../outside.txt",
    ],
)
def test_06_workspace_fs_blocks_unc_and_drive_relative_before_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_path: str
) -> None:
    root = (tmp_path / "ws_root").resolve()
    root.mkdir(parents=True, exist_ok=True)

    orig_resolve = Path.resolve
    resolved_targets: list[str] = []

    def _spy_resolve(self: Path, strict: bool = False) -> Path:
        resolved_targets.append(str(self))
        return orig_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", _spy_resolve)
    with pytest.raises(ValueError, match="访问被拒绝"):
        resolve_safe_path(root, bad_path)

    # Ensure Path.resolve was NEVER invoked on the attacker path itself
    assert not any(
        "attacker.example" in t or "win.ini" in t or "relative_escape" in t or "pipe" in t
        for t in resolved_targets
    )


# ---------------------------------------------------------------------------
# P0-4: Project Archive unauthorized export, sensitive skips, ADS/reserved names, 413 streaming
# ---------------------------------------------------------------------------


def test_07_archive_export_blocks_arbitrary_host_and_cross_project_paths(tmp_path: Path) -> None:
    proj_a = storage.create_project("Project A")
    proj_b = storage.create_project("Project B")
    cwd_b = Path(proj_b["cwd"]).resolve()
    cross_pdf = cwd_b / "secret_b.pdf"
    cross_pdf.write_bytes(b"%PDF-1.4\n% SECRET_PROJECT_B\n%%EOF\n")

    host_secret = tmp_path / "host_secret.pdf"
    host_secret.write_bytes(b"%PDF-1.4\n% HOST_SECRET_OUTSIDE\n%%EOF\n")

    p1 = storage.upsert_project_paper(proj_a["id"], {"title": "Host Pointer Paper"})
    storage.update_project_paper(proj_a["id"], p1["id"], local_pdf_path=str(host_secret))
    p2 = storage.upsert_project_paper(proj_a["id"], {"title": "Cross Project Paper"})
    storage.update_project_paper(proj_a["id"], p2["id"], local_pdf_path=str(cross_pdf))

    # Also place sensitive credential files inside project A workspace
    cwd_a = Path(proj_a["cwd"]).resolve()
    for fname in (".env.production", "tls.pem", "private.key", "id_rsa", "aws_credentials.json", ".vault.key"):
        (cwd_a / fname).write_text("DO_NOT_EXPORT_SECRET", encoding="utf-8")
    (cwd_a / "clean.txt").write_text("safe research notes", encoding="utf-8")

    zip_bytes, _, _ = project_archive.export_project_archive_bytes(proj_a["id"])
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = set(zf.namelist())
        assert "workspace/clean.txt" in names
        assert not any(n.startswith("assets/") for n in names)
        for member in names:
            raw = zf.read(member).decode("utf-8", errors="ignore")
            assert "HOST_SECRET_OUTSIDE" not in raw
            assert "SECRET_PROJECT_B" not in raw
            assert "DO_NOT_EXPORT_SECRET" not in raw


def test_08_archive_export_enforces_size_limits() -> None:
    proj = storage.create_project("Oversize Export")
    cwd = Path(proj["cwd"]).resolve()
    (cwd / "big.bin").write_bytes(b"X" * 2048)

    with pytest.raises(project_archive.ArchiveValidationError, match="单文件导出上限"):
        project_archive.export_project_archive_bytes(proj["id"], max_file_bytes=1024)

    (cwd / "big.bin").write_bytes(b"X" * 600)
    (cwd / "big2.bin").write_bytes(b"Y" * 600)
    with pytest.raises(project_archive.ArchiveValidationError, match="总大小超过"):
        project_archive.export_project_archive_bytes(proj["id"], max_file_bytes=1024, max_total_bytes=1000)


@pytest.mark.parametrize(
    "bad_member",
    [
        "workspace/file.txt:hidden_ads",
        "workspace/bad_trailing_dot.",
        "workspace/bad_trailing_space ",
        "workspace/CON",
        "workspace/nul.txt",
        "workspace/AUX.csv",
        "workspace/PRN",
        "workspace/COM1.log",
        "workspace/LPT9.dat",
    ],
)
def test_09_archive_import_blocks_ads_trailing_and_windows_device_names(bad_member: str) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(bad_member, "payload")
    with pytest.raises(project_archive.ArchiveValidationError):
        project_archive.import_project_archive_bytes(buf.getvalue())


def test_10_archive_import_blocks_windows_case_collision() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("workspace/Data.csv", "a,b\n1,2\n")
        zf.writestr("workspace/data.csv", "a,b\n9,9\n")
    with pytest.raises(project_archive.ArchiveValidationError, match="大小写冲突"):
        project_archive.import_project_archive_bytes(buf.getvalue())


def test_11_streaming_upload_limits_return_413_and_profiler_size_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.main as main_mod

    # 1. Project archive streaming 413
    monkeypatch.setattr(project_archive, "MAX_ARCHIVE_UPLOAD_BYTES", 1024)
    with TestClient(app) as client:
        r_arch = client.post(
            "/api/projects/archive/import",
            files={"file": ("huge.probelab.zip", b"Z" * 2048, "application/zip")},
        )
    assert r_arch.status_code == 413

    # 2. Repro multipart streaming 413
    monkeypatch.setattr(main_mod, "_MAX_REPRO_UPLOAD_BYTES", 1024)
    with TestClient(app) as client:
        r_repro = client.post(
            "/api/repro/profile-csv",
            files={"file": ("big.csv", b"a,b\n" + b"1,2\n" * 400, "text/csv")},
        )
    assert r_repro.status_code == 413

    # 3. data_profiler.load_clean_table file size cap + route 413
    big_csv = tmp_path / "oversized.csv"
    big_csv.write_bytes(b"a,b\n" + b"1,2\n" * 500)
    monkeypatch.setattr(data_profiler, "MAX_TABULAR_FILE_BYTES", 512)
    with pytest.raises(ValueError, match="exceeds limit"):
        data_profiler.load_clean_table(big_csv)

    proj = storage.create_project("Big CSV Project")
    proj_csv = Path(proj["cwd"]).resolve() / "oversized.csv"
    proj_csv.write_bytes(big_csv.read_bytes())
    with TestClient(app) as client:
        r_prof = client.post(
            "/api/repro/profile-csv",
            json={"project_id": proj["id"], "file_path": "oversized.csv"},
        )
    assert r_prof.status_code == 413


# ---------------------------------------------------------------------------
# P0-5: Diagnostics 5 redaction categories, desktop-logs, _KEY_PACKAGES, SSRF
# ---------------------------------------------------------------------------


def test_12_diagnostics_redacts_all_five_categories_and_collects_desktop_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample_lines = "\n".join(
        [
            "Authorization: Basic dXNlcjpzdXBlcnNlY3JldA==",
            "Authorization: Token tok_alpha_987654321",
            'Authorization: Digest username="alice", realm="lab", nonce="abc", response="deadbeef1234"',
            "Authorization: Api-Key my-custom-header-key-999",
            "proxy=https://alice_user:p4ssw0rd_xyz@proxy.example.com:8443/v1",
            "req=https://api.example.com/data?key=qkey123&api_key=qapi456&token=qtok789&access_token=qacc111&secret=qsec222&password=qpwd333&safe=ok",
            "vendors AIzaSyD1234567890abcdefghijk ghp_1234567890abcdef1234 AKIAIOSFODNN7EXAMPLE hf_AbCdEfGhIjKlMnOpQr pplx-abcdef1234567890 xoxb-1234-5678-secret",
            r"winpath loaded C:\Users\John Doe\Documents\file.csv from disk",
            "macpath loaded /Users/John Doe/Library/Application Support/ProbeLab/data.csv ok",
        ]
    )

    redacted = diagnostics_update.redact_diagnostic_text(sample_lines)
    for leaked in (
        "dXNlcjpzdXBlcnNlY3JldA==",
        "tok_alpha_987654321",
        "deadbeef1234",
        "my-custom-header-key-999",
        "alice_user",
        "p4ssw0rd_xyz",
        "qkey123",
        "qapi456",
        "qtok789",
        "qacc111",
        "qsec222",
        "qpwd333",
        "AIzaSyD1234567890abcdefghijk",
        "ghp_1234567890abcdef1234",
        "AKIAIOSFODNN7EXAMPLE",
        "hf_AbCdEfGhIjKlMnOpQr",
        "pplx-abcdef1234567890",
        "xoxb-1234-5678-secret",
        "John Doe",
    ):
        assert leaked not in redacted, f"Secret/path leaked in diagnostic output: {leaked!r}\n{redacted}"

    assert "https://[REDACTED_USER]:[REDACTED_PASS]@proxy.example.com:8443/v1" in redacted
    assert "safe=ok" in redacted
    assert "[LOCAL_PATH_" in redacted

    # Verify desktop-logs collection
    data_dir = (tmp_path / "diag_data").resolve()
    desktop_logs = data_dir / "desktop-logs"
    desktop_logs.mkdir(parents=True)
    (desktop_logs / "probelab-desktop.log").write_text(
        "desktop boot token=ghp_1234567890abcdef1234 ok\n", encoding="utf-8"
    )
    monkeypatch.setenv("PROBELAB_DATA_DIR", str(data_dir))
    collected = diagnostics_update._collect_redacted_logs(config.load_config())
    assert "probelab-desktop.log" in collected
    assert "ghp_1234567890abcdef1234" not in collected

    # Verify _KEY_PACKAGES synced to real core deps
    pkgs = set(diagnostics_update._KEY_PACKAGES)
    for expected in ("Pillow", "defusedxml", "python-pptx", "pydicom", "nibabel"):
        assert expected in pkgs
    for removed in ("pymupdf", "matplotlib", "scipy"):
        assert removed not in pkgs


@pytest.mark.parametrize(
    "redirect_target",
    [
        "http://updates.probelab.app/manifest.json",
        "https://127.0.0.1/manifest.json",
        "https://localhost/manifest.json",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.1/internal.json",
        "https://192.168.1.1/router.json",
    ],
)
def test_13_version_check_ssrf_redirect_and_downgrade_blocked(redirect_target: str) -> None:
    handler = diagnostics_update._SafeHTTPSRedirectHandler()
    orig_req = urllib.request.Request("https://updates.probelab.app/manifest.json")
    with pytest.raises(ValueError):
        handler.redirect_request(orig_req, None, 302, "Found", {}, redirect_target)


def test_14_version_check_blocks_initial_private_ip_url(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = config.load_config()
    cfg.privacy.mode = "shield"
    config.save_config(cfg)
    monkeypatch.setenv("PROBELAB_UPDATE_MANIFEST_URL", "https://127.0.0.1:8443/manifest.json")
    res = diagnostics_update.check_system_version(allow_network=True)
    assert res["status"] == "offline_skipped"
    assert res["network_used"] is False


# ---------------------------------------------------------------------------
# P1-1: Licensing crypto, malformed seats/b64url, small-order pubkey, frozen lockdown
# ---------------------------------------------------------------------------


def test_15_licensing_malformed_seats_never_500_and_strict_b64url() -> None:
    seed = bytes.fromhex("44" * 32)
    pub_hex = licensing.ed25519_public_key_from_seed(seed).hex()

    # Craft a properly signed token whose seats field is "abc"
    bad_payload = {
        "edition": "pro",
        "licensee": "Test Lab",
        "seats": "abc",
        "issued_at": "2027-01-01T00:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
        "alg": "ed25519",
        "key_id": "k-seats",
    }
    p_b64 = licensing._b64url_encode(json.dumps(bad_payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = licensing.ed25519_sign(seed, f"PL1.{p_b64}".encode("ascii"))
    bad_seats_token = f"PL1.{p_b64}.{licensing._b64url_encode(sig)}"

    res = licensing.verify_license_token(bad_seats_token, ed25519_public_keys={"k-seats": pub_hex})
    assert res["valid"] is False
    assert res["status"] == "invalid_format"
    assert res["edition"] == "community"

    # Also test unsigned tampered token with seats="abc" -> must return invalid_signature, NOT 500
    forged_seats_token = f"PL1.{p_b64}.{licensing._b64url_encode(b'x' * 64)}"
    with TestClient(app) as client:
        resp = client.post("/api/license/activate", json={"license_key": forged_seats_token})
    assert resp.status_code == 400

    # Strict Base64URL rejection
    for bad_b64 in ("abc+def", "abc/def", "abc=def", "abc!def", "a"):
        with pytest.raises(ValueError):
            licensing._b64url_decode(bad_b64)


def test_16_licensing_rejects_small_order_ed25519_public_keys() -> None:
    # Identity point (0, 1) compressed = 0x01 followed by 31 zero bytes (order 1)
    identity_pk = bytes([1]) + bytes(31)
    # Order-2 point (0, p - 1) compressed = (p - 1) little-endian
    order2_pk = (licensing._ED_P - 1).to_bytes(32, "little")
    # Forge a signature with R = identity_pk and s = 0, which satisfies s*B == R + k*A on small-order A
    forged_sig = identity_pk + bytes(32)

    assert licensing.ed25519_verify(identity_pk, b"anything", forged_sig) is False
    assert licensing.ed25519_verify(order2_pk, b"anything", forged_sig) is False


def test_17_licensing_frozen_mode_blocks_env_bypass_and_hmac_no_default_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed = bytes.fromhex("55" * 32)
    pub_hex = licensing.ed25519_public_key_from_seed(seed).hex()

    # Default key_id aligned to probelab-prod-2027-ed25519
    default_tok = licensing.issue_ed25519_license(seed=seed, edition="pro", licensee="Prod Alignment")
    default_payload = json.loads(licensing._b64url_decode(default_tok.split(".")[1]).decode("utf-8"))
    assert default_payload["key_id"] == "probelab-prod-2027-ed25519"

    # Dev mode: HMAC must NOT fall back to "default" when key_id doesn't match
    monkeypatch.setattr(config, "IS_FROZEN", False)
    monkeypatch.setenv("PROBELAB_LICENSE_HMAC_SECRET", "dev-hmac-secret")
    other_kid_tok = licensing.issue_hmac_license(
        secret="dev-hmac-secret", edition="lab", licensee="Lab", key_id="unknown-kid"
    )
    r_no_fb = licensing.verify_license_token(other_kid_tok)
    assert r_no_fb["valid"] is False
    assert r_no_fb["status"] == "invalid_signature"

    # Frozen mode: ignore PROBELAB_LICENSE_ED25519_PUBKEYS and disable hmac-sha256
    monkeypatch.setattr(config, "IS_FROZEN", True)
    monkeypatch.setenv("PROBELAB_LICENSE_ED25519_PUBKEYS", json.dumps({"injected-k": pub_hex}))
    monkeypatch.setenv("PROBELAB_LICENSE_HMAC_SECRET", "dev-hmac-secret")

    ed_tok = licensing.issue_ed25519_license(
        seed=seed, edition="lab", licensee="Bypass Attempt", key_id="injected-k"
    )
    r_ed = licensing.verify_license_token(ed_tok)
    assert r_ed["valid"] is False
    assert r_ed["edition"] == "community"

    hmac_tok = licensing.issue_hmac_license(
        secret="dev-hmac-secret", edition="lab", licensee="Bypass Attempt", key_id="default"
    )
    r_hmac = licensing.verify_license_token(hmac_tok)
    assert r_hmac["valid"] is False
    assert r_hmac["edition"] == "community"

    # Naive UTC now & invalid issued_at check (dev mode)
    monkeypatch.setattr(config, "IS_FROZEN", False)
    naive_now = datetime.datetime(2027, 6, 1, 12, 0, 0)
    r_naive = licensing.verify_license_token(
        ed_tok,
        ed25519_public_keys={"injected-k": pub_hex},
        now=naive_now,
    )
    assert r_naive["valid"] is True

    bad_issued_tok = licensing.issue_ed25519_license(
        seed=seed,
        edition="pro",
        licensee="Bad Issued",
        issued_at="not-a-timestamp",
        key_id="injected-k",
    )
    r_bad_iss = licensing.verify_license_token(
        bad_issued_tok, ed25519_public_keys={"injected-k": pub_hex}
    )
    assert r_bad_iss["valid"] is False
    assert r_bad_iss["status"] == "invalid_format"


# ---------------------------------------------------------------------------
# P1-2, P1-3, P1-4: LaTeX injection, DPI cap & CJK font, stats_engine, entailment, 2027 tex
# ---------------------------------------------------------------------------


def test_18_save_to_paper_sanitizes_latex_label_injection() -> None:
    proj = storage.create_project("LaTeX Label Security")
    paper = storage.create_paper_project(project_id=proj["id"], title="Injection Guard")
    spec = {
        "figure_type": "scatter_fit",
        "preset": "nature_single",
        "data": {
            "x": [1, 2, 3, 4],
            "y": [2, 4, 6, 8],
            "fit_x": [1, 4],
            "fit_y": [2, 8],
        },
    }
    with TestClient(app) as client:
        resp = client.post(
            "/api/figures/save-to-paper",
            json={
                "paper_id": paper["id"],
                "spec": spec,
                "label": r"fig:evil}\write18{calc}\label{pwn",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    label = body["label"]
    assert label.startswith("fig:")
    assert "\\" not in label
    assert "{" not in label
    assert "}" not in label
    assert r"\write18" not in body["latex_snippet"]


def test_19_pub_figure_dpi_bounds_and_cjk_rendering(tmp_path: Path) -> None:
    spec = {
        "figure_type": "scatter_fit",
        "preset": "nature_single",
        "x_label": "反应时间 (min)",
        "y_label": "降解效率 (%)",
        "data": {
            "x": [0, 10, 20, 30],
            "y": [0, 45, 78, 94],
            "fit_x": [0, 10, 20, 30],
            "fit_y": [0, 44, 79, 95],
        },
    }
    for bad_dpi in (0, 10, 35, 1201, 50000):
        with pytest.raises(ValueError, match="36 and 1200"):
            pub_figure.render_png_preview_bytes(spec, dpi=bad_dpi)

    # Agent tool must also block excessive DPI (anti-OOM)
    executor = ToolExecutor(tmp_path / "fig_ws")
    out, is_error, _ = asyncio.run(
        executor.execute("render_publication_figure", {"spec": {**spec, "dpi": 99999}})
    )
    assert is_error is True
    assert "36 and 1200" in out

    # Valid CJK figure renders cleanly to 300 DPI PNG
    png = pub_figure.render_png_preview_bytes(spec, dpi=300)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert any("msyh" in c.lower() or "pingfang" in c.lower() or "noto" in c.lower() for c in pub_figure._CJK_FONT_CANDIDATES)


def test_20_stats_engine_equal_var_and_arrhenius_overflow_guard() -> None:
    # Equal-size, equal-variance data defaults to Student; equal_var=False MUST select Welch
    a = [10.0, 11.0, 12.0, 13.0, 14.0]
    b = [15.0, 16.0, 17.0, 18.0, 19.0]
    r_auto = stats_engine.ttest_independent(a, b)
    r_welch = stats_engine.ttest_independent(a, b, {"equal_var": False})
    assert r_auto["recommended"] == "Student"
    assert r_welch["recommended"] == "Welch"
    assert "Welch" in r_welch["report_snippet_en"]

    # Unequal-size data defaults to Welch; equal_var=True MUST select Student
    r_student = stats_engine.ttest_independent(a, b + [20.0], {"equal_var": True})
    assert r_student["recommended"] == "Student"

    # Arrhenius with huge ln_A (> 709.78 -> math.exp OverflowError): must NOT raise 500
    temps = [300.0, 310.0, 320.0, 330.0, 340.0]
    gas = 0.00831446261815324
    # Ea = 2500 kJ/mol -> ln(A) ~ 1000 so k stays reasonable while A overflows float64
    ks = [math.exp(1000.0 - 2500.0 / (gas * t)) for t in temps]
    r_arr = stats_engine.fit_scientific_model("arrhenius", temps, ks)
    assert r_arr["converged"] is True
    assert abs(r_arr["ln_A"] - 1000.0) < 1e-3
    assert abs(r_arr["params"]["ln_A"] - 1000.0) < 1e-3
    assert r_arr["params"]["A"] is None
    assert r_arr["param_ci95"]["A"] is None
    json.dumps(r_arr, allow_nan=False)

    # REST route also returns 200 (never 500)
    with TestClient(app) as client:
        resp = client.post("/api/stats/fit", json={"model_type": "arrhenius", "x": temps, "y": ks})
    assert resp.status_code == 200
    assert abs(resp.json()["ln_A"] - 1000.0) < 1e-3


def test_21_claim_entailment_acronym_soft_penalty_and_tool_shared_llm_judge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Claim uses acronym "PMS" whereas cited fulltext writes "peroxymonosulfate"
    tex = r"The Fe-N4/C catalyst activated PMS with a removal efficiency of 94.5\% \cite{demo2027}."
    bib = "@article{demo2027, title={Peroxymonosulfate activation}, author={Li, Hua}, year={2027}}"
    papers = [{"id": "p_pms", "title": "Peroxymonosulfate activation", "year": 2027, "fulltext_status": "ready"}]
    chunks = {
        "p_pms": [
            {
                "page_number": 3,
                "source_scope": "fulltext",
                "text": "The Fe-N4/C catalyst activated peroxymonosulfate with a removal efficiency of 94.5% under neutral pH.",
            }
        ]
    }
    report = claim_entailment.audit_paper_citations(tex, bib, papers, chunks)
    assert report["claims"][0]["verdict"] == "supported"
    assert len(report["claims"][0]["evidence"]) >= 1

    # Verify tools._tool_audit_manuscript_citations invokes shared LLM judge when use_llm=True & not local_only
    cfg = config.load_config()
    cfg.privacy.mode = "shield"
    cfg.chat.api_key = "sk-test-judge-key"
    cfg.chat.base_url = "https://api.openai.com/v1"
    config.save_config(cfg)

    judge_fn, local_only = claim_entailment.build_llm_citation_judge(cfg, use_llm=True)
    assert local_only is False
    assert callable(judge_fn)

    proj = storage.create_project("Tool LLM Judge")
    stored_p = storage.upsert_project_paper(proj["id"], papers[0])
    storage.replace_paper_chunks(proj["id"], stored_p["id"], chunks["p_pms"])
    paper_proj = storage.create_paper_project(
        project_id=proj["id"],
        title="Audit Tool Check",
        manuscript_tex=tex,
        references_bib=bib,
    )

    called = {"n": 0}

    def _fake_builder(_cfg: Any, *, use_llm: bool):
        assert use_llm is True

        def _judge(_claim: str, _ev: list[dict[str, Any]]) -> dict[str, Any]:
            called["n"] += 1
            return {"verdict": "supported", "confidence": 0.92, "quote_index": 0, "rationale": "Verified by judge."}

        return _judge, False

    monkeypatch.setattr(claim_entailment, "build_llm_citation_judge", _fake_builder)
    executor = ToolExecutor(proj["cwd"], project_id=proj["id"])
    out, is_error, _ = asyncio.run(
        executor.execute("audit_manuscript_citations", {"paper_id": paper_proj["id"], "use_llm": True})
    )
    assert is_error is False
    parsed = json.loads(out)
    assert parsed["mode"] == "hybrid_llm"
    assert called["n"] == 1

    # sample_manuscript.tex year updated to 2027
    sample_tex = (REPO_ROOT / "backend" / "app" / "sample_data" / "sample_manuscript.tex").read_text(encoding="utf-8")
    assert r"\date{2027}" in sample_tex
    assert r"\date{2026}" not in sample_tex


# ---------------------------------------------------------------------------
# Packaging scripts sync: terminal hidden-import, docx/pptx collect-data, sample_data, diagnostics APP_VERSION
# ---------------------------------------------------------------------------


def test_22_packaging_scripts_include_terminal_docx_pptx_sample_data_and_version_sync(
    tmp_path: Path,
) -> None:
    # 1. scripts/build_desktop.py
    bd_mod = _load_script_module("scripts/build_desktop.py", "build_desktop_hardening_test")
    assert "terminal" in bd_mod.BACKEND_SCAN_PACKAGES
    found = bd_mod._discover_backend_hidden_imports(REPO_ROOT / "backend")
    assert "app.terminal.ws_shell" in found
    bd_src = (REPO_ROOT / "scripts" / "build_desktop.py").read_text(encoding="utf-8")
    assert '"--collect-data",\n        "docx"' in bd_src
    assert '"--collect-data",\n        "pptx"' in bd_src

    # 2. scripts/installers/build_app.py
    ba_mod = _load_script_module("scripts/installers/build_app.py", "build_app_hardening_test")
    stage_src = tmp_path / "stage_src"
    (stage_src / "backend" / "app" / "agents").mkdir(parents=True)
    (stage_src / "backend" / "app" / "sample_data").mkdir(parents=True)
    (stage_src / "frontend" / "src").mkdir(parents=True)
    (stage_src / "frontend" / "dist").mkdir(parents=True)
    (stage_src / "backend" / "app" / "main.py").write_text('app = FastAPI(title="ProbeLab", version="1.0.0")\n', encoding="utf-8")
    (stage_src / "backend" / "app" / "config.py").write_text("# config placeholder\n", encoding="utf-8")
    (stage_src / "backend" / "launch.py").write_text('APP_VERSION = "1.0.0"\n', encoding="utf-8")
    (stage_src / "backend" / "app" / "agents" / "diagnostics_update.py").write_text(
        'APP_VERSION = "1.0.0"\n', encoding="utf-8"
    )
    (stage_src / "frontend" / "src" / "App.tsx").write_text(
        "const [appVersion, setAppVersion] = useState('1.0.0');\n", encoding="utf-8"
    )
    (stage_src / "frontend" / "package.json").write_text('{"version": "1.0.0"}\n', encoding="utf-8")

    align = ba_mod.align_version_and_platform_compat(stage_src, "1.2.3")
    assert any("diagnostics_update.py" in c for c in align["changes"])
    assert 'APP_VERSION = "1.2.3"' in (
        stage_src / "backend" / "app" / "agents" / "diagnostics_update.py"
    ).read_text(encoding="utf-8")

    # Verify _copy_whitelisted_resources copies sample_data
    (stage_src / "frontend" / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")
    (stage_src / "backend" / "app" / "sample_data" / "demo_catalog.json").write_text("{}", encoding="utf-8")
    for slug in ba_mod.BUILTIN_SKILL_SLUGS:
        sd = stage_src / "skills" / slug
        sd.mkdir(parents=True)
        (sd / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    for fname in ba_mod.BUNDLED_AGENT_SCRIPTS:
        (stage_src / "backend" / "app" / "agents" / fname).write_text("# script\n", encoding="utf-8")

    staging_res = tmp_path / "staging_res"
    counts = ba_mod._copy_whitelisted_resources(stage_src, staging_res)
    assert counts["sample_data_files"] == 1
    assert (staging_res / "sample_data" / "demo_catalog.json").is_file()

    # 3. scripts/build_portable_win.py
    bp_mod = _load_script_module("scripts/build_portable_win.py", "build_portable_hardening_test")
    dst_sample = tmp_path / "portable_sample_data"
    copied = bp_mod._copy_whitelisted_sample_data(dst_sample)
    assert len(copied) >= 1
    assert any(p.endswith("demo_catalog.json") for p in copied)
    bp_src = (REPO_ROOT / "scripts" / "build_portable_win.py").read_text(encoding="utf-8")
    assert ";sample_data" in bp_src
