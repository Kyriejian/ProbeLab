"""Keep every test (including startup recovery) out of user data."""
import pytest

from app import config, storage


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    for name, value in {
        "RUNTIME_DIR": runtime,
        "CONFIG_PATH": runtime / "config.json",
        "WORKSPACES_DIR": tmp_path / "workspaces",
        "IMAGE_HISTORY_DIR": runtime / "images",
    }.items():
        monkeypatch.setattr(config, name, value)
    monkeypatch.setattr(storage, "DB_PATH", runtime / "tests.db")
    monkeypatch.setattr(storage, "WORKSPACES_DIR", config.WORKSPACES_DIR)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    config.save_config(config.AppConfig(default_workspace=str(config.WORKSPACES_DIR / "default")))
    storage.init_db()
