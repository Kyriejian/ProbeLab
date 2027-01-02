"""Round 9 Track 9A verification suite: desktop shell resilience, tray, warm splash, and checksums."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DESKTOP_DIR = REPO_ROOT / "desktop"
MAIN_CJS = DESKTOP_DIR / "main.cjs"
PRELOAD_CJS = DESKTOP_DIR / "preload.cjs"
BUILD_DESKTOP_PY = REPO_ROOT / "scripts" / "build_desktop.py"


def _load_build_desktop_module():
    spec = importlib.util.spec_from_file_location("build_desktop_r9_test", BUILD_DESKTOP_PY)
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


def test_crash_recovery_bounded_exponential_backoff_and_window_reset() -> None:
    """Auto-recovery must cap at 3 retries in 60s with 1s/2s/4s backoff and slide cleanly."""
    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
const d1 = m.evaluateCrashRecovery([], 10000);
const d2 = m.evaluateCrashRecovery(d1.nextHistory, 12000);
const d3 = m.evaluateCrashRecovery(d2.nextHistory, 15000);
const d4 = m.evaluateCrashRecovery(d3.nextHistory, 20000);
const d5 = m.evaluateCrashRecovery(d4.nextHistory, 71000);
console.log(JSON.stringify({{
  cfg: {{
    windowMs: m.CRASH_WINDOW_MS,
    maxRetries: m.CRASH_MAX_RETRIES,
    baseMs: m.CRASH_BACKOFF_BASE_MS,
    tailLines: m.CRASH_LOG_TAIL_LINES,
  }},
  d1, d2, d3, d4, d5,
}}));
"""
    res = _run_node_json(script)
    assert res["cfg"] == {"windowMs": 60000, "maxRetries": 3, "baseMs": 1000, "tailLines": 80}
    assert res["d1"]["shouldRestart"] is True and res["d1"]["retryAttempt"] == 1 and res["d1"]["delayMs"] == 1000
    assert res["d2"]["shouldRestart"] is True and res["d2"]["retryAttempt"] == 2 and res["d2"]["delayMs"] == 2000
    assert res["d3"]["shouldRestart"] is True and res["d3"]["retryAttempt"] == 3 and res["d3"]["delayMs"] == 4000
    assert res["d4"]["shouldRestart"] is False and res["d4"]["exhausted"] is True and res["d4"]["retryAttempt"] == 3
    assert res["d4"]["delayMs"] == 0
    # After the oldest crash ages past the 60s window, recovery becomes eligible again.
    assert res["d5"]["shouldRestart"] is True and res["d5"]["retryAttempt"] == 3 and res["d5"]["delayMs"] == 4000


def test_crash_exhaustion_writes_redacted_80_line_snapshot_json(tmp_path: Path) -> None:
    """After 3 retries in 60s, crash snapshot JSON must persist redacted <=80-line tail and halt."""
    data_dir = tmp_path / "data"
    log_dir = data_dir / "desktop-logs"
    log_dir.mkdir(parents=True)
    log_file = log_dir / "probelab-desktop.log"

    fake_sk = "sk-" + "proj-" + "SyntheticSecretValue987654321"
    fake_bearer = "eyJhbGciOi" + "JIUzI1NiJ9.SyntheticBearerPart"
    fake_api_key = "custom_" + "api_key_value_555666"
    lines = [f"line-{i:03d} boot ok" for i in range(1, 121)]
    lines[110] = f"line-111 auth=Bearer {fake_bearer} key={fake_sk}"
    lines[115] = f"line-116 api_key={fake_api_key} safe_metric=0.98"
    log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    fake_home = tmp_path / "fake-home"
    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
