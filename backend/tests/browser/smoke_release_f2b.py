"""Offline Edge browser acceptance test for Batch F2b: units/百分点, valid Pearson vs PCA, corrupted negative case, and wide compare layout.

100% offline: zero real model calls, zero gateway requests, zero reading real config/secrets.
Uses isolated temporary PROBELAB_DATA_DIR on D:, real offline Horst-2022 PCA + real offline Pearson
computed on penguins.csv, plus a preserved corrupted historical Pearson negative case.
Writes screenshots & verification JSON to runtime/release-f2b/.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
OUT_DIR = REPO_ROOT / "runtime" / "release-f2b"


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
            raise RuntimeError(f"F2b test server exited early (code={proc.returncode}):\n{err}")
        try:
            code, info = _http_req(f"{base_url}/api/health", timeout=3.0)
            if code == 200 and info.get("ok"):
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError("F2b test server did not become healthy.")


SERVER_BOOT = r"""
import os, sys
import uvicorn
sys.path.insert(0, os.getcwd())
from app import config, main, storage
from app.agents import doi_review, fulltext

async def _forbid_download(*args, **kwargs):
    raise RuntimeError("Network forbidden in F2b offline smoke")

fulltext.download = _forbid_download
doi_review.available = lambda: False

storage.init_db()
cfg = config.load_config()
cfg.appearance.splash_enabled = False
cfg.theme = "light"
cfg.chat.api_key = ""
config.save_config(cfg)
uvicorn.run(main.app, host="127.0.0.1", port=int(os.environ["F2B_PORT"]), log_level="warning")
"""

SEED_F2B_SCRIPT = r"""
import copy, json, os, sys, time
from pathlib import Path

sys.path.insert(0, os.getcwd())
from app import storage
from app.agents import discovery, replicate_stats as rstats, replication_audit, replication_research

pid = os.environ["F2B_PID"]
rep1_id = os.environ["F2B_REP1_ID"]
csv_path = Path(os.environ["F2B_CSV"])
rep1 = replication_audit.get_project_replication(pid, rep1_id)
assert rep1 is not None

# 1. Comparable shifted PCA run (for demonstrating '百分点' diff unit & A<->B swap clearly!)
rec_pca2 = copy.deepcopy(rep1["record"])
rec_pca2["primary_calculation"]["value"] = 88.0868224204992
rec_pca2["independent_check"]["value"] = 88.0868224204992
rec_pca2["inputs_and_method"]["input_summary"]["used_rows"] = 333
rec_pca2["inputs_and_method"]["sensitivity_enabled"] = False
rec_pca2["comparison_summary"]["delta_unrounded"] = 88.0868224204992 - 88.15
pca_shift = storage.upsert_replication_run(
    run_id="rep_f2b_pca_n333",
    project_id=pid,
    conversation_id=rep1["conversation_id"],
    assistant_message_id="m_pca_n333",
    source_run_id="s_pca_n333",
    method="example",
    effective_method="pca",
    status="blocked",
    offline_cache=True,
    paper_ref=rep1["paper_ref"],
    paper_sha256=rep1["paper_sha256"],
    data_ref=rep1["data_ref"],
    data_sha256=rep1["data_sha256"],
    folder=rep1["folder"],
    run_folder=rep1["run_folder"],
    record=rec_pca2,
)

# 2. REAL valid offline Pearson run computed directly from penguins.csv (bill_length_mm vs bill_depth_mm, unitless, r in [-1,1])
import hashlib
raw_csv = csv_path.read_bytes()
p_plan = {
    "method": "pearson",
    "columns": ["bill_length_mm", "bill_depth_mm"],
    "delimiter": ",",
    "sensitivity": False,
    "data_sha256": hashlib.sha256(raw_csv).hexdigest(),
}
p_prim = rstats.compute(raw_csv, p_plan, check=False)
p_chk = rstats.compute(raw_csv, p_plan, check=True)
assert -1.0 <= p_prim["value"] <= 1.0

