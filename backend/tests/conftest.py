"""Keep every test (including startup recovery) out of user data, and provide clean-checkout sample fallback."""
from pathlib import Path

import pytest

from app import config, storage
from app.agents import fulltext, replication
from _clean_checkout_fixtures import build_synthetic_horst_sample, has_real_round6_sample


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

    # On a clean CI checkout where gitignored runtime/round6-source/ does not exist,
    # synthesize an exact-geometry Horst-compatible PDF/CSV sample in tmp_path so
    # offline replication tests still run end-to-end without copyrighted files or network.
    if not has_real_round6_sample():
        pdf_bytes, csv_bytes = build_synthetic_horst_sample()
        ci_cache = tmp_path / "ci_sample_cache"
        ci_cache.mkdir(parents=True, exist_ok=True)
        (ci_cache / "paper.pdf").write_bytes(pdf_bytes)
        (ci_cache / "penguins.csv").write_bytes(csv_bytes)
        monkeypatch.setattr(fulltext, "PDF_HASH", fulltext.checksum(pdf_bytes))
        monkeypatch.setattr(fulltext, "CSV_HASH", fulltext.checksum(csv_bytes))
        monkeypatch.setattr(replication, "_cache_dir", lambda: Path(ci_cache))

    config.save_config(config.AppConfig(default_workspace=str(config.WORKSPACES_DIR / "default")))
    storage.init_db()
