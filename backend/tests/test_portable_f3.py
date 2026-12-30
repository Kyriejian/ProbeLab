"""Portable version consistency & allowlist unit tests (unified to 1.1.0)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

import launch as app_launch
from app.main import app as fastapi_app

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_VERSION = "1.1.0"


def _load_build_script():
    script_path = REPO_ROOT / "scripts" / "build_portable_win.py"
    spec = importlib.util.spec_from_file_location("build_portable_win", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_unified_rc1_version_across_backend_frontend_desktop_and_builder():
    assert app_launch.APP_VERSION == EXPECTED_VERSION
    assert fastapi_app.version == EXPECTED_VERSION

    fe_pkg = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    desk_pkg = json.loads((REPO_ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))
    assert fe_pkg["version"] == EXPECTED_VERSION
    assert desk_pkg["version"] == EXPECTED_VERSION

    builder = _load_build_script()
    assert builder.DEFAULT_VERSION == EXPECTED_VERSION


def test_port_conflict_handles_rc1_and_cross_version_2_0_0():
    fp_a = "1111111111111111"
    fp_b = "2222222222222222"
    assert (
        app_launch.classify_port_conflict(
            {"ok": True, "app": "probelab", "version": EXPECTED_VERSION, "data_root_fingerprint": fp_a},
            fp_a,
            "main",
            True,
        )
        == "same_instance"
    )
    assert (
        app_launch.classify_port_conflict(
            {"ok": True, "app": "probelab", "version": "2.1.0-rc.1", "data_root_fingerprint": fp_b},
            fp_a,
            "main",
            True,
        )
        == "other_probelab"
    )
    assert (
        app_launch.classify_port_conflict(
            {"ok": True, "app": "probelab", "version": "2.0.0", "data_root_fingerprint": fp_b},
            fp_a,
            "main",
            True,
        )
        == "other_probelab"
    )
    assert (
        app_launch.classify_port_conflict(
            {"ok": True, "app": "probelab", "version": "1.8.0", "data_root_fingerprint": fp_b},
            fp_a,
            "main",
            True,
        )
        == "other_probelab"
    )
    for foreign_ver in ("0.1.0", "9.0.0"):
        assert (
            app_launch.classify_port_conflict(
                {"ok": True, "app": "probelab", "version": foreign_ver, "data_root_fingerprint": fp_b},
                fp_a,
                "main",
                True,
            )
            == "other_service"
        )


def test_portable_audit_rejects_gguf_weights_and_llama_server(tmp_path):
    builder = _load_build_script()
    tree = tmp_path / "ProbeLab"
    (tree / "_internal" / "frontend" / "dist").mkdir(parents=True)
    (tree / "_internal" / "bundled_scripts").mkdir(parents=True)
    (tree / "ProbeLab.exe").write_bytes(b"MZ")
    (tree / "_internal" / "frontend" / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")
    (tree / "_internal" / "bundled_scripts" / "replicate_stats.py").write_text("pass\n", encoding="utf-8")

    # Clean tree passes
    clean = builder._audit_portable_tree(tree)
    assert clean["file_count"] == 3

    # Adding a .gguf file fails audit
    bad_gguf = tree / "_internal" / "model.gguf"
    bad_gguf.write_bytes(b"GGUF")
    with pytest.raises(RuntimeError, match="\\.gguf"):
        builder._audit_portable_tree(tree)
    bad_gguf.unlink()

    # Adding llama-server.exe fails audit
    bad_srv = tree / "_internal" / "llama-server.exe"
    bad_srv.write_bytes(b"MZ")
    with pytest.raises(RuntimeError, match="llama-server"):
        builder._audit_portable_tree(tree)