rec_pearson_real = copy.deepcopy(rep1["record"])
rec_pearson_real["inputs_and_method"]["effective_method"] = "pearson"
rec_pearson_real["inputs_and_method"]["metric_definition"] = "pearson_product_moment_r"
rec_pearson_real["inputs_and_method"]["metric_description"] = "双变量 Pearson 线性相关系数 r"
rec_pearson_real["inputs_and_method"]["columns"] = ["bill_length_mm", "bill_depth_mm"]
rec_pearson_real["inputs_and_method"]["input_summary"]["used_rows"] = p_prim["used"]
rec_pearson_real["paper_target"]["target_value"] = ""
rec_pearson_real["paper_target"]["target_numeric"] = None
rec_pearson_real["paper_target"]["unit"] = ""
rec_pearson_real["paper_target"]["diff_unit"] = ""
rec_pearson_real["primary_calculation"] = {
    "algorithm": "中心化向量点积相关 (NumPy centered dot)",
    "value": p_prim["value"],
    "used_rows": p_prim["used"],
    "components": [],
    "rounded_direct": round(p_prim["value"], 4),
    "rounded_by_parts": None,
}
rec_pearson_real["independent_check"] = {
    "algorithm": "Python 标准库独立相关 (statistics.correlation)",
    "value": p_chk["value"],
    "used_rows": p_chk["used"],
    "components": [],
    "methods_agree": True,
    "method_difference": abs(p_prim["value"] - p_chk["value"]),
    "precision_audit": None,
    "row_audit": None,
}
rec_pearson_real["comparison_summary"]["delta_unrounded"] = None
rec_pearson_real["run_meta"]["verdict_status"] = "blocked"
rec_pearson_real["run_meta"]["verdict_label"] = "受阻 · 证据不足或数值不符"
real_pearson = storage.upsert_replication_run(
    run_id="rep_f2b_pearson_real",
    project_id=pid,
    conversation_id=rep1["conversation_id"],
    assistant_message_id="m_p_real",
    source_run_id="s_p_real",
    method="pearson",
    effective_method="pearson",
    status="blocked",
    offline_cache=True,
    paper_ref=rep1["paper_ref"],
    paper_sha256=rep1["paper_sha256"],
    data_ref=rep1["data_ref"],
    data_sha256=rep1["data_sha256"],
    folder=rep1["folder"],
    run_folder=rep1["run_folder"],
    record=rec_pearson_real,
)

# 3. Corrupted historical Pearson negative case (stale PCA 88.156797 + empty target + stale delta +0.006797)
rec_corrupt = copy.deepcopy(rep1["record"])
rec_corrupt["inputs_and_method"]["effective_method"] = "pearson"
rec_corrupt["inputs_and_method"]["metric_definition"] = "pearson_product_moment_r"
rec_corrupt["inputs_and_method"]["metric_description"] = "双变量 Pearson 线性相关系数 r"
rec_corrupt["paper_target"]["target_value"] = ""
rec_corrupt["paper_target"]["unit"] = ""
corrupt_pearson = storage.upsert_replication_run(
    run_id="rep_f2b_corrupt_pearson",
    project_id=pid,
    conversation_id=rep1["conversation_id"],
    assistant_message_id="m_corrupt",
    source_run_id="s_corrupt",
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
    record=rec_corrupt,
)

