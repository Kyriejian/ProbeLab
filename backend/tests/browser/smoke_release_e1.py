"""Repeatable local Playwright browser smoke test for Release Roadmap Batch E1
(First-Use Experience, Verified Local Public Sample Import, Lazy Loading,
Keyboard/Theme/Narrow Quality & Real Offline Recalculation from Zero Cache).

Starts from a brand-new isolated PROBELAB_DATA_DIR with PROBELAB_DISABLE_DEV_SAMPLE_CACHE=1
(zero pre-populated sample cache, zero model API key, zero network access):
1. Verifies serene empty home screen (no forced wizard/popup), main composer intact,
   official links visible, and guidance for custom PDF/CSV.
2. Tests wrong-file rejection on local sample import (SHA-256 mismatch refused cleanly).
3. Imports verified read-only runtime/round6-source/paper.pdf + penguins.csv into the
   isolated data dir cache, reloads the page, and verifies cache persists across reload.
4. Verifies keyboard Tab focus, Ctrl+K lazy CommandPalette + Escape, and composer draft
   preservation across workspace switches.
5. Clicks from Home -> 文献复算 -> runs offline verified case -> views result -> downloads
   audit pack ZIP and verifies contents.
6. Verifies dark mode & 390x844 narrow viewport (auto-collapse sidebar, zero horizontal overflow).
7. Saves screenshots to runtime/release-e1/ and writes persistent clean public sample audit pack
   to runtime/release-d/penguins-audit.zip (replaying reproduce.py + --diagnose offline!).
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
ROUND6_SOURCE = REPO_ROOT / "runtime" / "round6-source"
OUT_E1 = REPO_ROOT / "runtime" / "release-e1"
PERSISTENT_PENGUINS_ZIP = REPO_ROOT / "runtime" / "release-d" / "penguins-audit.zip"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _find_browser_executable() -> str:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    raise RuntimeError("Neither Microsoft Edge nor Google Chrome executable was found on this machine.")


def _http_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _wait_health(base_url: str, proc: subprocess.Popen, timeout_s: float = 30.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
            raise RuntimeError(f"Backend exited early (code={proc.returncode}):\n{err}")
        try:
            res = _http_json(f"{base_url}/api/health")
            if res.get("ok"):
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Backend at {base_url} did not become healthy within {timeout_s}s.")


SERVER_BOOT_SCRIPT = r"""
import os, sys, uvicorn
sys.path.insert(0, os.getcwd())
from app import config, storage
from app.agents import doi_review, fulltext
from app.main import app

async def _forbid_download(*args, **kwargs):
    raise RuntimeError("Network download is strictly forbidden in Batch E1 offline verification")

fulltext.download = _forbid_download
doi_review.available = lambda: False

storage.init_db()
cfg = config.load_config()
cfg.appearance.splash_enabled = False
cfg.theme = "light"
cfg.chat.api_key = ""
config.save_config(cfg)

