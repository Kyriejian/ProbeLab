"""Repeatable local Playwright browser smoke test for Release Roadmap Batch B (Sprint Execution Records & Review).

Uses:
- Isolated temporary PROBELAB_DATA_DIR (zero daily user data touched)
- Ephemeral local port on 127.0.0.1
- Offline deterministic simulated execution shim (zero external LLM/network calls)
- System Python Playwright driving locally installed Microsoft Edge or Google Chrome
- Saves wide (light/dark) and narrow screenshots to runtime/release-b/
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
SCREENSHOT_DIR = REPO_ROOT / "runtime" / "release-b"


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


SERVER_BOOT_SCRIPT = r"""
import json, os, sys, uuid
from pathlib import Path
import uvicorn

sys.path.insert(0, os.getcwd())
from app import config, storage
from app.agents import missions
from app.main import app

storage.init_db()
cfg = config.load_config()
cfg.appearance.splash_enabled = False
cfg.theme = "light"
cfg.chat.api_key = ""
cfg.chat.base_url = "https://api.openai.com/v1"
config.save_config(cfg)

# Seed two isolated projects so project switching isolation is verified
proj_a = storage.create_project("电催化冲刺验收项目", description="演示冲刺失败、重试、离线预检与人工复核")
proj_b = storage.create_project("对照空项目 B", description="验证切换项目不残留上一项目冲刺")

mission_a = missions.create_mission_from_template(
    project_id=proj_a["id"],
    title="界面吸附能复算与消融验证",
    objective="核验五折吸附能误差并排查潜在数据泄露",
    template="repro_ablation",
)
s1 = mission_a["sprints"][0]
s2 = mission_a["sprints"][1]

# Sign Sprint 1 contract with crisp criteria
storage.save_sprint_contract(
    sprint_id=s1["id"],
    status="agreed",
    criteria=[
        {"id": "c1", "label": "复现脚本与结果表", "check": "在工作区产出可执行脚本与 CSV 定量结果", "threshold": "文件落盘", "required": True},
        {"id": "c2", "label": "定量指标与统计检验", "check": "汇报主方法 vs 基线 MAE 及 p < 0.05", "threshold": "含均值与显著性", "required": True},
        {"id": "c3", "label": "局限性披露", "check": "明确列出边界失效条件与风险", "threshold": "含局限分析", "required": True},
    ],
    note="初始化签署阶段 1 验收契约",
)

# Seed Sprint 2 as a legacy unbound sprint (pre-Batch-B data compatibility check)
storage.save_sprint_contract(
    sprint_id=s2["id"],
    status="agreed",
    criteria=[
        {"id": "c1", "label": "独立复算数据", "check": "核对误差表", "threshold": "数值一致", "required": True},
    ],
)
legacy_conv = storage.create_conversation(project_id=proj_a["id"], title="旧版未绑定会话")
(Path(legacy_conv["cwd"]) / "legacy_should_not_guess.csv").write_text("x\n1\n", encoding="utf-8")
storage.add_message(legacy_conv["id"], "assistant", "旧版历史消息不应该被自动猜测为新产出", metadata={"status": "completed"})
storage.update_mission_sprint(s2["id"], generator_conversation_id=legacy_conv["id"], attempt_count=1, status="evaluating")