let history = [];
const delays = [];
const states = [];
const events = [];
const rendered = [];
const results = [];
const times = [100000, 102000, 105000, 109000];
for (const t of times) {{
  const r = m.processBackendUnexpectedExit(
    'exit code=1, signal=SIGABRT key=' + {json.dumps(fake_sk)},
    1,
    'SIGABRT',
    {{
      nowMs: t,
      history,
      logDir: {json.dumps(str(log_dir))},
      logFile: {json.dumps(str(log_file))},
      dataDir: {json.dumps(str(data_dir))},
      homeDir: {json.dumps(str(fake_home))},
      appVersion: '1.1.0',
      writeRuntimeStateFn: (s) => states.push(s),
      notifyFn: (ch, p) => events.push({{ ch, p }}),
      showErrorFn: (msg, summary) => rendered.push({{ msg, html: m.buildErrorHtml(msg, summary, false) }}),
      logFn: () => {{}},
      scheduleFn: (_fn, d) => delays.push(d),
      restartFn: () => {{}},
    }},
  );
  history = r.nextHistory;
  results.push(r);
}}
console.log(JSON.stringify({{ delays, states, events, rendered, results }}));
"""
    out = _run_node_json(script)
    assert out["delays"] == [1000, 2000, 4000]
    assert [e["p"]["willAutoRetry"] for e in out["events"]] == [True, True, True, False]
    assert [s["status"] for s in out["states"]] == [
        "backend_restarting",
        "backend_restarting",
        "backend_restarting",
        "backend_crashed",
    ]
    assert all(r["payload"]["snapshotFile"] is None for r in out["results"][:3])

    snapshot_path_str = out["results"][3]["payload"]["snapshotFile"]
    assert snapshot_path_str
    snapshot_path = Path(snapshot_path_str)
    assert snapshot_path.is_file()
    assert snapshot_path.parent == log_dir

    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert snapshot["schema"] == "probelab.crash_snapshot.v1"
    assert snapshot["exit_code"] == 1
    assert snapshot["signal"] == "SIGABRT"
    assert snapshot["retry_count"] == 3
    assert snapshot["max_retries"] == 3
    assert snapshot["exhausted"] is True
    assert snapshot["log_tail_line_count"] == 80
    assert snapshot["log_file"].startswith("<DATA_DIR>")

    tail_text = snapshot["log_tail"]
    assert "line-040 " not in tail_text
    assert "line-041 " in tail_text
    assert "line-120 " in tail_text
    assert "safe_metric=0.98" in tail_text
    for secret in (fake_sk, fake_bearer, fake_api_key):
        assert secret not in tail_text
        assert secret not in snapshot["reason"]
    assert "***REDACTED***" in tail_text
    assert str(data_dir) not in snapshot["log_file"]

    final_html = out["rendered"][3]["html"]
    assert "3/3" in final_html
    assert snapshot_path.name in final_html
    assert "openLogDir()" in final_html
    assert "retryBackend()" in final_html
    assert fake_sk not in final_html


def test_graceful_shutdown_posix_timeout_and_handle_cleanup() -> None:
    """POSIX shutdown must wait graceTimeoutMs after SIGTERM, escalate to SIGKILL, and clean handles."""
    script = f"""
const EventEmitter = require('node:events');
const m = require({json.dumps(str(MAIN_CJS))});
function makeFakeProc(pid) {{
  const p = new EventEmitter();
  p.pid = pid;
  p.exitCode = null;
  p.signalCode = null;
  p.unrefCalled = false;
  p.unref = () => {{ p.unrefCalled = true; }};
  const makeStream = () => ({{
    destroyed: false,
    removed: false,
    destroy() {{ this.destroyed = true; }},
    removeAllListeners() {{ this.removed = true; }},
  }});
  p.stdin = makeStream();
  p.stdout = makeStream();
  p.stderr = makeStream();
  return p;
}}
(async () => {{
  const pHang = makeFakeProc(444444);
  const sigs = [];
  const res = await m.stopProcessTreeGracefully(pHang, {{
    platform: 'linux',
    graceTimeoutMs: 60,
    pollMs: 10,
    isAliveFn: () => true,
    killFn: (pid, sig) => sigs.push({{ pid, sig }}),
  }});
  console.log(JSON.stringify({{
    defaultTimeout: m.SHUTDOWN_TIMEOUT_MS,
    res,
    sigs,
    cleaned: {{
      unref: pHang.unrefCalled,
      stdin: pHang.stdin.destroyed,
      stdout: pHang.stdout.destroyed,
      stderr: pHang.stderr.destroyed,
      stdoutListeners: pHang.stdout.removed,
      stderrListeners: pHang.stderr.removed,
    }},
  }}));
}})();
"""
    out = _run_node_json(script)
    assert out["defaultTimeout"] == 2500
    assert out["res"] == {"stopped": True, "forced": True}
    assert out["sigs"] == [{"pid": 444444, "sig": "SIGTERM"}, {"pid": 444444, "sig": "SIGKILL"}]
    assert all(out["cleaned"].values())


def test_graceful_shutdown_windows_soft_first_then_force_escalation() -> None:
    """Windows shutdown must try soft `taskkill /T` first and only append `/F` if needed."""
    script = f"""
const EventEmitter = require('node:events');
const m = require({json.dumps(str(MAIN_CJS))});

function makeProc(pid) {{
  const p = new EventEmitter();
  p.pid = pid;
  p.exitCode = null;
  p.signalCode = null;
  p.unrefCalled = false;
  p.unref = () => {{ p.unrefCalled = true; }};
  p.stdout = {{ destroyed: false, destroy() {{ this.destroyed = true; }}, removeAllListeners() {{}} }};
  return p;
}}