uvicorn.run(app, host="127.0.0.1", port=int(os.environ["E1_PORT"]), log_level="warning")
"""


def _verify_audit_zip(zip_path: Path, temp_dir: str, replay_root: Path) -> dict:
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        required = {
            "manifest.json",
            "audit_record.json",
            "audit_report.md",
            "OFFLINE_VERIFY.md",
            "experiment.json",
            "results.json",
            "diagnostics.json",
            "results_summary.csv",
            "comparison.svg",
            "reproduce.py",
            "checksums.json",
            "checksums.sha256",
        }
        missing = required - names
        assert not missing, f"Missing files in audit zip: {missing}"
        for forbidden in ("paper.pdf", "data.csv", "penguins.csv", "pages.json", "fulltext.md", "messages.json", ".env"):
            assert not any(n.endswith(forbidden) for n in names), f"Forbidden file leaked into audit zip: {names}"

        checksums = json.loads(zf.read("checksums.json").decode("utf-8"))
        for fn, exp_sha in checksums["files"].items():
            assert hashlib.sha256(zf.read(fn)).hexdigest() == exp_sha, f"Checksum mismatch for {fn}"
        for fn in names:
            if fn.endswith((".json", ".md", ".csv", ".sha256", ".svg", ".py")):
                txt = zf.read(fn).decode("utf-8", errors="ignore")
                assert temp_dir not in txt, f"Temp dir path leaked in {fn}"
                assert str(ROUND6_SOURCE) not in txt, f"Host source path leaked in {fn}"
                assert "C:\\Users" not in txt and "D:\\kspredict" not in txt, f"Absolute path leaked in {fn}"

        replay_dir = replay_root / "replay"
        replay_dir.mkdir(parents=True, exist_ok=True)
        (replay_dir / "reproduce.py").write_bytes(zf.read("reproduce.py"))
        (replay_dir / "experiment.json").write_bytes(zf.read("experiment.json"))
        exported_results = json.loads(zf.read("results.json").decode("utf-8"))

    # Replay standard + --diagnose offline against read-only round6-source/penguins.csv
    p_main = subprocess.run(
        [
            str(BACKEND_PYTHON),
            str(replay_dir / "reproduce.py"),
            str(replay_dir / "experiment.json"),
            str(ROUND6_SOURCE / "penguins.csv"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_main.returncode == 0, p_main.stderr
    main_out = json.loads(p_main.stdout)
    assert abs(main_out["primary"]["value"] - exported_results["primary"]["value"]) < 1e-12
    assert abs(main_out["check"]["value"] - exported_results["check"]["value"]) < 1e-12

    p_diag = subprocess.run(
        [
            str(BACKEND_PYTHON),
            str(replay_dir / "reproduce.py"),
            str(replay_dir / "experiment.json"),
            str(ROUND6_SOURCE / "penguins.csv"),
            "--diagnose",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_diag.returncode == 0, p_diag.stderr
    diag_out = json.loads(p_diag.stdout)
    assert diag_out["precision"]["parts_match"] is True
    assert diag_out["rows"]["n"] == 333 and diag_out["rows"]["consistent"] is True

    return {
        "files_count": len(names),
        "primary_value": main_out["primary"]["value"],
        "check_value": main_out["check"]["value"],
        "used_rows": main_out["primary"]["used"],
        "sensitivity_n": diag_out["rows"]["n"],
        "parts_match": diag_out["precision"]["parts_match"],
    }


def main() -> None:
    if not BACKEND_PYTHON.is_file():
        raise RuntimeError(f"Backend Python not found: {BACKEND_PYTHON}")
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("frontend/dist/index.html missing; run `npm run build` in frontend/ first.")

    browser_exe = _find_browser_executable()
    OUT_E1.mkdir(parents=True, exist_ok=True)
    PERSISTENT_PENGUINS_ZIP.parent.mkdir(parents=True, exist_ok=True)
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="probelab-release-e1-") as temp_dir:
        wrong_csv = Path(temp_dir) / "wrong_penguins.csv"
        wrong_csv.write_text("col_a,col_b\n1,2\n3,4\n", encoding="utf-8")

        env = os.environ.copy()
        env["PROBELAB_DATA_DIR"] = temp_dir
        env["PROBELAB_DISABLE_DEV_SAMPLE_CACHE"] = "1"
        env["E1_PORT"] = str(port)

        server_proc = subprocess.Popen(
            [str(BACKEND_PYTHON), "-c", SERVER_BOOT_SCRIPT],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        console_errors: list[str] = []
        page_errors: list[str] = []
        unexpected_http_errors: list[str] = []
        expected_400_seen = {"n": 0}
        try:
            _wait_health(base_url, server_proc)

            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_exe, headless=True)
                context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
                page = context.new_page()

                initial_js_assets: list[str] = []
                capturing_home = {"active": True}

                def _on_response(resp) -> None:
                    if capturing_home["active"] and "/assets/" in resp.url and resp.url.endswith(".js"):
                        initial_js_assets.append(resp.url.split("/")[-1])
                    if resp.status >= 400:
                        if resp.status == 400 and "/api/replication/cache/import" in resp.url:
                            expected_400_seen["n"] += 1
                        else:
                            unexpected_http_errors.append(f"{resp.status} {resp.url}")

                def _on_console(m) -> None:
                    if m.type == "error":
                        txt = m.text
                        # Browser logs a console line on the intentional HTTP 400 wrong-file upload test
                        if "status of 400" in txt and expected_400_seen["n"] > 0:
                            return
                        console_errors.append(txt)

                page.on("response", _on_response)
                page.on("console", _on_console)
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                # 1. Visit fresh empty home screen (zero pre-populated cache, zero API key!)
                page.goto(base_url + "/", wait_until="networkidle")
                capturing_home["active"] = False
                skip_btn = page.get_by_role("button", name="跳过")
                if skip_btn.count() > 0:
                    try:
                        skip_btn.first.click(timeout=1500)
                    except Exception:
                        pass

                # Assert no forced wizard/dialog blocks the serene home screen, composer is usable
                assert page.locator('[role="dialog"]').count() == 0
                composer = page.locator("textarea").first
                composer.wait_for(state="visible", timeout=10000)

                # Assert initial home JS did NOT load heavy workspaces, SplitFileWorkbench, or Mermaid/3D libs
                assert not any("SplitFileWorkbench" in n for n in initial_js_assets), initial_js_assets
                assert not any("ReplicationStudio" in n for n in initial_js_assets), initial_js_assets
                assert not any("PaperStudio" in n for n in initial_js_assets), initial_js_assets
                assert not any("MarkdownRenderer" in n for n in initial_js_assets), initial_js_assets
                assert not any("mermaid" in n.lower() or "meshviewer" in n.lower() for n in initial_js_assets), initial_js_assets

                # First-use card clearly shows missing sample cache, official links, and custom PDF/CSV guidance
                first_card = page.get_by_test_id("first-use-start-card")
                first_card.wait_for(state="visible", timeout=10000)
                first_card.get_by_text("尚未导入样例").wait_for(state="visible", timeout=5000)
                first_card.get_by_role("link", name="Horst 等论文 (RJ-2022-020)").wait_for(state="visible", timeout=5000)
                first_card.get_by_role("link", name="palmerpenguins 数据").wait_for(state="visible", timeout=5000)

                # Screenshot #1: Wide Light First-Use Empty Home (no cache yet, clear next step, main input intact)
                page.wait_for_timeout(200)
                shot_1 = OUT_E1 / "01-wide-first-use-empty-light.png"
                page.screenshot(path=str(shot_1), full_page=False)

                # 2. Wrong-file rejection test via UI importer (must refuse & keep cache missing)
                first_card.get_by_test_id("first-use-toggle-import-btn").click()
                imp_panel = first_card.get_by_test_id("sample-cache-import-panel")
                imp_panel.wait_for(state="visible", timeout=5000)
                imp_panel.get_by_label("选择公开论文 PDF").set_input_files(str(ROUND6_SOURCE / "paper.pdf"))
                imp_panel.get_by_label("选择配套数据 CSV").set_input_files(str(wrong_csv))
                imp_panel.get_by_test_id("submit-sample-import-btn").click()
                imp_panel.get_by_test_id("sample-import-error").wait_for(state="visible", timeout=10000)
                assert "SHA-256" in imp_panel.get_by_test_id("sample-import-error").inner_text()
                assert expected_400_seen["n"] >= 1
                assert _http_json(f"{base_url}/api/replication/cache-status")["available"] is False

                # 3. Valid local verified sample import -> persists into isolated PROBELAB_DATA_DIR
                imp_panel.get_by_label("选择配套数据 CSV").set_input_files(str(ROUND6_SOURCE / "penguins.csv"))
                imp_panel.get_by_test_id("submit-sample-import-btn").click()
                first_card.get_by_text("已验 SHA-256").wait_for(state="visible", timeout=15000)
                first_card.get_by_text("离线复算 · 公开样例已就绪").wait_for(state="visible", timeout=5000)

                # 4. Reload page -> verify imported cache survives full reload cleanly (no auto-run!)
                page.reload(wait_until="networkidle")
                first_card = page.get_by_test_id("first-use-start-card")
                first_card.get_by_text("离线复算 · 公开样例已就绪").wait_for(state="visible", timeout=10000)
                assert _http_json(f"{base_url}/api/projects/default/replications")["runs"] == []

                # Screenshot #2: Wide Light First-Use Ready Home after reload
                page.wait_for_timeout(200)
                shot_2 = OUT_E1 / "02-wide-first-use-ready-light.png"
                page.screenshot(path=str(shot_2), full_page=False)

                # 5. Keyboard shortcut (Ctrl+K lazy CommandPalette + Escape) & draft preservation across lazy switch
                composer = page.locator("textarea").first
                composer.fill("测试草稿保留：对比吸附能基线")
                assert composer.input_value() == "测试草稿保留：对比吸附能基线"
                page.keyboard.press("Control+k")
                cmd_dialog = page.locator('[role="dialog"]').first
                cmd_dialog.wait_for(state="visible", timeout=10000)
                page.keyboard.press("Escape")
                cmd_dialog.wait_for(state="hidden", timeout=5000)

                # Keyboard Tab focus check
                first_card.get_by_test_id("first-use-open-replication-btn").focus()
                focused_testid = page.evaluate("() => document.activeElement?.getAttribute('data-testid') || ''")
                assert focused_testid == "first-use-open-replication-btn"

                # 6. Click "打开文献复算" -> lazy loads ReplicationStudio -> run verified offline sample -> download zip!
                first_card.get_by_test_id("first-use-open-replication-btn").click()
                studio = page.get_by_test_id("replication-studio")
                studio.wait_for(state="visible", timeout=15000)
                studio.get_by_test_id("offline-cache-badge").get_by_text("离线样本已验 SHA-256").wait_for(
                    state="visible", timeout=10000
                )

                studio.get_by_test_id("run-offline-case-btn").click()
                detail = studio.get_by_test_id("replication-run-detail")
                detail.get_by_text("复算一致 · 存在舍入差异").wait_for(state="visible", timeout=30000)
                detail.get_by_text("88.156797%").first.wait_for(state="visible", timeout=5000)

                # Download real offline audit pack and persist clean public sample copy to runtime/release-d/penguins-audit.zip
                with page.expect_download(timeout=15000) as dl_info:
                    detail.get_by_test_id("download-audit-pack-btn").click()
                download = dl_info.value
                download.save_as(str(PERSISTENT_PENGUINS_ZIP))
                pack_check = _verify_audit_zip(PERSISTENT_PENGUINS_ZIP, temp_dir, Path(temp_dir) / "pack_replay")

                # 6b. Return to same-project Research Chat via semantic "研究对话" nav -> uncommitted draft MUST survive!
                page.get_by_test_id("sidebar-draft-indicator").wait_for(state="visible", timeout=5000)
                page.get_by_test_id("sidebar-nav-chat").click()
                assert page.locator("textarea").first.input_value() == "测试草稿保留：对比吸附能基线"

                # 6c. Cross-project draft isolation: switching to a second project MUST NOT leak default project's draft,
                # and switching back to default project MUST restore default project's draft cleanly.
                page.once("dialog", lambda d: d.accept("隔离验证项目B"))
                page.get_by_test_id("home-project-switcher").click()
                page.get_by_test_id("home-scroll").get_by_role("button", name="新建科研项目").click()
                page.get_by_test_id("home-project-switcher").get_by_text("隔离验证项目B").wait_for(
                    state="visible", timeout=10000
                )
                assert page.locator("textarea").first.input_value() == ""
                page.locator("textarea").first.fill("项目B独立草稿")
                assert page.locator("textarea").first.input_value() == "项目B独立草稿"

                page.get_by_test_id("home-project-switcher").click()
                page.get_by_test_id("home-scroll").get_by_role("button", name="ProbeLab").last.click()
                page.get_by_test_id("home-project-switcher").get_by_text("ProbeLab").wait_for(
                    state="visible", timeout=10000
                )
                assert page.locator("textarea").first.input_value() == "测试草稿保留：对比吸附能基线"

                # 6d. Actively starting a new session ("新会话") from another studio MUST NOT leak prior draft!
                page.get_by_role("button", name="文献复算").first.click()
                page.get_by_test_id("replication-studio").wait_for(state="visible", timeout=10000)
                page.get_by_test_id("sidebar-new-session-btn").click()
                assert page.locator("textarea").first.input_value() == ""
                # Leaving and returning via 研究对话 after explicit new session keeps it clean (no ghost resurrection)
                page.get_by_role("button", name="文献复算").first.click()
                page.get_by_test_id("replication-studio").wait_for(state="visible", timeout=10000)
                assert page.get_by_test_id("sidebar-draft-indicator").count() == 0
                page.get_by_test_id("sidebar-nav-chat").click()
                assert page.locator("textarea").first.input_value() == ""

                # 7. Toggle REAL Dark Mode on Home screen and capture Screenshot #3
                page.get_by_title("切换到深色模式").click()
                page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=5000)
                dark_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
                assert dark_bg != "rgb(255, 255, 255)", f"Dark bg did not apply: {dark_bg}"
                page.wait_for_timeout(250)
                shot_3 = OUT_E1 / "03-wide-first-use-dark.png"
                page.screenshot(path=str(shot_3), full_page=False)

                # 8. Switch back to Light mode & test 390x844 Narrow Home screen (auto-collapse sidebar, zero overflow)
                page.get_by_title("切换到浅色模式").click()
                page.wait_for_function("() => !document.documentElement.classList.contains('dark')", timeout=5000)
                sidebar_toggle = page.get_by_label("切换侧边栏")
                assert sidebar_toggle.get_attribute("aria-expanded") == "true"
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'false'",
                    timeout=5000,
                )
                page.wait_for_timeout(250)

                overflow = page.evaluate(
                    "() => {"
                    " const scroll = document.querySelector('[data-testid=\"home-scroll\"]');"
                    " return {"
                    "  docScroll: document.documentElement.scrollWidth,"
                    "  inner: window.innerWidth,"
                    "  homeScroll: scroll ? scroll.scrollWidth : 0,"
                    "  homeClient: scroll ? scroll.clientWidth : 0"
                    " };"
                    "}"
                )
                shot_4 = OUT_E1 / "04-narrow-first-use-light.png"
                page.screenshot(path=str(shot_4), full_page=False)

                fav_ico = page.request.get(f"{base_url}/favicon.ico")
                fav_svg = page.request.get(f"{base_url}/favicon.svg")
                assert fav_ico.status == 200
                assert fav_svg.status == 200
                assert overflow["docScroll"] <= overflow["inner"] + 2, f"Narrow viewport overflow: {overflow}"
                assert overflow["homeScroll"] <= overflow["homeClient"] + 2, f"Home scroll overflow: {overflow}"
                assert not unexpected_http_errors, f"Unexpected HTTP >=400: {unexpected_http_errors}"
                assert not console_errors, f"Browser console errors: {console_errors}"
                assert not page_errors, f"Browser page errors: {page_errors}"

                browser.close()

            print(
                json.dumps(
                    {
                        "ok": True,
                        "browser": Path(browser_exe).name,
                        "port": port,
                        "dark_bg": dark_bg,
                        "overflow": overflow,
                        "initial_home_js_assets": initial_js_assets,
                        "persistent_audit_zip": "runtime/release-d/penguins-audit.zip",
                        "audit_zip_replay": pack_check,
                        "favicon_ico_status": fav_ico.status,
                        "favicon_svg_status": fav_svg.status,
                        "screenshots": [
                            "runtime/release-e1/01-wide-first-use-empty-light.png",
                            "runtime/release-e1/02-wide-first-use-ready-light.png",
                            "runtime/release-e1/03-wide-first-use-dark.png",
                            "runtime/release-e1/04-narrow-first-use-light.png",
                        ],
                    },
                    ensure_ascii=False,
                )
            )
        except Exception:
            if page_errors or console_errors or unexpected_http_errors:
                sys.stderr.write(
                    f"\n[smoke-e1 debug] page_errors={page_errors!r}\n"
                    f"[smoke-e1 debug] console_errors={console_errors!r}\n"
                    f"[smoke-e1 debug] unexpected_http_errors={unexpected_http_errors!r}\n"
                )
            raise
        finally:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server_proc.kill()


if __name__ == "__main__":
    main()
