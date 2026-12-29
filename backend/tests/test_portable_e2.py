"""Batch E2 unit & integration tests: Windows portable / frozen path isolation,
external Python non-recursion guard, launcher port-conflict classification,
bundled script lookup, and old DB migration + backup/restore.
"""
from __future__ import annotations

import asyncio
import http.server
import json
import shutil
import socket
import sqlite3
import sys
import threading
from pathlib import Path

import pytest

import launch as app_launch
from app import config, storage
from app.agents import lab_workers, replication
from app.agents.tools import ToolExecutor
from app.skills import importer as skill_importer


def test_frozen_data_root_separates_from_bundle_and_honors_explicit_env(tmp_path, monkeypatch):
    fake_bundle = tmp_path / "bundle_internal"
    fake_bundle.mkdir()
    fake_local = tmp_path / "FakeLocalAppData"
    monkeypatch.setattr(config, "IS_FROZEN", True)
    monkeypatch.delenv("PROBELAB_DATA_DIR", raising=False)
    monkeypatch.delenv("DEEPLAB_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(fake_local))

    default_root = config.resolve_data_root(fake_bundle)
    assert default_root != fake_bundle.resolve()
    assert default_root == (fake_local / "ProbeLab" / "data").resolve()

    explicit_dir = tmp_path / "explicit_data_dir"
    monkeypatch.setenv("PROBELAB_DATA_DIR", str(explicit_dir))
    assert config.resolve_data_root(fake_bundle) == explicit_dir.resolve()


def test_frozen_forbids_recursive_host_exe_as_python(tmp_path, monkeypatch):
    fake_exe = tmp_path / "ProbeLab.exe"
    fake_exe.write_bytes(b"MZ")
    monkeypatch.setattr(config, "IS_FROZEN", True)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.delenv("PROBELAB_PYTHON", raising=False)
    monkeypatch.setattr(shutil, "which", lambda _name: str(fake_exe))

    assert config.resolve_external_python() is None

    monkeypatch.setattr("app.agents.tools.IS_FROZEN", True)
    monkeypatch.setattr("app.agents.tools.resolve_external_python", config.resolve_external_python)
    ws = tmp_path / "ws"
    ws.mkdir()
    executor = ToolExecutor(ws)

    env_info = json.loads(executor._tool_inspect_environment())
    assert env_info["frozen_portable"] is True
    assert env_info["external_python_available"] is False
    assert env_info["python_executable"] == ""

    with pytest.raises(ValueError, match="便携版|递归启动"):
        asyncio.run(executor._tool_run_python({"code": "print('should never run')"}))

    monkeypatch.setattr(lab_workers, "IS_FROZEN", True)
    monkeypatch.setattr(lab_workers, "resolve_external_python", lambda: None)
    assert lab_workers.installed("ocr") is False
    assert lab_workers.installed("training") is False
    with pytest.raises(ValueError, match="便携版"):
        asyncio.run(lab_workers.execute("ocr", {}, b"", 5))


def test_read_bundled_agent_script_works_when_module_is_frozen_pyc(tmp_path, monkeypatch):
    fake_app_root = tmp_path / "frozen_internal"
    bundled = fake_app_root / "bundled_scripts"
    bundled.mkdir(parents=True)
    expected = b"# standalone reproduce script\nprint('ok')\n"
    (bundled / "replicate_stats.py").write_bytes(expected)
    monkeypatch.setattr(config, "APP_ROOT", fake_app_root)

    data = config.read_bundled_agent_script("replicate_stats.py", fallback_file=str(tmp_path / "missing.pyc"))
    assert data == expected


def test_frozen_disables_dev_cache_and_writes_skills_to_user_data(tmp_path, monkeypatch):
    monkeypatch.delenv("PROBELAB_DISABLE_DEV_SAMPLE_CACHE", raising=False)
    monkeypatch.setattr(replication, "IS_FROZEN", True)
    assert replication._dev_cache_enabled() is False

    monkeypatch.setattr(skill_importer, "IS_FROZEN", True)
    monkeypatch.setattr(skill_importer, "USER_SKILLS_DIR", tmp_path / "user_data" / "skills")
    monkeypatch.setattr(skill_importer, "DEFAULT_SKILLS_DIR", tmp_path / "readonly_bundle" / "skills")
    assert skill_importer._install_target_dir() == tmp_path / "user_data" / "skills"


def test_launcher_port_conflict_classification_and_refuses_foreign_service():
    fp_a = "aaaaaaaaaaaaaaaa"
    fp_b = "bbbbbbbbbbbbbbbb"

    assert (
        app_launch.classify_port_conflict(
            {"ok": True, "app": "probelab", "version": "2.0.0", "data_root_fingerprint": fp_a},
            fp_a,
            "main",
            True,
        )
        == "same_instance"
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
        app_launch.classify_port_conflict({"ok": True, "service": "foreign-app"}, fp_a, "main", True)
        == "other_service"
    )
    assert app_launch.classify_port_conflict(None, fp_a, "main", True) == "other_service"

    # Real foreign HTTP service occupying a loopback port: launcher must exit 1 and NOT disturb it
    class _ForeignHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"ok": True, "service": "other-local-tool"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ForeignHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        rc = app_launch.main(["--port", str(port), "--no-open"])
        assert rc == 1
        # Verify the foreign server is still alive and answering
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            pass
    finally:
        srv.shutdown()
        srv.server_close()


def test_legacy_db_migration_and_backup_restore_roundtrip(tmp_path, monkeypatch):
    data_root = tmp_path / "portable_data"
    runtime_dir = data_root / "runtime"
    ws_dir = data_root / "workspaces"
    runtime_dir.mkdir(parents=True)
    ws_dir.mkdir(parents=True)
    db_path = runtime_dir / "deeplab.sqlite3"

    # Seed minimal pre-release legacy schema (projects + conversations only)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            cwd TEXT NOT NULL,
            description TEXT DEFAULT '',
            created_at REAL NOT NULL
        );
        INSERT INTO projects (id, name, cwd, description, created_at)
        VALUES ('legacy_proj', '旧版迁移测试项目', 'legacy_ws', 'from old db', 1700000000.0);
        """
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(config, "DATA_ROOT", data_root)
    monkeypatch.setattr(config, "RUNTIME_DIR", runtime_dir)
    monkeypatch.setattr(config, "WORKSPACES_DIR", ws_dir)
    monkeypatch.setattr(config, "CONFIG_PATH", runtime_dir / "config.json")
    monkeypatch.setattr(config, "IMAGE_HISTORY_DIR", runtime_dir / "image_history")
    monkeypatch.setattr(storage, "RUNTIME_DIR", runtime_dir)
    monkeypatch.setattr(storage, "WORKSPACES_DIR", ws_dir)
    monkeypatch.setattr(storage, "DB_PATH", db_path)

    # First & second idempotent migration
    storage.init_db()
    storage.init_db()
    projects = storage.list_projects()
    assert any(p["id"] == "legacy_proj" and p["name"] == "旧版迁移测试项目" for p in projects)

    # Backup data root -> mutate DB -> restore backup -> verify recovery
    backup_dir = tmp_path / "backup_data"
    shutil.copytree(data_root, backup_dir)

    extra = storage.create_project("临时新增项目")
    assert any(p["id"] == extra["id"] for p in storage.list_projects())

    # Simulate restore by replacing data_root with backup_dir
    shutil.rmtree(data_root)
    shutil.copytree(backup_dir, data_root)
    storage.init_db()
    restored_ids = {p["id"] for p in storage.list_projects()}
    assert "legacy_proj" in restored_ids
    assert extra["id"] not in restored_ids