(async () => {{
  // Case 1: soft taskkill exits 0 and backend shuts down cleanly -> never invokes /F
  const calls1 = [];
  const p1 = makeProc(11111);
  const res1 = await m.stopProcessTreeGracefully(p1, {{
    platform: 'win32',
    graceTimeoutMs: 250,
    pollMs: 10,
    isAliveFn: () => p1.exitCode === null,
    spawnFn: (cmd, args) => {{
      calls1.push({{ cmd, args }});
      const k = new EventEmitter();
      k.unref = () => {{}};
      setTimeout(() => {{
        k.emit('exit', 0);
        setTimeout(() => {{ p1.exitCode = 0; p1.emit('exit', 0, null); }}, 20);
      }}, 5);
      return k;
    }},
  }});

  // Case 2: soft taskkill exits 0 but backend hangs past graceTimeoutMs -> escalates to /F
  const calls2 = [];
  const p2 = makeProc(22222);
  const res2 = await m.stopProcessTreeGracefully(p2, {{
    platform: 'win32',
    graceTimeoutMs: 60,
    pollMs: 10,
    isAliveFn: () => true,
    spawnFn: (cmd, args) => {{
      calls2.push({{ cmd, args }});
      const k = new EventEmitter();
      k.unref = () => {{}};
      setTimeout(() => k.emit('exit', 0), 5);
      return k;
    }},
  }});

  // Case 3: soft taskkill fails immediately (code 128 on windowless proc) -> escalates promptly to /F
  const calls3 = [];
  const p3 = makeProc(33333);
  const t0 = Date.now();
  const res3 = await m.stopProcessTreeGracefully(p3, {{
    platform: 'win32',
    graceTimeoutMs: 2000,
    pollMs: 10,
    isAliveFn: () => true,
    spawnFn: (cmd, args) => {{
      calls3.push({{ cmd, args }});
      const k = new EventEmitter();
      k.unref = () => {{}};
      const isForce = args.includes('/F');
      setTimeout(() => k.emit('exit', isForce ? 0 : 128), 5);
      return k;
    }},
  }});
  const elapsed3 = Date.now() - t0;

  console.log(JSON.stringify({{ res1, calls1, p1unref: p1.unrefCalled, res2, calls2, res3, calls3, elapsed3 }}));
}})();
"""
    out = _run_node_json(script)
    assert out["res1"] == {"stopped": True, "forced": False}
    assert out["calls1"] == [{"cmd": "taskkill", "args": ["/PID", "11111", "/T"]}]
    assert out["p1unref"] is True

    assert out["res2"] == {"stopped": True, "forced": True}
    assert [c["args"] for c in out["calls2"]] == [
        ["/PID", "22222", "/T"],
        ["/PID", "22222", "/T", "/F"],
    ]

    assert out["res3"] == {"stopped": True, "forced": True}
    assert [c["args"] for c in out["calls3"]] == [
        ["/PID", "33333", "/T"],
        ["/PID", "33333", "/T", "/F"],
    ]
    assert out["elapsed3"] < 800, f"Expected prompt escalation without full grace stall, got {out['elapsed3']}ms"


def test_graceful_shutdown_loopback_http_signal_guard() -> None:
    """Loopback-only HTTP shutdown signal must stop cleanly without spawning kills or touching remote URLs."""
    script = f"""
const EventEmitter = require('node:events');
const http = require('node:http');
const m = require({json.dumps(str(MAIN_CJS))});
(async () => {{
  const loopbackChecks = {{
    ip4: m.isLoopbackUrl('http://127.0.0.1:8765/api/shutdown'),
    localhost: m.isLoopbackUrl('http://localhost:8765/api/shutdown'),
    ip6: m.isLoopbackUrl('http://[::1]:8765/api/shutdown'),
    remote: m.isLoopbackUrl('https://example.com/api/shutdown'),
    badScheme: m.isLoopbackUrl('file:///etc/passwd'),
  }};

  let receivedPost = false;
  const fakeProc = new EventEmitter();
  fakeProc.pid = 55555;
  fakeProc.exitCode = null;
  fakeProc.signalCode = null;

  const srv = http.createServer((req, res) => {{
    if (req.method === 'POST' && req.url === '/shutdown') {{
      receivedPost = true;
      res.writeHead(200);
      res.end('ok');
      setTimeout(() => {{ fakeProc.exitCode = 0; fakeProc.emit('exit', 0, null); }}, 15);
      return;
    }}
    res.writeHead(404);
    res.end();
  }});
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  const port = srv.address().port;
  const spawns = [];
  const res = await m.stopProcessTreeGracefully(fakeProc, {{
    platform: 'win32',
    graceTimeoutMs: 400,
    pollMs: 10,
    shutdownUrl: `http://127.0.0.1:${{port}}/shutdown`,
    isAliveFn: () => fakeProc.exitCode === null,
    spawnFn: (...args) => {{ spawns.push(args); throw new Error('Should not force kill'); }},
  }});
  await new Promise((r) => srv.close(r));
  console.log(JSON.stringify({{ loopbackChecks, receivedPost, res, spawnCount: spawns.length }}));
}})();
"""
    out = _run_node_json(script)
    assert out["loopbackChecks"] == {
        "ip4": True,
        "localhost": True,
        "ip6": True,
        "remote": False,
        "badScheme": False,
    }
    assert out["receivedPost"] is True
    assert out["res"] == {"stopped": True, "forced": False}
    assert out["spawnCount"] == 0


def test_log_rotation_defaults_to_7_backups_while_preserving_r6_constant(tmp_path: Path) -> None:
    """Default rotation must retain 7 backups; legacy LOG_MAX_BACKUPS=3 remains intact for R6."""
    log_file = tmp_path / "probelab-desktop.log"
    log_file.write_bytes(b"N" * 150)
    for i in range(1, 8):
        (tmp_path / f"probelab-desktop.log.{i}").write_text(f"bak-{i}", encoding="utf-8")

    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
const rotated = m.rotateLogIfNeeded({json.dumps(str(log_file))}, 100);
console.log(JSON.stringify({{
  rotated,
  legacyMaxBackups: m.LOG_MAX_BACKUPS,
  retentionBackups: m.LOG_RETENTION_BACKUPS,
}}));
"""
    res = _run_node_json(script)
    assert res["legacyMaxBackups"] == 3
    assert res["retentionBackups"] == 7
    assert res["rotated"] is True
    assert not log_file.exists()
    assert (tmp_path / "probelab-desktop.log.1").read_bytes() == b"N" * 150
    for i in range(2, 8):
        assert (tmp_path / f"probelab-desktop.log.{i}").read_text(encoding="utf-8") == f"bak-{i - 1}"
    assert not (tmp_path / "probelab-desktop.log.8").exists()

    main_src = MAIN_CJS.read_text(encoding="utf-8")
    assert "rotateLogIfNeeded(LOG_FILE, LOG_MAX_BYTES, LOG_RETENTION_BACKUPS)" in main_src


