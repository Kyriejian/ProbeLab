"""Round 6 Track 6A verification suite: Electron shell hardening, zero-pollution packaging, and config defaults."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DESKTOP_DIR = REPO_ROOT / "desktop"
MAIN_CJS = DESKTOP_DIR / "main.cjs"
PRELOAD_CJS = DESKTOP_DIR / "preload.cjs"
PACKAGE_JSON = DESKTOP_DIR / "package.json"
BUILD_DESKTOP_PY = REPO_ROOT / "scripts" / "build_desktop.py"
CONFIG_PY = REPO_ROOT / "backend" / "app" / "config.py"


def _load_build_desktop_module():
    spec = importlib.util.spec_from_file_location("build_desktop_r6_test", BUILD_DESKTOP_PY)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_node_json(script: str, env: dict[str, str] | None = None) -> dict:
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    proc = subprocess.run(
        ["node", "-"],
        input=script,
        cwd=str(REPO_ROOT),
        env=full_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(proc.stdout.strip())


def test_desktop_js_syntax_check() -> None:
    """Both main.cjs and preload.cjs must pass `node --check` with zero errors."""
    for target in (MAIN_CJS, PRELOAD_CJS):
        proc = subprocess.run(
            ["node", "--check", str(target)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert proc.returncode == 0, f"node --check failed for {target}: {proc.stderr}"


def test_main_cjs_exact_origin_navigation_guard() -> None:
    """Exact origin matching must prevent prefix/subdomain/userinfo bypasses and non-http schemes."""
    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
const opts = {{ backendUrl: 'http://127.0.0.1:8765', devMode: false }};
const devOpts = {{ backendUrl: 'http://127.0.0.1:8765', devMode: true, frontendDevUrl: 'http://127.0.0.1:5173' }};
console.log(JSON.stringify({{
  ok_root: m.isAllowedAppUrl('http://127.0.0.1:8765/', opts),
  ok_path: m.isAllowedAppUrl('http://127.0.0.1:8765/api/health?x=1', opts),
  ok_dev: m.isAllowedAppUrl('http://127.0.0.1:5173/workspace', devOpts),
  block_dev_when_off: m.isAllowedAppUrl('http://127.0.0.1:5173/', opts),
  block_port_prefix: m.isAllowedAppUrl('http://127.0.0.1:87650/evil', opts),
  block_domain_prefix: m.isAllowedAppUrl('http://127.0.0.1:8765.evil.com/', opts),
  block_userinfo: m.isAllowedAppUrl('http://127.0.0.1:8765@evil.com/', opts),
  block_https_diff_origin: m.isAllowedAppUrl('https://127.0.0.1:8765/', opts),
  block_javascript: m.isAllowedAppUrl('javascript:alert(1)', opts),
  block_file: m.isAllowedAppUrl('file:///etc/passwd', opts),
  block_data: m.isAllowedAppUrl('data:text/html,<script>alert(1)</script>', opts),
  ext_http: m.isSafeExternalUrl('http://example.com/paper'),
  ext_https: m.isSafeExternalUrl('https://doi.org/10.1000/xyz'),
  ext_block_file: m.isSafeExternalUrl('file:///C:/Windows/System32/calc.exe'),
  ext_block_js: m.isSafeExternalUrl('javascript:void(0)'),
  ext_block_custom: m.isSafeExternalUrl('ms-msdt:/id'),
}}));
"""
    res = _run_node_json(script)
    assert res["ok_root"] is True
    assert res["ok_path"] is True
    assert res["ok_dev"] is True
    assert res["block_dev_when_off"] is False
    assert res["block_port_prefix"] is False
    assert res["block_domain_prefix"] is False
    assert res["block_userinfo"] is False
    assert res["block_https_diff_origin"] is False
    assert res["block_javascript"] is False
    assert res["block_file"] is False
    assert res["block_data"] is False
    assert res["ext_http"] is True
    assert res["ext_https"] is True
    assert res["ext_block_file"] is False
    assert res["ext_block_js"] is False
    assert res["ext_block_custom"] is False


def test_main_cjs_log_redaction() -> None:
    """Log redaction must mask sk-*, Bearer tokens, common API keys, and sensitive query params."""
    fake_sk = "sk-proj-AbCdEf1234567890XyZ"
    fake_bearer = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.secret"
    fake_google = "AIza" + "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5"
    fake_ghp = "ghp_" + "1234567890AbCdEfGhIjKlMnOpQrSt"
    sample = (
        f"key={fake_sk} Authorization: Bearer {fake_bearer} "
        f"url=https://api.example.com/v1?api_key=supersecret123&token=tok999&safe=ok "
        f"g={fake_google} gh={fake_ghp}"
    )
    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
