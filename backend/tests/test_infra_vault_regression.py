"""Regression tests for Secrets Vault dynamic RUNTIME_DIR initialization and isolation."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from app import config, storage
from app.agents import infra


def test_vault_key_initializes_under_current_runtime_dir_without_precreating(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """First-run vault key creation must dynamically create config.RUNTIME_DIR and never touch other dirs."""
    prev_runtime = Path(config.RUNTIME_DIR)
    prev_vault = prev_runtime / ".vault.key"
    prev_existed = prev_vault.exists()

    fresh_runtime = tmp_path / "brand_new_data" / "runtime"
    assert not fresh_runtime.exists()
    monkeypatch.setattr(config, "RUNTIME_DIR", fresh_runtime)

    token = infra.encrypt_secret("MOCK_SECRET_VALUE_42")
    assert token.startswith("v1:")
    vault_file = fresh_runtime / ".vault.key"
    assert vault_file.is_file()
    assert len(vault_file.read_bytes()) == 32
    assert infra.decrypt_secret(token) == "MOCK_SECRET_VALUE_42"
    assert prev_vault.exists() == prev_existed


def test_vault_preserves_existing_key_and_read_write_semantics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An existing >=32-byte .vault.key must be preserved in place and keep decrypting existing tokens."""
    rt = tmp_path / "existing_rt" / "runtime"
    rt.mkdir(parents=True, exist_ok=True)
    existing_key = bytes(range(1, 41))  # 40 bytes -> first 32 bytes used
    vault_file = rt / ".vault.key"
    vault_file.write_bytes(existing_key)
    monkeypatch.setattr(config, "RUNTIME_DIR", rt)

    token = infra.encrypt_secret("PRESERVED_TOKEN_99")
    assert vault_file.read_bytes() == existing_key
    assert infra.decrypt_secret(token) == "PRESERVED_TOKEN_99"

    # Switching RUNTIME_DIR isolates keys cleanly without touching the previous runtime dir
    other_rt = tmp_path / "second_rt" / "runtime"
    monkeypatch.setattr(config, "RUNTIME_DIR", other_rt)
    other_token = infra.encrypt_secret("OTHER_ISOLATED_SECRET")
    assert (other_rt / ".vault.key").is_file()
    assert vault_file.read_bytes() == existing_key
    assert infra.decrypt_secret(other_token) == "OTHER_ISOLATED_SECRET"


def test_lifecycle_hook_uses_current_runtime_dir_when_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """test_lifecycle_hook must resolve and create current config.RUNTIME_DIR dynamically."""
    fresh_runtime = tmp_path / "hook_rt" / "runtime"
    assert not fresh_runtime.exists()
    monkeypatch.setattr(config, "RUNTIME_DIR", fresh_runtime)

    hook = storage.create_lifecycle_hook(
        name="runtime-cwd-check",
        event="post_turn",
        command=f'"{sys.executable}" -c "import os; print(os.getcwd())"',
        fail_open=True,
    )
    out = asyncio.run(infra.test_lifecycle_hook(hook["id"]))
    assert out["result"]["ok"] is True
    assert fresh_runtime.is_dir()
    assert Path(out["result"]["output"].strip()).resolve() == fresh_runtime.resolve()