def test_data_dir_cli_override_validation_and_precedence(tmp_path: Path) -> None:
    """--data-dir must normalize safe paths, beat env/default, and reject unsafe overrides."""
    cli_dir = tmp_path / "usb-lab" / "my..notes"
    env_dir = tmp_path / "env-data"
    default_user_data = tmp_path / "default-user-data"
    nested_rel = "sub-dir/./clean-data"

    script = f"""
const path = require('node:path');
const m = require({json.dumps(str(MAIN_CJS))});
const mockApp = {{ getPath: () => {json.dumps(str(default_user_data))} }};
const cwd = {json.dumps(str(tmp_path))};
const env = {{ PROBELAB_DATA_DIR: {json.dumps(str(env_dir))} }};

const eqOverride = m.resolveDataDir({{ argv: ['app', '--data-dir=' + {json.dumps(str(cli_dir))}], env, app: mockApp, cwd }});
const spOverride = m.resolveDataDir({{ argv: ['app', '--data-dir', {json.dumps(nested_rel)}], env, app: mockApp, cwd }});

const warnings = [];
const emptyFallback = m.resolveDataDir({{
  argv: ['app', '--data-dir='],
  env: {{}},
  app: mockApp,
  cwd,
  onWarning: (w) => warnings.push(w),
}});
const missingFallback = m.resolveDataDir({{
  argv: ['app', '--data-dir', '--dev'],
  env: {{}},
  app: mockApp,
  cwd,
  onWarning: (w) => warnings.push(w),
}});
const traversalFallback = m.resolveDataDir({{
  argv: ['app', '--data-dir=../../escape'],
  env: {{}},
  app: mockApp,
  cwd,
  onWarning: (w) => warnings.push(w),
}});
const badChecks = {{
  empty: m.validateDataDirPath('').ok,
  whitespace: m.validateDataDirPath('   ').ok,
  nul: m.validateDataDirPath('C:\\\\safe\\\\bad\\0dir').ok,
  crlf: m.validateDataDirPath('C:\\\\safe\\\\bad\\ndir').ok,
  traversalRel: m.validateDataDirPath('../escape').ok,
  traversalMid: m.validateDataDirPath('lab/../escape').ok,
  unc: m.validateDataDirPath('\\\\\\\\server\\\\share\\\\data').ok,
  slashUnc: m.validateDataDirPath('//server/share/data').ok,
  winDriveRel: m.validateDataDirPath('C:relative', {{ platform: 'win32' }}).ok,
  doubleDotName: m.validateDataDirPath({json.dumps(str(cli_dir))}).ok,
}};
console.log(JSON.stringify({{
  eqOverride,
  spOverride,
  expectedSp: path.resolve(cwd, {json.dumps(nested_rel)}),
  emptyFallback,
  missingFallback,
  traversalFallback,
  expectedDefault: path.join({json.dumps(str(default_user_data))}, 'data'),
  warningsCount: warnings.length,
  badChecks,
}}));
"""
    out = _run_node_json(script)
    assert out["eqOverride"] == str(cli_dir.resolve())
    assert out["spOverride"] == out["expectedSp"]
    assert out["emptyFallback"] == out["expectedDefault"]
    assert out["missingFallback"] == out["expectedDefault"]
    assert out["traversalFallback"] == out["expectedDefault"]
    assert out["warningsCount"] == 3
    assert out["badChecks"] == {
        "empty": False,
        "whitespace": False,
        "nul": False,
        "crlf": False,
        "traversalRel": False,
        "traversalMid": False,
        "unc": False,
        "slashUnc": False,
        "winDriveRel": False,
        "doubleDotName": True,
    }