# Offline deterministic simulated execution outcomes for Sprint 1:
# 1st run -> needs_api_key failure (traceable, retryable, cannot auto-pass)
# 2nd run -> completed with grounded output + ablation_v2.csv (while pre-existing old/sensitive files stay excluded!)
# 3rd run -> completed after rework with full evidence + final_verified.csv
SIM_OUTCOMES = [
    {
        "status": "needs_api_key",
        "content": "尚未配置对话模型密钥，请配置后重试。",
        "write_files": {"stale_old.csv": "old\n1\n", ".env": "SECRET_KEY=do_not_expose\n"},
        "declared_artifacts": [".env"],
    },
    {
        "status": "completed",
        "content": (
            "第 2 轮完成初版复算（DOI: 10.1038/s41524-025-00218-1）："
            "主方法 MAE = 0.022 ± 0.003 eV，对比基线 0.035 ± 0.005 eV（paired Wilcoxon p = 0.008）。"
            "已产出 ablation_v2.csv。局限性（Limitations）：尚未补充高温相变样本对照。"
        ),
        "write_files": {"ablation_v2.csv": "model,mae\nours,0.022\nbaseline,0.035\n"},
        "declared_artifacts": ["ablation_v2.csv", ".env", "../escape_attempt.txt"],
    },
    {
        "status": "completed",
        "content": (
            "第 3 轮按返工意见补充高温相变与五折多种子验证（DOI: 10.1038/s41524-025-00218-1）："
            "主方法 MAE = 0.017 ± 0.001 eV，显著优于基线 0.034 ± 0.003 eV（paired Wilcoxon p = 0.0012 < 0.05，95% CI [0.013, 0.021]）。"
            "最终数据与复现脚本已落盘 final_verified.csv。局限性（Limitations）：超低配位缺陷位点外推方差仍偏高。"
        ),
        "write_files": {"final_verified.csv": "fold,ours_mae,base_mae\n1,0.017,0.034\n2,0.016,0.035\n"},
        "declared_artifacts": ["final_verified.csv"],
    },
]
sim_idx = {"n": 0}


async def _simulated_turn(*, conversation_id: str, user_text: str, mode_params=None, **kwargs):
    idx = sim_idx["n"]
    sim_idx["n"] += 1
    spec = SIM_OUTCOMES[min(idx, len(SIM_OUTCOMES) - 1)]
    conv = storage.get_conversation(conversation_id)
    cwd = Path(conv["cwd"])
    for rel, body in (spec.get("write_files") or {}).items():
        target = cwd / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    u_msg = storage.add_message(conversation_id, "user", user_text)
    declared = list(spec.get("declared_artifacts") or [])
    parts = [{"id": f"art_{uuid.uuid4().hex[:6]}", "type": "artifact", "path": a, "name": Path(a).name} for a in declared]
    a_msg = storage.add_message(
        conversation_id,
        "assistant",
        spec["content"],
        parts=parts,
        metadata={"status": spec["status"], "artifacts": declared},
    )
    return {"user_message": u_msg, "assistant_message": a_msg, "run_id": f"sim_b_{idx + 1}"}


missions.execute_conversation_turn = _simulated_turn

seed_file = Path(os.environ["BATCH_B_SEED_OUT"])
seed_file.write_text(
    json.dumps({"pid_a": proj_a["id"], "pid_b": proj_b["id"], "mission_id": mission_a["id"], "s1_id": s1["id"], "s2_id": s2["id"]}),
    encoding="utf-8",
)

