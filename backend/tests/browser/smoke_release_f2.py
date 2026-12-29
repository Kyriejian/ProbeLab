"""Offline Edge browser acceptance test for Batch F2: comparison, evidence traceback & automatic diagnostics.

100% offline: zero real model calls, zero gateway requests, zero reading real config/secrets.
Uses isolated temporary PROBELAB_DATA_DIR on D:, read-only public Horst-2022 inputs, and
clearly-labeled offline sanitized replay fixtures.
Writes screenshots & verification JSON to runtime/release-f2/.
"""
from __future__ import annotations

import copy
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
BACKEND_PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
OUT_DIR = REPO_ROOT / "runtime" / "release-f2"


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
    raise RuntimeError("Microsoft Edge / Chrome not found.")


def _http_req(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 60.0,
) -> tuple[int, dict[str, Any]]:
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
            body = json.loads(raw)
        except Exception:
            body = {"detail": raw}
        return exc.code, body


def _wait_health(base_url: str, proc: subprocess.Popen, timeout_s: float = 35.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
            raise RuntimeError(f"F2 test server exited early (code={proc.returncode}):\n{err}")
        try:
            code, info = _http_req(f"{base_url}/api/health", timeout=3.0)
            if code == 200 and info.get("ok"):
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError("F2 test server did not become healthy.")


SERVER_BOOT = r"""
import os, sys
import uvicorn
sys.path.insert(0, os.getcwd())
from app import config, main, storage
from app.agents import doi_review, fulltext

async def _forbid_download(*args, **kwargs):
    raise RuntimeError("Network forbidden in F2 offline smoke")

fulltext.download = _forbid_download
doi_review.available = lambda: False

storage.init_db()
cfg = config.load_config()
cfg.appearance.splash_enabled = False
cfg.theme = "light"
cfg.chat.api_key = ""
config.save_config(cfg)
uvicorn.run(main.app, host="127.0.0.1", port=int(os.environ["F2_PORT"]), log_level="warning")
"""

SEED_FIXTURE_SCRIPT = r"""
import copy, json, os, sys, time
from pathlib import Path

sys.path.insert(0, os.getcwd())
from app import storage
from app.agents import discovery, replication_audit, replication_research

pid_a = os.environ["F2_PID_A"]
rep1_id = os.environ["F2_REP1_ID"]
rep1 = replication_audit.get_project_replication(pid_a, rep1_id)
assert rep1 is not None

# 1. Seed one incomparable replication run (pearson + missing data_sha256)
rec_inc = copy.deepcopy(rep1["record"])
rec_inc["inputs_and_method"]["effective_method"] = "pearson"
rec_inc["inputs_and_method"]["metric_definition"] = "pearson_product_moment_r"
rec_inc["inputs_and_method"]["metric_description"] = "双变量 Pearson 线性相关系数 r"
rec_inc["inputs_and_method"]["data_sha256"] = ""
rec_inc["inputs_and_method"]["columns"] = ["bill_length_mm", "bill_depth_mm"]
rec_inc["paper_target"]["target_value"] = ""
rec_inc["paper_target"]["unit"] = ""
rec_inc["run_meta"]["verdict_status"] = "blocked"
rec_inc["run_meta"]["verdict_label"] = "受阻 · 证据不足或数值不符"
saved_inc = storage.upsert_replication_run(
    run_id="rep_f2_incomp_pearson",
    project_id=pid_a,
    conversation_id=rep1["conversation_id"],
    assistant_message_id="msg_incomp",
    source_run_id="src_incomp",
    method="pearson",
    effective_method="pearson",
    status="blocked",
    offline_cache=False,
    paper_ref=rep1["paper_ref"],
    paper_sha256=rep1["paper_sha256"],
    data_ref="",
    data_sha256="",
    folder=rep1["folder"],
    run_folder=rep1["run_folder"],
    record=rec_inc,
)

# 2. Seed two clearly-labeled sanitized offline replay multi-role research runs (R1 truncated, R2 blocked)
_run_obj, blobs, hashes = replication_research._load_verified_evidence_blobs(pid_a, rep1_id)

conv_r1 = storage.create_conversation(
    project_id=pid_a,
    title="脱敏回放 · F1 首轮输出截断（非实时调用）",
    workspace_mode="auto_discovery",
    workflow_mode="auto_pilot",
    execution_style="loop",
    metadata={"source_replication_run_id": rep1_id, "grounded_evidence_hashes": hashes, "offline_replay": True},
)
cwd1 = Path(conv_r1["cwd"])
(cwd1 / "evidence").mkdir(parents=True, exist_ok=True)
for fn, raw in blobs.items():
    (cwd1 / "evidence" / fn).write_bytes(raw)
rdir1 = cwd1 / "runs" / "replay_r1_trunc"
rdir1.mkdir(parents=True, exist_ok=True)
tel1 = [
    {"seq": 1, "round": 1, "phase": "plan", "role": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 10.0, "t_end": 32.8, "duration_s": 22.8, "prompt_tokens": 1824, "completion_tokens": 74, "finish_reason": "stop", "status": "ok"},
    {"seq": 2, "round": 1, "phase": "work", "role": "Worker:A", "task_id": "A", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 33.0, "t_end": 82.6, "duration_s": 49.6, "prompt_tokens": 2369, "completion_tokens": 96, "finish_reason": "stop", "status": "ok"},
    {"seq": 3, "round": 1, "phase": "work", "role": "Worker:B", "task_id": "B", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 33.2, "t_end": 81.6, "duration_s": 48.4, "prompt_tokens": 2371, "completion_tokens": 73, "finish_reason": "stop", "status": "ok"},
    {"seq": 4, "round": 1, "phase": "review", "role": "Reviewer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 83.0, "t_end": 175.0, "duration_s": 92.0, "prompt_tokens": 2704, "completion_tokens": 1392, "finish_reason": "length", "status": "truncated"},
]
prog1 = {
    "type": "research_progress", "id": "research_progress", "mode": "discovery", "run_id": "replay_r1_trunc",
    "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "status": "error", "phase": "review", "round": 1, "max_rounds": 2,
    "calls": 5, "max_calls": 12, "elapsed": 175.0, "updated": time.time(), "outcome": "", "activity": "执行异常",
    "folder": "runs/replay_r1_trunc", "last_error": "模型输出已达到上限，本次回答不完整。", "reviews": [],
    "source_replication_run_id": rep1_id, "call_telemetry": tel1,
}
(rdir1 / "manifest.json").write_text(json.dumps({
    **prog1, "error": "模型输出已达到上限，本次回答不完整。",
    "tasks": [{"round": 1, "task_id": "A", "name": "数据核对", "depends_on": [], "status": "done", "seconds": 49.8},
              {"round": 1, "task_id": "B", "name": "独立分析", "depends_on": [], "status": "done", "seconds": 48.7}],
    "stages": [{"id": "stage_plan_1_", "agent": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "制定方案", "round": 1, "seconds": 22.8, "status": "done"}],
    "evidence": [], "http_concurrency": discovery.summarize_http_concurrency(tel1),
}, ensure_ascii=False, indent=2), encoding="utf-8")
storage.add_message(conv_r1["id"], "assistant", "任务未完成：模型输出已达到上限，本次回答不完整。", parts=[prog1, {"id": "e1", "type": "text", "text": "模型输出已达到上限，本次回答不完整。", "error": True}], metadata={"status": "error"})

conv_r2 = storage.create_conversation(
    project_id=pid_a,
    title="脱敏回放 · F1 二轮受控小模型复核受阻（非实时调用）",
    workspace_mode="auto_discovery",
    workflow_mode="auto_pilot",
    execution_style="loop",
    metadata={"source_replication_run_id": rep1_id, "grounded_evidence_hashes": hashes, "controlled_small_model": True, "offline_replay": True},
)
cwd2 = Path(conv_r2["cwd"])
(cwd2 / "evidence").mkdir(parents=True, exist_ok=True)
for fn, raw in blobs.items():
    (cwd2 / "evidence" / fn).write_bytes(raw)
rdir2 = cwd2 / "runs" / "replay_r2_blocked"
rdir2.mkdir(parents=True, exist_ok=True)
ev_parts, ev_manifest = [], []
for idx, (fn, tname, targs) in enumerate(replication_research.CONTROLLED_TOOL_PLAN, 1):
    fp = cwd2 / "evidence" / fn
    st = fp.stat()
    eid = f"E{idx}"
    stamp = {"path": f"evidence/{fn}", "bytes": st.st_size, "modified_ns": st.st_mtime_ns}
    ev_parts.append({"id": f"prepare_1_tool_{idx}", "type": "tool", "name": tname, "stage": "prepare_1_", "status": "done", "evidence_id": eid, "round": 1, "input": targs, "output": f"read {fn}", "file": stamp})
    ev_manifest.append({"id": eid, "round": 1, "tool": tname, "stage": "prepare_1_", "input": targs, "output": f"read {fn}", "file": stamp})
tel2 = [
    {"seq": 1, "round": 1, "phase": "plan", "role": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 1.0, "t_end": 11.8, "duration_s": 10.8, "prompt_tokens": 674, "completion_tokens": 139, "finish_reason": "stop", "status": "ok"},
    {"seq": 2, "round": 1, "phase": "work", "role": "Worker:B", "task_id": "B", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 12.2, "t_end": 29.011, "duration_s": 16.811, "prompt_tokens": 604, "completion_tokens": 117, "finish_reason": "stop", "status": "ok"},
    {"seq": 3, "round": 1, "phase": "work", "role": "Worker:A", "task_id": "A", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 12.0, "t_end": 29.686, "duration_s": 17.686, "prompt_tokens": 606, "completion_tokens": 143, "finish_reason": "stop", "status": "ok"},
    {"seq": 4, "round": 1, "phase": "review", "role": "Reviewer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 30.0, "t_end": 47.926, "duration_s": 17.926, "prompt_tokens": 1091, "completion_tokens": 236, "finish_reason": "stop", "status": "ok"},
    {"seq": 5, "round": 1, "phase": "deliver", "role": "Writer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 48.0, "t_end": 68.234, "duration_s": 20.234, "prompt_tokens": 958, "completion_tokens": 363, "finish_reason": "stop", "status": "ok"},
]
revs2 = [{
    "round": 1, "verdict": "BLOCKED", "evidence": ["E1"],
    "note": "CHECK 1: REVISE [E1]\nCHECK 2: BLOCKED [E1]\nCHECK 3: BLOCKED [E1]\nCHECK 4: BLOCKED [E1]\nVERDICT: BLOCKED",
    "checks": [
        {"item": replication_research.DEFAULT_CHECKLIST[0], "verdict": "REVISE", "evidence": ["E1"]},
        {"item": replication_research.DEFAULT_CHECKLIST[1], "verdict": "BLOCKED", "evidence": ["E1"]},
        {"item": replication_research.DEFAULT_CHECKLIST[2], "verdict": "BLOCKED", "evidence": ["E1"]},
        {"item": replication_research.DEFAULT_CHECKLIST[3], "verdict": "BLOCKED", "evidence": ["E1"]},
    ],
}]
prog2 = {
    "type": "research_progress", "id": "research_progress", "mode": "discovery", "run_id": "replay_r2_blocked",
    "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "status": "partial", "phase": "done", "round": 1, "max_rounds": 2,
    "calls": 5, "max_calls": 12, "elapsed": 67.6, "updated": time.time(), "outcome": "blocked", "activity": "缺少必要材料或授权",
    "folder": "runs/replay_r2_blocked", "reviews": revs2, "controlled_small_model": True,
    "source_replication_run_id": rep1_id, "call_telemetry": tel2,
}
(rdir2 / "manifest.json").write_text(json.dumps({
    **prog2, "reason": "缺少必要材料或授权",
    "tasks": [{"round": 1, "task_id": "A", "name": "原文与测量列边界分析员", "depends_on": [], "status": "done", "seconds": 17.8},
              {"round": 1, "task_id": "B", "name": "双路数值与敏感性核查员", "depends_on": [], "status": "done", "seconds": 17.1}],
    "stages": [
        {"id": "stage_prepare_1_", "agent": "Researcher", "model": "本机只读工具", "label": "准备证据", "round": 1, "seconds": 0.46, "status": "done"},
        {"id": "stage_plan_1_", "agent": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "制定方案", "round": 1, "seconds": 10.9, "status": "done"},
        {"id": "stage_work_1_", "agent": "Investigator", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "执行研究", "round": 1, "seconds": 17.9, "status": "done"},
        {"id": "stage_review_1_", "agent": "Reviewer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "独立复核", "round": 1, "seconds": 18.0, "status": "done"},
        {"id": "stage_deliver_1_", "agent": "Writer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "汇总交付", "round": 1, "seconds": 20.3, "status": "done"},
    ],
    "evidence": ev_manifest, "http_concurrency": discovery.summarize_http_concurrency(tel2),
}, ensure_ascii=False, indent=2), encoding="utf-8")
storage.add_message(conv_r2["id"], "assistant", "**缺少必要材料或授权**", parts=[*ev_parts, prog2], metadata={"status": "partial"})
print(json.dumps({"incomp_id": saved_inc["id"], "conv_r1": conv_r1["id"], "conv_r2": conv_r2["id"]}))
"""


def main() -> None:
    assert BACKEND_PYTHON.is_file(), f"Missing {BACKEND_PYTHON}"
    assert (REPO_ROOT / "frontend" / "dist" / "index.html").is_file(), "Build frontend first."
    browser_exe = _find_browser_executable()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    work_dir = OUT_DIR / "_smoke_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    data_dir = work_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PROBELAB_DATA_DIR"] = str(data_dir)
    env["F2_PORT"] = str(port)
    env["TMP"] = str(work_dir)
    env["TEMP"] = str(work_dir)

    proc = subprocess.Popen(
        [str(BACKEND_PYTHON), "-c", SERVER_BOOT],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []

    try:
        _wait_health(base_url, proc)

        # Create Project A & empty Project B
        code, pa = _http_req(f"{base_url}/api/projects", method="POST", payload={"name": "F2 对比诊断项目A"})
        assert code == 200
        pid_a = pa["project"]["id"]
        code, pb = _http_req(f"{base_url}/api/projects", method="POST", payload={"name": "F2 空对照项目B"})
        assert code == 200
        pid_b = pb["project"]["id"]

        # Run 2 real offline Horst-2022 replications in Project A
        c1, r1 = _http_req(
            f"{base_url}/api/projects/{pid_a}/replications/run",
            method="POST",
            payload={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
            timeout=90.0,
        )
        assert c1 == 200
        rep1_id = r1["run"]["id"]
        c2, r2 = _http_req(
            f"{base_url}/api/projects/{pid_a}/replications/run",
            method="POST",
            payload={"method": "example", "offline_cache": True, "sensitivity": False, "cloud": False, "ocr": "off"},
            timeout=90.0,
        )
        assert c2 == 200
        rep2_id = r2["run"]["id"]

        # Seed incomparable run + 2 sanitized F1 replay research runs in isolated temp DB
        seed_env = {**env, "F2_PID_A": pid_a, "F2_REP1_ID": rep1_id}
        seed_proc = subprocess.run(
            [str(BACKEND_PYTHON), "-c", SEED_FIXTURE_SCRIPT],
            cwd=str(BACKEND_DIR),
            env=seed_env,
            capture_output=True,
            text=True,
            check=True,
        )
        seeded = json.loads(seed_proc.stdout.strip().splitlines()[-1])

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_exe, headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            page = context.new_page()
            page.on("response", lambda r: http_errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            page.goto(base_url + "/", wait_until="networkidle")
            skip_btn = page.get_by_role("button", name="跳过")
            if skip_btn.count() > 0:
                try:
                    skip_btn.first.click(timeout=1200)
                except Exception:
                    pass

            # Select Project A & open 文献复算
            page.get_by_role("button", name="项目总控").first.click()
            proj_select = page.get_by_label("选择科研项目")
            proj_select.wait_for(state="visible", timeout=15000)
            proj_select.select_option(pid_a)

            page.get_by_role("button", name="文献复算").first.click()
            studio = page.get_by_test_id("replication-studio")
            studio.wait_for(state="visible", timeout=15000)

            # Click rep1_id in history list so its linked research runs are shown
            studio.get_by_text(rep1_id).first.click()
            linked_panel = studio.get_by_test_id("linked-research-panel")
            linked_panel.wait_for(state="visible", timeout=10000)
            # Verify both sanitized replay runs & structured diagnosis codes rendered
            assert linked_panel.locator('[data-diagnosis-code="review_not_passed"]').count() >= 1
            assert linked_panel.locator('[data-diagnosis-code="output_truncated"]').count() >= 1
            assert linked_panel.get_by_test_id("evidence-coverage-warning").count() >= 1
            page.wait_for_timeout(200)
            page.screenshot(path=str(OUT_DIR / "01-wide-f2-detail-diagnosis-light.png"), full_page=False)

            # Click review check citation [E1] -> verify Evidence Inspector Drawer + live checksum + Escape focus return!
            cite_btn = linked_panel.get_by_test_id("review-cite-1-E1").first
            cite_btn.click()
            dialog = page.get_by_test_id("evidence-inspector-dialog")
            dialog.wait_for(state="visible", timeout=10000)
            v_badge = dialog.get_by_test_id("evidence-verification-status")
            v_badge.wait_for(state="visible", timeout=10000)
            assert v_badge.get_attribute("data-status") == "verified"
            assert "evidence/audit_record.json" in dialog.inner_text()
            assert "引用存在不等于语义成立" in dialog.inner_text()
            page.wait_for_timeout(150)
            page.screenshot(path=str(OUT_DIR / "02-wide-f2-evidence-drawer-light.png"), full_page=False)

            # Press Escape -> verify drawer closes & keyboard focus returns strictly to review-cite-1-E1!
            page.keyboard.press("Escape")
            dialog.wait_for(state="hidden", timeout=5000)
            page.wait_for_timeout(80)
            focused_testid = page.evaluate("document.activeElement?.getAttribute('data-testid') || ''")
            assert focused_testid == "review-cite-1-E1", f"Expected focus return to review-cite-1-E1, got {focused_testid!r}"

            # Export verification summary -> verify HTTP 200 & clean sanitized content
            with page.expect_download(timeout=15000) as dl_info:
                linked_panel.get_by_test_id("export-verification-summary-btn").first.click()
            dl = dl_info.value
            dl_path = work_dir / dl.suggested_filename
            dl.save_as(str(dl_path))
            summary_txt = dl_path.read_text(encoding="utf-8")
            assert "独立复核未通过" in summary_txt and "E1" in summary_txt

            # Switch to 同项目对比 tab & test swap direction + incomparable notice + multi-role research compare!
            studio.get_by_role("tab", name="同项目对比").click()
            cmp_view = studio.get_by_test_id("replication-compare-view")
            cmp_view.wait_for(state="visible", timeout=10000)

            sel_a = cmp_view.get_by_label("对比运行 A")
            sel_b = cmp_view.get_by_label("对比运行 B")
            sel_a.select_option(rep1_id)
            sel_b.select_option(rep2_id)
            cmp_view.get_by_test_id("comparable-summary").wait_for(state="visible", timeout=10000)
            # Swap A <-> B
            cmp_view.get_by_test_id("swap-compare-btn").click()
            page.wait_for_timeout(250)
            assert sel_a.input_value() == rep2_id and sel_b.input_value() == rep1_id

            # Switch B to incomparable pearson run -> verify incomparable notice & NO fake diff
            sel_b.select_option(seeded["incomp_id"])
            cmp_view.get_by_test_id("incomparable-notice").wait_for(state="visible", timeout=10000)
            assert cmp_view.get_by_test_id("compare-primary-diff").count() == 0

            # Multi-role research comparison section visible + swap works
            res_cmp = cmp_view.get_by_test_id("research-compare-section")
            res_cmp.wait_for(state="visible", timeout=10000)
            assert "不构成新的数值复算实验" in res_cmp.inner_text()
            res_cmp.get_by_test_id("swap-research-compare-btn").click()
            page.wait_for_timeout(250)

            # Switch to REAL Dark mode & capture Wide Dark comparison screenshot!
            page.get_by_title("切换到深色模式").first.click()
            page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=5000)
            dark_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
            assert dark_bg != "rgb(255, 255, 255)", f"Dark mode background did not change: {dark_bg}"
            res_cmp.scroll_into_view_if_needed()
            page.wait_for_timeout(3200)
            page.screenshot(path=str(OUT_DIR / "03-wide-f2-compare-dark.png"), full_page=False)

            # Switch back to Light mode & Narrow 390px single-column check
            page.get_by_title("切换到浅色模式").first.click()
            page.wait_for_function("() => !document.documentElement.classList.contains('dark')", timeout=5000)
            page.set_viewport_size({"width": 390, "height": 844})
            studio.get_by_role("tab", name="详情与核查包").click()
            page.wait_for_timeout(300)
            overflow = page.evaluate("""() => ({
                docScroll: document.documentElement.scrollWidth,
                inner: window.innerWidth,
                scrollW: document.querySelector('[data-testid="replication-scroll"]')?.scrollWidth || 0,
                scrollClient: document.querySelector('[data-testid="replication-scroll"]')?.clientWidth || 0
            })""")
            assert overflow["docScroll"] <= overflow["inner"], f"Narrow 390px horizontal overflow: {overflow}"
            page.screenshot(path=str(OUT_DIR / "04-narrow-f2-diagnosis-light.png"), full_page=False)

            # Switch to empty Project B -> verify zero stale leak from Project A
            page.set_viewport_size({"width": 1440, "height": 900})
            page.get_by_role("button", name="项目总控").first.click()
            page.get_by_label("选择科研项目").select_option(pid_b)
            page.get_by_role("button", name="文献复算").first.click()
            page.wait_for_timeout(350)
            assert studio.get_by_text(rep1_id).count() == 0, "Stale run from Project A leaked into Project B!"
            assert studio.get_by_test_id("linked-research-item").count() == 0, "Stale research run leaked into Project B!"

            browser.close()

        assert not console_errors, f"Console errors: {console_errors}"
        assert not page_errors, f"Page errors: {page_errors}"
        assert not http_errors, f"HTTP errors: {http_errors}"

        out_summary = {
            "ok": True,
            "browser": Path(browser_exe).name,
            "offline": True,
            "real_model_calls": 0,
            "dark_bg": dark_bg,
            "narrow_overflow": overflow,
            "focus_returned_to": focused_testid,
            "exported_summary_bytes": dl_path.stat().st_size,
            "console_errors": len(console_errors),
            "page_errors": len(page_errors),
            "http_errors": len(http_errors),
            "screenshots": [
                "runtime/release-f2/01-wide-f2-detail-diagnosis-light.png",
                "runtime/release-f2/02-wide-f2-evidence-drawer-light.png",
                "runtime/release-f2/03-wide-f2-compare-dark.png",
                "runtime/release-f2/04-narrow-f2-diagnosis-light.png",
            ],
        }
        (OUT_DIR / "f2_smoke_result.json").write_text(
            json.dumps(out_summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(out_summary, ensure_ascii=False))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
