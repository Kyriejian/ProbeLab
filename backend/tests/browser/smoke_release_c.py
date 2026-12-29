"""Repeatable local Playwright browser smoke test for Release Roadmap Batch C
(Unified Research Board, Plan-Board Sync, Concurrency Cap & Execution Recovery).

Uses:
- Isolated temporary PROBELAB_DATA_DIR (zero daily user data touched)
- Ephemeral local port on 127.0.0.1
- Offline deterministic simulated execution shim (zero external LLM/CLI/network calls)
- System Python Playwright driving locally installed Microsoft Edge or Google Chrome
- Saves wide (light/dark) and narrow screenshots to runtime/release-c/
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
SCREENSHOT_DIR = REPO_ROOT / "runtime" / "release-c"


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
            raise RuntimeError(f"Backend server exited early (code={proc.returncode}):\n{err}")
        try:
            res = _http_json(f"{base_url}/api/health")
            if res.get("ok"):
                return
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"Backend at {base_url} did not become healthy within {timeout_s}s.")


SERVER_BOOT_SCRIPT = r"""
import json, os, sys
from pathlib import Path
import uvicorn

sys.path.insert(0, os.getcwd())
from app import config, storage
from app.agents import orchestrator, plan_weave
from app.main import app

storage.init_db()
cfg = config.load_config()
cfg.appearance.splash_enabled = False
cfg.theme = "light"
cfg.chat.api_key = ""
cfg.chat.base_url = "https://api.openai.com/v1"
config.save_config(cfg)

# Seed two isolated projects for project-switch zero-leakage verification
proj_a = storage.create_project("电催化并行看板项目", description="验证方案导出、依赖门控、并发上限与审阅恢复")
proj_b = storage.create_project("对照空项目 B", description="验证切换项目不残留上一项目看板")

# Seed a structured Plan Weave plan with 3 chained blocks + 2 independent ready blocks (5 total)
plan = plan_weave.create_plan(
    project_id=proj_a["id"],
    title="界面催化五折消融方案",
    goal="验证界面吸附能主方法在五折交叉检验与表征对照下的稳定性",
)
# Give blocks clear researcher-facing titles
blocks = list(plan["blocks"])
blocks[0]["title"] = "准备基线数据与对比脚本"
blocks[0]["brief"] = "核验五折基线拆分与对照指标计算脚本"
blocks[1]["title"] = "运行主方法消融与对照实验"
blocks[1]["brief"] = "依赖基线通过后执行完整消融实验并输出统计表"
blocks[2]["title"] = "独立盲审统计显著性与局限"
blocks[2]["brief"] = "隔离上下文核验显著性检验与边界局限"
storage.update_research_plan(plan["id"], blocks=blocks)

plan = plan_weave.add_plan_block(
    plan["id"],
    title="同步校验催化剂表征数据",
    brief="核对 XPS/XRD 基线峰位与标定误差",
    kind="implementation",
    depends_on=[],
)["plan"]
plan = plan_weave.add_plan_block(
    plan["id"],
    title="预检补充敏感性对照",
    brief="验证低配位位点参数敏感性，超出并发上限时等待下次手动派发",
    kind="implementation",
    depends_on=[],
)["plan"]

# Deterministic offline simulated execution (zero external LLM/CLI calls)
call_counts = {}


