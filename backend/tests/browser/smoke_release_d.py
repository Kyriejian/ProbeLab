"""Repeatable local Playwright browser smoke test for Release Roadmap Batch D
(Literature Replication Traceability, Real Offline Recalculation, Run Comparison
& Self-Contained Offline Audit Pack Verification).

Uses:
- Read-only verified public fixed sample in runtime/round6-source/ (SHA-256 verified)
- Isolated temporary PROBELAB_DATA_DIR (zero daily user data touched)
- Ephemeral local port on 127.0.0.1
- ZERO network calls, ZERO external LLM/CLI calls (fulltext.download explicitly forbidden!)
- Real deterministic Python/NumPy computation (NO canned or faked outputs!)
- System Python Playwright driving locally installed Microsoft Edge or Google Chrome
- Saves wide (light/dark), narrow screenshots, and a concise real numeric report to runtime/release-d/
"""
from __future__ import annotations

import hashlib
import io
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
OUT_DIR = REPO_ROOT / "runtime" / "release-d"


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
import asyncio, io, json, os, sys
from pathlib import Path
import uvicorn
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

sys.path.insert(0, os.getcwd())
from app import config, storage
from app.agents import doi_review, fulltext, runtime as agent_runtime
from app.main import app
from app.sse.bus import event_bus

# Strictly forbid any network download or model participation in Batch D offline smoke
async def _forbid_download(*args, **kwargs):
    raise RuntimeError("Network download is strictly forbidden in Batch D offline verification")

fulltext.download = _forbid_download
doi_review.available = lambda: False

storage.init_db()
cfg = config.load_config()
cfg.appearance.splash_enabled = False
cfg.theme = "light"
cfg.chat.api_key = ""
cfg.chat.base_url = "https://api.openai.com/v1"
config.save_config(cfg)

proj_a = storage.create_project("Horst 2022 离线复算项目", description="验证固定公开缓存双路复算、运行对照与核查包导出")
proj_b = storage.create_project("对照空项目 B", description="验证切换项目不残留上一项目复算记录")

# Seed ONE real custom Pearson run inside Project A so incomparable comparison (PCA vs Pearson) is also exercised live!
def _synthetic_pearson_pdf() -> bytes:
    pdf = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page = pdf.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 12 700 Td (Linear association benchmark: Pearson r = -1.00 across four paired observations.) Tj ET")
    page[NameObject("/Contents")] = pdf._add_object(stream)
    buf = io.BytesIO()
    pdf.write(buf)
    return buf.getvalue()

async def _seed_custom_pearson():
    conv = storage.create_conversation(
        project_id=proj_a["id"],
        title="自定义对照 · Pearson r = -1.00",
        workspace_mode="focused",
        workflow_mode="auto_pilot",
    )
    cwd = Path(conv["cwd"])
    (cwd / "benchmark_pearson.pdf").write_bytes(_synthetic_pearson_pdf())
    (cwd / "paired_obs.csv").write_bytes(b"x,y\n1,4\n2,3\n3,2\n4,1\n")
    await agent_runtime.execute_conversation_turn(
        conversation_id=conv["id"],
        user_text="自定义 Pearson 基准复算",
        attachments=["benchmark_pearson.pdf", "paired_obs.csv"],
        mode_params={
            "replication": {
                "method": "pearson",
                "paper": "benchmark_pearson.pdf",
                "data": "paired_obs.csv",
                "columns": ["x", "y"],
                "query": "Linear association benchmark",
                "target": "-1.00",
                "page": 1,
                "ocr": "off",
            }
        },
    )
    active = event_bus.get_run(conv["id"])
    if active and active.task:
        await active.task

asyncio.run(_seed_custom_pearson())

seed_file = Path(os.environ["BATCH_D_SEED_OUT"])
seed_file.write_text(
    json.dumps({"pid_a": proj_a["id"], "pid_b": proj_b["id"]}),
    encoding="utf-8",
)

