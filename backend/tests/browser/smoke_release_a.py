"""Repeatable local Playwright browser smoke test for Release Roadmap Batch A (Project Knowledge Evidence Review).

Uses:
- Isolated temporary PROBELAB_DATA_DIR (zero daily user data touched)
- Ephemeral local port on 127.0.0.1
- Backend started via backend/.venv Python (zero external network calls)
- System Python Playwright driving locally installed Microsoft Edge or Google Chrome
- Saves wide (light/dark) and narrow screenshots to runtime/release-a/
"""
from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
SCREENSHOT_DIR = REPO_ROOT / "runtime" / "release-a"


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


def _http_json(url: str, *, method: str = "GET", body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _wait_health(base_url: str, timeout_s: float = 30.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            res = _http_json(f"{base_url}/api/health")
            if res.get("ok"):
                return
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"Backend at {base_url} did not become healthy within {timeout_s}s.")


def _seed_isolated_demo_data(data_dir: str) -> dict[str, str]:
    """Seed synthetic, isolated Batch A demo records directly via backend venv without touching daily data."""
    seed_code = r"""
import io, json, os, sys
from pathlib import Path
from PIL import Image

sys.path.insert(0, os.getcwd())
from app import config, storage
from app.agents import project_hub

storage.init_db()
cfg = config.load_config()
cfg.appearance.splash_enabled = False
cfg.theme = "light"
config.save_config(cfg)

proj_a = storage.create_project("催化基准复核演示项目", description="验证自动候选结论的人工复核与来源溯源")
pid_a = proj_a["id"]
proj_b = storage.create_project("对照切换空项目", description="用于验证切换项目时的状态隔离")
pid_b = proj_b["id"]

# 1. Conversation with quantitative tool stdout (auto_tool candidate) + failure lesson + literature
conv = storage.create_conversation(project_id=pid_a, title="多模态催化剂五折验证脚本", workspace_mode="focused")
parts = [
    {
        "id": "t_ok_1",
        "type": "tool",
        "name": "run_python",
        "input": {"code": "python eval_catalyst.py --folds 5"},
        "output": "Fold MAE = 0.0218 eV, R2 = 0.9684, Baseline MAE = 0.0345 eV\nExit code: 0",
        "error": False,
    },
    {
        "id": "t_fail_1",
        "type": "tool",
        "name": "run_python",
        "input": {"code": "python train.py --batch 2"},
        "output": "RuntimeError: BatchNorm2d requires batch_size > 2 during training",
        "error": True,
    },
    {
        "id": "t_lit_1",
        "type": "sources",
        "result": {
            "query": "equivariant interatomic potentials catalysis",
            "counts": {"openalex": 1},
            "errors": {},
            "retrieved": "2026-01-01",
            "papers": [
                {
                    "number": 1,
                    "title": "Equivariant Interatomic Potentials for Heterogeneous Catalysis",
                    "sources": ["openalex"],
                    "authors": ["Lin Chen", "Wei Zhang"],
                    "year": 2025,
                    "venue": "Nature Catalysis",
                    "doi": "10.1038/s41929-025-00112-8",
                    "url": "https://doi.org/10.1038/s41929-025-00112-8",
                    "abstract": "Demonstrates strong OOD generalization across transition-metal surfaces.",
                }
            ],
        },
    },
]
storage.add_message(conv["id"], "assistant", "已完成脚本运行。", parts=parts)
project_hub.metabolize_conversation_turn(
    project_id=pid_a,
    conversation_id=conv["id"],
    conversation_title=conv["title"],
    parts=parts,
)

# 2. Paper figure + CSV ground truth -> auto_figure candidate (jumpable to Paper Studio figures)
paper = storage.create_paper_project(project_id=pid_a, title="Equivariant Catalysis Study", venue_id="neurips_2026")
fig_path = Path(paper["cwd"]) / "figures" / "fig1_scaling.png"
fig_path.parent.mkdir(parents=True, exist_ok=True)
Image.new("RGB", (400, 280), color=(36, 98, 178)).save(fig_path, format="PNG")
csv_path = Path(paper["cwd"]) / "figures" / "fig1_scaling.csv"
csv_path.write_text("Model,MAE\nBaseline,0.0345\nEquivNet,0.0218\n", encoding="utf-8")
fig = storage.create_paper_figure(
    paper_id=paper["id"],
    label="fig:scaling",
    title="五折吸附能缩放曲线",
    file_path="figures/fig1_scaling.png",
    file_kind="png",
    caption="图件自动推断：MAE 降至 0.0218 eV（待人工复核）。",
)
storage.update_paper_figure(
    fig["id"],
    data_file_path="figures/fig1_scaling.csv",
    data_summary={"ground_truth_numbers": [0.0345, 0.0218]},
)
project_hub.metabolize_paper_project(storage.get_paper_project(paper["id"]))

# 3. AI-distilled candidate (non-jumpable source, clear reason)
storage.upsert_knowledge_card(
    project_id=pid_a,
    card_type="verified_finding",
    title="AI 提炼候选：跨晶面迁移误差收敛规律",
    summary="综合多轮记录提出迁移误差在 3 层等变消息传递后趋于平稳（待复核）。",
    evidence="基于 2 条历史活跃记录自动汇总（模型：offline-mock-distill），尚未做独立对照核查。",
    source_type="ai_metabolism",
    source_id="",
    source_label="AI 自动提炼候选",
    confidence=0.81,
    status="candidate",
    tags=["ai-synthesis", "candidate"],
    fingerprint="smoke_ai_distill_cand_1",
    verification_source="auto_distill",
    review_state="pending",
)

# 4. Researcher manual confirmed finding
project_hub.create_manual_knowledge_card(
    pid_a,
    card_type="verified_finding",
    title="人工基线核验：固定划分无数据泄露",
    summary="已人工复查 5 折分层划分脚本与随机种子 42–46，确认训练/测试集零重叠。",
    evidence="scripts/split_check.py 人工复查通过",
    confidence=0.96,
    pinned=True,
)

# Seed a simple manual note in Project B
project_hub.create_manual_knowledge_card(
    pid_b,
    card_type="method_decision",
    title="对照项目独立方法设定",
    summary="仅属于项目 B，用于验证项目切换无旧响应串扰。",
)

print(json.dumps({"pid_a": pid_a, "pid_b": pid_b, "conv_id": conv["id"], "paper_id": paper["id"]}))
"""
    env = os.environ.copy()
    env["PROBELAB_DATA_DIR"] = data_dir
    proc = subprocess.run(
        [str(BACKEND_PYTHON), "-c", seed_code],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Seed failed ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


def main() -> None:
    if not BACKEND_PYTHON.is_file():
        raise RuntimeError(f"Backend virtualenv Python not found: {BACKEND_PYTHON}")
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("frontend/dist/index.html missing; run `npm run build` in frontend/ first.")

    browser_exe = _find_browser_executable()
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="probelab-release-a-") as temp_dir:
        ids = _seed_isolated_demo_data(temp_dir)
        pid_a, pid_b = ids["pid_a"], ids["pid_b"]

        env = os.environ.copy()
        env["PROBELAB_DATA_DIR"] = temp_dir
        server_proc = subprocess.Popen(
            [
                str(BACKEND_PYTHON),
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
        console_errors: list[str] = []
        page_errors: list[str] = []
        failed_responses: list[str] = []
        try:
            _wait_health(base_url)

            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_exe, headless=True)
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()

                def _on_response(resp) -> None:
                    if resp.status >= 400:
                        failed_responses.append(f"{resp.status} {resp.url}")

                def _on_console(m) -> None:
                    if m.type != "error":
                        return
                    loc_url = ""
                    try:
                        loc_url = str((m.location or {}).get("url") or "")
                    except Exception:
                        loc_url = ""
                    console_errors.append(f"{m.text} ({loc_url})" if loc_url else m.text)

                page.on("response", _on_response)
                page.on("console", _on_console)
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                page.goto(base_url, wait_until="networkidle")
                # Dismiss splash if shown
                skip_btn = page.get_by_role("button", name="跳过")
                if skip_btn.count() > 0:
                    try:
                        skip_btn.first.click(timeout=1500)
                    except Exception:
                        pass

                # Navigate to Project Hub (项目总控)
                nav_btn = page.get_by_role("button", name="项目总控").first
                nav_btn.wait_for(state="visible", timeout=15000)
                nav_btn.click()

                # Select Project A
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=15000)
                proj_select.select_option(pid_a)

                # Wait for candidate tab count to show 3
                cand_tab = page.get_by_role("tab", name="待审候选 3")
                cand_tab.wait_for(state="visible", timeout=15000)
                cand_tab.click()

                # Verify 3 candidate cards are rendered with evidence & provenance
                tool_card = page.locator("article", has_text="计算观测：多模态催化剂五折验证脚本").first
                fig_card = page.locator("article", has_text="五折吸附能缩放曲线").first
                distill_card = page.locator("article", has_text="AI 提炼候选：跨晶面迁移误差收敛规律").first
                tool_card.wait_for(state="visible", timeout=10000)
                fig_card.wait_for(state="visible", timeout=10000)
                distill_card.wait_for(state="visible", timeout=10000)

                # Check source jump button on real-ID card & non-jumpable explanation on AI distill card
                assert tool_card.get_by_role("button", name="回看源会话").is_visible()
                assert fig_card.get_by_role("button", name="回看论文图件").is_visible()
                assert distill_card.get_by_text("无单一源会话可跳转").is_visible()

                # Scroll knowledge section into clear view & capture wide light screenshot #1
                page.get_by_text("项目知识与证据复核").scroll_into_view_if_needed()
                page.wait_for_timeout(250)
                shot_wide_cand = SCREENSHOT_DIR / "01-wide-candidates-light.png"
                page.screenshot(path=str(shot_wide_cand), full_page=False)

                # Test keyboard Escape cancels an opened review composer
                tool_card.get_by_role("button", name="人工确认").click()
                reason_input = tool_card.get_by_label("复核理由")
                reason_input.wait_for(state="visible", timeout=5000)
                reason_input.press("Escape")
                reason_input.wait_for(state="hidden", timeout=5000)

                # 1. Confirm Candidate #1 (tool output) — test empty reason validation first!
                tool_card.get_by_role("button", name="人工确认").click()
                tool_card.get_by_role("button", name="提交确认").click()
                tool_card.get_by_text("请填写复核理由或核验证据说明后再提交").wait_for(state="visible", timeout=5000)
                tool_card.get_by_label("复核理由").fill("已复核五折脚本输出，MAE=0.0218 数值一致")
                tool_card.get_by_label("核验证据说明").fill("eval_catalyst.py stdout 核对通过")
                tool_card.get_by_role("button", name="提交确认").click()

                page.get_by_role("tab", name="待审候选 2").wait_for(state="visible", timeout=10000)
                page.get_by_role("tab", name="已确认结论 2").wait_for(state="visible", timeout=10000)

                # 2. Reject Candidate #2 (figure inference)
                fig_card = page.locator("article", has_text="五折吸附能缩放曲线").first
                fig_card.get_by_role("button", name="驳回").click()
                fig_card.get_by_label("复核理由").fill("仅图件自动推断，尚未完成多种子误差线核查")
                fig_card.get_by_role("button", name="提交驳回").click()

                page.get_by_role("tab", name="待审候选 1").wait_for(state="visible", timeout=10000)
                page.get_by_role("tab", name="已驳回 1").wait_for(state="visible", timeout=10000)

                # 3. Hard page reload -> verify persisted counts & tabs
                page.reload(wait_until="networkidle")
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=15000)
                proj_select.select_option(pid_a)
                page.get_by_role("tab", name="待审候选 1").wait_for(state="visible", timeout=10000)
                page.get_by_role("tab", name="已确认结论 2").wait_for(state="visible", timeout=10000)
                page.get_by_role("tab", name="已驳回 1").wait_for(state="visible", timeout=10000)

                # Inspect Confirmed Findings + expand review history + open Context Preview drawer
                page.get_by_role("tab", name="已确认结论 2").click()
                confirmed_tool = page.locator("article", has_text="计算观测：多模态催化剂五折验证脚本").first
                confirmed_tool.wait_for(state="visible", timeout=10000)
                assert confirmed_tool.get_by_text("人工复核确认").is_visible()
                confirmed_tool.get_by_role("button", name="查看历史裁定 (1)").click()
                confirmed_tool.get_by_text("已复核五折脚本输出").first.wait_for(state="visible", timeout=5000)

                page.get_by_role("button", name="注入预览").click()
                page.get_by_text("跨会话记忆注入预览").wait_for(state="visible", timeout=10000)
                page.get_by_text("已自动排除").wait_for(state="visible", timeout=10000)
                preview_pre = page.locator("pre").first.inner_text()
                assert "计算观测：多模态催化剂五折验证脚本" in preview_pre
                assert "五折吸附能缩放曲线" not in preview_pre
                assert "AI 提炼候选：跨晶面迁移误差收敛规律" not in preview_pre

                shot_wide_confirmed = SCREENSHOT_DIR / "02-wide-confirmed-context-light.png"
                page.screenshot(path=str(shot_wide_confirmed), full_page=False)
                # Close preview drawer
                page.get_by_role("button", name="注入预览").click()

                # Verify real source jump ("回看源会话") navigates to source conversation and return cleanly
                confirmed_tool.get_by_role("button", name="回看源会话").click()
                page.get_by_text("多模态催化剂五折验证脚本").first.wait_for(state="visible", timeout=10000)
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=15000)
                proj_select.select_option(pid_a)

                # Inspect Rejected tab in real Dark Mode (using the real UI theme toggle button)
                page.get_by_role("tab", name="已驳回 1").click()
                rej_card = page.locator("article", has_text="五折吸附能缩放曲线").first
                rej_card.wait_for(state="visible", timeout=10000)
                assert rej_card.get_by_text("人工复核驳回").is_visible()
                rej_card.get_by_role("button", name="查看历史裁定 (1)").click()

                dark_btn = page.get_by_title("切换到深色模式")
                dark_btn.wait_for(state="visible", timeout=5000)
                dark_btn.click()
                page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=5000)
                dark_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
                assert dark_bg != "rgb(255, 255, 255)", f"Dark mode background did not change: {dark_bg}"
                page.get_by_text("项目知识与证据复核").scroll_into_view_if_needed()
                page.wait_for_timeout(250)
                shot_wide_dark = SCREENSHOT_DIR / "03-wide-rejected-dark.png"
                page.screenshot(path=str(shot_wide_dark), full_page=False)

                # Switch back to Light mode via real UI button and test switching to Project B & back to Project A
                page.get_by_title("切换到浅色模式").click()
                page.wait_for_function("() => !document.documentElement.classList.contains('dark')", timeout=5000)
                proj_select.select_option(pid_b)
                page.get_by_role("tab", name="待审候选 0").wait_for(state="visible", timeout=10000)
                page.get_by_role("tab", name="全部活跃 1").click()
                page.locator("article", has_text="对照项目独立方法设定").first.wait_for(state="visible", timeout=10000)
                proj_select.select_option(pid_a)
                page.get_by_role("tab", name="待审候选 1").wait_for(state="visible", timeout=10000)

                # Narrow viewport (390x844): sidebar MUST auto-yield without manual collapse!
                sidebar_toggle = page.get_by_label("切换侧边栏")
                assert sidebar_toggle.get_attribute("aria-expanded") == "true"
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'false'",
                    timeout=5000,
                )
                page.get_by_role("tab", name="待审候选 1").click()
                page.locator("article", has_text="AI 提炼候选：跨晶面迁移误差收敛规律").first.wait_for(state="visible", timeout=10000)
                page.get_by_text("项目知识与证据复核").scroll_into_view_if_needed()
                page.wait_for_timeout(250)

                overflow = page.evaluate(
                    "() => {"
                    " const hub = document.querySelector('[data-testid=\"project-hub-scroll\"]');"
                    " return {"
                    "  docScroll: document.documentElement.scrollWidth,"
                    "  inner: window.innerWidth,"
                    "  hubScroll: hub ? hub.scrollWidth : 0,"
                    "  hubClient: hub ? hub.clientWidth : 0"
                    " };"
                    "}"
                )
                shot_narrow = SCREENSHOT_DIR / "04-narrow-candidates-light.png"
                page.screenshot(path=str(shot_narrow), full_page=False)

                # Explicit open & close on narrow screen + restore desktop preference when widening back
                sidebar_toggle.click()
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'true'",
                    timeout=5000,
                )
                page.get_by_test_id("sidebar-backdrop").click()
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'false'",
                    timeout=5000,
                )
                page.set_viewport_size({"width": 1440, "height": 900})
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'true'",
                    timeout=5000,
                )
                # Explicitly collapse on desktop, shrink to narrow, widen back -> desktop closed pref preserved!
                sidebar_toggle.click()
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'false'",
                    timeout=5000,
                )
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(150)
                page.set_viewport_size({"width": 1440, "height": 900})
                page.wait_for_timeout(150)
                assert sidebar_toggle.get_attribute("aria-expanded") == "false"

                # Verify static favicon endpoints return 200 directly as well
                fav_ico = page.request.get(f"{base_url}/favicon.ico")
                fav_svg = page.request.get(f"{base_url}/favicon.svg")
                assert fav_ico.status == 200, f"/favicon.ico returned {fav_ico.status}"
                assert fav_svg.status == 200, f"/favicon.svg returned {fav_svg.status}"

                assert overflow["docScroll"] <= overflow["inner"] + 2, f"Narrow viewport horizontal overflow detected: {overflow}"
                assert overflow["hubScroll"] <= overflow["hubClient"] + 2, f"ProjectHub horizontal overflow detected: {overflow}"
                assert not failed_responses, f"Unexpected HTTP >=400 responses: {failed_responses}"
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
                        "favicon_ico_status": fav_ico.status,
                        "favicon_svg_status": fav_svg.status,
                        "screenshots": [
                            "runtime/release-a/01-wide-candidates-light.png",
                            "runtime/release-a/02-wide-confirmed-context-light.png",
                            "runtime/release-a/03-wide-rejected-dark.png",
                            "runtime/release-a/04-narrow-candidates-light.png",
                        ],
                    },
                    ensure_ascii=False,
                )
            )
        except Exception:
            if page_errors or console_errors or failed_responses:
                sys.stderr.write(
                    f"\n[smoke debug] page_errors={page_errors!r}\n"
                    f"[smoke debug] console_errors={console_errors!r}\n"
                    f"[smoke debug] failed_responses={failed_responses!r}\n"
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