def test_warm_paper_theme_splash_and_window_security() -> None:
    """Light/default window and splash must align to ProbeLab warm paper palette without white flash."""
    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
console.log(JSON.stringify({{
  light: m.themeColors(false),
  dark: m.themeColors(true),
  splashLight: m.buildLoadingHtml(false),
  splashDark: m.buildLoadingHtml(true),
  errLight: m.buildErrorHtml('boom', null, false),
}}));
"""
    out = _run_node_json(script)
    assert out["light"]["bg"] == "#faf8f2"
    assert out["light"]["text"] == "#1f1e1b"
    assert out["light"]["card"] == "#f3efe6"
    assert out["dark"]["dark"] is True
    assert out["dark"]["bg"] == "#111114"
    assert "#faf8f2" in out["splashLight"]
    assert "#1f1e1b" in out["splashLight"]
    assert "#111114" in out["splashDark"]
    assert "#faf8f2" in out["errLight"]
    assert "#f3efe6" in out["errLight"]
    assert "#1f1e1b" in out["errLight"]

    src = MAIN_CJS.read_text(encoding="utf-8")
    assert "backgroundColor: c.bg" in src
    assert "contextIsolation: true" in src
    assert "nodeIntegration: false" in src
    assert "sandbox: true" in src


def test_system_tray_menu_safe_degradation_and_cleanup(tmp_path: Path) -> None:
    """Tray must expose 4 actions, degrade silently without icon/UI/API, and destroy cleanly."""
    icon_file = tmp_path / "icon.png"
    icon_file.write_bytes(b"\x89PNG\r\n\x1a\n")

    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
const events = [];
const menuCalls = [];
let destroyedCount = 0;

class FakeTray {{
  constructor(img) {{
    this.img = img;
    this.destroyed = false;
    this.tooltip = '';
    this.menu = null;
    this.handlers = {{}};
  }}
  setToolTip(t) {{ this.tooltip = t; }}
  setContextMenu(menu) {{ this.menu = menu; }}
  on(ev, fn) {{ this.handlers[ev] = fn; }}
  isDestroyed() {{ return this.destroyed; }}
  destroy() {{ this.destroyed = true; destroyedCount += 1; }}
}}
class ThrowingTray {{
  constructor() {{ throw new Error('DBus tray unavailable'); }}
}}
const fakeMenu = {{
  buildFromTemplate: (tpl) => {{
    menuCalls.push(tpl.map((item) => item.type || item.label));
    return tpl;
  }},
}};
const okImage = {{ createFromPath: () => ({{ isEmpty: () => false }}) }};
const emptyImage = {{ createFromPath: () => ({{ isEmpty: () => true }}) }};
const actions = {{
  showWindow: () => events.push('show'),
  openDataDir: () => events.push('open'),
  restartBackend: () => events.push('restart'),
  quit: () => events.push('quit'),
}};
const logs = [];
const tray = m.createSystemTray({{
  TrayClass: FakeTray,
  MenuClass: fakeMenu,
  nativeImageLib: okImage,
  iconPath: {json.dumps(str(icon_file))},
  env: {{ DISPLAY: ':0' }},
  argv: ['probelab'],
  platform: 'linux',
  actions,
  logger: (msg) => logs.push(msg),
}});
for (const item of tray.menu) {{
  if (typeof item.click === 'function') item.click();
}}
tray.handlers['double-click']();
const firstDestroy = m.destroySystemTray(tray);
const secondDestroy = m.destroySystemTray(tray);

const degradedHeadless = m.createSystemTray({{
  TrayClass: FakeTray, MenuClass: fakeMenu, nativeImageLib: okImage,
  iconPath: {json.dumps(str(icon_file))}, env: {{ CI: 'true' }}, argv: [], platform: 'win32', logger: () => {{}},
}});
const degradedNoDisplay = m.createSystemTray({{
  TrayClass: FakeTray, MenuClass: fakeMenu, nativeImageLib: okImage,
  iconPath: {json.dumps(str(icon_file))}, env: {{}}, argv: [], platform: 'linux', logger: () => {{}},
}});
const degradedNoIcon = m.createSystemTray({{
  TrayClass: FakeTray, MenuClass: fakeMenu, nativeImageLib: okImage,
  iconPath: {json.dumps(str(tmp_path / 'missing.png'))}, env: {{}}, argv: [], platform: 'win32', logger: () => {{}},
}});
const degradedEmptyIcon = m.createSystemTray({{
  TrayClass: FakeTray, MenuClass: fakeMenu, nativeImageLib: emptyImage,
  iconPath: {json.dumps(str(icon_file))}, env: {{}}, argv: [], platform: 'win32', logger: () => {{}},
}});
const degradedThrow = m.createSystemTray({{
  TrayClass: ThrowingTray, MenuClass: fakeMenu, nativeImageLib: okImage,
  iconPath: {json.dumps(str(icon_file))}, env: {{}}, argv: [], platform: 'win32', logger: (msg) => logs.push(msg),
}});
console.log(JSON.stringify({{
  headlessFlags: {{
    flag: m.isHeadlessEnvironment({{}}, ['--headless'], 'win32'),
    noTrayEnv: m.isHeadlessEnvironment({{ PROBELAB_NO_TRAY: '1' }}, [], 'win32'),
    linuxNoDisplay: m.isHeadlessEnvironment({{}}, [], 'linux'),
    linuxWayland: m.isHeadlessEnvironment({{ WAYLAND_DISPLAY: 'wayland-0' }}, [], 'linux'),
  }},
  tooltip: tray.tooltip,
  menuLabels: menuCalls[0],
  events,
  firstDestroy,
  secondDestroy,
  destroyedCount,
  degraded: [degradedHeadless, degradedNoDisplay, degradedNoIcon, degradedEmptyIcon, degradedThrow].map((x) => x === null),
  hasDegradedLog: logs.some((l) => l.includes('DBus tray unavailable')),
}}));
"""
    out = _run_node_json(script)
    assert out["headlessFlags"] == {
        "flag": True,
        "noTrayEnv": True,
        "linuxNoDisplay": True,
        "linuxWayland": False,
    }
    assert out["tooltip"] == "ProbeLab"
    assert out["menuLabels"] == [
        "显示 / 恢复主窗口",
        "打开数据与日志目录",
        "重启本地科研引擎",
        "separator",
        "安全退出",
    ]
    assert out["events"] == ["show", "open", "restart", "quit", "show"]
    assert out["firstDestroy"] is True
    assert out["secondDestroy"] is False
    assert out["destroyedCount"] == 1
    assert out["degraded"] == [True, True, True, True, True]
    assert out["hasDegradedLog"] is True

    main_src = MAIN_CJS.read_text(encoding="utf-8")
    assert main_src.count("destroySystemTray()") >= 2