async def _simulated_turn(*, conversation_id: str, user_text: str, mode_params=None, **kwargs):
    conv = storage.get_conversation(conversation_id)
    title = str((conv or {}).get("title") or "")
    key = title or conversation_id
    call_counts[key] = call_counts.get(key, 0) + 1
    n = call_counts[key]

    u_msg = storage.add_message(conversation_id, "user", user_text)
    if "同步校验催化剂表征数据" in title and n == 1:
        # 1st attempt intentionally fails with needs_api_key to verify failure isolation + retry UX
        a_msg = storage.add_message(
            conversation_id,
            "assistant",
            "尚未配置对话模型密钥，请配置后重试。",
            metadata={"status": "needs_api_key"},
        )
        return {"user_message": u_msg, "assistant_message": a_msg, "run_id": f"sim_c_fail_{n}"}

    if "准备基线数据与对比脚本" in title:
        if n == 1:
            content = "第 1 轮已完成五折基线拆分与对比脚本校验：基线 MAE = 0.034 eV，所有脚本可复现运行。"
        else:
            content = "第 2 轮已按返工意见补充多种子误差区间：基线 MAE = 0.033 ± 0.002 eV（5 seeds），结果已归档。"
    elif "同步校验催化剂表征数据" in title:
        content = "重试成功：已完成 XPS/XRD 峰位标定核对，最大对齐误差 0.04 eV < 0.05 eV 阈值。"
    elif "运行主方法消融与对照实验" in title:
        content = "主方法五折消融 MAE = 0.018 ± 0.001 eV，对比基线显著提升（Wilcoxon p = 0.003）。"
    else:
        content = f"模拟执行完成（第 {n} 轮）：已生成结构化核验摘要与关键数据记录。"

    a_msg = storage.add_message(
        conversation_id,
        "assistant",
        content,
        metadata={"status": "completed"},
    )
    return {"user_message": u_msg, "assistant_message": a_msg, "run_id": f"sim_c_ok_{n}"}


plan_weave.execute_conversation_turn = _simulated_turn
orchestrator.execute_conversation_turn = _simulated_turn

seed_file = Path(os.environ["BATCH_C_SEED_OUT"])
seed_file.write_text(
    json.dumps({"pid_a": proj_a["id"], "pid_b": proj_b["id"], "plan_id": plan["id"]}),
    encoding="utf-8",
)

