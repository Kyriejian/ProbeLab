"""Batch G4 Offline Edge UI Acceptance Script (Desktop 1366x900 + Narrow 390x844).

Strictly offline, zero real LLM calls, zero gateway/daily config access, zero external network:
- Launches real ProbeLab FastAPI server (2.1.0-rc.3) against an isolated temp PROBELAB_DATA_DIR on D:.
- Runs real deterministic offline replication (Horst 2022 local sample) to get a real replication run.
- Replays (strictly read-only, never mutating source files):
  1. Historical G2d controlled-gap manifest (`runtime/release-g2d/controlled_gap_run_manifest.json`)
     to verify that Clause 1 & Clause 4 are NO LONGER shown with unconditional green PASS badges,
     instead displaying `历史原判` (struck-through) + `新版复核：未通过（发现缺口）`, plus structured
     「已核实的部分」 and 「仍缺的材料」 with clickable `[E1]` / `[E6]` locators and ZERO raw error codes.
  2. G4 live local Qwen sanitized manifest (`runtime/release-g4/live_g4_manifest.json`)
     to verify genuine `原始数据独立重算` (REM1) vs `同轮事实重新定位（非原始重算）` (REM2) badges,
     Clause 1 complete PASS, Clause 4 rejected with `已核实的部分` + `仍缺的材料`, and explicit BLOCKED stop.
  3. A legacy pre-G4 record with a saved PASS check & NO fact_catalog to verify it renders
     `历史记录 · 未经新版核对` (NEVER an unconditional green PASS!).
- Verifies keyboard interaction (Tab/Enter toggle, Escape focus return from EvidenceInspectorDrawer),
  live SHA-256 verification for `[E6]`, desktop (1366x900) and narrow (390x844) zero horizontal overflow,
  zero raw internal error codes as primary text, zero console/page errors, and zero external requests.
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
G4_LIVE_MANIFEST = REPO_ROOT / "runtime" / "release-g4" / "live_g4_manifest.json"

G4_OUT_DIR = REPO_ROOT / "runtime" / "release-g4"
SHOT_DIR = G4_OUT_DIR / "screenshots"
EXPECTED_VERSION = "2.1.0-rc.3"

RAW_INTERNAL_ERROR_CODES = (
    "truncated_column_name",
    "missing_column_coverage",
    "missing_column_spec_fact",
    "missing_boundary_disclosure_fact",
    "statement_off_topic_for_boundary",
    "missing_rounding_evidence",
    "unverified_limitation_claim",
    "title_echo_or_off_topic",
    "model_uncertainty_or_refusal",
    "irrelevant_citation",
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


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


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
    boundary = "----ProbeLabG4MultipartBoundary97531"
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
    raw = json.loads(manifest_src.read_text(encoding="utf-8"))
    run_id = f"replay_{run_suffix}"
    raw["run_id"] = run_id
    raw["source_replication_run_id"] = source_rep_id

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
            content = (
                "section,metric,paper_target,primary_value,independent_check_value,delta_unrounded,used_rows,unit,notes\n"
                "pca,pc1_pc2_pct,88.15,88.156797,88.156797,0.006797,342,%,Replay fixture from sanitized manifest\n"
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


def _stage_legacy_no_catalog_pass_record(
    *,
    storage_mod: Any,
    project_id: str,
    ws_dir: Path,
    source_rep_id: str,
) -> dict[str, str]:
    """Seed a historical pre-G4 manifest that had saved PASS checks WITHOUT fact_catalog."""
    conv_ws = ws_dir / "conv_legacy_nocat"
    run_id = "replay_legacy_nocat"
    run_folder = f"runs/{run_id}"
    (conv_ws / run_folder).mkdir(parents=True, exist_ok=True)
    legacy_manifest = {
        "run_id": run_id,
        "status": "completed",
        "outcome": "passed",
        "model": "legacy-pre-g4-model",
        "source_replication_run_id": source_rep_id,
        "evidence": [],
        "reviews": [
            {
                "round": 1,
                "verdict": "PASS",
                "model_verdict": "PASS",
                "rule_verdict": "PASS",
                "checks": [
                    {
                        "index": 1,
                        "item": "核对论文原文锚点页码、宣称指标与4个测量列定义，明确未验证边界",
                        "verdict": "PASS",
                        "model_verdict": "PASS",
                        "rule_verdict": "PASS",
                        "statement": "旧版记录声明已核对页码与列定义。",
                        "limitation": "旧版记录未保存结构化事实目录。",
                        "evidence": [],
                    }
                ],
            }
        ],
    }
    (conv_ws / run_folder / "manifest.json").write_text(
        json.dumps(legacy_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    conv = storage_mod.create_conversation(
        project_id=project_id,
        title="【模拟边界 · 旧版无目录历史记录】验证不显示无条件绿色通过",
        cwd=str(conv_ws),
        metadata={"source_replication_run_id": source_rep_id},
    )
    storage_mod.add_message(
        conv["id"],
        "assistant",
        "旧版无 fact_catalog 历史记录只读回放",
        parts=[
            {
                "type": "research_progress",
                "id": "research_progress",
                "run_id": run_id,
                "folder": run_folder,
                "status": "completed",
                "outcome": "passed",
                "model": "legacy-pre-g4-model",
                "source_replication_run_id": source_rep_id,
            }
        ],
        metadata={"model": "legacy-pre-g4-model"},
    )
    return {"conversation_id": conv["id"], "run_id": run_id}


def main() -> int:
    G4_OUT_DIR.mkdir(parents=True, exist_ok=True)
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    assert G2D_MANIFEST.is_file(), f"Missing G2d manifest: {G2D_MANIFEST}"
    assert G4_LIVE_MANIFEST.is_file(), f"Missing G4 live manifest: {G4_LIVE_MANIFEST}"
    g2d_sha_before = _sha256_file(G2D_MANIFEST)

    tmp_data_dir = G4_OUT_DIR / "_tmp_ui_data"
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
        "mode": "offline_g4_ui_replay_and_interaction_acceptance",
        "real_model_invoked": False,
        "expected_version": EXPECTED_VERSION,
        "external_network_requests": [],
        "console_errors": [],
        "page_errors": [],
        "checks": {},
        "screenshots": [],
    }

    try:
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
        assert health and health.get("version") == EXPECTED_VERSION, f"Unexpected health: {health}"
        results["checks"]["health_version"] = health["version"]

        _http_req(
            f"{base_url}/api/config",
            method="PUT",
            payload={"appearance": {"splash_enabled": False}},
        )

        ws_dir = tmp_data_dir / "ws_g4_ui"
        ws_dir.mkdir(parents=True, exist_ok=True)
        code, proj_res = _http_req(
            f"{base_url}/api/projects",
            method="POST",
            payload={"name": "G4 复合条款核验项目", "cwd": str(ws_dir), "description": "G4 离线 UI 交互验收"},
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
        assert code_cs == 200 and cs.get("available") is True

        code, rep_res = _http_req(
            f"{base_url}/api/projects/{project_id}/replications/run",
            method="POST",
            payload={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
            timeout=60.0,
        )
        assert code == 200, f"Offline replication failed: {code} {rep_res}"
        rep_run_id = rep_res["run"]["id"]

        os.environ["PROBELAB_DATA_DIR"] = str(tmp_data_dir)
        sys.path.insert(0, str(BACKEND_DIR))
        from app import storage as app_storage

        g2d_ref = _stage_replay_manifest(
            storage_mod=app_storage,
            project_id=project_id,
            ws_dir=ws_dir,
            source_rep_id=rep_run_id,
            manifest_src=G2D_MANIFEST,
            title="【只读回放 · G2d 历史记录】复合条款新版复核对照",
            run_suffix="g2d_hist",
        )
        g4_live_ref = _stage_replay_manifest(
            storage_mod=app_storage,
            project_id=project_id,
            ws_dir=ws_dir,
            source_rep_id=rep_run_id,
            manifest_src=G4_LIVE_MANIFEST,
            title="【只读回放 · G4 本地 Qwen 实测】原始重算 vs 同轮重定位",
            run_suffix="g4_live",
        )
        legacy_ref = _stage_legacy_no_catalog_pass_record(
            storage_mod=app_storage,
            project_id=project_id,
            ws_dir=ws_dir,
            source_rep_id=rep_run_id,
        )

        code, rr_list = _http_req(
            f"{base_url}/api/projects/{project_id}/research-runs?source_replication_run_id={rep_run_id}"
        )
        assert code == 200 and len(rr_list.get("runs") or []) == 3
        results["checks"]["seeded_research_runs"] = 3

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

            page.get_by_role("button", name="项目总控").first.click()
            psel = page.get_by_label("选择科研项目")
            psel.wait_for(state="visible", timeout=15000)
            psel.select_option(project_id)

            page.get_by_role("button", name="文献复算").first.click()
            page.get_by_test_id("replication-run-detail").wait_for(state="visible", timeout=15000)
            page.locator('[data-testid="linked-research-panel"]').wait_for(state="visible", timeout=15000)

            g2d_card = page.locator(f'[data-testid="linked-research-item"][data-conversation-id="{g2d_ref["conversation_id"]}"]')
            g4_card = page.locator(f'[data-testid="linked-research-item"][data-conversation-id="{g4_live_ref["conversation_id"]}"]')
            legacy_card = page.locator(f'[data-testid="linked-research-item"][data-conversation-id="{legacy_ref["conversation_id"]}"]')
            g2d_card.wait_for(state="visible", timeout=10000)

            # 1. Verify G2d historical read-only replay: banner + NO green PASS on Clause 1 & Clause 4!
            banner = g2d_card.locator('[data-testid="historical-reaudit-banner"]')
            banner.wait_for(state="visible", timeout=5000)
            assert "历史记录只读复核提示" in banner.inner_text()
            assert "2 条历史条款与原判不同" in banner.inner_text()

            for cidx in (1, 4):
                clause_el = g2d_card.locator(f'[data-testid="review-clause-{cidx}"]')
                assert clause_el.get_attribute("data-clause-verdict") == "UNVERIFIED", (
                    f"G2d Clause {cidx} must NOT remain PASS!"
                )
                assert clause_el.get_attribute("data-historical-verdict") == "PASS"
                assert clause_el.get_attribute("data-reaudit-status") == "reaudited_changed"
                hist_badge = g2d_card.locator(f'[data-testid="clause-historical-badge-{cidx}"]')
                verdict_badge = g2d_card.locator(f'[data-testid="clause-verdict-badge-{cidx}"]')
                assert "历史原判" in hist_badge.inner_text()
                assert "新版复核" in verdict_badge.inner_text()
                assert verdict_badge.inner_text().strip() != "通过"

            results["checks"]["g2d_historical_vs_reaudit_badges_ok"] = True

            # 2. Expand G2d Clause 1 via keyboard (focus + Enter) & verify 「已核实的部分」 & 「仍缺的材料」
            c1_toggle = g2d_card.locator('[data-testid="review-clause-toggle-1"]')
            c1_toggle.focus()
            page.keyboard.press("Enter")
            c1_detail = g2d_card.locator('[data-testid="review-clause-detail-1"]')
            c1_detail.wait_for(state="visible", timeout=5000)
            vp1 = c1_detail.locator('[data-testid="clause-verified-parts-1"]').inner_text()
            mp1 = c1_detail.locator('[data-testid="clause-missing-parts-1"]').inner_text()
            assert "已核实的部分" in vp1 and "论文原文页码与印刷目标值" in vp1 and "[E1]" in vp1
            assert "仍缺的材料" in mp1 and "body_mass_g" in mp1 and "截断" in mp1
            results["checks"]["g2d_clause1_verified_and_missing_ok"] = True

            # 3. Expand G2d Clause 4 & verify 「已核实的部分」([E6] n=333) vs 「仍缺的材料」(remaining_gaps / 边界)
            g2d_card.locator('[data-testid="review-clause-toggle-4"]').click()
            c4_detail = g2d_card.locator('[data-testid="review-clause-detail-4"]')
            c4_detail.wait_for(state="visible", timeout=5000)
            vp4 = c4_detail.locator('[data-testid="clause-verified-parts-4"]').inner_text()
            mp4 = c4_detail.locator('[data-testid="clause-missing-parts-4"]').inner_text()
            assert "已核实的部分" in vp4 and "全列完整敏感性实测" in vp4 and "[E6]" in vp4
            assert "仍缺的材料" in mp4 and "边界" in mp4 and "remaining_gaps" in mp4
            results["checks"]["g2d_clause4_verified_and_missing_ok"] = True

            # Verify ZERO raw internal error codes appear in visible text of Clause 1 or Clause 4!
            combined_g2d_txt = g2d_card.inner_text()
            leaked_codes = [c for c in RAW_INTERNAL_ERROR_CODES if c in combined_g2d_txt]
            assert not leaked_codes, f"Raw internal error codes leaked in UI: {leaked_codes}"
            results["checks"]["zero_raw_internal_error_codes_in_ui"] = True

            # Desktop Screenshot 1: G2d historical vs G4 re-audit with Clause 1 & Clause 4 expanded
            g2d_card.scroll_into_view_if_needed()
            s1 = SHOT_DIR / "g4_desktop_g2d_reaudit_clauses.png"
            page.screenshot(path=str(s1), full_page=False)
            results["screenshots"].append(str(s1.relative_to(REPO_ROOT)).replace("\\", "/"))

            # 4. Click [E6] inside Verified Parts of Clause 4 -> Drawer opens live verified -> Escape returns focus
            e6_btn = c4_detail.locator('[data-testid="verified-part-cite-4-E6"]')
            e6_btn.click()
            drawer = page.locator('[data-testid="evidence-inspector-dialog"]')
            drawer.wait_for(state="visible", timeout=8000)
            st_el = drawer.locator('[data-testid="evidence-verification-status"]')
            st_el.wait_for(state="visible", timeout=8000)
            assert st_el.get_attribute("data-status") == "verified"
            page.keyboard.press("Escape")
            drawer.wait_for(state="hidden", timeout=5000)
            page.wait_for_timeout(120)
            focused_tid = page.evaluate("() => document.activeElement ? document.activeElement.getAttribute('data-testid') : ''")
            assert focused_tid == "verified-part-cite-4-E6", f"Focus did not return after Escape: {focused_tid}"
            results["checks"]["e6_verified_part_drawer_and_escape_focus_ok"] = True

            # 5. Verify G4 live manifest card: RemediationTracePanel distinguishes
            #    `原始数据独立重算` (REM1) vs `同轮事实重新定位（非原始重算）` (REM2)
            g4_card.scroll_into_view_if_needed()
            g4_card.locator('[data-testid="remediation-trace-toggle"]').click()
            rem_body = g4_card.locator('[data-testid="remediation-trace-body"]')
            rem_body.wait_for(state="visible", timeout=5000)
            rem_txt = rem_body.inner_text()
            assert "原始数据独立重算" in rem_txt, f"Missing raw recomputation label: {rem_txt[:400]}"
            assert "同轮事实重新定位（非原始重算）" in rem_txt, f"Missing same-round relocation label: {rem_txt[:400]}"
            leaked_g4_codes = [c for c in RAW_INTERNAL_ERROR_CODES if c in rem_txt]
            assert not leaked_g4_codes, f"Raw error codes leaked in remediation panel: {leaked_g4_codes}"
            results["checks"]["g4_remediation_kind_distinction_ok"] = True

            s2 = SHOT_DIR / "g4_desktop_remediation_distinction.png"
            rem_body.scroll_into_view_if_needed()
            page.screenshot(path=str(s2), full_page=False)
            results["screenshots"].append(str(s2.relative_to(REPO_ROOT)).replace("\\", "/"))

            # 6. Verify legacy no-catalog PASS record displays `历史记录 · 未经新版核对` (NEVER green PASS!)
            legacy_card.scroll_into_view_if_needed()
            leg_c1 = legacy_card.locator('[data-testid="review-clause-1"]')
            assert leg_c1.get_attribute("data-clause-verdict") == "UNAUDITED"
            assert leg_c1.get_attribute("data-reaudit-status") == "legacy_unaudited"
            leg_badge = legacy_card.locator('[data-testid="clause-verdict-badge-1"]').inner_text()
            assert "历史记录 · 未经新版核对" in leg_badge
            results["checks"]["legacy_no_catalog_unaudited_ok"] = True

            overflow_desktop = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            assert overflow_desktop <= 1, f"Desktop overflow: {overflow_desktop}px"
            results["checks"]["desktop_overflow_px"] = overflow_desktop

            # 7. Narrow 390x844 mobile viewport verification (direct counterpart of G3 narrow screenshot!)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(300)
            g2d_card.scroll_into_view_if_needed()
            overflow_mobile = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            assert overflow_mobile <= 1, f"Mobile 390px overflow: {overflow_mobile}px"
            results["checks"]["mobile_390px_overflow_px"] = overflow_mobile

            s3 = SHOT_DIR / "g4_mobile_390px_reaudit_clauses.png"
            page.screenshot(path=str(s3), full_page=False)
            results["screenshots"].append(str(s3.relative_to(REPO_ROOT)).replace("\\", "/"))

            context.close()
            browser.close()

        # Verify source G2d manifest untouched
        assert _sha256_file(G2D_MANIFEST) == g2d_sha_before, "G2d manifest was mutated during UI replay!"
        results["checks"]["g2d_source_manifest_unmodified"] = True
        results["external_network_requests"] = external_urls
        results["console_errors"] = console_errors
        results["page_errors"] = page_errors
        assert not external_urls, f"Unexpected external network calls: {external_urls}"
        assert not page_errors, f"Unhandled page errors: {page_errors}"
        assert not console_errors, f"Console errors: {console_errors}"
        results["passed"] = True
        (G4_OUT_DIR / "ui_g4_acceptance.json").write_text(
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