def test_build_desktop_write_checksums_standard_relative_manifest(tmp_path: Path) -> None:
    """SHA256SUMS.txt must cover installers, archives, and key executables with POSIX relative paths."""
    mod = _load_build_desktop_module()
    out_dir = tmp_path / "dist-electron"
    out_dir.mkdir()

    installer = out_dir / "ProbeLab-1.1.0-Windows-x64-Setup.exe"
    archive = out_dir / "ProbeLab-1.1.0-portable.tar.gz"
    unpacked_exe = out_dir / "win-unpacked" / "ProbeLab.exe"
    backend_exe = out_dir / "win-unpacked" / "resources" / "backend-bin" / "probelab-backend.exe"
    linux_bin = out_dir / "linux-unpacked" / "probelab"
    mac_bin = out_dir / "mac-arm64" / "ProbeLab.app" / "Contents" / "MacOS" / "ProbeLab"
    ignored_json = out_dir / "build-manifest.json"
    ignored_cer = out_dir / "ProbeLab-SelfSigned-TestCert.cer"
    outside_file = tmp_path / "outside.exe"

    files_data = {
        installer: b"installer-bytes",
        archive: b"archive-bytes",
        unpacked_exe: b"unpacked-app",
        backend_exe: b"embedded-backend",
        linux_bin: b"linux-binary",
        mac_bin: b"mac-binary",
        ignored_json: b"{}",
        ignored_cer: b"cert",
        outside_file: b"outside",
    }
    for fp, data in files_data.items():
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_bytes(data)

    sums_path = mod.write_checksums([installer, outside_file], out_dir)
    assert sums_path == out_dir / "SHA256SUMS.txt"

    raw_bytes = sums_path.read_bytes()
    assert b"\r\n" not in raw_bytes
    text = raw_bytes.decode("utf-8")
    assert str(out_dir) not in text
    assert "\\" not in text

    entries: dict[str, str] = {}
    for line in text.splitlines():
        digest, rel = line.split("  ", 1)
        assert len(digest) == 64 and not rel.startswith("./") and not Path(rel).is_absolute()
        entries[rel] = digest

    expected_rels = [
        "ProbeLab-1.1.0-Windows-x64-Setup.exe",
        "ProbeLab-1.1.0-portable.tar.gz",
        "linux-unpacked/probelab",
        "mac-arm64/ProbeLab.app/Contents/MacOS/ProbeLab",
        "win-unpacked/ProbeLab.exe",
        "win-unpacked/resources/backend-bin/probelab-backend.exe",
    ]
    assert sorted(entries) == sorted(expected_rels)
    for rel in expected_rels:
        expected_sha = hashlib.sha256((out_dir / rel).read_bytes()).hexdigest()
        assert entries[rel] == expected_sha

    # Sidecar .sha256 files exist only at top level (never polluting unpacked bundles)
    assert (out_dir / "ProbeLab-1.1.0-Windows-x64-Setup.exe.sha256").is_file()
    assert (out_dir / "ProbeLab-1.1.0-portable.tar.gz.sha256").is_file()
    assert not (out_dir / "win-unpacked" / "ProbeLab.exe.sha256").exists()
    assert not (out_dir / "mac-arm64" / "ProbeLab.app" / "Contents" / "MacOS" / "ProbeLab.sha256").exists()

    # Empty out_dir produces empty manifest cleanly
    empty_dir = tmp_path / "empty-out"
    empty_sums = mod.write_checksums([], empty_dir)
    assert empty_sums.read_text(encoding="utf-8") == ""

    # Strict explicit mode rejects out-of-dir artifact path
    with pytest.raises(ValueError):
        mod.write_checksums([outside_file], out_dir, include_extra_outputs=False)