port = int(os.environ["BATCH_B_PORT"])
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
"""


def main() -> None:
    if not BACKEND_PYTHON.is_file():
        raise RuntimeError(f"Backend virtualenv Python not found: {BACKEND_PYTHON}")
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("frontend/dist/index.html missing; run `npm run build` in frontend/ first.")

    browser_exe = _find_browser_executable()
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="probelab-release-b-") as temp_dir:
        seed_out = Path(temp_dir) / "seed.json"
        env = os.environ.copy()
        env["PROBELAB_DATA_DIR"] = temp_dir
        env["BATCH_B_SEED_OUT"] = str(seed_out)
        env["BATCH_B_PORT"] = str(port)

        server_proc = subprocess.Popen(
            [str(BACKEND_PYTHON), "-c", SERVER_BOOT_SCRIPT],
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
            seed = json.loads(seed_out.read_text(encoding="utf-8"))
            pid_a = seed["pid_a"]
            pid_b = seed["pid_b"]

            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_exe, headless=True)
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()

                def _on_response(resp) -> None:
                    if resp.status >= 400:
                        failed_responses.append(f"{resp.status} {resp.url}")

                def _on_console(m) -> None:
                    if m.type == "error":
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
                skip_btn = page.get_by_role("button", name="跳过")
                if skip_btn.count() > 0:
                    try:
                        skip_btn.first.click(timeout=1500)
                    except Exception:
                        pass

                # Select Project A in ProjectHub first or sidebar, then navigate to 科研冲刺 (Missions)
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=15000)
                proj_select.select_option(pid_a)
                page.get_by_role("button", name="科研冲刺").first.click()

                missions_root = page.get_by_test_id("missions-studio")
                missions_root.get_by_text("界面吸附能复算与消融验证").first.wait_for(state="visible", timeout=15000)

                # Test Escape closes New Mission create form
                missions_root.get_by_role("button", name="新建", exact=True).first.click()
                missions_root.get_by_text("新建科研冲刺计划").wait_for(state="visible", timeout=5000)
                page.keyboard.press("Escape")
                missions_root.get_by_text("新建科研冲刺计划").wait_for(state="hidden", timeout=5000)

                # Attempt #1: Simulated needs_api_key failure -> shows failure reason, retry button, auto-eval disabled
                page.get_by_role("button", name="启动本轮执行").click()
                att_card = page.get_by_test_id("selected-attempt-card")
                att_card.wait_for(state="visible", timeout=10000)
                att_card.get_by_text("缺少密钥").first.wait_for(state="visible", timeout=10000)
                att_card.get_by_text("失败原因：").wait_for(state="visible", timeout=5000)
                assert page.get_by_role("button", name="运行离线预检").is_disabled()

                # Attempt #2: Retry -> completed with grounded output & ablation_v2.csv (NO stale_old.csv or .env!)
                page.get_by_role("button", name="重新执行一轮").click()
                att_card.get_by_text("本次执行（第 2 次）").wait_for(state="visible", timeout=10000)
                att_card.get_by_text("ablation_v2.csv", exact=True).wait_for(state="visible", timeout=5000)
                card_text_2 = att_card.inner_text()
                assert "stale_old.csv" not in card_text_2
                assert ".env" not in card_text_2

                # Run offline precheck -> advisory only, stays evaluating (never auto-passes)
                page.get_by_role("button", name="运行离线预检").click()
                page.get_by_text("离线预检记录").wait_for(state="visible", timeout=10000)

                # Click manual rework with explanation -> status becomes 需返工
                page.get_by_label("复核重点或人工裁定说明").fill("请补充高温相变样本与多种子区间后再审")
                page.get_by_role("button", name="打回返工").click()
                page.get_by_text("未通过，需返工").wait_for(state="visible", timeout=10000)

                # Switch to Attempt #1 in history to verify historical failure inspection, then back to #2
                page.get_by_role("tab", name="历史 · #1 缺少密钥").click()
                att_card.get_by_text("历史记录（第 1 次）").wait_for(state="visible", timeout=5000)
                page.get_by_role("tab", name="本次 · #2 需返工").click()
                att_card.get_by_text("本次执行（第 2 次）").wait_for(state="visible", timeout=5000)

                # Capture Screenshot #1: Wide Light (execution history, failure vs rework, artifacts, next step)
                page.get_by_text("执行与尝试记录").scroll_into_view_if_needed()
                page.wait_for_timeout(200)
                shot_1 = SCREENSHOT_DIR / "01-wide-history-retry-light.png"
                page.screenshot(path=str(shot_1), full_page=False)

                # Attempt #3: Retry with rework feedback -> completed with final_verified.csv -> Manual Pass!
                page.get_by_label("补充执行说明").fill("补充 5 折多种子检验并落盘 final_verified.csv")
                page.get_by_role("button", name="带返工意见再跑一轮").click()
                att_card.get_by_text("本次执行（第 3 次）").wait_for(state="visible", timeout=10000)
                att_card.get_by_text("final_verified.csv", exact=True).wait_for(state="visible", timeout=5000)
                assert "ablation_v2.csv" not in att_card.inner_text()

                page.get_by_label("复核重点或人工裁定说明").fill("已核对 final_verified.csv 全部五折数据，确认通过")
                page.get_by_role("button", name="人工裁定通过").click()
                page.get_by_text("通过于第 3 次尝试").wait_for(state="visible", timeout=10000)
                # Manual pass button is now cleanly disabled for already-passed current attempt (no duplicate pass!)
                assert page.get_by_role("button", name="人工裁定通过").is_disabled()

                # Toggle REAL Dark Mode via header button and capture Screenshot #2
                page.get_by_title("切换到深色模式").click()
                page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=5000)
                dark_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
                assert dark_bg != "rgb(255, 255, 255)", f"Dark mode background did not change: {dark_bg}"
                page.get_by_test_id("selected-attempt-card").scroll_into_view_if_needed()
                page.wait_for_timeout(250)
                shot_2 = SCREENSHOT_DIR / "02-wide-passed-dark.png"
                page.screenshot(path=str(shot_2), full_page=False)

                # Switch back to Light mode and check Sprint 2 (Legacy Unbound data — readable, never guesses old message!)
                page.get_by_title("切换到浅色模式").click()
                page.wait_for_function("() => !document.documentElement.classList.contains('dark')", timeout=5000)
                page.get_by_role("tab", name="阶段 2").first.click()
                page.get_by_text("该冲刺包含旧版未绑定单次运行的记录").wait_for(state="visible", timeout=10000)
                assert "旧版历史消息不应该被自动猜测为新产出" not in page.get_by_test_id("missions-detail-scroll").inner_text()
                assert page.get_by_role("button", name="运行离线预检").is_disabled()
                assert not page.get_by_role("button", name="人工裁定通过").is_disabled()

                # Switch back to Sprint 1 and verify Project B switch shows empty state (zero stale Mission A leakage!)
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=10000)
                proj_select.select_option(pid_b)
                page.get_by_role("button", name="科研冲刺").first.click()
                page.get_by_text("阶段性科研冲刺与独立复核").wait_for(state="visible", timeout=10000)
                assert page.get_by_text("界面吸附能复算与消融验证").count() == 0

                # Switch back to Project A -> reload -> verify persistence
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=10000)
                proj_select.select_option(pid_a)
                page.get_by_role("button", name="科研冲刺").first.click()
                page.get_by_text("通过于第 3 次尝试").wait_for(state="visible", timeout=10000)

                # Narrow viewport (390x844): sidebar auto-collapses WITHOUT manual click, zero horizontal overflow!
                sidebar_toggle = page.get_by_label("切换侧边栏")
                assert sidebar_toggle.get_attribute("aria-expanded") == "true"
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'false'",
                    timeout=5000,
                )
                page.get_by_test_id("selected-attempt-card").scroll_into_view_if_needed()
                page.wait_for_timeout(250)

                overflow = page.evaluate(
                    "() => {"
                    " const detail = document.querySelector('[data-testid=\"missions-detail-scroll\"]');"
                    " return {"
                    "  docScroll: document.documentElement.scrollWidth,"
                    "  inner: window.innerWidth,"
                    "  detailScroll: detail ? detail.scrollWidth : 0,"
                    "  detailClient: detail ? detail.clientWidth : 0"
                    " };"
                    "}"
                )
                shot_3 = SCREENSHOT_DIR / "03-narrow-missions-light.png"
                page.screenshot(path=str(shot_3), full_page=False)

                # Verify static favicons return 200 and zero console/page/HTTP errors
                fav_ico = page.request.get(f"{base_url}/favicon.ico")
                fav_svg = page.request.get(f"{base_url}/favicon.svg")
                assert fav_ico.status == 200
                assert fav_svg.status == 200

                assert overflow["docScroll"] <= overflow["inner"] + 2, f"Narrow viewport overflow: {overflow}"
                assert overflow["detailScroll"] <= overflow["detailClient"] + 2, f"Missions detail overflow: {overflow}"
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
                            "runtime/release-b/01-wide-history-retry-light.png",
                            "runtime/release-b/02-wide-passed-dark.png",
                            "runtime/release-b/03-narrow-missions-light.png",
                        ],
                    },
                    ensure_ascii=False,
                )
            )
        except Exception:
            if page_errors or console_errors or failed_responses:
                sys.stderr.write(
                    f"\n[smoke-b debug] page_errors={page_errors!r}\n"
                    f"[smoke-b debug] console_errors={console_errors!r}\n"
                    f"[smoke-b debug] failed_responses={failed_responses!r}\n"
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