# 4. Seed 2 clearly-labeled sanitized offline replay research runs linked to rep1_id
_run_obj, blobs, hashes = replication_research._load_verified_evidence_blobs(pid, rep1_id)
for tag, title, st, outc, err_txt, add_ev in (
    ("r1_trunc", "脱敏回放 · F1 首轮输出截断（非实时调用）", "error", "", "模型输出已达到上限，本次回答不完整。", False),
    ("r2_blocked", "脱敏回放 · F1 二轮受控小模型复核受阻（非实时调用）", "partial", "blocked", "", True),
):
    conv = storage.create_conversation(
        project_id=pid, title=title, workspace_mode="auto_discovery", workflow_mode="auto_pilot",
        execution_style="loop", metadata={"source_replication_run_id": rep1_id, "grounded_evidence_hashes": hashes, "offline_replay": True, "controlled_small_model": add_ev},
    )
    cwd = Path(conv["cwd"])
    (cwd / "evidence").mkdir(parents=True, exist_ok=True)
    for fn, raw in blobs.items():
        (cwd / "evidence" / fn).write_bytes(raw)
    rdir = cwd / "runs" / tag
    rdir.mkdir(parents=True, exist_ok=True)
    ev_parts, ev_man = [], []
    if add_ev:
        for idx, (fn, tname, targs) in enumerate(replication_research.CONTROLLED_TOOL_PLAN, 1):
            fp = cwd / "evidence" / fn
            fst = fp.stat()
            stamp = {"path": f"evidence/{fn}", "bytes": fst.st_size, "modified_ns": fst.st_mtime_ns}
            ev_parts.append({"id": f"p_tool_{idx}", "type": "tool", "name": tname, "stage": "prepare_1_", "status": "done", "evidence_id": f"E{idx}", "round": 1, "input": targs, "output": f"read {fn}", "file": stamp})
            ev_man.append({"id": f"E{idx}", "round": 1, "tool": tname, "stage": "prepare_1_", "input": targs, "output": f"read {fn}", "file": stamp})
    revs = [{
        "round": 1, "verdict": "BLOCKED", "evidence": ["E1"], "note": "VERDICT: BLOCKED",
        "checks": [
            {"item": replication_research.DEFAULT_CHECKLIST[0], "verdict": "REVISE", "evidence": ["E1"]},
            {"item": replication_research.DEFAULT_CHECKLIST[1], "verdict": "BLOCKED", "evidence": ["E1"]},
            {"item": replication_research.DEFAULT_CHECKLIST[2], "verdict": "BLOCKED", "evidence": ["E1"]},
            {"item": replication_research.DEFAULT_CHECKLIST[3], "verdict": "BLOCKED", "evidence": ["E1"]},
        ],
    }] if add_ev else []
    tel = [
        {"seq": 1, "round": 1, "phase": "plan", "role": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 1.0, "t_end": 11.8, "duration_s": 10.8, "prompt_tokens": 674, "completion_tokens": 139, "finish_reason": "stop", "status": "ok"},
        {"seq": 2, "round": 1, "phase": "work", "role": "Worker:B", "task_id": "B", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 12.2, "t_end": 29.011, "duration_s": 16.811, "prompt_tokens": 604, "completion_tokens": 117, "finish_reason": "stop", "status": "ok"},
        {"seq": 3, "round": 1, "phase": "work", "role": "Worker:A", "task_id": "A", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 12.0, "t_end": 29.686, "duration_s": 17.686, "prompt_tokens": 606, "completion_tokens": 143, "finish_reason": "stop", "status": "ok"},
        {"seq": 4, "round": 1, "phase": "review", "role": "Reviewer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 30.0, "t_end": 47.926, "duration_s": 17.926, "prompt_tokens": 1091, "completion_tokens": 236, "finish_reason": "stop" if add_ev else "length", "status": "ok" if add_ev else "truncated"},
    ]
    prog = {
        "type": "research_progress", "id": "research_progress", "mode": "discovery", "run_id": tag,
        "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "status": st, "phase": "done" if add_ev else "review",
        "round": 1, "max_rounds": 2, "calls": 5, "max_calls": 12, "elapsed": 67.6 if add_ev else 175.0,
        "updated": time.time(), "outcome": outc, "activity": "缺少必要材料或授权" if add_ev else "执行异常",
        "folder": f"runs/{tag}", "last_error": err_txt, "reviews": revs, "source_replication_run_id": rep1_id,
        "call_telemetry": tel,
    }
    (rdir / "manifest.json").write_text(json.dumps({
        **prog, "error": err_txt, "evidence": ev_man,
        "stages": [{"id": "s1", "agent": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "制定方案", "round": 1, "seconds": 10.9, "status": "done"}],
        "tasks": [{"round": 1, "task_id": "A", "name": "原文边界员", "depends_on": [], "status": "done", "seconds": 17.8},
                  {"round": 1, "task_id": "B", "name": "数值核查员", "depends_on": [], "status": "done", "seconds": 17.1}],
        "http_concurrency": discovery.summarize_http_concurrency(tel),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    parts = [*ev_parts, prog] + ([{"id": "err_1", "type": "text", "text": err_txt, "error": True}] if err_txt else [])
    storage.add_message(conv["id"], "assistant", err_txt or "受阻交付", parts=parts, metadata={"status": st, "error": err_txt})

print(json.dumps({
    "pca_shift_id": pca_shift["id"],
    "real_pearson_id": real_pearson["id"],
    "real_pearson_r": p_prim["value"],
    "corrupt_pearson_id": corrupt_pearson["id"],
}))
"""


def main() -> None:
    assert BACKEND_PYTHON.is_file()
    assert (REPO_ROOT / "frontend" / "dist" / "index.html").is_file()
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
    env["F2B_PORT"] = str(port)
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
        code, pa = _http_req(f"{base_url}/api/projects", method="POST", payload={"name": "F2b 单位布局验收项目"})
        assert code == 200
        pid = pa["project"]["id"]

        c1, r1 = _http_req(
            f"{base_url}/api/projects/{pid}/replications/run",
            method="POST",
            payload={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
            timeout=90.0,
        )
        assert c1 == 200
        rep1_id = r1["run"]["id"]

        seed_env = {
            **env,
            "F2B_PID": pid,
            "F2B_REP1_ID": rep1_id,
            "F2B_CSV": str(REPO_ROOT / "runtime" / "round6-source" / "penguins.csv"),
        }
        seed_out = subprocess.run(
            [str(BACKEND_PYTHON), "-c", SEED_F2B_SCRIPT],
            cwd=str(BACKEND_DIR),
            env=seed_env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip().splitlines()[-1]
        seeded = json.loads(seed_out)

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_exe, headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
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

            page.get_by_role("button", name="项目总控").first.click()
            page.get_by_label("选择科研项目").select_option(pid)
            page.get_by_role("button", name="文献复算").first.click()
            studio = page.get_by_test_id("replication-studio")
            studio.wait_for(state="visible", timeout=15000)

            # 1. Verify corrupted historical Pearson negative case in Detail (blocks 88.156797 & shows alert)
            studio.get_by_text(seeded["corrupt_pearson_id"]).first.click()
            studio.get_by_test_id("detail-value-integrity-alert").wait_for(state="visible", timeout=10000)
            detail_txt = studio.get_by_test_id("replication-run-detail").inner_text()
            assert "88.156797" not in detail_txt, "Corrupted Pearson value leaked in Detail!"
            assert "0.006797" not in detail_txt, "Stale delta leaked in Detail!"

            # 2. Switch to valid PCA run -> verify sticky detail + clickable [E1] + Escape focus return!
            studio.get_by_text(rep1_id).first.click()
            linked = studio.get_by_test_id("linked-research-panel")
            linked.wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(150)
            page.screenshot(path=str(OUT_DIR / "03-wide-f2b-detail-sticky-light.png"), full_page=False)

            cite_btn = linked.get_by_test_id("review-cite-1-E1").first
            cite_btn.click()
            dialog = page.get_by_test_id("evidence-inspector-dialog")
            dialog.wait_for(state="visible", timeout=10000)
            assert dialog.get_by_test_id("evidence-verification-status").get_attribute("data-status") == "verified"
            page.keyboard.press("Escape")
            dialog.wait_for(state="hidden", timeout=5000)
            page.wait_for_timeout(80)
            focused_id = page.evaluate("document.activeElement?.getAttribute('data-testid') || ''")
            assert focused_id == "review-cite-1-E1", f"Focus not restored: {focused_id}"

            # 3. Switch to 同项目对比 -> verify FULL-WIDTH layout (no dead left void!)
            studio.get_by_role("tab", name="同项目对比").click()
            full_main = studio.get_by_test_id("compare-full-width-main")
            full_main.wait_for(state="visible", timeout=10000)
            compare_width = full_main.bounding_box()["width"]
            assert compare_width > 1000, f"Compare view should span full width (>1000px), got {compare_width}"

            cmp_view = studio.get_by_test_id("replication-compare-view")
            sel_a = cmp_view.get_by_label("对比运行 A")
            sel_b = cmp_view.get_by_label("对比运行 B")

            # 3A. Corrupted historical Pearson negative case in Compare -> shows '数值异常（已拦截）', hides stale delta
            def _select_pair(a_id: str, b_id: str) -> None:
                cur_a, cur_b = sel_a.input_value(), sel_b.input_value()
                if cur_a == a_id and cur_b == b_id:
                    return
                # Avoid temporary A==B collision when swapping back from a previous swap
                if cur_b == a_id:
                    sel_b.select_option(b_id)
                    with page.expect_response(lambda r: "/replications/compare" in r.url and r.request.method == "POST", timeout=15000):
                        sel_a.select_option(a_id)
                else:
                    if cur_a != a_id:
                        sel_a.select_option(a_id)
                    if sel_b.input_value() != b_id:
                        with page.expect_response(lambda r: "/replications/compare" in r.url and r.request.method == "POST", timeout=15000):
                            sel_b.select_option(b_id)
                page.wait_for_timeout(150)

            _select_pair(rep1_id, seeded["corrupt_pearson_id"])
            cmp_view.get_by_test_id("incomparable-notice").wait_for(state="visible", timeout=10000)
            p_corrupt_txt = cmp_view.get_by_test_id("compare-primary-b").inner_text().strip()
            assert "数值异常（已拦截）" in p_corrupt_txt, f"Unexpected corrupt primary display: {p_corrupt_txt!r}"
            assert cmp_view.get_by_test_id("compare-target-b").inner_text().strip() == "未登记"
            assert cmp_view.get_by_test_id("compare-target-delta-b").inner_text().strip() == "—"

            # 3B. Comparable PCA vs shifted PCA -> verifies '百分点' unit + direction swap A <-> B!
            _select_pair(rep1_id, seeded["pca_shift_id"])
            cmp_view.get_by_test_id("comparable-summary").wait_for(state="visible", timeout=10000)
            diff_before = cmp_view.get_by_test_id("compare-primary-diff").inner_text().strip()
            assert "百分点" in diff_before and diff_before.startswith("-"), f"Expected negative 百分点 diff, got {diff_before}"
            page.wait_for_timeout(150)
            page.screenshot(path=str(OUT_DIR / "02-wide-f2b-compare-pp-light.png"), full_page=False)

            with page.expect_response(lambda r: "/replications/compare" in r.url and r.request.method == "POST", timeout=15000):
                cmp_view.get_by_test_id("swap-compare-btn").click()
            page.wait_for_timeout(150)
            diff_after = cmp_view.get_by_test_id("compare-primary-diff").inner_text().strip()
            assert "百分点" in diff_after and diff_after.startswith("+"), f"Expected positive 百分点 diff after swap, got {diff_after}"

            # 3C. Real Valid PCA vs Real Valid Pearson (Dark Mode, Full-Width!)
            _select_pair(rep1_id, seeded["real_pearson_id"])
            cmp_view.get_by_test_id("incomparable-notice").wait_for(state="visible", timeout=10000)
            p_b_txt = cmp_view.get_by_test_id("compare-primary-b").inner_text().strip()
            assert p_b_txt.startswith("-0.235") and "%" not in p_b_txt, f"Unexpected valid Pearson display: {p_b_txt}"
            assert cmp_view.get_by_test_id("compare-target-b").inner_text().strip() == "未登记"
            assert cmp_view.get_by_test_id("compare-target-delta-b").inner_text().strip() == "—"
            assert cmp_view.get_by_test_id("compare-primary-diff").count() == 0

            page.get_by_title("切换到深色模式").first.click()
            page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=5000)
            dark_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
            assert dark_bg != "rgb(255, 255, 255)"
            page.wait_for_timeout(200)
            page.screenshot(path=str(OUT_DIR / "01-wide-f2b-compare-pca-vs-pearson-dark.png"), full_page=False)

            # 4. Narrow 390px single-column check on Compare (Light mode)
            page.get_by_title("切换到浅色模式").first.click()
            page.wait_for_function("() => !document.documentElement.classList.contains('dark')", timeout=5000)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(250)
            overflow = page.evaluate("""() => ({
                docScroll: document.documentElement.scrollWidth,
                inner: window.innerWidth,
                scrollW: document.querySelector('[data-testid="replication-scroll"]')?.scrollWidth || 0,
                scrollClient: document.querySelector('[data-testid="replication-scroll"]')?.clientWidth || 0
            })""")
            assert overflow["docScroll"] <= overflow["inner"], f"Narrow 390px horizontal overflow: {overflow}"
            page.screenshot(path=str(OUT_DIR / "04-narrow-f2b-compare-light.png"), full_page=False)

            browser.close()

        assert not console_errors, console_errors
        assert not page_errors, page_errors
        assert not http_errors, http_errors

        out = {
            "ok": True,
            "offline": True,
            "real_model_calls": 0,
            "browser": Path(browser_exe).name,
            "compare_full_width_px": round(compare_width, 1),
            "dark_bg": dark_bg,
            "narrow_overflow": overflow,
            "pca_diff_before_swap": diff_before,
            "pca_diff_after_swap": diff_after,
            "real_pearson_display": p_b_txt,
            "corrupt_pearson_blocked": True,
            "focus_returned_to": focused_id,
            "console_errors": len(console_errors),
            "page_errors": len(page_errors),
            "http_errors": len(http_errors),
            "screenshots": [
                "runtime/release-f2b/01-wide-f2b-compare-pca-vs-pearson-dark.png",
                "runtime/release-f2b/02-wide-f2b-compare-pp-light.png",
                "runtime/release-f2b/03-wide-f2b-detail-sticky-light.png",
                "runtime/release-f2b/04-narrow-f2b-compare-light.png",
            ],
        }
        (OUT_DIR / "f2b_smoke_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(out, ensure_ascii=False))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