def test_desktop_static_hygiene_and_preload_unchanged_contract() -> None:
    """Whitelisted desktop files must avoid blocking waits, unsafe dialogs, and external brands."""
    combined = "\n".join([
        MAIN_CJS.read_text(encoding="utf-8"),
        PRELOAD_CJS.read_text(encoding="utf-8"),
        BUILD_DESKTOP_PY.read_text(encoding="utf-8"),
    ])
    forbidden_exact = (
        "Atomics" + ".wait",
        "win" + "dow.confirm",
        "win" + "dow.prompt",
    )
    for forbidden in forbidden_exact:
        assert forbidden not in combined, f"Forbidden token found: {forbidden}"
    combined_low = combined.lower()
    forbidden_ci = (
        "al" + "ma",
        "tra" + "ycer",
        "scien" + "tify",
        "no" + "vix",
        "len" + "ovo",
        "kspr" + "edict",
    )
    for forbidden in forbidden_ci:
        assert forbidden not in combined_low, f"Forbidden token found (case-insensitive): {forbidden}"
    assert "nodeIntegration: true" not in combined
    assert "contextIsolation: false" not in combined
    assert "sandbox: false" not in combined


def test_force_kill_windows_fallback_all_branches() -> None:
    """forceKillWindows must invoke killFn('SIGKILL') and report real liveness across all failure branches."""
    script = f"""
const EventEmitter = require('node:events');
const m = require({json.dumps(str(MAIN_CJS))});

function makeProc(pid) {{
  const p = new EventEmitter();
  p.pid = pid;
  p.exitCode = null;
  p.signalCode = null;
  p.unref = () => {{}};
  return p;
}}

async function runCase(mode, killStops) {{
  const proc = makeProc(90001);
  let alive = true;
  const sigs = [];
  const syncCalls = [];
  const res = await m.stopProcessTreeGracefully(proc, {{
    platform: 'win32',
    graceTimeoutMs: 120,
    pollMs: 10,
    isAliveFn: () => alive,
    killFn: (pid, sig) => {{
      sigs.push({{ pid, sig }});
      if (killStops) alive = false;
    }},
    spawnSyncFn: (cmd, args) => {{
      syncCalls.push({{ cmd, args }});
      if (mode === 'error_sync_kills') alive = false;
    }},
    spawnFn: (_cmd, args) => {{
      const isForce = args.includes('/F');
      if (!isForce) {{
        const soft = new EventEmitter();
        soft.unref = () => {{}};
        setTimeout(() => soft.emit('exit', 128), 5);
        return soft;
      }}
      if (mode === 'throw') {{
        throw new Error('spawn EACCES');
      }}
      if (mode === 'no_emitter') {{
        return {{}};
      }}
      const force = new EventEmitter();
      force.unref = () => {{}};
      setTimeout(() => {{
        if (mode === 'error_still_alive' || mode === 'error_sync_kills') {{
          force.emit('error', new Error('ENOENT taskkill'));
        }} else if (mode === 'exit_nonzero_dead') {{
          alive = false;
          force.emit('exit', 1);
        }} else {{
          force.emit('exit', 1);
        }}
      }}, 5);
      return force;
    }},
  }});
  return {{ res, sigs, syncCalls }};
}}

(async () => {{
  const out = {{
    errKilled: await runCase('error_still_alive', true),
    errStillAlive: await runCase('error_still_alive', false),
    errSyncKills: await runCase('error_sync_kills', false),
    exitNonzeroAliveKilled: await runCase('exit_nonzero', true),
    exitNonzeroStillAlive: await runCase('exit_nonzero', false),
    exitNonzeroAlreadyDead: await runCase('exit_nonzero_dead', true),
    noEmitterKilled: await runCase('no_emitter', true),
    noEmitterStillAlive: await runCase('no_emitter', false),
    throwKilled: await runCase('throw', true),
    throwStillAlive: await runCase('throw', false),
  }};
  console.log(JSON.stringify(out));
}})();
"""
    out = _run_node_json(script)
    assert out["errKilled"]["res"] == {"stopped": True, "forced": True}
    assert out["errKilled"]["sigs"] == [{"pid": 90001, "sig": "SIGKILL"}]
    assert len(out["errKilled"]["syncCalls"]) == 1

    assert out["errStillAlive"]["res"] == {"stopped": False, "forced": True}
    assert out["errStillAlive"]["sigs"] == [{"pid": 90001, "sig": "SIGKILL"}]
    assert len(out["errStillAlive"]["syncCalls"]) == 1

    assert out["errSyncKills"]["res"] == {"stopped": True, "forced": True}
    assert out["errSyncKills"]["sigs"] == [{"pid": 90001, "sig": "SIGKILL"}]

    assert out["exitNonzeroAliveKilled"]["res"] == {"stopped": True, "forced": True}
    assert out["exitNonzeroAliveKilled"]["sigs"] == [{"pid": 90001, "sig": "SIGKILL"}]

    assert out["exitNonzeroStillAlive"]["res"] == {"stopped": False, "forced": True}
    assert out["exitNonzeroStillAlive"]["sigs"] == [{"pid": 90001, "sig": "SIGKILL"}]

    assert out["exitNonzeroAlreadyDead"]["res"] == {"stopped": True, "forced": True}
    assert out["exitNonzeroAlreadyDead"]["sigs"] == []

    assert out["noEmitterKilled"]["res"] == {"stopped": True, "forced": True}
    assert out["noEmitterKilled"]["sigs"] == [{"pid": 90001, "sig": "SIGKILL"}]
    assert out["noEmitterStillAlive"]["res"] == {"stopped": False, "forced": True}

    assert out["throwKilled"]["res"] == {"stopped": True, "forced": True}
    assert out["throwKilled"]["sigs"] == [{"pid": 90001, "sig": "SIGKILL"}]
    assert out["throwStillAlive"]["res"] == {"stopped": False, "forced": True}


