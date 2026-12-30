"""Offline Playwright UI/UX Polish Acceptance Script (Desktop 1366x900 + Narrow 390x844).

Reusable, structure-based audit for the UI/UX polish workstream. Strictly offline,
zero real LLM calls, zero external network requests:
- Launches the real ProbeLab FastAPI server against an isolated temporary PROBELAB_DATA_DIR.
- Verifies zero console.error / pageerror on the main workspace and core studio views.
- Verifies zero horizontal overflow at 1366x900 and 390x844.
- Verifies de-AI polish constraints (no blocking opening splash, no template brand
  comparisons / marketing copy, no 11-sparkle constellation or purple-blue neon gradient
  in the reasoning-effort / model selector).
- Verifies sidebar information architecture and core view switching (研究对话, 项目总控,
  文献复算, 设置中心) with clear titles and main content regions.
- Verifies light/dark theme switching readability and settings modal open/close (Esc + button).
- Verifies keyboard focusability of core controls and no native window.confirm/window.prompt
  blocking regular flows.

Every check prints an individual PASS/FAIL line and is summarized at the end. With
``--strict`` (or when run as ``python smoke_ui_polish.py`` after frontend polish lands),
any failed check exits with status 1; without ``--strict`` the script reports the
baseline gaps and exits 0 so it can also be used as a diagnostic on the pre-polish build.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
UI_REPORT_DIR = REPO_ROOT / "runtime" / "ui-polish"
APPEARANCE_KEY = "probelab-appearance-v2"
THEME_MODE_KEY = "probelab-theme-mode-v2"

DESKTOP_VIEWPORT = {"width": 1366, "height": 900}
NARROW_VIEWPORT = {"width": 390, "height": 844}

# Template brand-comparison / marketing phrases that must not be visible in the UI.
MARKETING_PHRASES = (
    "Alma 级",
    "ProbeLab × Alma",
    "Scientify × Novix",
    "Traycer",
    "论文工坊 2.0",
    "AI 深度提炼",
    "Alma Harness",
    "Alma Sidebar",
    "Alma-Style",
    "Alma Pattern",
    "Alma References",
)

# Core sidebar views: (visible label, expected testid/selector, expected visible title hint).
CORE_VIEWS = (
    ("研究对话", '[data-testid="sidebar-nav-chat"]', ("ProbeLab", "严谨")),
    ("项目总控", '[data-testid="sidebar-nav-projects"], [data-testid="app-sidebar"] button:has-text("项目总控")', ("项目", "知识")),
    ("文献复算", '[data-testid="sidebar-nav-replication"], [data-testid="app-sidebar"] button:has-text("文献复算")', ("复算", "文献")),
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
    raise RuntimeError("Microsoft Edge / Chrome executable not found.")


def _find_backend_python() -> Path:
    """Return the Python interpreter that can import app.main (the backend venv when available).

    Playwright lives in the system Python on developer machines; the backend venv holds
    FastAPI/nibabel/etc. We launch uvicorn with the backend venv and drive Chromium with
    the current interpreter's Playwright installation.
    """
    candidates = [Path(sys.executable)]
    # Worktrees may not have their own .venv; backends commonly install it in the main checkout.
    sibling_venv = REPO_ROOT.parent / "DeepLab" / "backend" / ".venv" / "Scripts" / "python.exe"
    for root in (REPO_ROOT, REPO_ROOT.parent, REPO_ROOT.parent.parent):
        for sub in ("Scripts/python.exe", "bin/python"):
            venv_python = root / "backend" / ".venv" / sub
            if venv_python.is_file() and venv_python not in candidates:
                candidates.append(venv_python)
    if sibling_venv.is_file() and sibling_venv not in candidates:
        candidates.append(sibling_venv)
    for env_name in ("PROBELAB_BACKEND_PYTHON", "VIRTUAL_ENV"):
        override = os.environ.get(env_name)
        if override:
            extra = Path(override) / "Scripts" / "python.exe" if env_name == "VIRTUAL_ENV" else Path(override)
            if extra.is_file() and extra not in candidates:
                candidates.insert(0, extra)
    for candidate in candidates:
        probe = subprocess.run(
            [str(candidate), "-c", "import uvicorn, fastapi, nibabel"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if probe.returncode == 0:
            return candidate
    raise RuntimeError("No Python interpreter with uvicorn, fastapi and nibabel installed")


def _http_req(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None, timeout: float = 5.0) -> tuple[int, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"detail": raw}


class Audit:
    """Collects and prints an individual PASS/FAIL line for each assertion."""

    def __init__(self) -> None:
        self.results: list[dict[str, Any]] = []

    def check(self, code: str, label: str, ok: bool, detail: str = "") -> bool:
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {code} {label}" + (f" :: {detail}" if detail else ""), flush=True)
        self.results.append({"code": code, "label": label, "status": status, "detail": detail})
        return ok

    @property
    def failed(self) -> list[dict[str, Any]]:
        return [r for r in self.results if r["status"] == "FAIL"]


def _visible_text(page: Any) -> str:
    """Visible DOM text (body.inner_text covers rendered text, not source code)."""
    return page.evaluate("() => document.body ? document.body.innerText : ''") or ""


def _install_appearance_defaults(context: Any, *, splash_enabled: bool = False, mode: str = "light") -> None:
    """Seed isolated localStorage so the audit starts from a deterministic appearance."""
    script = (
        "(() => {"
        "  try {"
        f"    localStorage.setItem({json.dumps(APPEARANCE_KEY)}, JSON.stringify("
        "      {preset: 'percho', accent_color: '#18181b', surface_tint: 'pure',"
        f"       custom_bg: '#ffffff', font_scale: 'normal', splash_enabled: {'true' if splash_enabled else 'false'},"
        "       brand_name: 'ProbeLab', hero_slogan: '严谨、可复现的科研工作台'}));"
        f"    localStorage.setItem({json.dumps(THEME_MODE_KEY)}, {json.dumps(mode)});"
        "  } catch {}"
        "})();"
    )
    context.add_init_script(script)


def _open_settings(page: Any) -> Any:
    """Open the settings modal via sidebar '设置' or Ctrl+, and return its dialog locator."""
    dialog = page.locator('[role="dialog"][aria-label*="设置"]')
    if dialog.count() and dialog.first.is_visible():
        return dialog.first
    trigger = page.locator('[data-testid="app-sidebar"] button:has-text("设置")').first
    if trigger.count() and trigger.is_visible():
        trigger.click()
    else:
        page.keyboard.press("Control+,")
    dialog.wait_for(state="visible", timeout=10000)
    return dialog.first


def _check_overflow(page: Any, label: str) -> tuple[int, str]:
    return page.evaluate(
        """() => {
            const el = document.documentElement;
            const over = Math.max(0, el.scrollWidth - el.clientWidth);
            return [over, `scrollWidth=${el.scrollWidth}, clientWidth=${el.clientWidth}`];
        }"""
    )


def _check_theme_readability(page: Any, audit: Audit, mode: str) -> None:
    """Check canvas/body text contrast and absence of large hardcoded dark surfaces."""
    metrics = page.evaluate(
        r"""() => {
            const s = getComputedStyle(document.documentElement);
            const body = getComputedStyle(document.body);
            const parseRgba = (v) => {
                const t = String(v || '').trim().toLowerCase();
                if (!t || t === 'transparent') return {rgb: [0, 0, 0], a: 0};
                if (/^#[0-9a-f]{6}$/.test(t)) {
                    return {rgb: [1, 3, 5].map(i => parseInt(t.slice(i, i + 2), 16)), a: 1};
                }
                if (/^#[0-9a-f]{3}$/.test(t)) {
                    return {rgb: [1, 2, 3].map(i => parseInt(t[i] + t[i], 16)), a: 1};
                }
                const fnMatch = t.match(/^rgba?\(([^)]+)\)$/);
                if (fnMatch) {
                    const inner = fnMatch[1].trim();
                    const slashParts = inner.split('/');
                    const rgbPart = slashParts[0].trim();
                    const rawChannels = rgbPart.split(/[\s,]+/).filter(Boolean).map(Number);
                    let a = 1;
                    if (slashParts.length === 2) {
                        const rawA = slashParts[1].trim();
                        a = rawA.endsWith('%') ? parseFloat(rawA) / 100 : parseFloat(rawA);
                    } else if (rawChannels.length >= 4) {
                        a = rawChannels[3];
                    }
                    if (!Number.isFinite(a)) a = 1;
                    return {rgb: rawChannels.slice(0, 3), a: Math.max(0, Math.min(1, a))};
                }
                return {rgb: (t.match(/[0-9]+(?:\.[0-9]+)?/g) || []).slice(0, 3).map(Number), a: 1};
            };
            const parse = (v) => parseRgba(v).rgb;
            const lum = (rgb) => {
                if (rgb.length < 3) return 0;
                const c = rgb.map(x => {
                    const u = x / 255;
                    return u <= 0.03928 ? u / 12.92 : Math.pow((u + 0.055) / 1.055, 2.4);
                });
                return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
            };
            const bg = parse(s.getPropertyValue('--dl-bg')) ;
            const fg = parse(s.getPropertyValue('--dl-text'));
            const bgVarMissing = s.getPropertyValue('--dl-bg').trim() === '';
            const fgVarMissing = s.getPropertyValue('--dl-text').trim() === '';
            const bgLum = (!bgVarMissing && bg.length === 3) ? lum(bg) : lum(parse(body.backgroundColor));
            const fgLum = (!fgVarMissing && fg.length === 3) ? lum(fg) : lum(parse(body.color));
            const contrast = (Math.max(bgLum, fgLum) + 0.05) / (Math.min(bgLum, fgLum) + 0.05);
            // Inspect visible top-level surfaces for large dark panels in light mode.
            // Ignore transparent/low-alpha washes (e.g. --dl-wash-bg rgba(28, 28, 33, 0.03))
            // while still catching opaque or high-alpha (a >= 0.25) dark backgrounds.
            let darkPanels = 0;
            if (!document.documentElement.classList.contains('dark')) {
                const nodes = document.querySelectorAll('body *');
                for (const n of nodes) {
                    const r = n.getBoundingClientRect();
                    if (r.width < 320 || r.height < 220 || r.width * r.height < 120000) continue;
                    const cs = getComputedStyle(n);
                    if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) < 0.1) continue;
                    const {rgb, a} = parseRgba(cs.backgroundColor);
                    if (a < 0.25) continue;
                    if (rgb.length === 3 && lum(rgb) < 0.04) {
                        // Ignore explicit dark overlay backdrops / dialogs.
                        if (n.closest('[role="dialog"], [aria-hidden="true"], .fixed')) continue;
                        darkPanels += 1;
                    }
                }
            }
            return {
                dark: document.documentElement.classList.contains('dark'),
                bgLum: bgLum, fgLum: fgLum, contrast: contrast,
                darkPanels: darkPanels,
                bodyBg: body.backgroundColor, bodyColor: body.color,
            };
        }"""
    )
    expected_dark = mode == "dark"
    is_consistent = bool(metrics["dark"]) == expected_dark
    audit.check(
        f"E1.{mode}",
        f"{mode} 模式主题变量生效且正文对比度 >= 4.5",
        is_consistent and metrics["contrast"] >= 4.5,
        f"dark={metrics['dark']}, contrast={metrics['contrast']:.2f}, bodyBg={metrics['bodyBg']}",
    )
    audit.check(
        f"E2.{mode}",
        f"{mode} 模式无大面积硬编码深色底导致文字不可读",
        metrics["darkPanels"] == 0,
        f"darkPanels={metrics['darkPanels']}",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="ProbeLab UI/UX polish Playwright audit")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero when any check fails")
    parser.add_argument("--report", action="store_true", help="Always write a JSON report to runtime/ui-polish")
    parser.add_argument(
        "--frontend-dist",
        type=str,
        default="",
        help="Optional path to a built frontend/dist directory (defaults to worktree frontend/dist)",
    )
    args = parser.parse_args()

    UI_REPORT_DIR.mkdir(parents=True, exist_ok=True)
    tmp_data_dir = UI_REPORT_DIR / "_tmp_ui_data"
    if tmp_data_dir.exists():
        shutil.rmtree(tmp_data_dir, ignore_errors=True)
    tmp_data_dir.mkdir(parents=True, exist_ok=True)

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PROBELAB_DATA_DIR"] = str(tmp_data_dir)
    env["PYTHONPATH"] = str(BACKEND_DIR)
    env["PYTHONUTF8"] = "1"
    env["PROBELAB_DISABLE_DEV_SAMPLE_CACHE"] = "1"
    env.pop("PROBELAB_FORCE_CLEAN_CHECKOUT_TEST", None)
    if args.frontend_dist:
        dist_path = Path(args.frontend_dist).expanduser().resolve()
        if not (dist_path / "index.html").is_file():
            raise RuntimeError(f"--frontend-dist does not contain index.html: {dist_path}")
        env["PROBELAB_FRONTEND_DIST"] = str(dist_path)
    elif (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        env["PROBELAB_FRONTEND_DIST"] = str((REPO_ROOT / "frontend" / "dist").resolve())

    server_proc = subprocess.Popen(
        [
            str(_find_backend_python()),
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    audit = Audit()
    console_errors: list[str] = []
    page_errors: list[str] = []
    external_urls: list[str] = []
    native_dialogs_triggered: list[str] = []

    try:
        health = None
        deadline = time.time() + 60.0
        while time.time() < deadline:
            if server_proc.poll() is not None:
                err = (server_proc.stderr.read() if server_proc.stderr else b"").decode("utf-8", errors="replace")
                raise RuntimeError(f"Uvicorn exited early: {err}")
            try:
                code, info = _http_req(f"{base_url}/api/health", timeout=3.0)
                if code == 200 and isinstance(info, dict) and info.get("ok"):
                    health = info
                    break
            except Exception:
                pass
            time.sleep(0.25)
        if not health:
            raise RuntimeError("ProbeLab backend failed to become healthy")

        exe_path = _find_browser_executable()
        with sync_playwright() as p:
            browser = p.chromium.launch(
                executable_path=exe_path,
                headless=True,
                args=["--no-first-run", "--disable-gpu"],
            )

            # ---- C1b. Clean-install empty localStorage + reload must never show SplashIntro ----
            clean_ctx = browser.new_context(viewport=DESKTOP_VIEWPORT, locale="zh-CN")
            clean_page = clean_ctx.new_page()

            def _guard_clean(route: Any) -> None:
                url = route.request.url
                if url.startswith(("http://127.0.0.1:", "http://localhost:", "data:", "blob:")):
                    route.continue_()
                else:
                    route.abort()

            clean_page.route("**/*", _guard_clean)
            clean_page.goto(base_url, wait_until="networkidle", timeout=30000)
            clean_page.locator('[data-testid="app-sidebar"]').wait_for(state="visible", timeout=15000)
            clean_splash = clean_page.locator('[aria-label*="启动过渡"], [aria-label*="Splash"]')
            first_visit_splash = clean_splash.count() > 0 and clean_splash.first.is_visible()
            clean_page.reload(wait_until="networkidle", timeout=30000)
            clean_page.locator('[data-testid="app-sidebar"]').wait_for(state="visible", timeout=15000)
            clean_page.wait_for_timeout(150)
            clean_splash_after = clean_page.locator('[aria-label*="启动过渡"], [aria-label*="Splash"]')
            reload_splash = clean_splash_after.count() > 0 and clean_splash_after.first.is_visible()
            audit.check(
                "C1b",
                "全新空 localStorage 首访与重载后均无阻塞型 Splash 开场遮罩",
                not first_visit_splash and not reload_splash,
                f"firstVisitSplash={first_visit_splash}, reloadSplash={reload_splash}",
            )
            clean_ctx.close()

            # Disable opening splash via backend config too for subsequent deterministic checks.
            _http_req(f"{base_url}/api/config", method="PUT", payload={"appearance": {"splash_enabled": False}})

            context = browser.new_context(viewport=DESKTOP_VIEWPORT, locale="zh-CN")
            _install_appearance_defaults(context, splash_enabled=False, mode="light")
            page = context.new_page()

            def _guard_route(route: Any) -> None:
                url = route.request.url
                if url.startswith(("http://127.0.0.1:", "http://localhost:", "data:", "blob:")):
                    route.continue_()
                else:
                    external_urls.append(url)
                    route.abort()

            page.route("**/*", _guard_route)
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "dialog",
                lambda dlg: (native_dialogs_triggered.append(f"{dlg.type}:{dlg.message}"), dlg.dismiss()),
            )

            page.goto(base_url, wait_until="networkidle", timeout=30000)
            page.locator('[data-testid="app-sidebar"]').wait_for(state="visible", timeout=15000)

            # ---- A. Zero console/page errors ----
            audit.check("A1", "主界面无 console.error / pageerror", not console_errors and not page_errors,
                        f"console={console_errors[:2]}, page={page_errors[:2]}")
            audit.check("A2", "零外部网络请求（离线运行）", not external_urls, f"external={external_urls[:2]}")

            # ---- B. Dual-viewport layout stability ----
            over, detail = _check_overflow(page, "desktop")
            audit.check("B1", "桌面 1366x900 无水平溢出 (scrollWidth <= clientWidth + 2)", over <= 2, f"{detail}, over={over}px")

            # ---- C. De-AI polish checks ----
            splash = page.locator('[aria-label*="启动过渡"], [aria-label*="Splash"]')
            audit.check("C1", "首屏默认无阻塞型 Splash 开场遮罩", splash.count() == 0 or not splash.first.is_visible(),
                        f"splashVisible={splash.count() > 0 and splash.first.is_visible()}")

            visible = _visible_text(page)
            found_phrases = [phrase for phrase in MARKETING_PHRASES if phrase in visible]
            audit.check("C2", "可见文案不含模板化品牌对标/营销腔", not found_phrases, f"found={found_phrases}")

            # Open the model / reasoning-effort selector and inspect its DOM & CSS.
            picker_btn = page.locator('[data-testid="composer-model-picker-btn"]')
            if picker_btn.count() and picker_btn.is_visible():
                picker_btn.first.click()
                # Support both the new segmented control (radiogroup "推理强度") and legacy slider ("推理深度").
                segmented = page.locator('[role="radiogroup"][aria-label="推理强度"]')
                slider = page.locator('[role="slider"][aria-label="推理深度"]')
                effort_root = None
                effort_mode = "missing"
                try:
                    segmented.wait_for(state="visible", timeout=5000)
                    effort_root = segmented
                    effort_mode = "segmented"
                except Exception:
                    slider.wait_for(state="visible", timeout=5000)
                    effort_root = slider
                    effort_mode = "slider"
                if effort_mode == "segmented":
                    max_radio = effort_root.locator('[role="radio"]').last
                    max_radio.click()
                    page.wait_for_timeout(80)
                    effort_text = effort_root.text_content() or ""
                    audit.check(
                        "C3c",
                        "推理强度分段控制器使用规范中文档位（低/中/高/极高）",
                        all(lbl in effort_text for lbl in ("低", "中", "高", "极高")),
                        f"text={effort_text}",
                    )
                else:
                    effort_root.focus()
                    for _ in range(4):
                        page.keyboard.press("ArrowRight")
                        page.wait_for_timeout(60)
                    effort_text = effort_root.text_content() or ""
                sparkle_count = effort_text.count("✦")
                audit.check(
                    "C3a",
                    "推理强度选择器无 11 颗星光星座 (✦)",
                    sparkle_count == 0,
                    f"mode={effort_mode}, sparkles={sparkle_count}",
                )
                neon = page.evaluate(
                    r"""() => {
                        const root =
                            document.querySelector('[role="radiogroup"][aria-label="推理强度"]') ||
                            document.querySelector('[role="slider"][aria-label="推理深度"]');
                        if (!root) return {gradient: false, purple: false, sparkleNodes: 0};
                        const styles = [root, ...root.querySelectorAll('*')].map(n => {
                            const s = getComputedStyle(n);
                            return {bg: s.backgroundImage, box: s.boxShadow, color: s.color};
                        });
                        const gradient = styles.some(s => /linear-gradient|radial-gradient/.test(s.bg));
                        const purple = styles.some(s => /147,\s*51,|139,\s*92,|167,\s*139,|#8b5cf6|#a78bfa/i.test(s.bg + s.box + s.color));
                        const sparkleNodes = document.querySelectorAll('.reasoning-effort-sparkle, .reasoning-effort-sparkle-glint, .reasoning-effort-max-sparkles').length;
                        return {gradient, purple, sparkleNodes};
                    }"""
                )
                has_neon = neon["gradient"] or neon["purple"] or neon["sparkleNodes"] > 0
                audit.check(
                    "C3b",
                    "推理强度/模型选择器无紫蓝霓虹渐变与星光节点",
                    not has_neon,
                    f"detail={neon}",
                )
                # Close popover by clicking the trigger again.
                picker_btn.first.click()
            else:
                audit.check("C3a", "推理强度选择器无 11 颗星光星座 (✦)", False, "model picker trigger not found")
                audit.check("C3b", "推理强度/模型选择器无紫蓝霓虹渐变与星光节点", False, "model picker trigger not found")

            # ---- D. Sidebar IA & core view switching ----
            sidebar = page.locator('[data-testid="app-sidebar"]')
            nav_buttons = sidebar.locator("button")
            audit.check("D0", "侧栏提供清晰的主导航按钮 (>= 4)", nav_buttons.count() >= 4,
                        f"count={nav_buttons.count()}")
            sidebar_txt = sidebar.inner_text() or ""
            core_entries = ("研究对话", "项目总控", "文献复算")
            missing_core = [g for g in core_entries if g not in sidebar_txt]
            has_projects_section = "项目与会话" in sidebar_txt
            has_footer_settings = "设置" in sidebar_txt
            dispatch_toggle = sidebar.locator('[data-testid="sidebar-dispatch-toggle"]')
            has_footer_dispatch = dispatch_toggle.count() > 0 and dispatch_toggle.first.is_visible()
            studios_toggle = sidebar.locator('[data-testid="sidebar-studios-toggle"]')
            studios_default_collapsed = (
                studios_toggle.count() > 0 and studios_toggle.first.get_attribute("aria-expanded") == "false"
            )
            missing_studios: list[str] = []
            if studios_toggle.count() > 0 and studios_toggle.first.is_visible():
                if studios_default_collapsed:
                    studios_toggle.first.click()
                    page.wait_for_timeout(180)
                expanded_txt = sidebar.inner_text() or ""
                expected_studios = [
                    "论文工坊",
                    "方案编排",
                    "科研看板",
                    "科研冲刺",
                    "头脑风暴",
                    "科研绘图",
                    "技能中心",
                    "自主探索",
                ]
                if health.get("scheduling"):
                    expected_studios.append("定时任务")
                missing_studios = [s for s in expected_studios if s not in expanded_txt]
                # Collapse back to keep initial sidebar layout clean for subsequent assertions.
                studios_toggle.first.click()
                page.wait_for_timeout(150)
            else:
                missing_studios = ["科研工坊折叠按钮缺失"]
            d0b_ok = (
                not missing_core
                and has_projects_section
                and has_footer_settings
                and has_footer_dispatch
                and studios_default_collapsed
                and not missing_studios
            )
            audit.check(
                "D0b",
                "侧栏采用 3 段式原生架构（3 核心入口 + 默认折叠科研工坊 + 项目与会话 + 底栏设置/调度台）",
                d0b_ok,
                f"missingCore={missing_core}, projects={has_projects_section}, settings={has_footer_settings}, "
                f"dispatch={has_footer_dispatch}, defaultCollapsed={studios_default_collapsed}, missingStudios={missing_studios}",
            )

            for idx, (label, selector, hints) in enumerate(CORE_VIEWS, start=1):
                btn = page.locator(selector).first
                if not (btn.count() and btn.is_visible()):
                    audit.check(f"D{idx}", f"切换到「{label}」视图并正常渲染", False, "nav button not found")
                    continue
                btn.click()
                # Lazy-loaded studio views (e.g. ProjectHub) first show a loading state;
                # wait for either a main content region or a non-empty loading/empty state.
                try:
                    page.wait_for_function(
                        """() => {
                            const roots = [...document.querySelectorAll(
                                'main, [data-testid="project-hub-scroll"], [data-testid="replication-scroll"], [data-testid="home-scroll"]'
                            )];
                            return roots.some(r => r.getBoundingClientRect().height >= 200);
                        }""",
                        timeout=8000,
                    )
                except Exception:
                    pass
                body = _visible_text(page)
                title_ok = any(h in body for h in hints)
                content_nodes = page.evaluate(
                    """() => {
                        const roots = [...document.querySelectorAll(
                            'main, [data-testid="project-hub-scroll"], [data-testid="replication-scroll"], [data-testid="home-scroll"]'
                        )];
                        return Math.round(Math.max(0, ...roots.map(r => r.getBoundingClientRect().height)));
                    }"""
                )
                err_count = len(console_errors) + len(page_errors)
                # A view is considered rendered if either its main content region has
                # height, or there is a visible loading/empty-state region in the workspace.
                has_content = content_nodes >= 200 or page.evaluate(
                    """() => {
                        const body = document.querySelector('[data-testid="app-sidebar"]')?.nextElementSibling;
                        return !!(body && body.innerText.trim().length > 30);
                    }"""
                )
                audit.check(
                    f"D{idx}",
                    f"切换到「{label}」视图并正常渲染（有标题与主内容区）",
                    title_ok and has_content and err_count == 0,
                    f"titleOk={title_ok}, mainHeight={content_nodes}px, errors={err_count}",
                )

            # Settings view (settings center modal) must render a clear title.
            settings_dialog = _open_settings(page)
            settings_text = settings_dialog.inner_text() or ""
            audit.check("D4", "设置中心弹窗正常打开且有清晰标题与主内容区",
                        "设置" in settings_text and len(settings_text) > 80,
                        f"dialogTextLen={len(settings_text)}")

            # Close settings temporarily to run D5 single-header guard across 6 studios.
            page.keyboard.press("Escape")
            try:
                settings_dialog.wait_for(state="hidden", timeout=6000)
            except Exception:
                pass
            single_header_targets = (
                ("项目总控", False),
                ("文献复算", False),
                ("论文工坊", True),
                ("科研看板", True),
                ("科研绘图", True),
                ("技能中心", True),
            )
            header_issues: list[str] = []
            for st_label, in_studios in single_header_targets:
                if in_studios and studios_toggle.count() > 0:
                    if studios_toggle.first.get_attribute("aria-expanded") != "true":
                        studios_toggle.first.click()
                        page.wait_for_timeout(150)
                nav_btn = sidebar.locator("button", has_text=st_label).first
                if not (nav_btn.count() and nav_btn.is_visible()):
                    header_issues.append(f"{st_label}:nav-missing")
                    continue
                nav_btn.click()
                page.wait_for_timeout(350)
                h_info = page.evaluate(
                    """() => {
                        const headers = [...document.querySelectorAll('header')].filter(h => {
                            const cs = getComputedStyle(h);
                            if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) < 0.1) return false;
                            const r = h.getBoundingClientRect();
                            return r.width > 0 && r.height > 0;
                        });
                        return {
                            count: headers.length,
                            heights: headers.map(h => Math.round(h.getBoundingClientRect().height)),
                        };
                    }"""
                )
                if h_info["count"] != 1 or any(hh > 46 for hh in h_info["heights"]):
                    header_issues.append(f"{st_label}:count={h_info['count']},heights={h_info['heights']}")
            if studios_toggle.count() > 0 and studios_toggle.first.get_attribute("aria-expanded") == "true":
                studios_toggle.first.click()
                page.wait_for_timeout(120)
            chat_nav = page.locator('[data-testid="sidebar-nav-chat"]').first
            if chat_nav.count() and chat_nav.is_visible():
                chat_nav.click()
                page.wait_for_timeout(220)
            audit.check(
                "D5",
                "六大工作室桌面态均为单顶栏 (visible <header> == 1 且高度 <= 46px)",
                not header_issues,
                f"issues={header_issues}",
            )
            # Re-open settings so subsequent E1.light check matches previous flow cleanly.
            settings_dialog = _open_settings(page)

            # ---- E. Light/dark theme + settings modal close ----
            _check_theme_readability(page, audit, "light")
            # Close settings first so the modal backdrop does not intercept header clicks.
            page.keyboard.press("Escape")
            try:
                settings_dialog.wait_for(state="hidden", timeout=6000)
            except Exception:
                pass
            theme_toggle = page.locator('button[aria-label="切换浅色或深色主题"]')
            if theme_toggle.count() and theme_toggle.is_visible():
                theme_toggle.first.click()
                page.wait_for_timeout(250)
                audit.check("E3", "亮暗主题切换按钮生效", True)
            else:
                audit.check("E3", "亮暗主题切换按钮生效", False, "theme toggle not found")
            _check_theme_readability(page, audit, "dark")

            # Reopen settings while in dark mode to verify modal close paths.
            settings_dialog = _open_settings(page)

            # Close via Escape.
            page.keyboard.press("Escape")
            try:
                settings_dialog.wait_for(state="hidden", timeout=6000)
                esc_closed = True
            except Exception:
                esc_closed = not settings_dialog.is_visible()
            audit.check("E4", "设置弹窗可通过 Esc 关闭", esc_closed)

            # Reopen and close via close button.
            settings_dialog = _open_settings(page)
            close_btn = settings_dialog.locator('button[aria-label="关闭设置"]')
            if close_btn.count() and close_btn.is_visible():
                close_btn.first.click()
                try:
                    settings_dialog.wait_for(state="hidden", timeout=6000)
                    btn_closed = True
                except Exception:
                    btn_closed = not settings_dialog.is_visible()
                audit.check("E5", "设置弹窗可通过关闭按钮关闭", btn_closed)
            else:
                audit.check("E5", "设置弹窗可通过关闭按钮关闭", False, "close button not found")

            # Restore light mode for narrow-viewport checks.
            theme_toggle = page.locator('button[aria-label="切换浅色或深色主题"]')
            if theme_toggle.count() and theme_toggle.is_visible():
                theme_toggle.first.click()
                page.wait_for_timeout(250)

            # ---- F. Interaction & focus availability ----
            focus_results: list[str] = []
            new_btn = sidebar.locator('[data-testid="sidebar-new-session-btn"]').first
            if new_btn.count() and new_btn.is_visible():
                new_btn.focus()
                if not page.evaluate("() => document.activeElement?.getAttribute('data-testid') === 'sidebar-new-session-btn'"):
                    focus_results.append("sidebar-new-session-btn:not-focused")
            else:
                focus_results.append("sidebar-new-session-btn:missing")

            focus_targets = [
                ("研究对话",),
                ("设置",),
                ("项目总控",),
                ("文献复算",),
            ]
            for label_opts in focus_targets:
                loc = None
                chosen_label = label_opts[0]
                for opt in label_opts:
                    cand = sidebar.locator("button", has_text=opt).first
                    if cand.count() and cand.is_visible():
                        loc = cand
                        chosen_label = opt
                        break
                if loc is None:
                    focus_results.append(f"{label_opts[0]}:missing")
                    continue
                loc.focus()
                focused = page.evaluate(
                    """(label) => {
                        const el = document.activeElement;
                        return !!(el && el.tagName === 'BUTTON' && el.innerText.includes(label));
                    }""",
                    chosen_label,
                )
                if not focused:
                    focus_results.append(f"{chosen_label}:not-focused")
            picker_btn = page.locator('[data-testid="composer-model-picker-btn"]')
            if picker_btn.count() and picker_btn.is_visible():
                picker_btn.first.focus()
                if not page.evaluate("() => document.activeElement?.getAttribute('data-testid') === 'composer-model-picker-btn'"):
                    focus_results.append("composer-model-picker-btn:not-focused")
            audit.check("F1", "核心按钮/输入框可正常键盘聚焦", not focus_results, f"issues={focus_results}")

            # Trigger non-destructive "重命名" / "新建项目" style flow only if it wouldn't
            # mutate state; instead assert no native dialog during normal navigation & settings.
            audit.check("F2", "常规流程不依赖 window.confirm / window.prompt 阻断",
                        not native_dialogs_triggered, f"dialogs={native_dialogs_triggered[:3]}")

            # Narrow 390x844 checks on the main views.
            page.set_viewport_size(NARROW_VIEWPORT)
            page.wait_for_timeout(350)
            over, detail = _check_overflow(page, "narrow")
            audit.check("B2", "紧凑/窄屏 390x844 无水平溢出 (scrollWidth <= clientWidth + 2)", over <= 2,
                        f"{detail}, over={over}px")

            # Also check core views at narrow width. On narrow screens the sidebar is
            # collapsed by default, so open it with the header toggle before each click.
            sidebar_toggle = page.locator('button[aria-label="切换侧边栏"]')
            for idx, (label, selector, _hints) in enumerate(CORE_VIEWS, start=1):
                if sidebar_toggle.count() and sidebar_toggle.is_visible():
                    expanded = sidebar_toggle.first.get_attribute("aria-expanded") == "true"
                    if not expanded:
                        sidebar_toggle.first.click()
                        page.wait_for_timeout(200)
                btn = page.locator(selector).first
                if btn.count() and btn.is_visible():
                    btn.click()
                    page.wait_for_timeout(300)
                over_v, detail_v = _check_overflow(page, "narrow-view")
                audit.check(
                    f"B2.{idx}",
                    f"窄屏下「{label}」视图无水平溢出",
                    over_v <= 2,
                    f"{detail_v}, over={over_v}px",
                )
                if label in ("项目总控", "文献复算"):
                    clipped = page.evaluate(
                        """() => {
                            const vw = window.innerWidth;
                            const isInHScroll = (el) => {
                                let cur = el.parentElement;
                                while (cur && cur !== document.body) {
                                    const ov = getComputedStyle(cur).overflowX;
                                    if ((ov === 'auto' || ov === 'scroll') && cur.scrollWidth > cur.clientWidth + 2) {
                                        return true;
                                    }
                                    cur = cur.parentElement;
                                }
                                return false;
                            };
                            const bad = [];
                            for (const btn of document.querySelectorAll('button')) {
                                if (btn.closest('[data-testid="app-sidebar"]')) continue;
                                const cs = getComputedStyle(btn);
                                if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) < 0.1) continue;
                                const r = btn.getBoundingClientRect();
                                if (r.width <= 0 || r.height <= 0 || r.left < -2) continue;
                                if (isInHScroll(btn)) continue;
                                if (r.right > vw + 2) {
                                    bad.push({
                                        text: (btn.innerText || btn.getAttribute('aria-label') || '').trim().slice(0, 24),
                                        right: Math.round(r.right),
                                        vw,
                                    });
                                }
                            }
                            return bad;
                        }"""
                    )
                    audit.check(
                        f"B2.{idx}b",
                        f"窄屏下「{label}」可见按钮右边界未裁切 (right <= viewport + 2)",
                        not clipped,
                        f"clipped={clipped[:4]}",
                    )

            audit.check("A3", "全量视图切换后仍无 console.error / pageerror",
                        not console_errors and not page_errors,
                        f"console={console_errors[:2]}, page={page_errors[:2]}")

            context.close()
            browser.close()

    finally:
        if server_proc.poll() is None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server_proc.kill()
                server_proc.wait(timeout=5)
        shutil.rmtree(tmp_data_dir, ignore_errors=True)

    failed = audit.failed
    print("\n" + "=" * 72)
    print(f"UI POLISH AUDIT SUMMARY: {len(audit.results) - len(failed)}/{len(audit.results)} PASS, {len(failed)} FAIL")
    for item in failed:
        print(f"  FAIL {item['code']} {item['label']} :: {item['detail']}")
    print("=" * 72, flush=True)

    report = {
        "mode": "offline_ui_polish_acceptance",
        "strict": args.strict,
        "backend_health": health,
        "total": len(audit.results),
        "passed": len(audit.results) - len(failed),
        "failed": len(failed),
        "checks": audit.results,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "external_network_requests": external_urls,
        "native_dialogs": native_dialogs_triggered,
    }
    if args.report or args.strict or failed:
        (UI_REPORT_DIR / "ui_polish_audit.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    return 1 if (args.strict and failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