console.log(JSON.stringify({{ out: m.redactSensitive({json.dumps(sample)}) }}));
"""
    out = _run_node_json(script)["out"]
    assert fake_sk not in out
    assert fake_bearer not in out
    assert "supersecret123" not in out
    assert "tok999" not in out
    assert fake_google not in out
    assert fake_ghp not in out
    assert "safe=ok" in out
    assert "***REDACTED***" in out


def test_main_cjs_log_rotation(tmp_path: Path) -> None:
    """Log rotation must roll over at maxBytes and retain at most maxBackups archives."""
    log_file = tmp_path / "probelab-desktop.log"
    log_file.write_bytes(b"A" * 120)
    (tmp_path / "probelab-desktop.log.1").write_text("old-1", encoding="utf-8")
    (tmp_path / "probelab-desktop.log.2").write_text("old-2", encoding="utf-8")
    (tmp_path / "probelab-desktop.log.3").write_text("old-3", encoding="utf-8")

    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
const rotatedSmall = m.rotateLogIfNeeded({json.dumps(str(log_file))}, 500, 3);
const rotated = m.rotateLogIfNeeded({json.dumps(str(log_file))}, 100, 3);
console.log(JSON.stringify({{ rotatedSmall, rotated, maxBytes: m.LOG_MAX_BYTES, maxBackups: m.LOG_MAX_BACKUPS }}));
"""
    res = _run_node_json(script)
    assert res["maxBytes"] == 5 * 1024 * 1024
    assert res["maxBackups"] == 3
    assert res["rotatedSmall"] is False
    assert res["rotated"] is True
    assert not log_file.exists()
    assert (tmp_path / "probelab-desktop.log.1").read_bytes() == b"A" * 120
    assert (tmp_path / "probelab-desktop.log.2").read_text(encoding="utf-8") == "old-1"
    assert (tmp_path / "probelab-desktop.log.3").read_text(encoding="utf-8") == "old-2"
    assert not (tmp_path / "probelab-desktop.log.4").exists()


def test_main_cjs_no_blocking_wait_and_crash_splash_hooks() -> None:
    """main.cjs must eliminate Atomics.wait, handle render-process-gone, and deduplicate splash."""
    src = MAIN_CJS.read_text(encoding="utf-8")
    assert "Atomics.wait" not in src
    assert "render-process-gone" in src
    assert "handleUnexpectedBackendExit" in src
    assert "probelab:getSplashState" in src
    assert "probelab:backendCrashed" in src

    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
console.log(JSON.stringify({{
  withFlag: m.buildTargetUrlWithSplashFlag('http://127.0.0.1:8765/', true),
  keepQuery: m.buildTargetUrlWithSplashFlag('http://127.0.0.1:8765/?view=lab#top', true),
  withoutFlag: m.buildTargetUrlWithSplashFlag('http://127.0.0.1:8765/', false),
}}));
"""
    res = _run_node_json(script)
    assert "native_splash=1" in res["withFlag"]
    assert "view=lab" in res["keepQuery"] and "native_splash=1" in res["keepQuery"] and res["keepQuery"].endswith("#top")
    assert "native_splash" not in res["withoutFlag"]


def test_main_cjs_async_graceful_shutdown_helper() -> None:
    """stopProcessTreeGracefully must exit asynchronously via SIGTERM without blocking."""
    script = f"""
const EventEmitter = require('node:events');
const m = require({json.dumps(str(MAIN_CJS))});
(async () => {{
  const fakeProc = new EventEmitter();
  fakeProc.pid = 999999;
  fakeProc.exitCode = null;
  const signals = [];
  const res = await m.stopProcessTreeGracefully(fakeProc, {{
    platform: 'linux',
    timeoutMs: 300,
    pollMs: 10,
    killFn: (pid, sig) => {{
      signals.push({{ pid, sig }});
      setTimeout(() => {{ fakeProc.exitCode = 0; fakeProc.emit('exit', 0, sig); }}, 20);
    }},
  }});
  console.log(JSON.stringify({{ res, signals }}));
}})();
"""
    out = _run_node_json(script)
    assert out["res"] == {"stopped": True, "forced": False}
    assert out["signals"] == [{"pid": 999999, "sig": "SIGTERM"}]


def test_preload_cjs_exposes_canonical_and_alias_bridges() -> None:
    """preload.cjs must expose unified APIs on both probelabDesktop and deeplabDesktop."""
    script = f"""