def test_is_path_within_dir_and_log_redaction_win_long_path_prefix() -> None:
    """Windows \\\\?\\ drive and UNC long-path prefixes must normalize for containment & log redaction."""
    script = f"""
const m = require({json.dumps(str(MAIN_CJS))});
const baseDrive = 'C:\\\\Users\\\\researcher\\\\AppData\\\\ProbeLab';
const longTarget = '\\\\\\\\?\\\\C:\\\\Users\\\\researcher\\\\AppData\\\\ProbeLab\\\\desktop-logs\\\\app.log';
const longBase = '\\\\\\\\?\\\\c:\\\\users\\\\researcher\\\\appdata\\\\probelab';
const longOutside = '\\\\\\\\?\\\\D:\\\\Other\\\\secret.log';
const uncBase = '\\\\\\\\fileserver\\\\share\\\\probelab';
const uncLongTarget = '\\\\\\\\?\\\\UNC\\\\fileserver\\\\share\\\\probelab\\\\logs\\\\out.log';
const uncLongOutside = '\\\\\\\\?\\\\UNC\\\\otherhost\\\\share\\\\probelab\\\\logs\\\\out.log';

console.log(JSON.stringify({{
  longTargetInBase: m.isPathWithinDir(longTarget, baseDrive, {{ platform: 'win32' }}),
  plainTargetInLongBase: m.isPathWithinDir(baseDrive + '\\\\a.log', longBase, {{ platform: 'win32' }}),
  longOutside: m.isPathWithinDir(longOutside, baseDrive, {{ platform: 'win32' }}),
  uncLongInBase: m.isPathWithinDir(uncLongTarget, uncBase, {{ platform: 'win32' }}),
  uncLongOutside: m.isPathWithinDir(uncLongOutside, uncBase, {{ platform: 'win32' }}),
  redactedData: m.formatSafeLogPath(longTarget, {{
    dataDir: baseDrive,
    homeDir: 'C:\\\\Users\\\\researcher',
    platform: 'win32',
  }}),
  redactedHome: m.formatSafeLogPath('\\\\\\\\?\\\\C:\\\\Users\\\\researcher\\\\notes.txt', {{
    dataDir: 'D:\\\\ProbeLabData',
    homeDir: 'C:\\\\Users\\\\researcher',
    platform: 'win32',
  }}),
  revealBlocked: m.isAllowedRevealPath(longTarget, {{
    allowedDirs: [baseDrive],
    checkExists: false,
    platform: 'win32',
  }}),
}}));
"""
    out = _run_node_json(script)
    assert out["longTargetInBase"] is True
    assert out["plainTargetInLongBase"] is True
    assert out["longOutside"] is False
    assert out["uncLongInBase"] is True
    assert out["uncLongOutside"] is False
    assert out["redactedData"].startswith("<DATA_DIR>")
    assert "researcher" not in out["redactedData"]
    assert out["redactedHome"].startswith("<USER_HOME>")
    assert "researcher" not in out["redactedHome"]
    assert out["revealBlocked"] is False
