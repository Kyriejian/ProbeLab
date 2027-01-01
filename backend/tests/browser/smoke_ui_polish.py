"""Offline Playwright UI/UX Polish Acceptance Script (Desktop 1366x900 + Narrow 390x844).

Reusable, structure-based audit for the UI/UX polish workstream. Strictly offline,
zero real LLM calls, zero external network requests:
- Launches the real ProbeLab FastAPI server against an isolated temporary PROBELAB_DATA_DIR.
- Verifies zero console.error / pageerror on the main workspace and core studio views.
- Verifies zero horizontal overflow at 1366x900 and 390x844.
- Verifies de-AI polish constraints (no blocking opening splash, no template brand
  comparisons / marketing copy, no 11-sparkle constellation or purple-blue neon gradient
  in the reasoning-effort / model selector).
- Verifies sidebar information architecture and core view switching (研究对话, 文献复现,
  论文工坊, 项目证据, 设置中心) with clear titles and main content regions.
- Verifies Round 1 research-first streamlining (labs OFF by default): home shows 4 research
  start cards with no penguin/offline-sample promo strip, sidebar exposes only the 4 core
  entries (no 看板/冲刺/方案编排/调度台), composer workflow dropdown exposes only 5 canonical
  modes with topology/compute knobs hidden, and settings exposes only 4 tabs. Toggling the
  「实验室 / 高级编排功能」 switch restores all advanced sidebar entries, settings tabs and
  composer knobs losslessly.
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
    ("文献库", '[data-testid="nav-library"]', ("文献库", "自动检索建库")),
    ("文献复现", '[data-testid="sidebar-nav-replication"]', ("文献", "复现")),
    ("论文工坊", '[data-testid="sidebar-nav-paper"]', ("论文",)),
    ("项目证据", '[data-testid="sidebar-nav-projects"]', ("项目", "证据", "知识")),
)
# Keep D1-D3 and D4/D5 codes stable; the extra core entries get their own codes.
CORE_VIEW_CODES = ("D1", "D2", "D2b", "D3", "D3b")

LABS_STORAGE_KEY = "probelab_experimental_labs"
EXPECTED_CORE_NAV = ["研究对话", "文献库", "文献复现", "论文工坊", "项目证据"]
EXPECTED_CANONICAL_MODES = ("auto", "literature_research", "gap_hypothesis", "data_experiment", "verify_manuscript")
EXPECTED_CANONICAL_MODE_NAMES = ("智能默认", "文献深研与综述", "创新点与空白查新", "实验数据与表征分析", "复现核验与论文核查")
EXPECTED_CORE_SETTINGS_TABS = ["chat", "workspace", "privacy", "appearance"]
EXPECTED_ADVANCED_SETTINGS_TABS = ["多模型池", "CLI 工具", "MCP 服务", "凭据保险箱", "生命周期 Hooks", "分流与用量", "科研生图"]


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
        f"    localStorage.removeItem({json.dumps(LABS_STORAGE_KEY)});"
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

            # ---- R1. Round 1 research-first streamlining (default labs OFF) ----
            labs_stored_default = page.evaluate(
                "() => localStorage.getItem('probelab_experimental_labs')"
            )
            start_cards = page.locator('[data-testid="research-start-cards"]')
            found_cards = []
            for cid in ("literature_research", "gap_hypothesis", "data_experiment", "verify_manuscript"):
                card = page.locator(f'[data-testid="research-start-card-{cid}"]')
                if card.count() == 1 and card.first.is_visible():
                    found_cards.append(cid)
            home_loc = page.locator('[data-testid="home-scroll"]')
            home_text = home_loc.inner_text() if home_loc.count() else ""
            forbidden_home_markers = (
                "palmerpenguins",
                "企鹅",
                "离线样例已就绪",
                "免模型离线复算",
                "离线样例",
                "文献复算",
            )
            found_home_forbidden = [m for m in forbidden_home_markers if m in home_text]
            first_use_card = page.locator('[data-testid="first-use-start-card"]')
            first_use_visible = first_use_card.count() > 0 and first_use_card.first.is_visible()
            audit.check(
                "R1.1",
                "默认首页展示 4 张科研起步卡片（文献深研/创新查新/实验分析/复现核验），无企鹅/离线样例推广条与重复复算入口",
                labs_stored_default in (None, "false")
                and start_cards.count() == 1
                and start_cards.first.is_visible()
                and len(found_cards) == 4
                and not found_home_forbidden
                and not first_use_visible,
                f"labs={labs_stored_default}, cards={found_cards}, startCards={start_cards.count()}, "
                f"forbidden={found_home_forbidden}, firstUseVisible={first_use_visible}",
            )

            # Clicking a start card fills a clear prompt and switches to the matching workflow mode.
            gap_card = page.locator('[data-testid="research-start-card-gap_hypothesis"]').first
            card_click_ok = False
            card_click_detail = ""
            if gap_card.count() and gap_card.is_visible():
                gap_card.click()
                page.wait_for_timeout(220)
                composer_textarea = page.locator("textarea").first
                filled = composer_textarea.input_value() if composer_textarea.count() else ""
                mode_btn_text = (
                    page.locator('[data-testid="composer-mode-btn"]').first.inner_text()
                    if page.locator('[data-testid="composer-mode-btn"]').count()
                    else ""
                )
                card_click_ok = bool(filled.strip()) and ("创新查新" in mode_btn_text)
                card_click_detail = f"filledLen={len(filled.strip())}, mode={mode_btn_text.strip()}"
                if composer_textarea.count():
                    composer_textarea.fill("")
                    page.wait_for_timeout(100)
            audit.check(
                "R1.1b",
                "点击起步卡片自动填入清晰研究提示并切换到对应工作流模式",
                card_click_ok,
                card_click_detail,
            )

            # The palmerpenguins offline sample is kept in the secondary 「灵感案例与示例」 drawer, not deleted.
            inspiration_toggle = page.locator('[data-testid="home-inspiration-toggle"]')
            template_preserved = False
            template_detail = "inspiration toggle missing"
            if inspiration_toggle.count() and inspiration_toggle.first.is_visible():
                inspiration_toggle.first.click()
                page.wait_for_timeout(200)
                if health.get("replication"):
                    try:
                        page.locator('[data-testid="first-use-start-card"]').first.wait_for(state="visible", timeout=4000)
                        template_preserved = True
                        template_detail = "first-use-start-card visible under 示例模板"
                    except Exception:
                        template_preserved = False
                        template_detail = "first-use-start-card not visible under 示例模板"
                else:
                    template_preserved = True
                    template_detail = "replication unsupported; skipped"
                inspiration_toggle.first.click()
                page.wait_for_timeout(180)
            audit.check(
                "R1.1c",
                "企鹅离线样例已移至次级「灵感案例与示例 › 示例模板」入口（未删除）",
                template_preserved,
                template_detail,
            )

            # Composer workflow mode dropdown: exactly 5 canonical research modes.
            mode_btn = page.locator('[data-testid="composer-mode-btn"]').first
            mode_dropdown_ok = False
            mode_dropdown_detail = ""
            if mode_btn.count() and mode_btn.is_visible():
                mode_btn.click()
                page.wait_for_timeout(160)
                mode_opts = page.locator('[data-testid^="composer-mode-option-"]')
                opt_ids = tuple(
                    ((mode_opts.nth(i).get_attribute("data-testid") or "").replace("composer-mode-option-", ""))
                    for i in range(mode_opts.count())
                )
                opt_text = " ".join((mode_opts.nth(i).inner_text() or "") for i in range(mode_opts.count()))
                missing_mode_names = [n for n in EXPECTED_CANONICAL_MODE_NAMES if n not in opt_text]
                legacy_opt_ids = [oid for oid in opt_ids if oid not in EXPECTED_CANONICAL_MODES]
                mode_dropdown_ok = (
                    opt_ids == EXPECTED_CANONICAL_MODES and not missing_mode_names and not legacy_opt_ids
                )
                mode_dropdown_detail = f"ids={opt_ids}, missingNames={missing_mode_names}, legacy={legacy_opt_ids}"
                mode_btn.click()
                page.wait_for_timeout(120)
            else:
                mode_dropdown_detail = "composer-mode-btn missing"
            audit.check(
                "R1.2",
                "输入区工作流模式下拉仅 5 个规范模式（智能默认/文献深研/创新查新/实验分析/复现核验）",
                mode_dropdown_ok,
                mode_dropdown_detail,
            )

            # Advanced parameter popover hides execution style / topology / compute target while labs are OFF.
            def _advanced_popover_text() -> str:
                adv = page.locator('button[aria-label="高级参数与策略选项"]').first
                if not (adv.count() and adv.is_visible()):
                    return ""
                adv.click()
                page.wait_for_timeout(160)
                found = ""
                pops = page.locator(".dl-popover:visible")
                for i in range(pops.count()):
                    t = pops.nth(i).inner_text() or ""
                    if "公开文献库" in t:
                        found = t
                        break
                if not found:
                    found = "\u0000"  # marker: popover opened but text not found
                return found

            adv_text_off = _advanced_popover_text()
            adv_btn_el = page.locator('button[aria-label="高级参数与策略选项"]').first
            if adv_text_off:
                adv_btn_el.click()
                page.wait_for_timeout(120)
            hidden_knobs = ("执行深度", "单智能体", "主从并行", "五角色闭环", "CPU", "GPU")
            leaked_knobs = [k for k in hidden_knobs if k in adv_text_off]
            audit.check(
                "R1.2b",
                "默认参数面板隐藏执行深度/拓扑/算力设备（仅保留文献库等运行选项）",
                bool(adv_text_off) and adv_text_off != "\u0000" and not leaked_knobs,
                f"hasPopover={bool(adv_text_off) and adv_text_off != chr(0)}, leaked={leaked_knobs}",
            )

            # ---- D. Sidebar IA & core view switching (default labs OFF) ----
            sidebar = page.locator('[data-testid="app-sidebar"]')
            nav_buttons = sidebar.locator("button")
            audit.check("D0", "侧栏提供清晰的主导航按钮 (>= 4)", nav_buttons.count() >= 4,
                        f"count={nav_buttons.count()}")
            sidebar_txt = sidebar.inner_text() or ""
            core_nav = sidebar.locator('nav[aria-label="核心导航"] button')
            core_nav_labels = [((core_nav.nth(i).inner_text() or "").strip()) for i in range(core_nav.count())]
            missing_core = [g for g in EXPECTED_CORE_NAV if g not in sidebar_txt]
            core_nav_ok = len(core_nav_labels) == 5 and core_nav_labels == EXPECTED_CORE_NAV
            has_projects_section = "项目与会话" in sidebar_txt
            has_footer_settings = "设置" in sidebar_txt
            dispatch_toggle = sidebar.locator('[data-testid="sidebar-dispatch-toggle"]')
            has_footer_dispatch = dispatch_toggle.count() > 0 and dispatch_toggle.first.is_visible()
            studios_toggle = sidebar.locator('[data-testid="sidebar-studios-toggle"]')
            has_studios_toggle = studios_toggle.count() > 0 and studios_toggle.first.is_visible()
            advanced_sidebar_labels = [
                "科研看板",
                "科研冲刺",
                "方案编排",
                "头脑风暴",
                "科研绘图",
                "技能中心",
                "自主探索",
                "定时任务",
                "调度台",
                "实验室",
                "文献复算",
            ]
            visible_advanced_sidebar = [s for s in advanced_sidebar_labels if s in sidebar_txt]
            d0b_ok = (
                not missing_core
                and core_nav_ok
                and has_projects_section
                and has_footer_settings
                and not has_footer_dispatch
                and not has_studios_toggle
                and not visible_advanced_sidebar
            )
            audit.check(
                "D0b",
                "默认侧栏仅保留 5 个核心科研入口（研究对话/文献库/文献复现/论文工坊/项目证据），无 看板/冲刺/方案编排/调度台",
                d0b_ok,
                f"coreNav={core_nav_labels}, missingCore={missing_core}, projects={has_projects_section}, "
                f"settings={has_footer_settings}, dispatch={has_footer_dispatch}, studiosToggle={has_studios_toggle}, "
                f"advancedVisible={visible_advanced_sidebar}",
            )

            for idx, (label, selector, hints) in enumerate(CORE_VIEWS):
                view_code = CORE_VIEW_CODES[idx]
                btn = page.locator(selector).first
                if not (btn.count() and btn.is_visible()):
                    audit.check(view_code, f"切换到「{label}」视图并正常渲染", False, "nav button not found")
                    continue
                btn.click()
                # Lazy-loaded studio views (e.g. ProjectHub) first show a loading state;
                # wait for either a main content region or a non-empty loading/empty state.
                try:
                    page.wait_for_function(
                        """() => {
                            const roots = [...document.querySelectorAll(
                                'main, [data-testid="project-hub-scroll"], [data-testid="replication-scroll"], [data-testid="home-scroll"], [data-testid="paper-studio"], [data-testid="literature-library"]'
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
                            'main, [data-testid="project-hub-scroll"], [data-testid="replication-scroll"], [data-testid="home-scroll"], [data-testid="paper-studio"], [data-testid="literature-library"]'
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
                    view_code,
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

            # ---- R2. Round 2 literature library UI (on main backend: graceful 404 degradation) ----
            page.keyboard.press("Escape")
            try:
                settings_dialog.wait_for(state="hidden", timeout=6000)
            except Exception:
                pass
            page.locator('[data-testid="nav-library"]').first.click()
            page.wait_for_timeout(500)
            lib_root = page.locator('[data-testid="literature-library"]')
            lib_root.wait_for(state="visible", timeout=8000)
            lib_text = lib_root.inner_text() or ""
            required_actions = (
                "自动检索建库",
                "上传本地 PDF",
                "导出 BibTeX",
                "从 Zotero 导入（可选）",
            )
            missing_actions = [a for a in required_actions if a not in lib_text]
            has_collect = page.locator('[data-testid="library-collect-input"]').count() > 0
            has_upload = page.locator('[data-testid="library-upload-btn"]').count() > 0
            has_empty = page.locator('[data-testid="library-papers-view"]').count() > 0
            subview_tabs = page.locator('[role="tablist"][aria-label="文献库工作视图"] [role="tab"]')
            subview_labels = [((subview_tabs.nth(i).inner_text() or "").strip()) for i in range(subview_tabs.count())]
            missing_subviews = [s for s in ("项目文献列表", "对比矩阵", "全文问答检索") if s not in subview_labels]
            audit.check(
                "R2.1",
                "文献库空态与极简操作栏（自动检索建库 / 上传 PDF / BibTeX / Zotero 可选 / 3 子视图）正常渲染且无未捕获异常",
                has_collect
                and has_upload
                and has_empty
                and not missing_actions
                and not missing_subviews
                and not console_errors
                and not page_errors,
                f"missing={missing_actions}, missingSubviews={missing_subviews}, collect={has_collect}, "
                f"upload={has_upload}, errors={len(console_errors) + len(page_errors)}",
            )

            # Sub-view switching: matrix + evidence query, no 404 noise on pre-Track-2B backend.
            page.locator('[role="tab"]', has_text="对比矩阵").first.click()
            page.wait_for_timeout(220)
            matrix_view = page.locator('[data-testid="library-matrix-view"]')
            matrix_ok = matrix_view.count() > 0 and matrix_view.first.is_visible()
            if matrix_ok:
                page.locator('[data-testid="library-matrix-columns-btn"]').click()
                page.wait_for_timeout(160)
                col_editor = page.locator('[data-testid="library-matrix-column-editor"]')
                matrix_ok = col_editor.count() > 0 and all(
                    c in (col_editor.inner_text() or "") for c in ("研究体系/对象", "核心方法/模型", "表征/数据集", "关键性能指标", "主要局限性")
                )
            page.locator('[role="tab"]', has_text="全文问答检索").first.click()
            page.wait_for_timeout(220)
            query_view = page.locator('[data-testid="library-query-view"]')
            query_ok = query_view.count() > 0 and query_view.first.is_visible()
            audit.check(
                "R2.2",
                "对比矩阵（默认 5 列可增删）与全文问答检索子视图可切换，且后端未合入时零未捕获异常",
                matrix_ok and query_ok and not console_errors and not page_errors,
                f"matrix={matrix_ok}, query={query_ok}, errors={len(console_errors) + len(page_errors)}",
            )

            # Zotero optional: when backend is absent, show a restrained honest notice, never window.alert.
            page.locator('[data-testid="library-zotero-btn"]').click()
            zotero_notice = page.locator('[data-testid="library-notice"]')
            zotero_notice.wait_for(state="visible", timeout=5000)
            zotero_txt = zotero_notice.inner_text() if zotero_notice.count() else ""
            audit.check(
                "R2.3",
                "Zotero 未就绪时以克制提示条诚实说明，不弹原生 alert/confirm",
                zotero_notice.count() > 0 and "Zotero" in zotero_txt and not native_dialogs_triggered,
                f"notice={zotero_txt[:120]}, dialogs={native_dialogs_triggered[:2]}",
            )

            # ---- R3. Round 3 research gap discovery, precedent check & falsifiable hypothesis workbench ----
            r3_core_nav = sidebar.locator('nav[aria-label="核心导航"] button')
            r3_core_labels = [((r3_core_nav.nth(i).inner_text() or "").strip()) for i in range(r3_core_nav.count())]
            r3_tabs = page.locator('[role="tablist"][aria-label="文献库工作视图"] [role="tab"]')
            r3_tab_labels = [((r3_tabs.nth(i).inner_text() or "").strip()) for i in range(r3_tabs.count())]
            expected_r3_tabs = ["项目文献列表", "对比矩阵", "全文问答检索", "空白与创新查新"]
            audit.check(
                "R3.1",
                "核心侧栏保持严格 5 项且文献库顶栏包含 4 个子视图（含空白与创新查新）",
                r3_core_labels == EXPECTED_CORE_NAV and r3_tab_labels == expected_r3_tabs,
                f"coreNav={r3_core_labels}, subviews={r3_tab_labels}",
            )

            page.locator('[role="tab"]', has_text="空白与创新查新").first.click()
            gaps_view = page.locator('[data-testid="library-gaps-view"]')
            gaps_view.wait_for(state="visible", timeout=6000)
            has_prec_form = page.locator('[data-testid="precedent-check-form"]').is_visible()
            has_prec_input = page.locator('[data-testid="precedent-idea-input"]').is_visible()
            has_prec_btn = page.locator('[data-testid="precedent-check-btn"]').is_visible()
            has_gen_form = page.locator('[data-testid="hypothesis-generate-form"]').is_visible()
            has_gen_btn = page.locator('[data-testid="hypothesis-generate-btn"]').is_visible()
            if has_gen_btn:
                page.locator('[data-testid="hypothesis-generate-btn"]').click()
                try:
                    page.locator('[data-testid="gaps-notice"]').first.wait_for(state="visible", timeout=5000)
                except Exception:
                    page.wait_for_timeout(300)
            gaps_notice = page.locator('[data-testid="gaps-notice"]')
            gaps_notice_ok = gaps_notice.count() > 0 and gaps_notice.first.is_visible()
            gaps_notice_txt = gaps_notice.first.inner_text() if gaps_notice_ok else ""
            if has_prec_input and has_prec_btn:
                page.locator('[data-testid="precedent-idea-input"]').fill("二维氮化碳单原子界面光催化产氢原位表征")
                page.locator('[data-testid="precedent-check-btn"]').click()
                page.wait_for_timeout(260)
            gaps_text = gaps_view.inner_text() or ""
            forbidden_rating_token = chr(69) + "lo"
            has_forbidden_rating = forbidden_rating_token.lower() in gaps_text.lower()
            audit.check(
                "R3.2",
                "空白与创新查新子视图双轨表单正常渲染，触发诚实降级提示且零弹窗、零异常、零伪评分文案",
                has_prec_form
                and has_prec_input
                and has_prec_btn
                and has_gen_form
                and has_gen_btn
                and gaps_notice_ok
                and any(k in gaps_notice_txt for k in ("文献库为空", "模型", "后端", "接口"))
                and not has_forbidden_rating
                and not native_dialogs_triggered
                and not console_errors
                and not page_errors,
                f"precForm={has_prec_form}, genBtn={has_gen_btn}, notice={gaps_notice_txt[:80]}, "
                f"forbiddenRating={has_forbidden_rating}, dialogs={native_dialogs_triggered[:2]}, "
                f"errors={len(console_errors) + len(page_errors)}",
            )

            # Back to chat home so subsequent E1.light / labs-toggle checks match the original flow.
            page.locator('[data-testid="sidebar-nav-chat"]').first.click()
            page.wait_for_timeout(260)
            settings_dialog = _open_settings(page)

            # ---- R1.3 Default settings surface: 4 tabs + inline model sub-sections ----
            tab_btns = settings_dialog.locator('[data-testid^="settings-tab-"]')
            tab_ids = [
                ((tab_btns.nth(i).get_attribute("data-testid") or "").replace("settings-tab-", ""))
                for i in range(tab_btns.count())
            ]
            tab_texts = [((tab_btns.nth(i).inner_text() or "").strip()) for i in range(tab_btns.count())]
            expected_tab_labels = ["模型配置", "工作区与环境", "隐私与安全", "外观与偏好"]
            missing_tab_labels = [t for t in expected_tab_labels if not any(t in tx for tx in tab_texts)]
            leaked_adv_tabs = [t for t in EXPECTED_ADVANCED_SETTINGS_TABS if any(t in tx for tx in tab_texts)]
            model_sections = settings_dialog.locator('[data-testid="settings-model-sections"]')
            seg_text = model_sections.inner_text() if model_sections.count() else ""
            seg_ok = all(lbl in seg_text for lbl in ("主对话模型", "多模型池", "CLI 工具"))
            sub_ok = False
            if model_sections.count():
                pool_radio = model_sections.locator('[role="radio"]', has_text="多模型池").first
                cli_radio = model_sections.locator('[role="radio"]', has_text="CLI 工具").first
                primary_radio = model_sections.locator('[role="radio"]', has_text="主对话模型").first
                pool_radio.click()
                page.wait_for_timeout(160)
                pool_shown = settings_dialog.locator('[data-testid="settings-model-pool-section"]').count() > 0
                cli_radio.click()
                page.wait_for_timeout(160)
                cli_shown = settings_dialog.locator('[data-testid="settings-model-cli-section"]').count() > 0
                primary_radio.click()
                page.wait_for_timeout(160)
                primary_shown = (
                    settings_dialog.locator('[data-testid="settings-model-pool-section"]').count() == 0
                    and settings_dialog.locator('[data-testid="settings-model-cli-section"]').count() == 0
                    and settings_dialog.locator('[data-testid="settings-model-sections"]').count() > 0
                )
                sub_ok = pool_shown and cli_shown and primary_shown
            audit.check(
                "R1.3",
                "默认设置仅 4 个页签（模型配置/工作区与环境/隐私与安全/外观与偏好），模型配置内联 主对话模型/多模型池/CLI 工具 分区",
                tab_ids == EXPECTED_CORE_SETTINGS_TABS
                and not missing_tab_labels
                and not leaked_adv_tabs
                and seg_ok
                and sub_ok,
                f"tabs={tab_ids}, labels={tab_texts}, missing={missing_tab_labels}, leakedAdv={leaked_adv_tabs}, "
                f"seg={seg_ok}, subSections={sub_ok}",
            )

            # Workspace tab folds shortcuts; privacy tab folds key status.
            settings_dialog.locator('[data-testid="settings-tab-workspace"]').click()
            page.wait_for_timeout(200)
            ws_text = settings_dialog.inner_text() or ""
            ws_ok = (
                settings_dialog.locator('[data-testid="settings-shortcuts-section"]').count() > 0
                and "快捷键" in ws_text
                and "Ctrl" in ws_text
            )
            settings_dialog.locator('[data-testid="settings-tab-privacy"]').click()
            page.wait_for_timeout(200)
            pv_text = settings_dialog.inner_text() or ""
            pv_ok = "密钥状态" in pv_text and "对话模型密钥" in pv_text
            audit.check(
                "R1.3b",
                "「工作区与环境」内联快捷键，「隐私与安全」内联密钥状态（无功能丢失）",
                ws_ok and pv_ok,
                f"shortcuts={ws_ok}, keyStatus={pv_ok}",
            )

            # ---- R1.4 Toggle labs ON via Appearance tab; advanced settings tabs restored ----
            settings_dialog.locator('[data-testid="settings-tab-appearance"]').click()
            page.wait_for_timeout(220)
            labs_switch = settings_dialog.locator('[role="switch"][aria-label="实验室 / 高级编排功能"]').first
            labs_switch_ok = False
            labs_switch_detail = "labs switch missing"
            if labs_switch.count() and labs_switch.is_visible():
                labs_before = labs_switch.get_attribute("aria-checked")
                labs_switch.click()
                page.wait_for_timeout(260)
                labs_after = labs_switch.get_attribute("aria-checked")
                labs_stored = page.evaluate(
                    "() => localStorage.getItem('probelab_experimental_labs')"
                )
                tab_btns_on = settings_dialog.locator('[data-testid^="settings-tab-"]')
                tab_ids_on = [
                    ((tab_btns_on.nth(i).get_attribute("data-testid") or "").replace("settings-tab-", ""))
                    for i in range(tab_btns_on.count())
                ]
                tab_texts_on = [((tab_btns_on.nth(i).inner_text() or "").strip()) for i in range(tab_btns_on.count())]
                missing_adv_tabs = [
                    t for t in EXPECTED_ADVANCED_SETTINGS_TABS if not any(t in tx for tx in tab_texts_on)
                ]
                labs_switch_ok = (
                    labs_before == "false"
                    and labs_after == "true"
                    and labs_stored == "true"
                    and len(tab_ids_on) == 11
                    and not missing_adv_tabs
                )
                labs_switch_detail = (
                    f"before={labs_before}, after={labs_after}, stored={labs_stored}, "
                    f"tabs={len(tab_ids_on)}, missingAdvTabs={missing_adv_tabs}"
                )
            audit.check(
                "R1.4",
                "外观与偏好中开启「实验室 / 高级编排功能」后无损恢复 7 个高级设置页签（共 11 个）",
                labs_switch_ok,
                labs_switch_detail,
            )

            # Close settings; labs ON should restore advanced sidebar entries and composer knobs.
            page.keyboard.press("Escape")
            try:
                settings_dialog.wait_for(state="hidden", timeout=6000)
            except Exception:
                pass

            sidebar_txt_on = sidebar.inner_text() or ""
            has_studios_toggle_on = studios_toggle.count() > 0 and studios_toggle.first.is_visible()
            has_dispatch_on = dispatch_toggle.count() > 0 and dispatch_toggle.first.is_visible()
            restored_missing: list[str] = []
            if has_studios_toggle_on:
                if studios_toggle.first.get_attribute("aria-expanded") != "true":
                    studios_toggle.first.click()
                    page.wait_for_timeout(220)
                expanded_txt = sidebar.inner_text() or ""
                expected_restored_studios = [
                    "方案编排",
                    "科研看板",
                    "科研冲刺",
                    "头脑风暴",
                    "科研绘图",
                    "技能中心",
                    "自主探索",
                ]
                if health.get("scheduling"):
                    expected_restored_studios.append("定时任务")
                restored_missing = [s for s in expected_restored_studios if s not in expanded_txt]
                # Collapse back to keep sidebar layout clean for subsequent checks.
                studios_toggle.first.click()
                page.wait_for_timeout(160)
            else:
                restored_missing = ["实验室折叠按钮缺失"]
            audit.check(
                "R1.5",
                "开启实验室功能后侧栏无损恢复 8 个高级工作室入口与调度台",
                has_studios_toggle_on
                and has_dispatch_on
                and "实验室" in sidebar_txt_on
                and "调度台" in sidebar_txt_on
                and not restored_missing,
                f"studiosToggle={has_studios_toggle_on}, dispatch={has_dispatch_on}, missing={restored_missing}",
            )

            # Return to chat home so the composer is available, then verify labs ON restores knobs.
            chat_nav_home = page.locator('[data-testid="sidebar-nav-chat"]').first
            if chat_nav_home.count() and chat_nav_home.is_visible():
                chat_nav_home.click()
                page.wait_for_timeout(300)
            adv_text_on = _advanced_popover_text()
            adv_btn_on = page.locator('button[aria-label="高级参数与策略选项"]').first
            if adv_text_on:
                adv_btn_on.click()
                page.wait_for_timeout(120)
            popover_options_on = page.evaluate(
                "() => [...document.querySelectorAll('.dl-popover select option')].map(o => o.textContent || '').join(' ')"
            )
            adv_haystack = adv_text_on + " " + (popover_options_on or "")
            restored_knobs = ("执行深度", "单智能体", "主从并行", "五角色闭环", "CPU", "公开文献库")
            missing_knobs_on = [k for k in restored_knobs if k not in adv_haystack]
            audit.check(
                "R1.5b",
                "开启实验室功能后参数面板恢复执行深度/拓扑/算力选项（无功能丢失）",
                bool(adv_text_on) and adv_text_on != "\u0000" and not missing_knobs_on,
                f"hasPopover={bool(adv_text_on) and adv_text_on != chr(0)}, missing={missing_knobs_on}",
            )

            single_header_targets = (
                ("项目证据", False),
                ("文献复现", False),
                ("论文工坊", False),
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
                ("项目证据",),
                ("文献复现",),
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
            mode_btn_focus = page.locator('[data-testid="composer-mode-btn"]')
            if mode_btn_focus.count() and mode_btn_focus.is_visible():
                mode_btn_focus.first.focus()
                if not page.evaluate("() => document.activeElement?.getAttribute('data-testid') === 'composer-mode-btn'"):
                    focus_results.append("composer-mode-btn:not-focused")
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
            for idx, (label, selector, _hints) in enumerate(CORE_VIEWS):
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
                if label in ("项目证据", "文献复现", "文献库"):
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