port = int(os.environ["BATCH_C_PORT"])
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
"""


def _card_by_title(page, title: str):
    return page.locator('[data-testid="board-card"]').filter(has_text=title).first


def main() -> None:
    if not BACKEND_PYTHON.is_file():
        raise RuntimeError(f"Backend virtualenv Python not found: {BACKEND_PYTHON}")
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("frontend/dist/index.html missing; run `npm run build` in frontend/ first.")

    browser_exe = _find_browser_executable()
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="probelab-release-c-") as temp_dir:
        seed_out = Path(temp_dir) / "seed.json"
        env = os.environ.copy()
        env["PROBELAB_DATA_DIR"] = temp_dir
        env["BATCH_C_SEED_OUT"] = str(seed_out)
        env["BATCH_C_PORT"] = str(port)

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
            _wait_health(base_url, server_proc)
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

                # 1. Select Project A -> Open Plan Weave -> Export to Research Board
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=15000)
                proj_select.select_option(pid_a)

                page.get_by_role("button", name="方案编排").first.click()
                page.get_by_text("界面催化五折消融方案").first.wait_for(state="visible", timeout=15000)
                page.get_by_role("button", name="导出看板").click()

                # Lands directly on linked ResearchBoard
                board_root = page.get_by_test_id("research-board")
                board_root.wait_for(state="visible", timeout=15000)
                board_root.get_by_text("准备基线数据与对比脚本").first.wait_for(state="visible", timeout=15000)
                assert board_root.locator('[data-testid="board-card"]').count() == 5

                # 2. Verify idempotent re-export from Plan Weave (zero duplicate cards)
                page.get_by_role("button", name="方案编排").first.click()
                page.get_by_role("button", name="导出看板").wait_for(state="visible", timeout=10000)
                page.get_by_role("button", name="导出看板").click()
                board_root.wait_for(state="visible", timeout=15000)
                board_root.get_by_text("准备基线数据与对比脚本").first.wait_for(state="visible", timeout=10000)
                assert board_root.locator('[data-testid="board-card"]').count() == 5

                # 3. Verify dependency gate UI on Block 2 (prerequisite title + disabled run + visible reason)
                card_b2 = _card_by_title(board_root, "运行主方法消融与对照实验")
                card_b2.get_by_text("前置依赖", exact=True).wait_for(state="visible", timeout=5000)
                card_b2.get_by_text("准备基线数据与对比脚本", exact=True).wait_for(state="visible", timeout=5000)
                assert card_b2.get_by_role("button", name="启动执行").is_disabled()
                assert "前置条件未通过：准备基线数据与对比脚本" in card_b2.inner_text()

                # 4. Verify Escape closes inline add-card composer, and manual cards stay explicitly labeled
                board_root.get_by_role("button", name="新增卡片").click()
                board_root.get_by_label("手工卡片标题").wait_for(state="visible", timeout=5000)
                page.keyboard.press("Escape")
                board_root.get_by_label("手工卡片标题").wait_for(state="hidden", timeout=5000)

                board_root.get_by_role("button", name="新增卡片").click()
                board_root.get_by_label("手工卡片标题").fill("手工核对实验台账")
                board_root.get_by_label("手工卡片执行简报").fill("手工检查原始表征文件命名规范")
                board_root.get_by_role("button", name="加入待办列").click()
                manual_card = _card_by_title(board_root, "手工核对实验台账")
                manual_card.wait_for(state="visible", timeout=10000)
                manual_card.get_by_text("手工卡片", exact=True).wait_for(state="visible", timeout=5000)

                # 5. Open "运行就绪任务" confirmation modal -> inspect cap (2), planned (2), deferred, skipped
                board_root.get_by_test_id("open-run-ready-btn").click()
                modal = page.get_by_test_id("run-ready-modal")
                modal.wait_for(state="visible", timeout=10000)
                modal.get_by_text("预计本次派发（2 项）").wait_for(state="visible", timeout=10000)
                modal.get_by_text("超出并发上限，等待下次手动运行").wait_for(state="visible", timeout=5000)
                modal.get_by_text("本次跳过的任务及原因").wait_for(state="visible", timeout=5000)
                # Confirm nothing executed before user clicks confirm
                assert board_root.get_by_test_id("board-col-review").locator('[data-testid="board-card"]').count() == 0

                # Screenshot #1: Wide Light with RunReady confirmation modal open
                page.wait_for_timeout(200)
                shot_1 = SCREENSHOT_DIR / "01-wide-run-ready-modal-light.png"
                page.screenshot(path=str(shot_1), full_page=False)

                # 6. Confirm batch dispatch (2 items): Block 1 succeeds into Review; Block 4 fails (needs_api_key) in Todo!
                modal.get_by_role("button", name="确认派发 (2 项)").click()
                modal.wait_for(state="hidden", timeout=15000)

                review_col = board_root.get_by_test_id("board-col-review")
                todo_col = board_root.get_by_test_id("board-col-todo")
                done_col = board_root.get_by_test_id("board-col-done")

                # Block 1 succeeded into Review (waiting researcher)
                b1_review = _card_by_title(review_col, "准备基线数据与对比脚本")
                b1_review.wait_for(state="visible", timeout=10000)
                b1_review.get_by_text("等待研究者", exact=True).wait_for(state="visible", timeout=5000)

                # Block 4 failed independently without stopping Block 1 -> visible failure reason + retry button
                b4_todo = _card_by_title(todo_col, "同步校验催化剂表征数据")
                b4_todo.wait_for(state="visible", timeout=10000)
                b4_todo.get_by_text("允许重试", exact=True).wait_for(state="visible", timeout=5000)
                b4_todo.get_by_text("对话模型尚未配置密钥").first.wait_for(state="visible", timeout=5000)
                assert not b4_todo.get_by_role("button", name="重试执行").is_disabled()

                # Block 5 stayed in Todo (never auto-dispatched beyond cap!)
                b5_todo = _card_by_title(todo_col, "预检补充敏感性对照")
                b5_todo.wait_for(state="visible", timeout=5000)

                # Screenshot #2: Wide Light showing Review (waiting researcher), Retryable failure, and Blocked dependency
                page.wait_for_timeout(200)
                shot_2 = SCREENSHOT_DIR / "02-wide-review-retry-light.png"
                page.screenshot(path=str(shot_2), full_page=False)

                # 7. Rework Block 1 -> Retry Block 1 -> Pass Block 1 -> Verify Block 2 unlocks!
                b1_review.get_by_role("button", name="打回返工").click()
                b1_review.get_by_label("返工意见").fill("请补充多种子误差区间后再提交审阅")
                b1_review.get_by_role("button", name="确认打回返工").click()

                b1_todo = _card_by_title(todo_col, "准备基线数据与对比脚本")
                b1_todo.wait_for(state="visible", timeout=10000)
                b1_todo.get_by_text("请补充多种子误差区间后再提交审阅").wait_for(state="visible", timeout=5000)
                b1_todo.get_by_role("button", name="重试执行").click()

                b1_review = _card_by_title(review_col, "准备基线数据与对比脚本")
                b1_review.wait_for(state="visible", timeout=10000)
                b1_review.get_by_role("button", name="审阅通过").click()

                # Block 1 moves to Done (已通过) AND Block 2 automatically unlocks to 就绪!
                b1_done = _card_by_title(done_col, "准备基线数据与对比脚本")
                b1_done.wait_for(state="visible", timeout=10000)
                b1_done.get_by_text("已通过", exact=True).wait_for(state="visible", timeout=5000)

                b2_unlocked = _card_by_title(todo_col, "运行主方法消融与对照实验")
                b2_unlocked.get_by_text("就绪", exact=True).wait_for(state="visible", timeout=10000)
                assert not b2_unlocked.get_by_role("button", name="启动执行").is_disabled()

                # Retry Block 4 -> succeeds into Review!
                b4_todo = _card_by_title(todo_col, "同步校验催化剂表征数据")
                b4_todo.get_by_role("button", name="重试执行").click()
                b4_review = _card_by_title(review_col, "同步校验催化剂表征数据")
                b4_review.wait_for(state="visible", timeout=10000)

                # 8. Toggle REAL Dark Mode and capture Screenshot #3
                page.get_by_title("切换到深色模式").click()
                page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=5000)
                dark_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
                assert dark_bg != "rgb(255, 255, 255)", f"Dark mode background did not change: {dark_bg}"
                page.wait_for_timeout(250)
                shot_3 = SCREENSHOT_DIR / "03-wide-unlocked-passed-dark.png"
                page.screenshot(path=str(shot_3), full_page=False)

                # Switch back to Light mode
                page.get_by_title("切换到浅色模式").click()
                page.wait_for_function("() => !document.documentElement.classList.contains('dark')", timeout=5000)

                # 9. Verify bidirectional sync back in Plan Weave via "查看方案"
                b1_done.get_by_role("button", name="查看方案").click()
                page.get_by_text("DAG 任务图 (1/5)").wait_for(state="visible", timeout=10000)
                page.get_by_text("已通过 ✓").first.wait_for(state="visible", timeout=5000)

                # 10. Verify Project B switch isolates state cleanly (zero stale Project A boards/cards)
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=10000)
                proj_select.select_option(pid_b)
                page.get_by_role("button", name="科研看板").first.click()
                board_root.wait_for(state="visible", timeout=10000)
                assert board_root.get_by_text("准备基线数据与对比脚本").count() == 0

                # Switch back to Project A and open the linked plan board
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=10000)
                proj_select.select_option(pid_a)
                page.get_by_role("button", name="科研看板").first.click()
                board_root.wait_for(state="visible", timeout=10000)
                board_select = board_root.get_by_label("选择科研看板")
                page.wait_for_function(
                    "() => {"
                    " const el = document.querySelector('[aria-label=\"选择科研看板\"]');"
                    " return Boolean(el && Array.from(el.options).some(o => o.text.includes('界面催化五折消融方案')));"
                    "}",
                    timeout=10000,
                )
                plan_board_val = board_select.evaluate(
                    "el => { const opt = Array.from(el.options).find(o => o.text.includes('界面催化五折消融方案')); return opt ? opt.value : ''; }"
                )
                assert plan_board_val, "Linked plan board not found after project switch back"
                board_select.select_option(plan_board_val)
                board_root.get_by_text("准备基线数据与对比脚本").first.wait_for(state="visible", timeout=10000)

                # 11. Narrow viewport (390x844): auto-collapse sidebar, accessible status tabs, zero horizontal overflow
                sidebar_toggle = page.get_by_label("切换侧边栏")
                assert sidebar_toggle.get_attribute("aria-expanded") == "true"
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_function(
                    "() => document.querySelector('[aria-label=\"切换侧边栏\"]')?.getAttribute('aria-expanded') === 'false'",
                    timeout=5000,
                )

                tablist = board_root.get_by_role("tablist", name="看板状态筛选")
                tablist.wait_for(state="visible", timeout=5000)
                tablist.get_by_role("tab", name="完成").click()
                board_root.get_by_text("准备基线数据与对比脚本").first.wait_for(state="visible", timeout=5000)
                tablist.get_by_role("tab", name="全部").click()
                page.wait_for_timeout(200)

                overflow = page.evaluate(
                    "() => {"
                    " const scroll = document.querySelector('[data-testid=\"board-scroll\"]');"
                    " const badge = document.querySelector('[data-testid=\"board-concurrency-badge\"]');"
                    " const runBtn = document.querySelector('[data-testid=\"open-run-ready-btn\"]');"
                    " const br = badge ? badge.getBoundingClientRect() : null;"
                    " const rr = runBtn ? runBtn.getBoundingClientRect() : null;"
                    " const headerOverlap = Boolean(br && rr && !(br.right <= rr.left + 1 || rr.right <= br.left + 1 || br.bottom <= rr.top + 1 || rr.bottom <= br.top + 1));"
                    " return {"
                    "  docScroll: document.documentElement.scrollWidth,"
                    "  inner: window.innerWidth,"
                    "  boardScroll: scroll ? scroll.scrollWidth : 0,"
                    "  boardClient: scroll ? scroll.clientWidth : 0,"
                    "  headerOverlap"
                    " };"
                    "}"
                )
                shot_4 = SCREENSHOT_DIR / "04-narrow-board-light.png"
                page.screenshot(path=str(shot_4), full_page=False)

                # Verify favicons & strict zero errors
                fav_ico = page.request.get(f"{base_url}/favicon.ico")
                fav_svg = page.request.get(f"{base_url}/favicon.svg")
                assert fav_ico.status == 200
                assert fav_svg.status == 200
                assert not overflow["headerOverlap"], f"Narrow header elements overlap: {overflow}"
                assert overflow["docScroll"] <= overflow["inner"] + 2, f"Narrow viewport overflow: {overflow}"
                assert overflow["boardScroll"] <= overflow["boardClient"] + 2, f"Board scroll overflow: {overflow}"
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
                            "runtime/release-c/01-wide-run-ready-modal-light.png",
                            "runtime/release-c/02-wide-review-retry-light.png",
                            "runtime/release-c/03-wide-unlocked-passed-dark.png",
                            "runtime/release-c/04-narrow-board-light.png",
                        ],
                    },
                    ensure_ascii=False,
                )
            )
        except Exception:
            if page_errors or console_errors or failed_responses:
                sys.stderr.write(
                    f"\n[smoke-c debug] page_errors={page_errors!r}\n"
                    f"[smoke-c debug] console_errors={console_errors!r}\n"
                    f"[smoke-c debug] failed_responses={failed_responses!r}\n"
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