port = int(os.environ["BATCH_D_PORT"])
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
"""


def _write_numeric_report(out_path: Path, run1: dict, run2: dict, pack_files: list[str], replay_out: dict) -> None:
    rec = run1["record"]
    tgt = rec["paper_target"]
    inp = rec["inputs_and_method"]
    prim = rec["primary_calculation"]
    chk = rec["independent_check"]
    comp = rec["comparison_summary"]
    extra = rec["extra_analyses"]
    env = rec["environment"]
    r2_prim = run2["record"]["primary_calculation"]["value"]
    diff_runs = abs(float(prim["value"]) - float(r2_prim))

    gc = extra["grouped_correlations"]
    sens = extra["sensitivity_all_complete"]
    lines = [
        "# ProbeLab 批次 D 真实离线复算数值报告",
        "",
        "- **固定样本**：Horst et al. (2022, *The R Journal*, `10.32614/RJ-2022-020`) 与 `palmerpenguins`（只读来源 `runtime/round6-source`）",
        f"- **输入校验**：PDF SHA-256 `{tgt['paper_sha256']}`（{tgt['pages_total']} 页，{tgt['characters_extracted']} 字符）；CSV SHA-256 `{inp['data_sha256']}`",
        f"- **原文定位**：缺失值统计（`19, out of 2,752`）位于 **PDF 第 {tgt['named_anchors'].get('missing')} 页**；分组相关与 PCA `88.15%` 位于 **PDF 第 {tgt['named_anchors'].get('variance')} 页**（纯文本确定性定位，模型参与：`{rec['run_meta']['model_participation']}`）。",
        f"- **样本量**：总行数 `{inp['input_summary']['rows_total']}`，4 测量列完整有效样本 **`n = {inp['input_summary']['used_rows']}`**，缺失单元格 `{inp['input_summary']['missing_cells']}/{inp['input_summary']['cells_total']}`；全列完整敏感性样本 **`n = {sens['n']}`**。",
        "",
        "## 核心数值对照（两次独立离线运行）",
        "",
        "| 指标项 | 论文宣称 | 主算 Path A (SVD) | 独立核对 Path B (eigvalsh) | 未舍入差值 | 备注 |",
        "|---|---:|---:|---:|---:|---|",
        f"| PC1 + PC2 累计解释率 | {tgt['target_value']}% | {prim['value']:.8f}% | {chk['value']:.8f}% | {comp['delta_unrounded']:+.8f} pp | 直接舍入 {prim['rounded_direct']}%；分项舍入 {prim['rounded_by_parts']}%；两路差 {chk['method_difference']:.2e} |",
        f"| PC1 / PC2 分量 | — | {prim['components'][0]:.6f}% / {prim['components'][1]:.6f}% | {chk['components'][0]:.6f}% / {chk['components'][1]:.6f}% | — | 68.84% + 19.31% = 88.15% |",
        f"| 两次离线复算一致性 | — | Run1 `{run1['id']}` | Run2 `{run2['id']}` | {diff_runs:.2e} | 独立临时工作区双次实算完全一致 |",
        f"| 核查包离线脚本重跑 | — | {replay_out['primary']['value']:.8f}% | {replay_out['check']['value']:.8f}% | {abs(replay_out['primary']['value'] - prim['value']):.2e} | 解压 ZIP 后直接运行 `reproduce.py` 实测 |",
        "",
        "## 额外分析（独立于论文主目标）",
        "",
        f"- **分组 Pearson 相关（bill_length_mm vs bill_depth_mm）**：总体（n={inp['input_summary']['used_rows']}）`{gc['overall_r']:+.5f}`；"
        + "，".join(f"{g['name']}（n={g['n']}）`{g['value']:+.5f}`" for g in gc["groups"])
        + "（方向反转确认，不作因果推断）。",
        f"- **全列完整行敏感性检验**：`n = {sens['n']}`，PC1+PC2 = `{sens['value']:.6f}%`（相对主算 `{sens['delta_from_primary']:+.6f}` pp）。",
        "",
        "## 离线核查包与环境",
        "",
        f"- **浏览器实际下载核查包文件数**：{len(pack_files)} 项（`{', '.join(sorted(pack_files))}`），已排除原始 PDF/CSV、全文转储、完整会话、密钥与绝对路径。",
        f"- **核查结论**：`{rec['run_meta']['verdict_status']}`（{rec['run_meta']['verdict_label']}）——明确披露 0.01 个百分点舍入差异与未运行作者原脚本等剩余缺口。",
        f"- **运行环境**：Python `{env['python_version']}` · NumPy `{env['numpy_version']}` · pypdf `{env['pypdf_version']}` · `{env['platform_system']}`。",
    ]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    if not BACKEND_PYTHON.is_file():
        raise RuntimeError(f"Backend virtualenv Python not found: {BACKEND_PYTHON}")
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("frontend/dist/index.html missing; run `npm run build` in frontend/ first.")

    browser_exe = _find_browser_executable()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="probelab-release-d-") as temp_dir:
        seed_out = Path(temp_dir) / "seed.json"
        env = os.environ.copy()
        env["PROBELAB_DATA_DIR"] = temp_dir
        env["BATCH_D_SEED_OUT"] = str(seed_out)
        env["BATCH_D_PORT"] = str(port)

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
                context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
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

                # 1. Select Project A -> Open 文献复算 (ReplicationStudio)
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=15000)
                proj_select.select_option(pid_a)

                page.get_by_role("button", name="文献复算").first.click()
                studio = page.get_by_test_id("replication-studio")
                studio.wait_for(state="visible", timeout=15000)
                studio.get_by_test_id("offline-cache-badge").get_by_text("离线样本已验 SHA-256").wait_for(
                    state="visible", timeout=10000
                )

                # 2. Click "离线运行已验证案例" (Real offline recalculation #1!)
                studio.get_by_test_id("run-offline-case-btn").click()
                detail = studio.get_by_test_id("replication-run-detail")
                detail.get_by_text("复算一致 · 存在舍入差异").wait_for(state="visible", timeout=30000)
                detail.get_by_text("88.156797%").first.wait_for(state="visible", timeout=5000)
                detail.get_by_text("PDF 第 5 页").first.wait_for(state="visible", timeout=5000)
                detail.get_by_text("3. 额外分析（独立于论文主目标）").wait_for(state="visible", timeout=5000)

                # Assert discrepancy badge is AMBER (not green!)
                badge_cls = detail.get_by_test_id("detail-verdict-badge").get_attribute("class") or ""
                assert "text-amber-300" in badge_cls and "text-emerald-300" not in badge_cls, badge_cls

                # Screenshot #1: Wide Light Detail showing Target / Path A / Path B / Amber Discrepancy / Extra Analyses
                page.wait_for_timeout(200)
                shot_1 = OUT_DIR / "01-wide-detail-discrepancy-light.png"
                page.screenshot(path=str(shot_1), full_page=False)

                # 3. Click "下载离线核查包 (.zip)" and verify actual downloaded zip & replay reproduce.py!
                with page.expect_download(timeout=15000) as dl_info:
                    detail.get_by_test_id("download-audit-pack-btn").click()
                download = dl_info.value
                assert download.suggested_filename.endswith(".zip")
                zip_path = Path(temp_dir) / download.suggested_filename
                download.save_as(str(zip_path))

                with zipfile.ZipFile(zip_path) as zf:
                    pack_names = set(zf.namelist())
                    for req_f in (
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
                    ):
                        assert req_f in pack_names, f"Missing {req_f} in downloaded audit pack"
                    for forbidden in ("paper.pdf", "data.csv", "penguins.csv", "pages.json", "fulltext.md", "messages.json"):
                        assert forbidden not in pack_names, f"Forbidden file leaked into downloaded zip: {forbidden}"

                    checksums = json.loads(zf.read("checksums.json").decode("utf-8"))
                    for fn, exp_sha in checksums["files"].items():
                        assert hashlib.sha256(zf.read(fn)).hexdigest() == exp_sha, f"Bad SHA-256 for {fn}"
                    for fn in pack_names:
                        if fn.endswith((".json", ".md", ".csv", ".sha256", ".svg", ".py")):
                            content_txt = zf.read(fn).decode("utf-8", errors="ignore")
                            assert temp_dir not in content_txt, f"Temp path leaked in {fn}"
                            assert str(ROUND6_SOURCE) not in content_txt, f"Host cache path leaked in {fn}"

                    # Actually replay exported reproduce.py offline against read-only round6-source/penguins.csv!
                    replay_dir = Path(temp_dir) / "edge_zip_replay"
                    replay_dir.mkdir()
                    (replay_dir / "reproduce.py").write_bytes(zf.read("reproduce.py"))
                    (replay_dir / "experiment.json").write_bytes(zf.read("experiment.json"))
                    zip_results = json.loads(zf.read("results.json").decode("utf-8"))

                replay_proc = subprocess.run(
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
                assert replay_proc.returncode == 0, replay_proc.stderr
                replay_out = json.loads(replay_proc.stdout)
                assert abs(replay_out["primary"]["value"] - zip_results["primary"]["value"]) < 1e-12

                # 4. Run offline verified sample a SECOND time (Real recalculation #2!)
                studio.get_by_test_id("run-offline-case-btn").click()
                page.wait_for_function(
                    "() => {"
                    " const btn = document.querySelector('[data-testid=\"run-offline-case-btn\"]');"
                    " const cards = document.querySelectorAll('[data-testid=\"replication-run-card\"]').length;"
                    " return Boolean(btn && !btn.disabled && cards >= 3);"
                    "}",
                    timeout=30000,
                )

                # Fetch live runs via API for concise numeric report
                runs_data = _http_json(f"{base_url}/api/projects/{pid_a}/replications")["runs"]
                horst_runs = [r for r in runs_data if r.get("offline_cache")]
                pearson_runs = [r for r in runs_data if r.get("effective_method") == "pearson"]
                assert len(horst_runs) == 2 and len(pearson_runs) == 1, (
                    f"Unexpected runs: {[(r['id'], r['method'], r['effective_method'], r['status'], r['offline_cache'], r['legacy']) for r in runs_data]}"
                )
                run2, run1 = horst_runs[0], horst_runs[1]
                pearson_run = pearson_runs[0]

                # 5. Switch to "同项目对比" -> verify Run 2 vs Run 1 are comparable & identical!
                studio.get_by_role("tab", name="同项目对比").click()
                cmp_view = studio.get_by_test_id("replication-compare-view")
                cmp_view.get_by_test_id("comparable-summary").wait_for(state="visible", timeout=10000)
                cmp_view.get_by_text("两次独立复算数值完全一致").wait_for(state="visible", timeout=5000)

                # Screenshot #2: Wide Light Comparable Identical Runs
                page.wait_for_timeout(200)
                shot_2 = OUT_DIR / "02-wide-compare-identical-light.png"
                page.screenshot(path=str(shot_2), full_page=False)

                # 6. Select Custom Pearson run as Run B -> verify explicit INCOMPARABLE warning (method + SHA-256 diff)
                cmp_view.get_by_label("对比运行 B").select_option(pearson_run["id"])
                cmp_view.get_by_test_id("incomparable-notice").wait_for(state="visible", timeout=10000)
                incomp_txt = cmp_view.get_by_test_id("incomparable-notice").inner_text()
                assert "方法" in incomp_txt and ("数据版本" in incomp_txt or "SHA-256" in incomp_txt)

                # 7. Toggle REAL Dark Mode and capture Screenshot #3
                page.get_by_title("切换到深色模式").click()
                page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=5000)
                dark_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
                assert dark_bg != "rgb(255, 255, 255)", f"Dark mode background did not change: {dark_bg}"
                page.wait_for_timeout(250)
                shot_3 = OUT_DIR / "03-wide-incomparable-dark.png"
                page.screenshot(path=str(shot_3), full_page=False)

                # Switch back to Light mode
                page.get_by_title("切换到浅色模式").click()
                page.wait_for_function("() => !document.documentElement.classList.contains('dark')", timeout=5000)

                # 8. Open "自定义复算" modal -> check explicit offline cache control -> Escape closes cleanly
                studio.get_by_role("button", name="自定义复算").click()
                lab_dialog = page.get_by_role("dialog", name="全文与实验复现")
                lab_dialog.wait_for(state="visible", timeout=5000)
                lab_dialog.get_by_text("仅离线使用已验证本机缓存（不联网）").wait_for(state="visible", timeout=5000)
                page.keyboard.press("Escape")
                lab_dialog.wait_for(state="hidden", timeout=5000)

                # 9. Switch to Project B -> verify zero stale Project A leakage (empty state)
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=10000)
                proj_select.select_option(pid_b)
                page.get_by_role("button", name="文献复算").first.click()
                studio.get_by_test_id("replication-empty-history").wait_for(state="visible", timeout=10000)

                # Switch back to Project A and open Run 1 detail
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=10000)
                proj_select.select_option(pid_a)
                page.get_by_role("button", name="文献复算").first.click()
                studio.get_by_test_id("replication-run-detail").wait_for(state="visible", timeout=10000)
                studio.get_by_role("tab", name="详情与核查包").click()

                # 10. Narrow viewport (390x844): auto-collapse sidebar, zero horizontal overflow, zero header overlap!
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
                    " const scroll = document.querySelector('[data-testid=\"replication-scroll\"]');"
                    " const badge = document.querySelector('[data-testid=\"offline-cache-badge\"]');"
                    " const runBtn = document.querySelector('[data-testid=\"run-offline-case-btn\"]');"
                    " const br = badge ? badge.getBoundingClientRect() : null;"
                    " const rr = runBtn ? runBtn.getBoundingClientRect() : null;"
                    " const headerOverlap = Boolean(br && rr && !(br.right <= rr.left + 1 || rr.right <= br.left + 1 || br.bottom <= rr.top + 1 || rr.bottom <= br.top + 1));"
                    " return {"
                    "  docScroll: document.documentElement.scrollWidth,"
                    "  inner: window.innerWidth,"
                    "  scrollW: scroll ? scroll.scrollWidth : 0,"
                    "  scrollClient: scroll ? scroll.clientWidth : 0,"
                    "  headerOverlap"
                    " };"
                    "}"
                )
                shot_4 = OUT_DIR / "04-narrow-replication-light.png"
                page.screenshot(path=str(shot_4), full_page=False)

                # Write concise verified numeric report to runtime/release-d/numeric-report.md
                report_path = OUT_DIR / "numeric-report.md"
                _write_numeric_report(report_path, run1, run2, sorted(pack_names), replay_out)

                fav_ico = page.request.get(f"{base_url}/favicon.ico")
                fav_svg = page.request.get(f"{base_url}/favicon.svg")
                assert fav_ico.status == 200
                assert fav_svg.status == 200
                assert not overflow["headerOverlap"], f"Narrow header overlap: {overflow}"
                assert overflow["docScroll"] <= overflow["inner"] + 2, f"Narrow viewport overflow: {overflow}"
                assert overflow["scrollW"] <= overflow["scrollClient"] + 2, f"Replication scroll overflow: {overflow}"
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
                        "downloaded_pack": download.suggested_filename,
                        "pack_file_count": len(pack_names),
                        "run1_id": run1["id"],
                        "run2_id": run2["id"],
                        "primary_value": run1["record"]["primary_calculation"]["value"],
                        "check_value": run1["record"]["independent_check"]["value"],
                        "favicon_ico_status": fav_ico.status,
                        "favicon_svg_status": fav_svg.status,
                        "numeric_report": "runtime/release-d/numeric-report.md",
                        "screenshots": [
                            "runtime/release-d/01-wide-detail-discrepancy-light.png",
                            "runtime/release-d/02-wide-compare-identical-light.png",
                            "runtime/release-d/03-wide-incomparable-dark.png",
                            "runtime/release-d/04-narrow-replication-light.png",
                        ],
                    },
                    ensure_ascii=False,
                )
            )
        except Exception:
            if page_errors or console_errors or failed_responses:
                sys.stderr.write(
                    f"\n[smoke-d debug] page_errors={page_errors!r}\n"
                    f"[smoke-d debug] console_errors={console_errors!r}\n"
                    f"[smoke-d debug] failed_responses={failed_responses!r}\n"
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