const fs = require('node:fs');
const vm = require('node:vm');
const exposed = {{}};
const listeners = [];
const mockElectron = {{
  contextBridge: {{
    exposeInMainWorld: (name, api) => {{ exposed[name] = api; }},
  }},
  ipcRenderer: {{
    invoke: (ch, ...args) => Promise.resolve({{ ch, args }}),
    send: () => {{}},
    on: (ch, fn) => listeners.push({{ ch, fn }}),
    removeListener: () => {{}},
  }},
}};
const code = fs.readFileSync({json.dumps(str(PRELOAD_CJS))}, 'utf8');
vm.runInNewContext(code, {{
  require: (id) => id === 'electron' ? mockElectron : null,
}});
const unsub = exposed.probelabDesktop.onBackendCrashed(() => {{}});
console.log(JSON.stringify({{
  hasCanonical: Boolean(exposed.probelabDesktop),
  hasAlias: Boolean(exposed.deeplabDesktop),
  sameRef: exposed.probelabDesktop === exposed.deeplabDesktop,
  frozen: Object.isFrozen(exposed.probelabDesktop),
  keys: Object.keys(exposed.probelabDesktop).sort(),
  listenerChannels: listeners.map((l) => l.ch),
  unsubIsFn: typeof unsub === 'function',
}}));
"""
    res = _run_node_json(script)
    assert res["hasCanonical"] is True
    assert res["hasAlias"] is True
    assert res["sameRef"] is True
    assert res["frozen"] is True
    assert res["keys"] == [
        "getRuntimeInfo",
        "getSplashState",
        "onBackendCrashed",
        "onRendererGone",
        "openLogDir",
        "pickDirectory",
        "retryBackend",
        "revealPath",
    ]
    assert res["listenerChannels"] == ["probelab:backendCrashed"]
    assert res["unsubIsFn"] is True


def test_desktop_package_json_commercial_metadata() -> None:
    """package.json must retain version/signing config and clean commercial metadata."""
    data = json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))
    assert data["name"] == "probelab-desktop"
    assert data["version"] == "1.1.0"
    assert data["license"] == "Apache-2.0"
    assert isinstance(data["repository"], dict) and "url" in data["repository"]
    assert isinstance(data["author"], dict) and "name" in data["author"]
    assert data["autoUpdate"]["enabled"] is False
    assert data["build"]["afterSign"] == "afterSign.cjs"
    assert data["build"]["win"]["signtoolOptions"]["rfc3161TimeStampServer"]
    assert data["build"]["mac"]["hardenedRuntime"] is True
    assert "dependencies" not in data  # no uninstalled runtime deps breaking offline builds


def test_build_desktop_discovers_all_subpackage_hidden_imports(tmp_path: Path) -> None:
    """Hidden-import scanner must recursively cover all 6 subpackages and skip private files."""
    mod = _load_build_desktop_module()
    fake_backend = tmp_path / "backend"
    for pkg in ("agents", "files", "media", "presentation", "skills", "sse"):
        pkg_dir = fake_backend / "app" / pkg
        pkg_dir.mkdir(parents=True)
        (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
        (pkg_dir / "_private.py").write_text("", encoding="utf-8")
        (pkg_dir / f"{pkg}_mod.py").write_text("", encoding="utf-8")
        nested = pkg_dir / "sub"
        nested.mkdir()
        (nested / "nested_mod.py").write_text("", encoding="utf-8")
        (nested / "__init__.py").write_text("", encoding="utf-8")
        priv_dir = pkg_dir / "_internal"
        priv_dir.mkdir()
        (priv_dir / "hidden.py").write_text("", encoding="utf-8")

    found = mod._discover_backend_hidden_imports(fake_backend)
    for pkg in ("agents", "files", "media", "presentation", "skills", "sse"):
        assert f"app.{pkg}.{pkg}_mod" in found
        assert f"app.{pkg}.sub.nested_mod" in found
        assert f"app.{pkg}._private" not in found
        assert f"app.{pkg}.__init__" not in found
        assert f"app.{pkg}._internal.hidden" not in found

    # Verify against the real worktree backend tree
    real_found = mod._discover_backend_hidden_imports(REPO_ROOT / "backend")
    for required in (
        "app.agents.plan_weave",
        "app.agents.missions",
        "app.files.workspace_fs",
        "app.media.vectorizer",
        "app.presentation.generator",
        "app.skills.manager",
        "app.sse.bus",
    ):
        assert required in real_found


def test_build_desktop_sample_data_add_data_whitelist(tmp_path: Path) -> None:
    """sample_data directory must be included in --add-data only when present and non-empty."""
    mod = _load_build_desktop_module()
    backend_dir = tmp_path / "backend"
    (backend_dir / "app").mkdir(parents=True)
    staging_res = tmp_path / "res"
    skills_dst = staging_res / "skills"
    scripts_dst = staging_res / "bundled_scripts"
    skills_dst.mkdir(parents=True)
    scripts_dst.mkdir(parents=True)

    entries_empty, count_empty = mod._collect_add_data_entries(
        backend_dir=backend_dir,
        skills_dst=skills_dst,
        scripts_dst=scripts_dst,
        staging_res=staging_res,
        add_sep=";",
    )
    assert count_empty == 0
    assert all(not e.endswith(";sample_data") for e in entries_empty)

    sample_dir = backend_dir / "app" / "sample_data"
    sample_dir.mkdir(parents=True)
    (sample_dir / "demo.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    (sample_dir / ".DS_Store").write_text("ignore", encoding="utf-8")
    cache_dir = sample_dir / "__pycache__"
    cache_dir.mkdir()
    (cache_dir / "x.cpython-312.pyc").write_bytes(b"0")

    entries, count = mod._collect_add_data_entries(
        backend_dir=backend_dir,
        skills_dst=skills_dst,
        scripts_dst=scripts_dst,
        staging_res=staging_res,
        add_sep=";",
    )
    assert count == 1
    assert any(e.endswith(";sample_data") for e in entries)
    assert (staging_res / "sample_data" / "demo.csv").is_file()
    assert not (staging_res / "sample_data" / ".DS_Store").exists()
    assert not (staging_res / "sample_data" / "__pycache__").exists()


def test_build_desktop_workspace_isolation_no_source_pollution(tmp_path: Path) -> None:
    """prepare_desktop_workspace must isolate staging/build outside source_dir/desktop."""
    mod = _load_build_desktop_module()
    source_dir = tmp_path / "repo"
    src_desktop = source_dir / "desktop"
    src_desktop.mkdir(parents=True)
    (src_desktop / "main.cjs").write_text("// main", encoding="utf-8")
    (src_desktop / "package.json").write_text("{}", encoding="utf-8")
    # Simulate pre-existing dirty dirs and node_modules that must not be mutated/copied
    (src_desktop / "stage").mkdir()
    (src_desktop / "stage" / "stale.txt").write_text("stale", encoding="utf-8")
    (src_desktop / "build").mkdir()
    (src_desktop / "build" / "old.ico").write_text("old", encoding="utf-8")
    src_nm = src_desktop / "node_modules"
    (src_nm / "fake-pkg").mkdir(parents=True)
    (src_nm / "fake-pkg" / "index.js").write_text("module.exports = 1;", encoding="utf-8")

    # Reject work_dir inside source desktop
    with pytest.raises(ValueError):
        mod.prepare_desktop_workspace(source_dir, src_desktop / "nested-work")

    work_dir = tmp_path / "isolated-work"
    work_dir.mkdir()
    dst_desktop = mod.prepare_desktop_workspace(source_dir, work_dir, reuse_node_modules=True)
    assert dst_desktop == work_dir.resolve() / "desktop"
    assert (dst_desktop / "main.cjs").is_file()
    assert not (dst_desktop / "stage").exists()
    assert not (dst_desktop / "build").exists()
    assert (dst_desktop / "node_modules" / "fake-pkg" / "index.js").is_file()

    # Writing stage/build inside dst_desktop must NOT touch source_dir/desktop
    (dst_desktop / "stage" / "backend-bin").mkdir(parents=True)
    (dst_desktop / "stage" / "backend-bin" / "new.bin").write_bytes(b"ok")
    assert not (src_desktop / "stage" / "backend-bin").exists()

    # Cleaning isolated work_dir must NOT delete source_dir/desktop/node_modules contents
    mod._safe_remove_dir(work_dir)
    assert not work_dir.exists()
    assert (src_nm / "fake-pkg" / "index.js").is_file()


def test_build_desktop_self_sign_offline_timestamp_fallback(tmp_path: Path) -> None:
    """_self_sign_windows_artifacts must support --no-timestamp and offline fallback."""
    mod = _load_build_desktop_module()
    exe = tmp_path / "ProbeLab-Setup.exe"
    exe.write_bytes(b"MZ")

    calls: list[list[str]] = []

    def fake_run_fallback(cmd, **kwargs):
        calls.append(list(cmd))
        if cmd[0] == "signtool.exe" and "/tr" in cmd:
            raise subprocess.CalledProcessError(1, cmd)
        proc = subprocess.CompletedProcess(cmd, 0, stdout="THUMB123\n", stderr="")
        return proc

    with patch.object(mod, "_find_signtool", return_value="signtool.exe"), patch.object(
        mod.subprocess, "run", side_effect=fake_run_fallback
    ):
        info = mod._self_sign_windows_artifacts([exe], tmp_path, use_timestamp=True, allow_timestamp_fallback=True)
    assert info["signing_status"] == "self_signed_test"
    assert info["timestamped"] is False
    assert info["timestamp_fallback"] is True
    assert any("/tr" in c for c in calls if c[0] == "signtool.exe")
    assert any("/tr" not in c for c in calls if c[0] == "signtool.exe")

    calls.clear()

    def fake_run_no_ts(cmd, **kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="THUMB456\n", stderr="")

    with patch.object(mod, "_find_signtool", return_value="signtool.exe"), patch.object(
        mod.subprocess, "run", side_effect=fake_run_no_ts
    ):
        info_no_ts = mod._self_sign_windows_artifacts([exe], tmp_path, use_timestamp=False)
    assert info_no_ts["timestamped"] is False
    assert info_no_ts["timestamp_fallback"] is False
    sign_calls = [c for c in calls if c[0] == "signtool.exe"]
    assert len(sign_calls) == 1 and "/tr" not in sign_calls[0]


def test_config_default_user_data_root_cross_platform(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """default_user_data_root must follow OS conventions for Windows, macOS, and Linux."""
    from types import SimpleNamespace
    from app import config as cfg_mod

    monkeypatch.setattr(cfg_mod.Path, "home", classmethod(lambda cls: tmp_path / "home"))

    # Windows
    monkeypatch.setattr(cfg_mod, "os", SimpleNamespace(name="nt", environ={"LOCALAPPDATA": str(tmp_path / "LocalAppData")}))
    assert cfg_mod.default_user_data_root() == (tmp_path / "LocalAppData" / "ProbeLab" / "data").resolve()

    # macOS
    monkeypatch.setattr(cfg_mod, "os", SimpleNamespace(name="posix", environ={}))
    monkeypatch.setattr(cfg_mod.sys, "platform", "darwin")
    assert cfg_mod.default_user_data_root() == (
        tmp_path / "home" / "Library" / "Application Support" / "ProbeLab" / "data"
    ).resolve()

    # Linux
    monkeypatch.setattr(cfg_mod, "os", SimpleNamespace(name="posix", environ={"XDG_DATA_HOME": str(tmp_path / "xdg")}))
    monkeypatch.setattr(cfg_mod.sys, "platform", "linux")
    assert cfg_mod.default_user_data_root() == (tmp_path / "xdg" / "probelab").resolve()


def test_config_mask_secret_hardening() -> None:
    """mask_secret must safely redact empty, short, medium, and long secrets."""
    from app.config import mask_secret

    assert mask_secret("") == ""
    assert mask_secret("   ") == ""
    assert mask_secret(None) == ""
    assert mask_secret("12345678") == "********"
    assert mask_secret("1234567890") == "**********"
    assert mask_secret("abcdefghijkl") == "ab***kl"
    assert mask_secret("sk-proj-1234567890abcdef") == "sk-p...cdef"


def test_config_suggested_skill_dirs_no_host_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """config.py must not hardcode host/personal skill paths and must support env injection."""
    src = CONFIG_PY.read_text(encoding="utf-8")
    for forbidden in ("ExternalAPI", "local_skills", ".gemini", ".agents"):
        assert forbidden not in src, f"Forbidden hardcoded path token found in config.py: {forbidden}"

    from app import config as cfg_mod

    extra_dir = tmp_path / "custom_skills"
    (extra_dir / "demo-skill").mkdir(parents=True)
    (extra_dir / "demo-skill" / "SKILL.md").write_text("# Demo\n", encoding="utf-8")

    monkeypatch.setattr(cfg_mod, "IS_FROZEN", False)
    monkeypatch.setenv("PROBELAB_EXTRA_SKILL_DIRS", f"Lab Shared={extra_dir}")
    dirs = cfg_mod.detect_suggested_skill_dirs()
    matched = [d for d in dirs if Path(d["path"]).resolve() == extra_dir.resolve()]
    assert len(matched) == 1
    assert matched[0]["label"] == "Lab Shared"
    assert matched[0]["skill_count"] == 1
