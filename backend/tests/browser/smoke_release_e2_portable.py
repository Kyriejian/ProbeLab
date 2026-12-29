"""Repeatable end-to-end offline acceptance test for ProbeLab Windows x64 Portable Candidate (Batch E2).

Strictly isolated on D: inside runtime/release-e2/_verify_work:
1. Audits ProbeLab-Windows-x64.zip SHA-256 and manifest whitelist (zero user data/source/samples/keys).
2. Unpacks into a D: path with spaces and Chinese characters ("便携 验证 目录 v1").
3. Runs unpacked ProbeLab.exe with cwd=unpacked_dir, explicit D: PROBELAB_DATA_DIR, and SANITIZED PATH
   (no Python, no Node, no project .venv).
4. Verifies offline Edge: home screen, 390px narrow light & dark (no orphan hero wrap, readable model
   picker, keyboard focus, round Send button, zero overflow), create project, import verified read-only
   public sample (paper.pdf + penguins.csv), run offline replication, verify 88.156797% & download ZIP.
5. Verifies port conflict handling (same data dir -> exit 0; other data dir -> exit 1; foreign HTTP
   service -> exit 1 without disturbing foreign service) and orderly shutdown / port release.
6. Verifies restart persistence, upgrade via a second unpacked directory ("便携 验证 目录 v2"),
   legacy DB migration on frozen exe, backup/restore, and data preservation after removing program dirs.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_PYTHON = REPO_ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
ROUND6_SOURCE = REPO_ROOT / "runtime" / "round6-source"
OUT_E2 = REPO_ROOT / "runtime" / "release-e2"
CANDIDATE_DIR = OUT_E2 / "candidate-v2.0.0"
ZIP_PATH = CANDIDATE_DIR / "ProbeLab-Windows-x64.zip"
SHA_PATH = CANDIDATE_DIR / "ProbeLab-Windows-x64.zip.sha256"

FORBIDDEN_ZIP_TOKENS = (
    "/.git/",
    "/.env",
    "config.json",
    ".sqlite3",
    "paper.pdf",
    "penguins.csv",
    "round6-source",
    "round9-public",
    "penguins-audit.zip",
    "/workspaces/",
    "/runtime/",
    "pytest",
    "pygments",
    "playwright",
    ".log",
)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _find_browser_executable() -> str:
    for path in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ):
        if os.path.isfile(path):
            return path
    raise RuntimeError("Microsoft Edge / Google Chrome executable not found.")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _http_json(url: str, timeout: float = 15.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _sanitized_env(data_dir: Path, tmp_dir: Path) -> dict[str, str]:
    sys_root = os.environ.get("SystemRoot", r"C:\Windows")
    clean_path = os.pathsep.join(
        [
            os.path.join(sys_root, "System32"),
            sys_root,
            os.path.join(sys_root, "System32", "Wbem"),
            os.path.join(sys_root, "System32", "WindowsPowerShell", "v1.0"),
        ]
    )
    fake_home = tmp_dir / "_isolated_user_home"
    fake_local = fake_home / "AppData" / "Local"
    fake_local.mkdir(parents=True, exist_ok=True)
    env = {
        "SystemRoot": sys_root,
        "WINDIR": sys_root,
        "SystemDrive": os.environ.get("SystemDrive", "C:"),
        "COMSPEC": os.environ.get("COMSPEC", os.path.join(sys_root, "System32", "cmd.exe")),
        "PATHEXT": os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD"),
        "PATH": clean_path,
        "USERPROFILE": str(fake_home),
        "HOME": str(fake_home),
        "LOCALAPPDATA": str(fake_local),
        "PROBELAB_DATA_DIR": str(data_dir),
        "TMP": str(tmp_dir),
        "TEMP": str(tmp_dir),
        "PYTHONUTF8": "1",
    }
    return env


def _start_portable(exe_path: Path, port: int, data_dir: Path, tmp_dir: Path) -> subprocess.Popen:
    env = _sanitized_env(data_dir, tmp_dir)
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    return subprocess.Popen(
        [str(exe_path), "--port", str(port), "--no-open"],
        cwd=str(exe_path.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=flags,
    )


def _wait_health(base_url: str, proc: subprocess.Popen, timeout_s: float = 40.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            out = (proc.stdout.read() if proc.stdout else b"").decode("utf-8", errors="replace")
            err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
            raise RuntimeError(f"Portable exe exited early (code={proc.returncode}):\nSTDOUT:\n{out}\nSTDERR:\n{err}")
        try:
            info = _http_json(f"{base_url}/api/health", timeout=3.0)
            if info.get("ok"):
                return info
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Portable exe at {base_url} did not become healthy within {timeout_s}s.")


def _stop_portable(proc: subprocess.Popen, port: int) -> None:
    if proc.poll() is None:
        try:
            if os.name == "nt":
                proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                proc.terminate()
            proc.wait(timeout=10)
        except Exception:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    # Confirm port is released cleanly
    deadline = time.time() + 10.0
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return
            except OSError:
                time.sleep(0.2)
    raise RuntimeError(f"Port {port} remained occupied after stopping portable exe.")


def _audit_zip(zip_path: Path, sha_path: Path) -> dict:
    assert zip_path.is_file(), f"Missing portable zip: {zip_path}"
    assert sha_path.is_file(), f"Missing sha256 file: {sha_path}"
    actual_sha = _sha256_file(zip_path)
    recorded_sha = sha_path.read_text(encoding="utf-8").strip().split()[0]
    assert actual_sha == recorded_sha, f"SHA-256 mismatch: {actual_sha} != {recorded_sha}"

    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        assert len(names) > 50, f"Unexpectedly few zip entries: {len(names)}"
        for n in names:
            low = "/" + n.replace("\\", "/").lower()
            for tok in FORBIDDEN_ZIP_TOKENS:
                assert tok not in low, f"Forbidden content '{tok}' found in zip: {n}"
        name_set = set(names)
        for req in (
            "ProbeLab-Windows-x64/ProbeLab.exe",
            "ProbeLab-Windows-x64/启动 ProbeLab.bat",
            "ProbeLab-Windows-x64/LICENSE",
            "ProbeLab-Windows-x64/THIRD_PARTY_NOTICES.md",
            "ProbeLab-Windows-x64/使用指南.md",
            "ProbeLab-Windows-x64/_internal/frontend/dist/index.html",
            "ProbeLab-Windows-x64/_internal/bundled_scripts/replicate_stats.py",
        ):
            assert req in name_set, f"Missing required zip entry: {req}"
    return {"sha256": actual_sha, "zip_bytes": zip_path.stat().st_size, "entries": len(names)}


def _verify_downloaded_audit_pack(zip_path: Path, data_dir: Path, replay_dir: Path) -> dict:
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        assert len(names) == 12, f"Expected 12 audit files, got {len(names)}: {names}"
        for forbidden in ("paper.pdf", "data.csv", "penguins.csv", "pages.json", "fulltext.md", ".env"):
            assert not any(n.endswith(forbidden) for n in names), f"Forbidden file in audit pack: {names}"
        cs = json.loads(zf.read("checksums.json").decode("utf-8"))
        for fn, exp_sha in cs["files"].items():
            assert hashlib.sha256(zf.read(fn)).hexdigest() == exp_sha, f"Checksum mismatch for {fn}"
        for fn in names:
            txt = zf.read(fn).decode("utf-8", errors="ignore")
            assert str(data_dir) not in txt, f"Data dir path leaked in {fn}"
            assert "D:\\kspredict" not in txt and "C:\\Users" not in txt, f"Host path leaked in {fn}"
        replay_dir.mkdir(parents=True, exist_ok=True)
        (replay_dir / "reproduce.py").write_bytes(zf.read("reproduce.py"))
        (replay_dir / "experiment.json").write_bytes(zf.read("experiment.json"))
        exp_results = json.loads(zf.read("results.json").decode("utf-8"))

    # Replay exported reproduce.py offline using project venv python against read-only penguins.csv
    r1 = subprocess.run(
        [str(BACKEND_PYTHON), str(replay_dir / "reproduce.py"), str(replay_dir / "experiment.json"), str(ROUND6_SOURCE / "penguins.csv")],
        capture_output=True,
        text=True,
        check=True,
    )
    o1 = json.loads(r1.stdout)
    assert abs(o1["primary"]["value"] - exp_results["primary"]["value"]) < 1e-12
    assert abs(o1["check"]["value"] - exp_results["check"]["value"]) < 1e-12
    r2 = subprocess.run(
        [str(BACKEND_PYTHON), str(replay_dir / "reproduce.py"), str(replay_dir / "experiment.json"), str(ROUND6_SOURCE / "penguins.csv"), "--diagnose"],
        capture_output=True,
        text=True,
        check=True,
    )
    o2 = json.loads(r2.stdout)
    assert o2["precision"]["parts_match"] is True and o2["rows"]["n"] == 333
    return {
        "files_count": len(names),
        "primary_value": o1["primary"]["value"],
        "check_value": o1["check"]["value"],
        "used_rows": o1["primary"]["used"],
        "parts_match": o2["precision"]["parts_match"],
    }


def _seed_no_splash_config(data_dir: Path) -> None:
    runtime_dir = data_dir / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = runtime_dir / "config.json"
    if not cfg_path.exists():
        cfg_path.write_text(
            json.dumps({"theme": "light", "appearance": {"splash_enabled": False}}, indent=2),
            encoding="utf-8",
        )


def main() -> None:
    browser_exe = _find_browser_executable()
    OUT_E2.mkdir(parents=True, exist_ok=True)
    zip_audit = _audit_zip(ZIP_PATH, SHA_PATH)

    verify_work = OUT_E2 / "_verify_work"
    if verify_work.exists():
        shutil.rmtree(verify_work)
    verify_work.mkdir(parents=True, exist_ok=True)

    tmp_d = verify_work / "tmp"
    data_dir = verify_work / "便携 数据 根目录"
    other_data_dir = verify_work / "另一 隔离 数据"
    legacy_data_dir = verify_work / "旧库 迁移 数据"
    backup_dir = verify_work / "备份 数据 副本"
    v1_root = verify_work / "便携 验证 目录 v1"
    v2_root = verify_work / "便携 验证 目录 v2"
    for d in (tmp_d, data_dir, other_data_dir, legacy_data_dir):
        d.mkdir(parents=True, exist_ok=True)

    try:
        # Unpack v1 into path containing BOTH spaces and Chinese characters
        with zipfile.ZipFile(ZIP_PATH) as zf:
            zf.extractall(v1_root)
        v1_exe = v1_root / "ProbeLab-Windows-x64" / "ProbeLab.exe"
        assert v1_exe.is_file()

        # Quick --version check with sanitized PATH
        ver_proc = subprocess.run(
            [str(v1_exe), "--version"],
            cwd=str(v1_exe.parent),
            env=_sanitized_env(data_dir, tmp_d),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        assert "ProbeLab 2.0.0 (portable-frozen)" in ver_proc.stdout

        _seed_no_splash_config(data_dir)
        port1 = _find_free_port()
        base_url = f"http://127.0.0.1:{port1}"
        proc1 = _start_portable(v1_exe, port1, data_dir, tmp_d)

        console_errors: list[str] = []
        page_errors: list[str] = []
        http_errors: list[str] = []
        narrow_metrics: dict = {}
        pack_replay: dict = {}
        created_project_name = "便携离线验收项目A"

        try:
            health1 = _wait_health(base_url, proc1)
            assert health1["app"] == "probelab"
            assert health1["frozen"] is True
            assert health1["capabilities"]["offline_replication"] is True
            assert health1["capabilities"]["external_python"] is False
            cache0 = _http_json(f"{base_url}/api/replication/cache-status")
            assert cache0["available"] is False and cache0["state"] == "missing"

            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_exe, headless=True)
                context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
                page = context.new_page()
                page.on("response", lambda r: http_errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                # 1. Load Home from frozen ProbeLab.exe (offline, zero API key, zero preloaded cache)
                page.goto(base_url + "/", wait_until="networkidle")
                skip_btn = page.get_by_role("button", name="跳过")
                if skip_btn.count() > 0:
                    try:
                        skip_btn.first.click(timeout=1200)
                    except Exception:
                        pass

                first_card = page.get_by_test_id("first-use-start-card")
                first_card.wait_for(state="visible", timeout=10000)
                first_card.get_by_text("尚未导入样例").wait_for(state="visible", timeout=5000)
                assert page.request.get(f"{base_url}/favicon.ico").status == 200
                assert page.request.get(f"{base_url}/favicon.svg").status == 200

                # 2. Verify E2 item 3: 390px Narrow Light & Dark (hero wrap, readable model picker, keyboard, Send button)
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'false'",
                    timeout=5000,
                )
                page.wait_for_timeout(200)

                # Keyboard focus check on model picker button in narrow mode
                model_btn = page.get_by_test_id("composer-model-picker-btn")
                model_btn.focus()
                focused_id = page.evaluate("() => document.activeElement?.getAttribute('data-testid') || ''")
                assert focused_id == "composer-model-picker-btn"

                narrow_metrics = page.evaluate(
                    """() => {
                        const h1 = document.querySelector('[data-testid="home-hero-heading"]');
                        const h1Rect = h1 ? h1.getBoundingClientRect() : null;
                        const h1Style = h1 ? getComputedStyle(h1) : null;
                        const h1Lh = h1Style ? parseFloat(h1Style.lineHeight) : 0;
                        const h1Lines = h1Rect && h1Lh ? Math.round(h1Rect.height / h1Lh) : 0;
                        const btn = document.querySelector('[data-testid="composer-model-picker-btn"]');
                        const btnRect = btn ? btn.getBoundingClientRect() : null;
                        const sendBtn = document.querySelector('button[aria-label="发送"]');
                        const sendRect = sendBtn ? sendBtn.getBoundingClientRect() : null;
                        const scroll = document.querySelector('[data-testid="home-scroll"]');
                        return {
                            docScroll: document.documentElement.scrollWidth,
                            inner: window.innerWidth,
                            homeScroll: scroll ? scroll.scrollWidth : 0,
                            homeClient: scroll ? scroll.clientWidth : 0,
                            heroLines: h1Lines,
                            heroHeight: h1Rect ? Math.round(h1Rect.height) : 0,
                            modelBtnText: btn ? btn.innerText.trim() : '',
                            modelBtnWidth: btnRect ? Math.round(btnRect.width) : 0,
                            sendWidth: sendRect ? Math.round(sendRect.width) : 0,
                            sendHeight: sendRect ? Math.round(sendRect.height) : 0,
                        };
                    }"""
                )
                assert narrow_metrics["docScroll"] <= narrow_metrics["inner"] + 2, narrow_metrics
                assert narrow_metrics["homeScroll"] <= narrow_metrics["homeClient"] + 2, narrow_metrics
                assert narrow_metrics["heroLines"] == 1, f"390px hero wrapped awkwardly: {narrow_metrics}"
                assert "gpt-4o" in narrow_metrics["modelBtnText"] and narrow_metrics["modelBtnWidth"] >= 110, narrow_metrics
                assert narrow_metrics["sendWidth"] >= 30 and narrow_metrics["sendHeight"] >= 30, narrow_metrics

                page.screenshot(path=str(OUT_E2 / "03-narrow-390-light.png"), full_page=False)

                # Switch to dark mode on 390px and capture dark narrow screenshot
                page.get_by_title("切换到深色模式").click()
                page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=5000)
                page.wait_for_timeout(200)
                page.screenshot(path=str(OUT_E2 / "04-narrow-390-dark.png"), full_page=False)

                # Return to wide light mode for full portable researcher workflow
                page.get_by_title("切换到浅色模式").click()
                page.wait_for_function("() => !document.documentElement.classList.contains('dark')", timeout=5000)
                page.set_viewport_size({"width": 1440, "height": 900})
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'true'",
                    timeout=5000,
                )

                # 3. Create project in UI
                page.once("dialog", lambda d: d.accept(created_project_name))
                page.get_by_test_id("home-project-switcher").click()
                page.get_by_test_id("home-scroll").get_by_role("button", name="新建科研项目").click()
                page.get_by_test_id("home-project-switcher").get_by_text(created_project_name).wait_for(
                    state="visible", timeout=10000
                )

                # 4. Import verified read-only public sample into portable data_dir
                first_card = page.get_by_test_id("first-use-start-card")
                first_card.get_by_test_id("first-use-toggle-import-btn").click()
                imp_panel = first_card.get_by_test_id("sample-cache-import-panel")
                imp_panel.wait_for(state="visible", timeout=5000)
                imp_panel.get_by_label("选择公开论文 PDF").set_input_files(str(ROUND6_SOURCE / "paper.pdf"))
                imp_panel.get_by_label("选择配套数据 CSV").set_input_files(str(ROUND6_SOURCE / "penguins.csv"))
                imp_panel.get_by_test_id("submit-sample-import-btn").click()
                first_card.get_by_text("已验 SHA-256").wait_for(state="visible", timeout=15000)
                page.screenshot(path=str(OUT_E2 / "01-wide-portable-home-ready-light.png"), full_page=False)

                # 5. Open 文献复算 -> run offline verified case -> check numeric output & download audit pack
                first_card.get_by_test_id("first-use-open-replication-btn").click()
                studio = page.get_by_test_id("replication-studio")
                studio.wait_for(state="visible", timeout=15000)
                studio.get_by_test_id("run-offline-case-btn").click()
                detail = studio.get_by_test_id("replication-run-detail")
                detail.get_by_text("复算一致 · 存在舍入差异").wait_for(state="visible", timeout=30000)
                detail.get_by_text("88.156797%").first.wait_for(state="visible", timeout=5000)
                page.wait_for_timeout(200)
                page.screenshot(path=str(OUT_E2 / "02-wide-portable-replication-light.png"), full_page=False)

                dl_zip = verify_work / "downloaded-portable-audit.zip"
                with page.expect_download(timeout=15000) as dl_info:
                    detail.get_by_test_id("download-audit-pack-btn").click()
                dl_info.value.save_as(str(dl_zip))
                pack_replay = _verify_downloaded_audit_pack(dl_zip, data_dir, verify_work / "audit_replay")

                assert not http_errors, f"Unexpected HTTP >=400: {http_errors}"
                assert not console_errors, f"Console errors: {console_errors}"
                assert not page_errors, f"Page errors: {page_errors}"
                browser.close()

            # 6. Port conflict & duplicate launch verification while proc1 is alive
            # 6a. Same port + SAME data_dir -> recognizes existing ProbeLab, returns 0
            dup_same = subprocess.run(
                [str(v1_exe), "--port", str(port1), "--no-open"],
                cwd=str(v1_exe.parent),
                env=_sanitized_env(data_dir, tmp_d),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
            )
            assert dup_same.returncode == 0, f"Duplicate same-data launch failed: {dup_same.stdout} {dup_same.stderr}"

            # 6b. Same port + DIFFERENT data_dir -> refuses with exit 1, does NOT kill proc1
            dup_other = subprocess.run(
                [str(v1_exe), "--port", str(port1), "--no-open"],
                cwd=str(v1_exe.parent),
                env=_sanitized_env(other_data_dir, tmp_d),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
            )
            assert dup_other.returncode == 1, f"Other-data launch should fail with 1: {dup_other.stdout} {dup_other.stderr}"
            assert _http_json(f"{base_url}/api/health")["ok"] is True

            # 6c. Foreign HTTP service occupying another port -> refuses with exit 1, foreign service stays alive
            class _ForeignHandler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    body = b'{"service":"foreign"}'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, format, *args):
                    pass

            foreign_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ForeignHandler)
            foreign_port = foreign_srv.server_address[1]
            threading.Thread(target=foreign_srv.serve_forever, daemon=True).start()
            try:
                foreign_res = subprocess.run(
                    [str(v1_exe), "--port", str(foreign_port), "--no-open"],
                    cwd=str(v1_exe.parent),
                    env=_sanitized_env(other_data_dir, tmp_d),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=15,
                )
                assert foreign_res.returncode == 1
                assert _http_json(f"http://127.0.0.1:{foreign_port}/api/health")["service"] == "foreign"
            finally:
                foreign_srv.shutdown()
                foreign_srv.server_close()

        finally:
            _stop_portable(proc1, port1)

        # 7. Restart v1_exe on a fresh port with SAME data_dir -> verify project & run survive restart!
        port2 = _find_free_port()
        proc2 = _start_portable(v1_exe, port2, data_dir, tmp_d)
        try:
            _wait_health(f"http://127.0.0.1:{port2}", proc2)
            projs = _http_json(f"http://127.0.0.1:{port2}/api/projects")["projects"]
            target_proj = next(p for p in projs if p["name"] == created_project_name)
            runs = _http_json(f"http://127.0.0.1:{port2}/api/projects/{target_proj['id']}/replications")["runs"]
            assert len(runs) == 1
            assert abs(runs[0]["record"]["primary_calculation"]["value"] - 88.15679694372629) < 1e-9
            assert _http_json(f"http://127.0.0.1:{port2}/api/replication/cache-status")["available"] is True
        finally:
            _stop_portable(proc2, port2)

        # 8. Upgrade simulation: unpack SECOND directory ("便携 验证 目录 v2") & point at SAME data_dir
        with zipfile.ZipFile(ZIP_PATH) as zf:
            zf.extractall(v2_root)
        v2_exe = v2_root / "ProbeLab-Windows-x64" / "ProbeLab.exe"
        assert v2_exe.is_file()

        port3 = _find_free_port()
        proc3 = _start_portable(v2_exe, port3, data_dir, tmp_d)
        try:
            h3 = _wait_health(f"http://127.0.0.1:{port3}", proc3)
            assert h3["frozen"] is True
            projs3 = _http_json(f"http://127.0.0.1:{port3}/api/projects")["projects"]
            assert any(p["name"] == created_project_name for p in projs3)
            runs3 = _http_json(f"http://127.0.0.1:{port3}/api/projects/{target_proj['id']}/replications")["runs"]
            assert len(runs3) == 1
        finally:
            _stop_portable(proc3, port3)

        # 9. Backup & restore + legacy DB migration against frozen v2_exe
        shutil.copytree(data_dir, backup_dir)
        # Mutate live DB (remove sqlite3 file), then restore from backup
        live_db = data_dir / "runtime" / "deeplab.sqlite3"
        assert live_db.is_file()
        live_db.unlink()
        shutil.rmtree(data_dir)
        shutil.copytree(backup_dir, data_dir)

        port4 = _find_free_port()
        proc4 = _start_portable(v2_exe, port4, data_dir, tmp_d)
        try:
            _wait_health(f"http://127.0.0.1:{port4}", proc4)
            restored_projs = _http_json(f"http://127.0.0.1:{port4}/api/projects")["projects"]
            assert any(p["name"] == created_project_name for p in restored_projs)
            restored_runs = _http_json(f"http://127.0.0.1:{port4}/api/projects/{target_proj['id']}/replications")["runs"]
            assert len(restored_runs) == 1
        finally:
            _stop_portable(proc4, port4)

        # Legacy minimal SQLite DB migration on frozen v2_exe
        leg_rt = legacy_data_dir / "runtime"
        leg_rt.mkdir(parents=True, exist_ok=True)
        leg_db = leg_rt / "deeplab.sqlite3"
        conn = sqlite3.connect(str(leg_db))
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
            VALUES ('legacy_e2', '旧版冻结迁移验证项目', 'legacy_ws', 'pre-v2', 1700000000.0);
            """
        )
        conn.commit()
        conn.close()
        _seed_no_splash_config(legacy_data_dir)
        port5 = _find_free_port()
        proc5 = _start_portable(v2_exe, port5, legacy_data_dir, tmp_d)
        try:
            _wait_health(f"http://127.0.0.1:{port5}", proc5)
            leg_projs = _http_json(f"http://127.0.0.1:{port5}/api/projects")["projects"]
            assert any(p["id"] == "legacy_e2" and p["name"] == "旧版冻结迁移验证项目" for p in leg_projs)
        finally:
            _stop_portable(proc5, port5)

        # 10. Program removal simulation: delete BOTH unpacked program dirs -> confirm user data preserved!
        shutil.rmtree(v1_root)
        shutil.rmtree(v2_root)
        assert not v1_root.exists() and not v2_root.exists()
        assert (data_dir / "runtime" / "deeplab.sqlite3").is_file()
        assert (data_dir / "runtime" / "config.json").is_file()
        assert (data_dir / "runtime" / "verified-samples" / "horst-2022" / "paper.pdf").is_file()
        assert (data_dir / "runtime" / "verified-samples" / "horst-2022" / "penguins.csv").is_file()
        # Confirm default user LocalAppData path was NEVER written when PROBELAB_DATA_DIR was explicitly set
        assert not (tmp_d / "_isolated_user_home" / "AppData" / "Local" / "ProbeLab").exists()

        result = {
            "ok": True,
            "browser": Path(browser_exe).name,
            "zip_audit": zip_audit,
            "narrow_390_metrics": narrow_metrics,
            "audit_pack_replay": pack_replay,
            "checks": {
                "space_and_chinese_unpack_path": True,
                "sanitized_path_no_python_no_node": True,
                "frozen_offline_edge_flow": True,
                "port_conflict_same_instance": True,
                "port_conflict_other_data_dir": True,
                "port_conflict_foreign_service": True,
                "orderly_exit_port_released": True,
                "restart_persistence": True,
                "second_dir_upgrade": True,
                "backup_and_restore": True,
                "legacy_db_migration": True,
                "remove_program_preserves_data": True,
            },
            "screenshots": [
                "runtime/release-e2/01-wide-portable-home-ready-light.png",
                "runtime/release-e2/02-wide-portable-replication-light.png",
                "runtime/release-e2/03-narrow-390-light.png",
                "runtime/release-e2/04-narrow-390-dark.png",
            ],
        }
        (OUT_E2 / "e2-verify-result.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(json.dumps(result, ensure_ascii=False))
    finally:
        shutil.rmtree(verify_work, ignore_errors=True)


if __name__ == "__main__":
    main()
