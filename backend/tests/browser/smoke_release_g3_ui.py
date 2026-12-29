"""Batch G3 Offline Edge UI Acceptance Script (Desktop 1366x900 + Narrow 390x844).

Strictly offline, zero real LLM calls, zero gateway/daily config access, zero external network:
- Launches real ProbeLab FastAPI server against an isolated temp PROBELAB_DATA_DIR on D:.
- Runs real deterministic offline replication (Horst 2022 local sample) to get a real replication run.
- Replays sanitized read-only G2d controlled-gap manifest (with [E6] remediated_diagnostics.json),
  sanitized read-only G2c natural manifest, and a legacy incomplete + prior-failure/XSS-safety record
  (explicitly labeled as read-only replays / synthetic edge-case fixtures; never modifies historical dirs).
- Verifies compact-by-default layout, first-glance pass/manual-review/researcher_todo summary,
  per-clause expansion (statement, raw model judgment, F# vs [E#], independent_numeric_check with
  scope disclaimer, rule gate verdict), clickable [E6] EvidenceInspectorDrawer live SHA-256 + Escape
  focus return, remediation trace (reused vs rerun, budget, stop reason, prior_failures recovery),
  context_guard estimated vs actual token separation, 390px zero horizontal overflow, and zero
  unexpected external network requests.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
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
VENV_PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
SAMPLE_SRC_DIR = REPO_ROOT / "runtime" / "round6-source"
G2D_MANIFEST = REPO_ROOT / "runtime" / "release-g2d" / "controlled_gap_run_manifest.json"
G2C_MANIFEST = REPO_ROOT / "runtime" / "release-g2c" / "natural_run_manifest.json"

G3_OUT_DIR = REPO_ROOT / "runtime" / "release-g3"
SHOT_DIR = G3_OUT_DIR / "screenshots"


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


def _http_req(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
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


def _multipart_upload(url: str, files: list[tuple[str, Path, str]]) -> dict[str, Any]:
    boundary = "----ProbeLabG3MultipartBoundary246810"
    parts: list[bytes] = []
    for field_name, file_path, ctype in files:
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{field_name}"; filename="{file_path.name}"\r\n'
                f"Content-Type: {ctype}\r\n\r\n"
            ).encode("utf-8")
            + file_path.read_bytes()
            + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _reconstruct_file_from_read_file_output(output_text: str) -> str:
    """Reconstruct plain text from `File: name (lines 1-N of N)\\n1: ...` read_file evidence output."""
    lines = output_text.splitlines()
    if lines and lines[0].startswith("File: "):
        lines = lines[1:]
    rebuilt = []
    for ln in lines:
        m = re.match(r"^\d+:\s?(.*)$", ln)
        rebuilt.append(m.group(1) if m else ln)
    return "\n".join(rebuilt)


def _stage_replay_manifest(
    *,
    storage_mod: Any,
    project_id: str,
    ws_dir: Path,
    source_rep_id: str,
    manifest_src: Path,
    title: str,
    run_suffix: str,
) -> dict[str, str]:
    """Read-only copy of a historical sanitized manifest into the isolated temp workspace + DB."""
    raw = json.loads(manifest_src.read_text(encoding="utf-8"))
    run_id = f"replay_{run_suffix}"
    raw["run_id"] = run_id
    raw["source_replication_run_id"] = source_rep_id

    # Stage evidence files inside this conversation's dedicated sub-workspace so SHA-256 verifies live!
    conv_ws = ws_dir / f"conv_{run_suffix}"
    conv_ws.mkdir(parents=True, exist_ok=True)
    ev_hashes: dict[str, str] = {}

    for ev in raw.get("evidence") or []:
        fmeta = ev.get("file") if isinstance(ev.get("file"), dict) else {}
        rel = str(fmeta.get("path") or "").replace("\\", "/")
        if not rel or not rel.startswith("evidence/"):
            continue
        out_path = conv_ws / rel
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_text = str(ev.get("output") or "")
        if rel.endswith(".csv"):
            # profile_table output is summary, create compact CSV matching the replay
            content = (
                "section,metric,paper_target,primary_value,independent_check_value,delta_unrounded,used_rows,unit,notes\n"
                "pca,pc1_pc2_pct,88.15,88.156797,88.156797,0.006797,342,%,Replay fixture from sanitized G2d manifest\n"
            )
        else:
            content = _reconstruct_file_from_read_file_output(out_text)
        raw_bytes = content.encode("utf-8")
        out_path.write_bytes(raw_bytes)
        st = out_path.stat()
        sha = hashlib.sha256(raw_bytes).hexdigest()
        fmeta["bytes"] = len(raw_bytes)
        fmeta["modified_ns"] = st.st_mtime_ns
        fmeta["sha256"] = sha
        ev["file"] = fmeta
        ev_hashes[Path(rel).name] = sha

    raw["grounded_evidence_hashes"] = ev_hashes
    run_folder = f"runs/{run_id}"
    (conv_ws / run_folder).mkdir(parents=True, exist_ok=True)
    (conv_ws / run_folder / "manifest.json").write_text(
        json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    conv = storage_mod.create_conversation(
        project_id=project_id,
        title=title,
        cwd=str(conv_ws),
        metadata={
            "source_replication_run_id": source_rep_id,
            "controlled_small_model": True,
            "grounded_evidence_hashes": ev_hashes,
        },
    )
    storage_mod.add_message(
        conv["id"],
        "assistant",
        f"只读脱敏回放：{title}",
        parts=[
            {
                "type": "research_progress",
                "id": "research_progress",
                "run_id": run_id,
                "folder": run_folder,
                "status": raw.get("status", "partial"),
                "outcome": raw.get("outcome", "needs_review"),
                "model": raw.get("model", ""),
                "source_replication_run_id": source_rep_id,
                "grounded_evidence_hashes": ev_hashes,
            }
        ],
        metadata={"model": raw.get("model", "")},
    )
    return {"conversation_id": conv["id"], "run_id": run_id}


def _stage_legacy_and_edge_case_record(
    *,
    storage_mod: Any,
    project_id: str,
    ws_dir: Path,
    source_rep_id: str,
) -> dict[str, str]:
    """Seed a legacy incomplete record (missing manifest/remediation/numeric check) + XSS-safe text check."""
    conv_ws = ws_dir / "conv_legacy_edge"
    conv_ws.mkdir(parents=True, exist_ok=True)
    conv = storage_mod.create_conversation(
        project_id=project_id,
        title="【模拟边界 · 旧版缺字段记录】<script>window.__xss_fired=1</script> 超长标题与中英混排 Legacy Fallback Test",
        cwd=str(conv_ws),
        metadata={"source_replication_run_id": source_rep_id},
    )
    storage_mod.add_message(
        conv["id"],
        "assistant",
        "旧版无 manifest 记录（零证据、无补证）",
        parts=[
            {
                "type": "research_progress",
                "id": "research_progress",
                "run_id": "legacy_g3_edge",
                "status": "completed",
                "outcome": "needs_review",
                "model": "legacy-model-v0",
                "source_replication_run_id": source_rep_id,
            },
            {
                "type": "parallel_task",
                "round": 1,
                "task_id": "A",
                "name": "历史首次失败后返工恢复示例 <img src=x onerror='window.__xss_fired=2'>",
                "depends_on": [],
                "status": "done",
                "reworked": True,
                "rework_reason": "补证后局部重跑恢复",
                "prior_failures": [
                    {"stage": "work_r1", "status": "error", "reason": "首次运行超时失败（历史记录）"}
                ],
            },
        ],
        metadata={"model": "legacy-model-v0"},
    )
    return {"conversation_id": conv["id"], "run_id": "legacy_g3_edge"}


def main() -> int:
    G3_OUT_DIR.mkdir(parents=True, exist_ok=True)
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    tmp_data_dir = G3_OUT_DIR / "_tmp_ui_data"
    if tmp_data_dir.exists():
        shutil.rmtree(tmp_data_dir, ignore_errors=True)
    tmp_data_dir.mkdir(parents=True, exist_ok=True)

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PROBELAB_DATA_DIR"] = str(tmp_data_dir)
    env["PYTHONPATH"] = str(BACKEND_DIR)
    env["PYTHONUTF8"] = "1"

    server_proc = subprocess.Popen(
        [
            str(VENV_PYTHON),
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

    results: dict[str, Any] = {
        "mode": "offline_ui_replay_and_edge_case_verification",
        "real_model_invoked": False,
        "external_network_requests": [],
        "console_errors": [],
        "page_errors": [],
        "checks": {},
        "screenshots": [],
    }

    try:
        # 1. Wait for server health
        deadline = time.time() + 30.0
        health = None
        while time.time() < deadline:
            if server_proc.poll() is not None:
                err = (server_proc.stderr.read() if server_proc.stderr else b"").decode("utf-8", errors="replace")
                raise RuntimeError(f"Uvicorn exited early: {err}")
            try:
                code, info = _http_req(f"{base_url}/api/health", timeout=3.0)
                if code == 200 and info.get("ok"):
                    health = info
                    break
            except Exception:
                pass
            time.sleep(0.25)
        assert health and health.get("version") == "2.1.0-rc.2", f"Unexpected health: {health}"
        results["checks"]["health_version"] = health["version"]

        # Disable splash screen cleanly via PUT /api/config
        _http_req(
            f"{base_url}/api/config",
            method="PUT",
            payload={"appearance": {"splash_enabled": False}},
        )

        # 2. Create project, import local verified public sample offline, and run real deterministic replication
        ws_dir = tmp_data_dir / "ws_g3_ui"
        ws_dir.mkdir(parents=True, exist_ok=True)
        code, proj_res = _http_req(
            f"{base_url}/api/projects",
            method="POST",
            payload={"name": "G3 证据核验项目", "cwd": str(ws_dir), "description": "G3 离线 UI 回放验收"},
        )
        assert code == 200, f"Create project failed: {code} {proj_res}"
        project_id = proj_res["project"]["id"]

        code_cs, cs = _http_req(f"{base_url}/api/replication/cache-status")
        if not (code_cs == 200 and cs.get("available")):
            _multipart_upload(
                f"{base_url}/api/replication/cache/import",
                [
                    ("paper_pdf", SAMPLE_SRC_DIR / "paper.pdf", "application/pdf"),
                    ("penguins_csv", SAMPLE_SRC_DIR / "penguins.csv", "text/csv"),
                ],
            )
            code_cs, cs = _http_req(f"{base_url}/api/replication/cache-status")
        assert code_cs == 200 and cs.get("available") is True, f"Sample cache not available: {cs}"

        code, rep_res = _http_req(
            f"{base_url}/api/projects/{project_id}/replications/run",
            method="POST",
            payload={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
            timeout=60.0,
        )
        assert code == 200, f"Offline replication failed: {code} {rep_res}"
        rep_run_id = rep_res["run"]["id"]
        results["checks"]["offline_replication_run_id"] = rep_run_id

        # 3. Seed read-only replays directly into the isolated temp SQLite DB via storage module
        os.environ["PROBELAB_DATA_DIR"] = str(tmp_data_dir)
        sys.path.insert(0, str(BACKEND_DIR))
        from app import storage as app_storage

        g2d_ref = _stage_replay_manifest(
            storage_mod=app_storage,
            project_id=project_id,
            ws_dir=ws_dir,
            source_rep_id=rep_run_id,
            manifest_src=G2D_MANIFEST,
            title="【只读回放 · G2d 受控补证组】Horst 2022 多角色证据核验",
            run_suffix="g2d_ctrl",
        )
        g2c_ref = _stage_replay_manifest(
            storage_mod=app_storage,
            project_id=project_id,
            ws_dir=ws_dir,
            source_rep_id=rep_run_id,
            manifest_src=G2C_MANIFEST,
            title="【只读回放 · G2c 自然对照组】Horst 2022 多角色证据核验",
            run_suffix="g2c_nat",
        )
        legacy_ref = _stage_legacy_and_edge_case_record(
            storage_mod=app_storage,
            project_id=project_id,
            ws_dir=ws_dir,
            source_rep_id=rep_run_id,
        )

        # Verify backend research-runs list returns all 3 records
        code, rr_list = _http_req(
            f"{base_url}/api/projects/{project_id}/research-runs?source_replication_run_id={rep_run_id}"
        )
        assert code == 200 and len(rr_list.get("runs") or []) == 3, f"Expected 3 research runs, got {rr_list}"
        results["checks"]["seeded_research_runs"] = 3

        # 4. Run real Microsoft Edge Playwright checks (Desktop 1366x900 + Narrow 390x844)
        exe_path = _find_browser_executable()
        external_urls: list[str] = []
        console_errors: list[str] = []
        page_errors: list[str] = []

        with sync_playwright() as p:
            browser = p.chromium.launch(
                executable_path=exe_path,
                headless=True,
                args=["--no-first-run", "--disable-gpu"],
            )
            context = browser.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN")
            page = context.new_page()

            def _guard_route(route):
                url = route.request.url
                if url.startswith(("http://127.0.0.1:", "http://localhost:", "data:", "blob:")):
                    route.continue_()
                else:
                    external_urls.append(url)
                    route.abort()

            page.route("**/*", _guard_route)
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(base_url, wait_until="networkidle", timeout=30000)

            # Switch to our project via 项目总控 -> 选择科研项目, then open 文献复算
            page.get_by_role("button", name="项目总控").first.click()
            psel = page.get_by_label("选择科研项目")
            psel.wait_for(state="visible", timeout=15000)
            psel.select_option(project_id)

            rep_nav = page.get_by_role("button", name="文献复算").first
            rep_nav.wait_for(state="visible", timeout=15000)
            rep_nav.click()

            # Wait for replication detail and linked research panel
            page.get_by_test_id("replication-run-detail").wait_for(state="visible", timeout=15000)
            page.locator('[data-testid="linked-research-panel"]').wait_for(state="visible", timeout=15000)
            g2d_card = page.locator(f'[data-testid="linked-research-item"][data-conversation-id="{g2d_ref["conversation_id"]}"]')
            g2d_card.wait_for(state="visible", timeout=10000)
            g2c_card = page.locator(f'[data-testid="linked-research-item"][data-conversation-id="{g2c_ref["conversation_id"]}"]')
            legacy_card = page.locator(f'[data-testid="linked-research-item"][data-conversation-id="{legacy_ref["conversation_id"]}"]')

            # Check compact-by-default: details collapsed, summary & researcher_todo visible immediately
            assert g2d_card.locator('[data-testid="review-outcome-summary"]').is_visible()
            assert "需人工复核" in g2d_card.locator('[data-testid="review-outcome-summary"]').inner_text()
            assert g2d_card.locator('[data-testid="researcher-todo-list"]').is_visible()
            assert g2d_card.locator('[data-testid="review-clause-detail-4"]').count() == 0
            assert g2d_card.locator('[data-testid="remediation-trace-body"]').count() == 0
            assert g2d_card.locator('[data-testid="context-guard-body"]').count() == 0
            results["checks"]["compact_by_default_ok"] = True

            # Verify no XSS executed from legacy card title/task text
            xss_val = page.evaluate("() => window.__xss_fired || 0")
            assert xss_val == 0, f"XSS triggered: {xss_val}"
            results["checks"]["xss_plain_text_safe"] = True

            # Verify desktop zero horizontal overflow
            overflow_desktop = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            assert overflow_desktop <= 1, f"Desktop horizontal overflow: {overflow_desktop}px"
            results["checks"]["desktop_overflow_px"] = overflow_desktop

            # Screenshot 1: Compact desktop overview
            g2d_card.scroll_into_view_if_needed()
            s1 = SHOT_DIR / "g3_desktop_compact_overview.png"
            page.screenshot(path=str(s1), full_page=False)
            results["screenshots"].append(str(s1.relative_to(REPO_ROOT)).replace("\\", "/"))

            # Expand Clause 4 (PASS with [E6], F26, consistent numeric check + boundary disclaimer)
            g2d_card.locator('[data-testid="review-clause-toggle-4"]').click()
            c4_detail = g2d_card.locator('[data-testid="review-clause-detail-4"]')
            c4_detail.wait_for(state="visible", timeout=5000)
            c4_txt = c4_detail.inner_text()
            assert "F26" in c4_txt and "[E6]" in c4_txt
            assert "88.086822" in c4_txt and "333" in c4_txt
            assert "不代表完整科研结论已获证实" in c4_txt or "不代表完整研究结论已通过" in c4_txt
            assert "未验证边界" in c4_txt

            # Expand Clause 2 (BLOCKED with numeric conflict & honored non-pass)
            g2d_card.locator('[data-testid="review-clause-toggle-2"]').click()
            c2_detail = g2d_card.locator('[data-testid="review-clause-detail-2"]')
            c2_detail.wait_for(state="visible", timeout=5000)
            c2_txt = c2_detail.inner_text()
            assert "冲突" in c2_txt and "保留模型非通过判定" in c2_txt
            results["checks"]["clause_expansion_numeric_and_rule_ok"] = True

            # Screenshot 2: Expanded clauses showing model opinion vs independent numeric check vs rule verdict
            c4_detail.scroll_into_view_if_needed()
            s2 = SHOT_DIR / "g3_desktop_clauses_expanded.png"
            page.screenshot(path=str(s2), full_page=False)
            results["screenshots"].append(str(s2.relative_to(REPO_ROOT)).replace("\\", "/"))

            # Click [E6] trigger inside Clause 4 -> verify EvidenceInspectorDrawer live SHA-256 verified + Escape focus return
            e6_btn = g2d_card.locator('[data-testid="review-cite-4-E6"]')
            e6_btn.click()
            drawer = page.locator('[data-testid="evidence-inspector-dialog"]')
            drawer.wait_for(state="visible", timeout=8000)
            status_el = drawer.locator('[data-testid="evidence-verification-status"]')
            status_el.wait_for(state="visible", timeout=8000)
            assert status_el.get_attribute("data-status") == "verified", f"E6 status: {status_el.get_attribute('data-status')}"
            drawer_txt = drawer.inner_text()
            assert "remediated_diagnostics.json" in drawer_txt
            assert "n=333" in drawer_txt and "88.086822" in drawer_txt
            assert "F26" in drawer_txt
            results["checks"]["e6_drawer_live_verified"] = True

            # Screenshot 3: [E6] Evidence Inspector Drawer
            s3 = SHOT_DIR / "g3_desktop_e6_drawer.png"
            page.screenshot(path=str(s3), full_page=False)
            results["screenshots"].append(str(s3.relative_to(REPO_ROOT)).replace("\\", "/"))

            # Press Escape -> drawer closes & focus returns to review-cite-4-E6
            page.keyboard.press("Escape")
            drawer.wait_for(state="hidden", timeout=5000)
            page.wait_for_timeout(120)
            focused_tid = page.evaluate("() => document.activeElement ? document.activeElement.getAttribute('data-testid') : ''")
            assert focused_tid == "review-cite-4-E6", f"Focus did not return to [E6] trigger: {focused_tid}"
            results["checks"]["escape_focus_return_ok"] = True

            # Expand Remediation Trace & Context Guard (estimated vs actual tokens)
            g2d_card.locator('[data-testid="remediation-trace-toggle"]').click()
            rem_body = g2d_card.locator('[data-testid="remediation-trace-body"]')
            rem_body.wait_for(state="visible", timeout=5000)
            rem_txt = rem_body.inner_text()
            assert "E6" in rem_txt and "直接复用分析角色：A" in rem_txt and "仅局部重跑受影响角色：B" in rem_txt
            assert "已调用 6 次 / 上限 8 次（剩余 2 次）" in rem_txt
            assert "受控只读范围内无新增独立证据" in rem_txt

            g2d_card.locator('[data-testid="context-guard-toggle"]').click()
            ctx_body = g2d_card.locator('[data-testid="context-guard-body"]')
            ctx_body.wait_for(state="visible", timeout=5000)
            ctx_txt = ctx_body.inner_text()
            assert "估算输入 1992" in ctx_txt
            assert "模型服务端返回实测 Token" in ctx_txt and "实测输入" in ctx_txt
            results["checks"]["remediation_and_context_guard_ok"] = True

            # Screenshot 4: Remediation trace + context guard expanded
            rem_body.scroll_into_view_if_needed()
            s4 = SHOT_DIR / "g3_desktop_remediation_context.png"
            page.screenshot(path=str(s4), full_page=False)
            results["screenshots"].append(str(s4.relative_to(REPO_ROOT)).replace("\\", "/"))

            # Verify G2c natural replay shows rule gate rejection (title_echo_or_off_topic)
            g2c_card.scroll_into_view_if_needed()
            g2c_card.locator('[data-testid="review-clause-toggle-1"]').click()
            g2c_c1_txt = g2c_card.locator('[data-testid="review-clause-detail-1"]').inner_text()
            assert "规则门控拦截" in g2c_c1_txt and "仅复述条款标题" in g2c_c1_txt
            results["checks"]["g2c_rule_rejection_visible"] = True

            # Verify Legacy incomplete record + prior_failures recovery distinction
            legacy_card.scroll_into_view_if_needed()
            assert legacy_card.locator('[data-testid="legacy-incomplete-badge"]').is_visible()
            legacy_card.locator('[data-testid="remediation-trace-toggle"]').click()
            legacy_rem_txt = legacy_card.locator('[data-testid="remediation-trace-body"]').inner_text()
            assert "历史首次失败 → 返工后已恢复" in legacy_rem_txt
            assert "不代表当前失败" in legacy_rem_txt
            results["checks"]["legacy_and_prior_failure_recovery_ok"] = True

            # Narrow mobile viewport (~390px) verification
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(300)
            g2d_card.scroll_into_view_if_needed()
            overflow_mobile = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            assert overflow_mobile <= 1, f"Mobile 390px horizontal overflow: {overflow_mobile}px"
            results["checks"]["mobile_390px_overflow_px"] = overflow_mobile

            s5 = SHOT_DIR / "g3_mobile_390px_review.png"
            page.screenshot(path=str(s5), full_page=False)
            results["screenshots"].append(str(s5.relative_to(REPO_ROOT)).replace("\\", "/"))

            # Open [E6] drawer on 390px mobile too
            g2d_card.locator('[data-testid="evidence-chip-E6"]').click()
            drawer.wait_for(state="visible", timeout=5000)
            overflow_mobile_drawer = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            assert overflow_mobile_drawer <= 1, f"Mobile 390px drawer overflow: {overflow_mobile_drawer}px"
            page.keyboard.press("Escape")
            drawer.wait_for(state="hidden", timeout=5000)
            results["checks"]["mobile_390px_drawer_ok"] = True

            context.close()
            browser.close()

        results["external_network_requests"] = external_urls
        results["console_errors"] = console_errors
        results["page_errors"] = page_errors
        assert not external_urls, f"Unexpected external network requests: {external_urls}"
        assert not page_errors, f"Unhandled page errors: {page_errors}"
        assert not console_errors, f"Console errors: {console_errors}"
        results["passed"] = True
        (G3_OUT_DIR / "ui_smoke_results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    finally:
        if server_proc.poll() is None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server_proc.kill()
                server_proc.wait(timeout=5)
        shutil.rmtree(tmp_data_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
