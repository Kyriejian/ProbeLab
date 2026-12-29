"""Batch F3 End-to-End Acceptance Verification for ProbeLab 2.1.0-rc.1 Windows Portable Package.

Strictly verifies the ACTUAL UNPACKED 2.1.0-rc.1 ProbeLab.exe (zero patches, sanitized PATH,
isolated D: PROBELAB_DATA_DIR, ephemeral loopback ports, zero external network, zero real models):
1. Archive integrity (SHA-256) + whitelist cleanliness audit (no configs/keys/DB/weights/llama-server)
   + verifies preserved E2 2.0.0 zip SHA-256 is untouched.
2. Unpack 2.1.0-rc.1 zip to a path with spaces & Chinese characters; check `ProbeLab.exe --version`,
   `/api/health` (`version == 2.1.0-rc.1`, `frozen == True`), and foreign port-conflict guard.
3. Simulated E2 2.0.0 -> 2.1.0-rc.1 upgrade migration + backup & clean rollback to E2 2.0.0
   using BOTH actual unpacked executables on isolated temp PROBELAB_DATA_DIR.
4. Full F1 + F2 + F2b + E2/E3 verification from unpacked 2.1.0-rc.1 via real Microsoft Edge +
   an ephemeral in-process 127.0.0.1 OpenAI-compatible mock server (explicitly NOT a real model):
   - Settings Center shows `ProbeLab v2.1.0-rc.1` and self-managed local OpenAI/llama.cpp guide.
   - Offline replication (Horst 2022 verified sample -> 88.156797%, n=342) + audit-pack zip download.
   - Before model config: disabled "发起多角色证据研究" shows clear inline reason & settings shortcut.
   - After configuring loopback mock: ACTUALLY CLICK "发起多角色证据研究" in Edge ->
     real HTTP parallel analysts (Barrier(2) concurrency >= 2), real [E1..E5] read-only tool
     evidence -> click [E1] Evidence Drawer (live SHA-256 `verified`) + Escape focus return +
     privacy-safe verification summary export.
   - Second grounded research run with BLOCKED review -> structured DiagnosisCard verification.
   - Comparable PCA (`百分点` + A <-> B swap) and incomparable real PCA vs real Pearson:
     verifies natural cause-based Chinese heading (no engineering jargon), NO fake diff,
     AND high-contrast Dark Mode red heading RGB luminance check!
   - E3 Multi-Agent parity: Plan Weave -> Export Board -> parallel dispatch (Barrier(2)) ->
     rework with feedback -> approve -> --isolated blind review (clean final evidence only) ->
     restart unpacked exe -> Mission Sprint signed contract -> incomplete review rejected (no KB)
     -> valid review approved (KB written, duplicate rejected HTTP 409).
   - 390px narrow screen check + 5 screenshots saved under runtime/release-f3/.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[3]
E2_ZIP = REPO_ROOT / "runtime" / "release-e2" / "candidate-v2.0.0" / "ProbeLab-Windows-x64.zip"
E2_EXPECTED_SHA = "7c8d491d5fc290a7259c9635511530dc9bae68b2767b75e8e21882632bff386f"

F3_DIR = REPO_ROOT / "runtime" / "release-f3"
F3_CANDIDATE_DIR = F3_DIR / "candidate-v2.1.0-rc.1"
F3_ZIP = F3_CANDIDATE_DIR / "ProbeLab-2.1.0-rc.1-Windows-x64.zip"
F3_SHA = F3_CANDIDATE_DIR / "ProbeLab-2.1.0-rc.1-Windows-x64.zip.sha256"

SAMPLE_SRC_DIR = REPO_ROOT / "runtime" / "round6-source"
EXPECTED_VERSION = "2.1.0-rc.1"
MOCK_MODEL = "mock-f3-loopback-v1"
DUMMY_API_KEY = "sk-f3-loopback-synthetic-only"

TASK_TAG_A = "F3_TASK_ALPHA_9101"
TASK_TAG_B = "F3_TASK_BETA_9102"
TASK_TAG_REVIEW = "F3_TASK_BLIND_REVIEW_9103"
TASK_TAG_MISSION = "F3_MISSION_SPRINT_9201"
EVIDENCE_A_R1_STALE = "F3_EVIDENCE_A_R1_STALE_4401"
EVIDENCE_A_R2_FINAL = "F3_EVIDENCE_A_R2_FINAL_4402"
EVIDENCE_B_R1_FINAL = "F3_EVIDENCE_B_R1_FINAL_4501"
EVIDENCE_REVIEW_FINAL = "F3_EVIDENCE_BLIND_REVIEW_4601"
REWORK_TOKEN_A2 = "F3_REWORK_REQ_SEED_CI_7702"
EVIDENCE_MISSION_FINAL = "F3_EVIDENCE_MISSION_VALID_8801"

FORBIDDEN_ZIP_TOKENS = (
    "/.git/",
    "/.env",
    "config.json",
    ".sqlite3",
    ".gguf",
    "llama-server",
    "llama.cpp",
    "optional-model",
    "paper.pdf",
    "penguins.csv",
    "/workspaces/",
    "/runtime/",
    "/tests/",
    "pytest",
    "playwright",
    ".log",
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


def _http_bytes(url: str, timeout: float = 30.0) -> tuple[int, bytes, dict[str, str]]:
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read(), dict(resp.headers.items())


def _sanitized_env(data_dir: Path, tmp_dir: Path) -> dict[str, str]:
    sys_root = os.environ.get("SystemRoot", r"C:\Windows")
    clean_path = os.pathsep.join(
        [
            os.path.join(sys_root, "System32"),
            sys_root,
            os.path.join(sys_root, "System32", "Wbem"),
            os.path.join(sys_root, "System32", "WindowsPowerShell", "v1.0"),
        ]
    )
    env = {
        "SystemRoot": sys_root,
        "WINDIR": sys_root,
        "COMSPEC": os.environ.get("COMSPEC", os.path.join(sys_root, "System32", "cmd.exe")),
        "PATH": clean_path,
        "PROBELAB_DATA_DIR": str(data_dir),
        "TMP": str(tmp_dir),
        "TEMP": str(tmp_dir),
        "LOCALAPPDATA": str(tmp_dir / "localappdata"),
        "USERPROFILE": str(tmp_dir / "userprofile"),
        "HOME": str(tmp_dir / "userprofile"),
        "PYTHONUTF8": "1",
    }
    Path(env["LOCALAPPDATA"]).mkdir(parents=True, exist_ok=True)
    Path(env["USERPROFILE"]).mkdir(parents=True, exist_ok=True)
    return env


def _start_portable(exe_path: Path, port: int, data_dir: Path, tmp_dir: Path) -> subprocess.Popen:
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    return subprocess.Popen(
        [str(exe_path), "--port", str(port), "--no-open"],
        cwd=str(exe_path.parent),
        env=_sanitized_env(data_dir, tmp_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=flags,
    )


def _wait_health(base_url: str, proc: subprocess.Popen, timeout_s: float = 45.0) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            out = (proc.stdout.read() if proc.stdout else b"").decode("utf-8", errors="replace")
            err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
            raise RuntimeError(f"Portable exe exited early (code={proc.returncode}):\nSTDOUT:\n{out}\nSTDERR:\n{err}")
        try:
            code, info = _http_req(f"{base_url}/api/health", timeout=3.0)
            if code == 200 and info.get("ok"):
                return info
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Portable exe at {base_url} did not become healthy within {timeout_s}s.")


def _stop_portable(proc: subprocess.Popen, port: int) -> None:
    if proc.poll() is None:
        try:
            if os.name == "nt":
                proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                proc.terminate()
            proc.wait(timeout=10)
        except Exception:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    deadline = time.time() + 12.0
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return
            except OSError:
                time.sleep(0.2)
    raise RuntimeError(f"Port {port} remained occupied after stopping ProbeLab.exe.")


def _multipart_upload(url: str, files: list[tuple[str, Path, str]]) -> dict[str, Any]:
    boundary = "----ProbeLabF3MultipartBoundary987654"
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
        assert resp.status == 200
        return json.loads(resp.read().decode("utf-8"))


def _multipart_upload_sample(base_url: str, pdf_path: Path, csv_path: Path) -> dict[str, Any]:
    _multipart_upload(
        f"{base_url}/api/replication/cache/import",
        [
            ("paper_pdf", pdf_path, "application/pdf"),
            ("penguins_csv", csv_path, "text/csv"),
        ],
    )
    code, status = _http_req(f"{base_url}/api/replication/cache-status")
    assert code == 200 and status.get("available") is True, status
    return status


class LoopbackF3ModelState:
    """In-process deterministic OpenAI-compatible loopback mock supporting BOTH
    grounded multi-role replication research (JSON schema phases) and E3 board/mission workflows."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.research_barrier = threading.Barrier(2, timeout=20.0)
        self.board_barrier = threading.Barrier(2, timeout=20.0)
        self.research_barrier_passed = False
        self.board_barrier_passed = False
        self.in_flight = 0
        self.max_in_flight = 0
        self.research_max_in_flight = 0
        self.board_max_in_flight = 0
        self.total_requests = 0
        self.counts_by_tag: dict[str, int] = {}
        self.review_mode = "pass"  # switched to "blocked" for 2nd research run
        self.mission_eval_mode = "incomplete"  # switched to "valid" for 2nd pass
        self.review_prompt_checks: dict[str, bool] = {}
        self.rework_prompt_saw_feedback = False
        self._research_worker_calls = 0

    def reply(self, body: dict[str, Any]) -> str:
        messages = body.get("messages") or []
        combined = "\n".join(str(m.get("content") or "") for m in messages if isinstance(m, dict))
        sys_text = "\n".join(
            str(m.get("content") or "") for m in messages if isinstance(m, dict) and m.get("role") == "system"
        )
        rf = body.get("response_format") or {}
        schema_name = str(((rf.get("json_schema") or {}) if isinstance(rf, dict) else {}).get("name") or "")

        if schema_name in ("research_plan", "worker_analysis", "independent_review", "final_synthesis"):
            tag = f"f1_{schema_name}"
        elif "科研冲刺盲审验收官" in sys_text:
            tag = "mission_evaluator"
        elif TASK_TAG_REVIEW in combined:
            tag = "blk_review"
        elif TASK_TAG_A in combined:
            tag = "blk_a"
        elif TASK_TAG_B in combined:
            tag = "blk_b"
        elif TASK_TAG_MISSION in combined:
            tag = "mission_generator"
        else:
            tag = "auxiliary"

        with self.lock:
            self.total_requests += 1
            self.in_flight += 1
            if self.in_flight > self.max_in_flight:
                self.max_in_flight = self.in_flight
            attempt_n = self.counts_by_tag.get(tag, 0) + 1
            self.counts_by_tag[tag] = attempt_n
            rev_mode = self.review_mode
            eval_mode = self.mission_eval_mode
            if tag == "f1_worker_analysis":
                self._research_worker_calls += 1
                rw_call = self._research_worker_calls
            else:
                rw_call = 0

        try:
            # Prove real HTTP concurrency for grounded multi-role research workers (first 2 workers)
            if tag == "f1_worker_analysis" and rw_call in (1, 2):
                try:
                    self.research_barrier.wait()
                    with self.lock:
                        if self.in_flight > self.research_max_in_flight:
                            self.research_max_in_flight = self.in_flight
                        self.research_barrier_passed = True
                    time.sleep(0.16)
                except threading.BrokenBarrierError:
                    pass

            # Prove real HTTP concurrency for E3 board parallel dispatch (blk_a + blk_b round 1)
            if tag in ("blk_a", "blk_b") and attempt_n == 1:
                try:
                    self.board_barrier.wait()
                    with self.lock:
                        if self.in_flight > self.board_max_in_flight:
                            self.board_max_in_flight = self.in_flight
                        self.board_barrier_passed = True
                    time.sleep(0.16)
                except threading.BrokenBarrierError:
                    pass

            if tag == "f1_research_plan":
                return json.dumps(
                    {
                        "workers": [
                            {
                                "id": "A",
                                "name": "原文与口径边界分析员",
                                "scope": "核对 Horst (2022) 88.15% 原文页码锚点、四列测量定义及证据边界 [E1][E5]。",
                                "depends_on": [],
                            },
                            {
                                "id": "B",
                                "name": "数值与敏感性核查员",
                                "scope": "核对 SVD 主算 88.156797%、eigvalsh 核对、n=342 与全列 n=333 敏感性及舍入顺序 [E2][E3][E4]。",
                                "depends_on": [],
                            },
                        ]
                    },
                    ensure_ascii=False,
                )

            if tag == "f1_worker_analysis":
                if "原文" in combined or "边界" in combined:
                    return json.dumps(
                        {
                            "role_summary": "论文目标 88.15% 已在第 6 页锚定，四项形态测量列口径明确且已披露未运行原作者脚本的边界。",
                            "key_findings": [
                                "[E1] 论文印刷目标为 88.15%，锚定于 PDF 第 6 页，测量列为 bill_length_mm 等 4 列。",
                                "[E5] 核查报告明确披露未执行作者原始 R 脚本，验证范围限于当前版本数据与指定 PCA 指标。",
                            ],
                            "cited_evidence": ["E1", "E5"],
                            "limitations": ["未运行原作者 R 脚本，无法证实作者报告中的舍入步骤。"],
                        },
                        ensure_ascii=False,
                    )
                return json.dumps(
                    {
                        "role_summary": "双路计算 SVD 与 eigvalsh 均得 88.156797%（n=342），直接舍入 88.16% 与分项舍入 88.15% 清晰可辨。",
                        "key_findings": [
                            "[E2] 四列完整样本 n=342，主算 SVD 与独立核对 eigvalsh 均为 88.156797%（PC1 68.8439%，PC2 19.3129%）。",
                            "[E3] 全列完整敏感性 n=333 得 88.154471%，分项先舍入再相加得 88.15%，直接舍入得 88.16%。",
                            "[E4] results_summary.csv 字段与上述两路数值及敏感性记录一致。",
                        ],
                        "cited_evidence": ["E2", "E3", "E4"],
                        "limitations": ["不同缺失值处理策略仅做敏感性核验，未涵盖其他统计模型。"],
                    },
                    ensure_ascii=False,
                )

            if tag == "f1_independent_review":
                if rev_mode == "blocked":
                    return json.dumps(
                        {
                            "checks": [
                                {"index": 1, "verdict": "PASS", "evidence_ids": ["E1"], "reason": "原文目标 88.15% 与测量列已由 E1 锚定。"},
                                {"index": 2, "verdict": "PASS", "evidence_ids": ["E2"], "reason": "两路计算均为 88.156797% 且 n=342 已由 E2 验证。"},
                                {"index": 3, "verdict": "BLOCKED", "evidence_ids": ["E3"], "reason": "模拟阻塞项：需人工确认舍入口径是否与作者源码一致。"},
                                {"index": 4, "verdict": "BLOCKED", "evidence_ids": ["E5"], "reason": "模拟阻塞项：尚未获取作者原始 R 脚本核实全流程。"},
                            ],
                            "overall_verdict": "BLOCKED",
                            "next_step": "补充核对原作者 R 脚本与全列缺失过滤条件后再复核。",
                        },
                        ensure_ascii=False,
                    )
                return json.dumps(
                    {
                        "checks": [
                            {"index": 1, "verdict": "PASS", "evidence_ids": ["E1"], "reason": "原文目标 88.15% 与第 6 页锚点已在 E1 核实。"},
                            {"index": 2, "verdict": "PASS", "evidence_ids": ["E2", "E4"], "reason": "双路 PCA 88.156797% (n=342) 在 E2/E4 互证一致。"},
                            {"index": 3, "verdict": "PASS", "evidence_ids": ["E3"], "reason": "直接舍入 88.16% 与分项舍入 88.15% 及 n=333 敏感性在 E3 明确。"},
                            {"index": 4, "verdict": "PASS", "evidence_ids": ["E5"], "reason": "未运行作者原始脚本等证据缺口已在 E5 完整披露。"},
                        ],
                        "overall_verdict": "PASS",
                        "next_step": "可进一步按物种分组检验 PCA 载荷稳定性以扩展复算维度。",
                    },
                    ensure_ascii=False,
                )

            if tag == "f1_final_synthesis":
                return json.dumps(
                    {
                        "conclusion": "基于回环模拟模型与本机确定性工具证据 [E1]-[E5]，Horst (2022) PCA 前两主成分累计解释率为 88.156797%（n=342），与印刷值 88.15% 存在明确可解释的舍入差异。",
                        "deterministic_facts": [
                            "[E2] SVD 主算与 eigvalsh 独立核对均给出 88.156797%（n=342，两路差 < 1e-13）。",
                            "[E3] 全列完整敏感性 n=333 为 88.154471%，分项舍入相加得 88.15%，直接舍入得 88.16%。",
                        ],
                        "model_judgments": [
                            "[E1][E4] 双角色分析员分别核对了原文第 6 页锚点、四列口径与摘要表一致性。",
                            "[E5] 独立复核已按 [E1]-[E5] 逐条核对并记录结论边界。",
                        ],
                        "unresolved_gaps": [
                            "[E5] 未运行原作者原始 R 脚本，无法最终证实论文印刷 88.15% 的确切舍入实现。",
                        ],
                        "next_suggestion": "在真实科研分析中请使用正式本地或云端大模型，并由研究者人工复核作者源码。",
                    },
                    ensure_ascii=False,
                )

            if tag == "blk_a":
                if attempt_n == 1:
                    return f"【模拟输出·任务A第1轮】初查 MAE = 0.041 eV，记录标识 {EVIDENCE_A_R1_STALE}。"
                saw_fb = REWORK_TOKEN_A2 in combined
                with self.lock:
                    self.rework_prompt_saw_feedback = saw_fb
                return (
                    f"【模拟输出·任务A返工第{attempt_n}轮】已补充 5 组随机种子置信区间："
                    f"MAE = 0.032 ± 0.001 eV，最终确认标识 {EVIDENCE_A_R2_FINAL}。"
                )

            if tag == "blk_b":
                return (
                    f"【模拟输出·任务B第{attempt_n}轮】消融误差统计完成："
                    f"MAE = 0.019 ± 0.002 eV，Wilcoxon p = 0.002，最终确认标识 {EVIDENCE_B_R1_FINAL}。"
                )

            if tag == "blk_review":
                checks = {
                    "has_a_round2_final": EVIDENCE_A_R2_FINAL in combined,
                    "has_b_round1_final": EVIDENCE_B_R1_FINAL in combined,
                    "excludes_a_round1_stale": EVIDENCE_A_R1_STALE not in combined,
                }
                with self.lock:
                    self.review_prompt_checks = checks
                return (
                    f"【模拟输出·下游独立盲审】已独立核对上游最终通过成果并排除旧轮次，"
                    f"裁定标识 {EVIDENCE_REVIEW_FINAL}。"
                )

            if tag == "mission_generator":
                return (
                    f"【模拟输出·冲刺执行第{attempt_n}轮】虚构催化基准完成（DOI: 10.1000/f3-synthetic）："
                    f"主方法 MAE = 0.021 ± 0.002 eV，paired Wilcoxon p = 0.004，标识 {EVIDENCE_MISSION_FINAL}。"
                    "局限性（Limitations）：仅用于 F3 离线回环验证。"
                )

            if tag == "mission_evaluator":
                if eval_mode == "incomplete":
                    return json.dumps(
                        {
                            "grades": [
                                {
                                    "criterion_id": "c1",
                                    "label": "定量指标与显著性",
                                    "score": 8.5,
                                    "passed": True,
                                    "evidence": f"发现定量指标与 {EVIDENCE_MISSION_FINAL}",
                                    "critique": "达标",
                                }
                            ],
                            "overall_passed": True,
                            "feedback_summary": "故意遗漏必选条款 c2（应被后端拒绝）",
                        },
                        ensure_ascii=False,
                    )
                return json.dumps(
                    {
                        "grades": [
                            {
                                "criterion_id": "c1",
                                "label": "定量指标与显著性",
                                "score": 9.0,
                                "passed": True,
                                "evidence": f"含 MAE=0.021±0.002 eV、p=0.004 与 {EVIDENCE_MISSION_FINAL}",
                                "critique": "指标与统计检验完整",
                            },
                            {
                                "criterion_id": "c2",
                                "label": "明确局限性披露",
                                "score": 8.6,
                                "passed": True,
                                "evidence": "已明确披露仅用于离线回环验证的边界",
                                "critique": "局限说明清晰",
                            },
                        ],
                        "overall_passed": True,
                        "feedback_summary": "两项必选验收条款均通过独立盲审。",
                    },
                    ensure_ascii=False,
                )

            return "【模拟辅助响应】ok"
        finally:
            with self.lock:
                self.in_flight -= 1


def _start_mock_server(state: LoopbackF3ModelState) -> tuple[http.server.ThreadingHTTPServer, int]:
    class _Handler(http.server.BaseHTTPRequestHandler):
        def _send_json(self, code: int, obj: dict[str, Any]) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path.rstrip("/").endswith("/models"):
                self._send_json(200, {"object": "list", "data": [{"id": MOCK_MODEL, "object": "model"}]})
                return
            self._send_json(200, {"ok": True, "mock": "f3-loopback"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(n) if n > 0 else b"{}"
            body = json.loads(raw.decode("utf-8", errors="replace"))
            content = state.reply(body)
            is_stream = bool(body.get("stream"))
            if is_stream:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                chunk1 = {
                    "id": "chatcmpl-f3-mock",
                    "object": "chat.completion.chunk",
                    "model": MOCK_MODEL,
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": None}],
                }
                chunk2 = {
                    "id": "chatcmpl-f3-mock",
                    "object": "chat.completion.chunk",
                    "model": MOCK_MODEL,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 90, "completion_tokens": 60, "total_tokens": 150},
                }
                self.wfile.write(f"data: {json.dumps(chunk1, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.write(f"data: {json.dumps(chunk2, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            else:
                self._send_json(
                    200,
                    {
                        "id": "chatcmpl-f3-mock",
                        "object": "chat.completion",
                        "model": MOCK_MODEL,
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": content},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {"prompt_tokens": 90, "completion_tokens": 60, "total_tokens": 150},
                    },
                )

        def log_message(self, format, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = int(srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def _poll_until(fn, timeout_s: float = 45.0, interval: float = 0.25, label: str = "condition"):
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"Timed out waiting for {label} after {timeout_s}s (last={last!r})")


def _color_lightness(color_str: str) -> float:
    s = color_str.strip().lower()
    if s.startswith("oklch("):
        first = s[len("oklch("):].split()[0].rstrip("%")
        val = float(first)
        return val / 100.0 if "%" in s[len("oklch("):].split()[0] else val
    nums = [int(float(x.strip())) for x in s.replace("rgba(", "").replace("rgb(", "").replace(")", "").split(",")[:3]]
    r, g, b = [c / 255.0 for c in nums]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def run_f3_acceptance() -> dict[str, Any]:
    assert F3_ZIP.is_file(), f"Missing F3 portable zip: {F3_ZIP}"
    assert F3_SHA.is_file(), f"Missing F3 SHA file: {F3_SHA}"
    assert E2_ZIP.is_file(), f"Preserved E2 zip missing: {E2_ZIP}"
    assert (SAMPLE_SRC_DIR / "paper.pdf").is_file() and (SAMPLE_SRC_DIR / "penguins.csv").is_file(), (
        f"Local verified public sample source missing at {SAMPLE_SRC_DIR}"
    )

    # 1. Verify E2 preservation + F3 SHA-256 + zip whitelist cleanliness
    e2_actual_sha = _sha256_file(E2_ZIP)
    assert e2_actual_sha == E2_EXPECTED_SHA, f"E2 zip SHA changed! {e2_actual_sha} != {E2_EXPECTED_SHA}"

    f3_actual_sha = _sha256_file(F3_ZIP)
    sha_file_line = F3_SHA.read_text(encoding="utf-8").strip()
    assert sha_file_line.startswith(f3_actual_sha), f"F3 SHA mismatch: {sha_file_line} vs {f3_actual_sha}"

    with zipfile.ZipFile(F3_ZIP, "r") as zf:
        names = zf.namelist()
        assert len(names) > 100
        for name in names:
            low = "/" + name.lower()
            for bad in FORBIDDEN_ZIP_TOKENS:
                assert bad not in low, f"Forbidden token {bad!r} found inside F3 zip entry: {name}"
        assert any(n.endswith("/ProbeLab.exe") for n in names)
        assert any(n.endswith("/使用指南.md") for n in names)

    work_dir = F3_DIR / "_verify_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = work_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "version": EXPECTED_VERSION,
        "f3_zip": str(F3_ZIP.relative_to(REPO_ROOT).as_posix()),
        "f3_zip_sha256": f3_actual_sha,
        "f3_zip_bytes": F3_ZIP.stat().st_size,
        "f3_zip_entries": len(names),
        "e2_zip_preserved_sha256": e2_actual_sha,
        "checks": {},
        "screenshots": [],
    }

    mock_state = LoopbackF3ModelState()
    mock_srv, mock_port = _start_mock_server(mock_state)
    mock_base_url = f"http://127.0.0.1:{mock_port}/v1"

    active_procs: list[tuple[subprocess.Popen, int]] = []
    try:
        # 2. Unpack 2.1.0-rc.1 into path with spaces & Chinese chars + unpack preserved E2 2.0.0
        unpack_f3 = work_dir / "便携试用 2.1.0-rc.1"
        unpack_e2 = work_dir / "old_e2_200"
        with zipfile.ZipFile(F3_ZIP, "r") as zf:
            zf.extractall(unpack_f3)
        with zipfile.ZipFile(E2_ZIP, "r") as zf:
            zf.extractall(unpack_e2)

        f3_exe = next(unpack_f3.rglob("ProbeLab.exe"))
        e2_exe = next(unpack_e2.rglob("ProbeLab.exe"))

        # Check --version output from unpacked 2.1.0-rc.1 exe
        ver_proc = subprocess.run(
            [str(f3_exe), "--version"],
            cwd=str(f3_exe.parent),
            env=_sanitized_env(work_dir / "ver_data", tmp_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert ver_proc.returncode == 0
        assert f"ProbeLab {EXPECTED_VERSION} (portable-frozen)" in ver_proc.stdout, ver_proc.stdout
        summary["checks"]["cli_version"] = ver_proc.stdout.strip()

        # Check foreign port conflict guard on unpacked 2.1.0-rc.1
        foreign_srv = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0),
            type(
                "_Foreign",
                (http.server.BaseHTTPRequestHandler,),
                {
                    "do_GET": lambda self: (
                        self.send_response(200),
                        self.send_header("Content-Type", "application/json"),
                        self.end_headers(),
                        self.wfile.write(b'{"ok":true,"service":"other"}'),
                    ),
                    "log_message": lambda self, *a: None,
                },
            ),
        )
        foreign_port = int(foreign_srv.server_address[1])
        threading.Thread(target=foreign_srv.serve_forever, daemon=True).start()
        try:
            conflict_proc = subprocess.run(
                [str(f3_exe), "--port", str(foreign_port), "--no-open"],
                cwd=str(f3_exe.parent),
                env=_sanitized_env(work_dir / "conflict_data", tmp_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )
            assert conflict_proc.returncode == 1, f"Expected rc=1 on foreign port, got {conflict_proc.returncode}"
            with socket.create_connection(("127.0.0.1", foreign_port), timeout=2):
                pass
            summary["checks"]["foreign_port_guard"] = "passed (rc=1, foreign untouched)"
        finally:
            foreign_srv.shutdown()
            foreign_srv.server_close()

        # 3. Simulated E2 2.0.0 -> 2.1.0-rc.1 Upgrade Migration & Clean Backup Rollback
        upg_data = work_dir / "upgrade_data"
        upg_backup = work_dir / "upgrade_data_backup"
        p_e2_port = _find_free_port()
        p_e2_url = f"http://127.0.0.1:{p_e2_port}"
        p_e2 = _start_portable(e2_exe, p_e2_port, upg_data, tmp_dir)
        active_procs.append((p_e2, p_e2_port))
        e2_health = _wait_health(p_e2_url, p_e2)
        assert e2_health["version"] == "2.0.0" and e2_health["frozen"] is True

        code, proj_res = _http_req(f"{p_e2_url}/api/projects", method="POST", payload={"name": "E2 升级迁移项目"})
        assert code == 200
        upg_pid = proj_res["project"]["id"]
        imp_res = _multipart_upload_sample(p_e2_url, SAMPLE_SRC_DIR / "paper.pdf", SAMPLE_SRC_DIR / "penguins.csv")
        assert imp_res["available"] is True
        code, rep_res = _http_req(
            f"{p_e2_url}/api/projects/{upg_pid}/replications/run",
            method="POST",
            payload={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
        )
        assert code == 200
        e2_rep_id = rep_res["run"]["id"]
        assert abs(float(rep_res["run"]["record"]["primary_calculation"]["value"]) - 88.156797) < 1e-4

        _stop_portable(p_e2, p_e2_port)
        active_procs.pop()

        # Backup E2 data dir BEFORE upgrading to 2.1.0-rc.1
        shutil.copytree(upg_data, upg_backup)

        # Start unpacked 2.1.0-rc.1 on the SAME data dir
        p_rc_port = _find_free_port()
        p_rc_url = f"http://127.0.0.1:{p_rc_port}"
        p_rc = _start_portable(f3_exe, p_rc_port, upg_data, tmp_dir)
        active_procs.append((p_rc, p_rc_port))
        rc_health = _wait_health(p_rc_url, p_rc)
        assert rc_health["version"] == EXPECTED_VERSION and rc_health["frozen"] is True

        code, plist = _http_req(f"{p_rc_url}/api/projects")
        assert code == 200 and any(p["id"] == upg_pid and p["name"] == "E2 升级迁移项目" for p in plist["projects"])
        code, rlist = _http_req(f"{p_rc_url}/api/projects/{upg_pid}/replications")
        assert code == 200
        migrated_run = next((r for r in rlist["runs"] if r["id"] == e2_rep_id), None)
        assert migrated_run is not None
        assert migrated_run["audit_pack_available"] is True
        assert abs(float(migrated_run["record"]["primary_calculation"]["value"]) - 88.156797) < 1e-4
        # Create a 2.1.0-rc.1-only project to prove rollback restores pre-upgrade state cleanly
        code, rc_only = _http_req(f"{p_rc_url}/api/projects", method="POST", payload={"name": "RC1 试运行新增项目"})
        assert code == 200
        rc_only_pid = rc_only["project"]["id"]

        _stop_portable(p_rc, p_rc_port)
        active_procs.pop()

        # Rollback: restore E2 backup and start E2 2.0.0 again
        shutil.rmtree(upg_data)
        shutil.copytree(upg_backup, upg_data)
        p_rb_port = _find_free_port()
        p_rb_url = f"http://127.0.0.1:{p_rb_port}"
        p_rb = _start_portable(e2_exe, p_rb_port, upg_data, tmp_dir)
        active_procs.append((p_rb, p_rb_port))
        rb_health = _wait_health(p_rb_url, p_rb)
        assert rb_health["version"] == "2.0.0"
        code, rb_projs = _http_req(f"{p_rb_url}/api/projects")
        assert code == 200
        rb_ids = {p["id"] for p in rb_projs["projects"]}
        assert upg_pid in rb_ids and rc_only_pid not in rb_ids
        code, rb_reps = _http_req(f"{p_rb_url}/api/projects/{upg_pid}/replications")
        assert code == 200 and any(r["id"] == e2_rep_id for r in rb_reps["runs"])

        _stop_portable(p_rb, p_rb_port)
        active_procs.pop()

        summary["checks"]["upgrade_and_rollback_e2_to_rc1"] = {
            "e2_version": e2_health["version"],
            "rc1_version": rc_health["version"],
            "migrated_project_id": upg_pid,
            "migrated_replication_id": e2_rep_id,
            "rollback_verified": True,
        }

        # 4. Main Unpacked 2.1.0-rc.1 Session: Full F1 + F2 + F2b + E3 + Real Edge UI
        main_data = work_dir / "main_f3_data"
        main_port = _find_free_port()
        main_url = f"http://127.0.0.1:{main_port}"
        proc = _start_portable(f3_exe, main_port, main_data, tmp_dir)
        active_procs.append((proc, main_port))
        health = _wait_health(main_url, proc)
        assert health["version"] == EXPECTED_VERSION and health["frozen"] is True
        assert health["capabilities"]["offline_replication"] is True
        assert health["capabilities"]["external_python"] is False  # sanitized PATH has no Python!

        # Create clean project, import sample, run 1st offline PCA replication
        code, proj_f3 = _http_req(f"{main_url}/api/projects", method="POST", payload={"name": "F3 便携包实测项目"})
        assert code == 200
        pid = proj_f3["project"]["id"]

        imp_main = _multipart_upload_sample(main_url, SAMPLE_SRC_DIR / "paper.pdf", SAMPLE_SRC_DIR / "penguins.csv")
        assert imp_main["available"] is True

        code, rep1_res = _http_req(
            f"{main_url}/api/projects/{pid}/replications/run",
            method="POST",
            payload={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
        )
        assert code == 200
        rep1 = rep1_res["run"]
        rep1_id = rep1["id"]
        assert abs(float(rep1["record"]["primary_calculation"]["value"]) - 88.156797) < 1e-4
        assert int(rep1["record"]["primary_calculation"]["used_rows"]) == 342

        # Download & verify audit-pack ZIP from unpacked 2.1.0-rc.1
        st_zip, pack_bytes, _hdrs = _http_bytes(f"{main_url}/api/projects/{pid}/replications/{rep1_id}/audit-pack")
        assert st_zip == 200 and len(pack_bytes) > 1000
        pack_file = work_dir / f"audit-pack-{rep1_id}.zip"
        pack_file.write_bytes(pack_bytes)
        with zipfile.ZipFile(pack_file, "r") as zf:
            pnames = set(zf.namelist())
            assert "reproduce.py" in pnames and "audit_record.json" in pnames and "results.json" in pnames
            assert "paper.pdf" not in pnames and "penguins.csv" not in pnames
        summary["checks"]["offline_replication_and_audit_pack"] = {
            "run_id": rep1_id,
            "primary_value": rep1["record"]["primary_calculation"]["value"],
            "used_rows": rep1["record"]["primary_calculation"]["used_rows"],
            "audit_pack_entries": len(pnames),
        }

        # Run a 2nd offline PCA (comparable) AND a real custom Pearson run on penguins.csv (incomparable!)
        code, rep2_res = _http_req(
            f"{main_url}/api/projects/{pid}/replications/run",
            method="POST",
            payload={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
        )
        assert code == 200
        rep2_id = rep2_res["run"]["id"]

        # Run a REAL custom Pearson calculation via public conversation upload + message endpoint (no DB/disk bypass!)
        code, pconv_res = _http_req(
            f"{main_url}/api/conversations",
            method="POST",
            payload={
                "project_id": pid,
                "title": "自定义对照 · Pearson bill_length_mm vs bill_depth_mm",
                "workspace_mode": "focused",
                "workflow_mode": "auto_pilot",
            },
        )
        assert code == 200, pconv_res
        pconv_id = pconv_res["conversation"]["id"]
        _multipart_upload(
            f"{main_url}/api/conversations/{pconv_id}/files/upload",
            [("file", SAMPLE_SRC_DIR / "paper.pdf", "application/pdf")],
        )
        _multipart_upload(
            f"{main_url}/api/conversations/{pconv_id}/files/upload",
            [("file", SAMPLE_SRC_DIR / "penguins.csv", "text/csv")],
        )
        code, pmsg_res = _http_req(
            f"{main_url}/api/conversations/{pconv_id}/messages",
            method="POST",
            payload={
                "text": "自定义 Pearson 复算（bill_length_mm vs bill_depth_mm）",
                "attachments": ["paper.pdf", "penguins.csv"],
                "mode_params": {
                    "replication": {
                        "method": "pearson",
                        "paper": "paper.pdf",
                        "data": "penguins.csv",
                        "columns": ["bill_length_mm", "bill_depth_mm"],
                        "query": "bill_length_mm",
                        "target": "-0.235",
                        "page": 6,
                        "ocr": "off",
                    }
                },
            },
        )
        assert code == 200, pmsg_res

        def _wait_pearson_saved():
            c, d = _http_req(f"{main_url}/api/projects/{pid}/replications")
            if c != 200:
                return None
            return next(
                (r for r in d.get("runs", []) if r.get("conversation_id") == pconv_id),
                None,
            )

        pearson_run = _poll_until(_wait_pearson_saved, timeout_s=30.0, label="custom Pearson replication saved")
        pearson_id = pearson_run["id"]
        pearson_val = float(pearson_run["record"]["primary_calculation"]["value"])
        assert -1.0 <= pearson_val <= 1.0 and abs(pearson_val - (-0.235053)) < 1e-3, pearson_val

        # Open Real Microsoft Edge against unpacked 2.1.0-rc.1!
        browser_exe = _find_browser_executable()
        console_errors: list[str] = []
        page_errors: list[str] = []

        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=browser_exe, headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            page = context.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            page.goto(main_url, wait_until="networkidle", timeout=30000)
            page.evaluate("() => { localStorage.setItem('probelab-theme-mode-v2', 'light'); }")
            page.reload(wait_until="networkidle", timeout=30000)
            skip_btn = page.get_by_role("button", name="跳过")
            if skip_btn.count() > 0:
                try:
                    skip_btn.first.click(timeout=1500)
                except Exception:
                    pass
            page.wait_for_timeout(300)

            # A. Open Settings Center -> verify unified version 2.1.0-rc.1 + local OpenAI / llama.cpp hint
            page.keyboard.press("Control+,")
            page.get_by_test_id("settings-app-version").wait_for(state="visible", timeout=10000)
            ver_text = page.get_by_test_id("settings-app-version").inner_text().strip()
            assert EXPECTED_VERSION in ver_text, f"Expected {EXPECTED_VERSION} in settings version, got {ver_text}"
            page.get_by_role("button", name="主对话模型").click()
            hint_box = page.get_by_test_id("local-openai-hint")
            hint_box.wait_for(state="visible", timeout=5000)
            hint_text = hint_box.inner_text()
            assert "llama.cpp" in hint_text and "127.0.0.1:8080/v1" in hint_text and ("不含" in hint_text or "不包含" in hint_text)
            page.wait_for_timeout(200)
            shot4 = F3_DIR / "04-wide-f3-portable-settings-local-llm.png"
            page.screenshot(path=str(shot4), full_page=False)
            summary["screenshots"].append(str(shot4.relative_to(REPO_ROOT).as_posix()))
            page.get_by_label("关闭设置").click()
            page.wait_for_timeout(250)

            # B. Navigate to project & ReplicationStudio -> verify disabled-reason banner BEFORE configuring model
            page.get_by_role("button", name="项目总控").first.click()
            psel = page.get_by_label("选择科研项目")
            psel.wait_for(state="visible", timeout=15000)
            psel.select_option(pid)
            page.get_by_role("button", name="文献复算").first.click()
            studio = page.get_by_test_id("replication-studio")
            studio.wait_for(state="visible", timeout=15000)
            page.get_by_test_id("replication-run-detail").wait_for(state="visible", timeout=15000)

            launch_btn = page.get_by_test_id("launch-grounded-research-btn")
            assert launch_btn.is_disabled(), "Expected multi-role launch button disabled before model config"
            disabled_reason = page.get_by_test_id("launch-research-disabled-reason")
            disabled_reason.wait_for(state="visible", timeout=5000)
            dr_txt = disabled_reason.inner_text()
            assert "llama.cpp" in dr_txt and ("不含模型权重" in dr_txt or "不包含" in dr_txt)
            page.get_by_test_id("open-model-settings-from-replication").wait_for(state="visible", timeout=5000)
            summary["checks"]["disabled_reason_before_model_config"] = True

            # C. Configure unpacked 2.1.0-rc.1 to point at loopback mock OpenAI server (local_only safe!)
            code, cfg_res = _http_req(
                f"{main_url}/api/config",
                method="PUT",
                payload={
                    "appearance": {"splash_enabled": False},
                    "chat": {
                        "provider_type": "openai",
                        "base_url": mock_base_url,
                        "api_key": DUMMY_API_KEY,
                        "model": MOCK_MODEL,
                    },
                    "privacy": {"mode": "local_only"},
                },
            )
            assert code == 200, cfg_res

            # Reload page -> navigate back to F3 project -> ReplicationStudio -> click "发起多角色证据研究"
            page.reload(wait_until="networkidle", timeout=30000)
            page.get_by_role("button", name="项目总控").first.click()
            psel2 = page.get_by_label("选择科研项目")
            psel2.wait_for(state="visible", timeout=15000)
            psel2.select_option(pid)
            page.get_by_role("button", name="文献复算").first.click()
            page.get_by_test_id("replication-run-detail").wait_for(state="visible", timeout=15000)
            # Select rep1_id explicitly
            page.get_by_text(rep1_id).first.click()
            page.wait_for_timeout(200)

            launch_btn = page.get_by_test_id("launch-grounded-research-btn")
            assert not launch_btn.is_disabled(), "Expected launch button enabled after loopback model config"
            with page.expect_response(
                lambda r: f"/replications/{rep1_id}/research-loop" in r.url and r.request.method == "POST",
                timeout=20000,
            ) as resp_info:
                launch_btn.click()
            launch_payload = resp_info.value.json()
            res1_cid = launch_payload["conversation_id"]
            assert res1_cid

            # Wait for grounded multi-role research run #1 to complete via REAL HTTP + loopback mock
            def _check_run1():
                c, d = _http_req(f"{main_url}/api/projects/{pid}/research-runs")
                if c != 200:
                    return None
                for r in d.get("runs", []):
                    if r.get("conversation_id") == res1_cid and r.get("status") in ("done", "completed", "partial", "error", "stopped"):
                        return r
                return None

            run1_done = _poll_until(_check_run1, timeout_s=45.0, label="F3 UI-launched grounded research #1")
            assert run1_done["status"] in ("done", "completed") and run1_done["outcome"] == "passed", run1_done
            assert len(run1_done["evidence"]) >= 5, f"Expected 5 real [E#] tools, got {len(run1_done['evidence'])}"
            assert mock_state.research_barrier_passed, "Grounded research analysts did not overlap concurrently!"
            assert mock_state.research_max_in_flight >= 2

            # Launch a 2nd grounded research run with BLOCKED review so structured diagnosis is also verified!
            mock_state.review_mode = "blocked"
            code, launch2 = _http_req(
                f"{main_url}/api/projects/{pid}/replications/{rep1_id}/research-loop",
                method="POST",
                payload={"max_rounds": 1, "max_calls": 10, "parallelism": 2},
            )
            assert code == 200, launch2
            res2_cid = launch2["conversation_id"]

            def _check_run2():
                c, d = _http_req(f"{main_url}/api/projects/{pid}/research-runs")
                if c != 200:
                    return None
                for r in d.get("runs", []):
                    if r.get("conversation_id") == res2_cid and r.get("status") in ("done", "completed", "partial", "error", "stopped"):
                        return r
                return None

            run2_done = _poll_until(_check_run2, timeout_s=45.0, label="F3 blocked diagnosis research #2")
            assert run2_done["diagnosis"]["code"] in ("review_not_passed", "review_blocked", "review_revise"), run2_done["diagnosis"]

            # Return to 文献复算 view -> inspect linked research panel, [E1] drawer, Escape focus return, summary export
            page.get_by_role("button", name="文献复算").first.click()
            page.get_by_test_id("linked-research-panel").wait_for(state="visible", timeout=15000)
            page.get_by_test_id("evidence-chip-E1").first.wait_for(state="visible", timeout=15000)
            page.wait_for_timeout(250)
            shot1 = F3_DIR / "01-wide-f3-portable-replication-light.png"
            page.screenshot(path=str(shot1), full_page=False)
            summary["screenshots"].append(str(shot1.relative_to(REPO_ROOT).as_posix()))

            # Click [E1] chip -> verify Evidence Inspector Drawer live checksum verified -> screenshot -> Escape returns focus
            e1_chip = page.get_by_test_id("evidence-chip-E1").first
            e1_chip.click()
            drawer = page.get_by_test_id("evidence-inspector-dialog")
            drawer.wait_for(state="visible", timeout=10000)
            ver_badge = drawer.get_by_test_id("evidence-verification-status")
            ver_badge.wait_for(state="visible", timeout=10000)
            drawer_txt = ver_badge.inner_text()
            assert "校验通过" in drawer_txt or "一致" in drawer_txt or "verified" in drawer_txt.lower(), drawer_txt
            page.wait_for_timeout(200)
            shot2 = F3_DIR / "02-wide-f3-portable-evidence-drawer.png"
            page.screenshot(path=str(shot2), full_page=False)
            summary["screenshots"].append(str(shot2.relative_to(REPO_ROOT).as_posix()))

            page.keyboard.press("Escape")
            drawer.wait_for(state="hidden", timeout=5000)
            focused_tid = page.evaluate("() => document.activeElement?.getAttribute('data-testid') || ''")
            assert focused_tid == "evidence-chip-E1", f"Escape did not return focus to E1 chip: {focused_tid!r}"

            # Click "导出核验摘要" -> verify downloaded markdown has NO secrets and NO host absolute paths
            with page.expect_download(timeout=15000) as dl_info:
                page.get_by_test_id("export-verification-summary-btn").first.click()
            dl_path = dl_info.value.path()
            assert dl_path
            summary_md = Path(dl_path).read_text(encoding="utf-8")
            assert DUMMY_API_KEY not in summary_md
            assert "D:\\kspredict" not in summary_md and "D:/kspredict" not in summary_md
            assert "E1" in summary_md
            summary["checks"]["ui_grounded_research_and_evidence_drawer"] = {
                "run1_cid": res1_cid,
                "run1_evidence_count": len(run1_done["evidence"]),
                "research_barrier_passed": mock_state.research_barrier_passed,
                "research_max_in_flight": mock_state.research_max_in_flight,
                "run2_blocked_diagnosis_code": run2_done["diagnosis"]["code"],
                "escape_focus_returned": True,
                "summary_export_privacy_safe": True,
            }

            # D. Switch to 同项目对比 tab -> comparable PCA (百分点 + A <-> B) + incomparable PCA vs Pearson Dark Mode contrast!
            page.get_by_role("tab", name="同项目对比").click()
            cmp_view = page.get_by_test_id("replication-compare-view")
            cmp_view.wait_for(state="visible", timeout=10000)

            sel_a = cmp_view.get_by_label("对比运行 A")
            sel_b = cmp_view.get_by_label("对比运行 B")

            # D1. Comparable PCA vs PCA
            sel_a.select_option(rep1_id)
            if sel_b.input_value() != rep2_id:
                with page.expect_response(lambda r: "/replications/compare" in r.url and r.request.method == "POST", timeout=15000):
                    sel_b.select_option(rep2_id)
            cmp_view.get_by_test_id("comparable-summary").wait_for(state="visible", timeout=10000)
            diff_txt = cmp_view.get_by_test_id("compare-primary-diff").inner_text().strip()
            assert "百分点" in diff_txt, f"Expected 百分点 unit in PCA compare diff, got {diff_txt!r}"
            with page.expect_response(lambda r: "/replications/compare" in r.url and r.request.method == "POST", timeout=15000):
                cmp_view.get_by_test_id("swap-compare-btn").click()
            page.wait_for_timeout(150)

            # D2. Incomparable PCA vs real Pearson -> natural user copy + Dark Mode contrast check!
            sel_a.select_option(rep1_id)
            with page.expect_response(lambda r: "/replications/compare" in r.url and r.request.method == "POST", timeout=15000):
                sel_b.select_option(pearson_id)
            notice = cmp_view.get_by_test_id("incomparable-notice")
            notice.wait_for(state="visible", timeout=10000)
            heading_el = cmp_view.get_by_test_id("incomparable-heading")
            heading_txt = heading_el.inner_text().strip()
            assert "禁止伪差值与排名" not in heading_txt, f"Engineering jargon still present: {heading_txt!r}"
            assert "仅展示各自结果" in heading_txt and "方法" in heading_txt, f"Unexpected heading: {heading_txt!r}"
            assert cmp_view.get_by_test_id("compare-primary-diff").count() == 0

            # Toggle REAL Dark Mode -> assert bright high-contrast rose-200 heading RGB!
            page.get_by_title("切换到深色模式").first.click()
            page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=5000)
            page.wait_for_timeout(250)
            dark_heading_rgb = heading_el.evaluate("el => getComputedStyle(el).color")
            dark_lum = _color_lightness(dark_heading_rgb)
            assert dark_lum > 0.75, f"Dark mode incomparable heading too dim: {dark_heading_rgb} (L={dark_lum:.3f})"
            shot3 = F3_DIR / "03-wide-f3-portable-compare-dark.png"
            page.screenshot(path=str(shot3), full_page=False)
            summary["screenshots"].append(str(shot3.relative_to(REPO_ROOT).as_posix()))

            summary["checks"]["compare_polish_and_dark_contrast"] = {
                "heading_text": heading_txt,
                "dark_heading_rgb": dark_heading_rgb,
                "dark_heading_luminance": round(dark_lum, 3),
                "no_fake_diff_enforced": True,
            }

            # E. 390px narrow screen check (Light mode, zero horizontal overflow)
            page.get_by_title("切换到浅色模式").first.click()
            page.wait_for_function("() => !document.documentElement.classList.contains('dark')", timeout=5000)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(300)
            overflow_px = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            assert overflow_px <= 2, f"390px narrow overflow detected: {overflow_px}px"
            shot5 = F3_DIR / "05-narrow-390-f3-portable.png"
            page.screenshot(path=str(shot5), full_page=False)
            summary["screenshots"].append(str(shot5.relative_to(REPO_ROOT).as_posix()))
            summary["checks"]["narrow_390_overflow_px"] = overflow_px

            browser.close()

        assert not console_errors, f"Console errors in Edge: {console_errors}"
        assert not page_errors, f"Page errors in Edge: {page_errors}"

        # 5. E3 Multi-Agent Parity on Unpacked 2.1.0-rc.1 (Plan -> Edge Board -> Parallel -> Rework -> Blind Review -> Restart -> Mission + KB)
        code, e3_proj = _http_req(f"{main_url}/api/projects", method="POST", payload={"name": "F3 多智能体并发验收"})
        assert code == 200
        e3_pid = e3_proj["project"]["id"]

        plan_blocks = [
            {
                "id": "blk_a",
                "kind": "implementation",
                "title": "并行任务A · 基线特征核验",
                "brief": f"[{TASK_TAG_A}] 执行虚构基线特征核验并输出指标与标识。",
                "depends_on": [],
                "acceptance_criteria": ["输出定量误差指标", "包含多种子置信区间"],
                "runtime_kind": "native",
                "engine_id": "primary",
            },
            {
                "id": "blk_b",
                "kind": "implementation",
                "title": "并行任务B · 消融误差统计",
                "brief": f"[{TASK_TAG_B}] 执行虚构消融误差统计并汇报显著性检验。",
                "depends_on": [],
                "acceptance_criteria": ["输出消融误差", "给出统计检验 p 值"],
                "runtime_kind": "native",
                "engine_id": "primary",
            },
            {
                "id": "blk_review",
                "kind": "review",
                "title": "下游独立盲审门控 (--isolated)",
                "brief": f"[{TASK_TAG_REVIEW}] 独立核验两项前置任务最终证据与边界局限。",
                "depends_on": ["blk_a", "blk_b"],
                "acceptance_criteria": ["仅基于最终通过证据完成盲审", "给出明确裁定"],
                "runtime_kind": "native",
                "engine_id": "primary",
            },
        ]
        code, plan_res = _http_req(
            f"{main_url}/api/plans",
            method="POST",
            payload={
                "project_id": e3_pid,
                "title": "F3 便携包并发编排方案",
                "goal": "验证两项就绪块并行执行、依赖门控、返工隔离与下游盲审",
                "blocks": plan_blocks,
            },
        )
        assert code == 200, plan_res
        plan_id = plan_res["plan"]["id"]

        # Premature execution of dependent block MUST be rejected (HTTP 400)
        pre_code, _ = _http_req(
            f"{main_url}/api/plans/{plan_id}/blocks/blk_review/execute",
            method="POST",
            payload={"permission_mode": "workspace"},
        )
        assert pre_code == 400, f"Dependent block should be rejected before deps pass, got {pre_code}"

        # Drive Edge UI: ProjectHub select project -> Plan Weave -> Export Board -> Confirm parallel dispatch -> Rework -> Blind Review
        with sync_playwright() as p2:
            browser2 = p2.chromium.launch(executable_path=browser_exe, headless=True)
            ctx2 = browser2.new_context(viewport={"width": 1440, "height": 900})
            pg2 = ctx2.new_page()
            pg2.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            pg2.on("pageerror", lambda e: page_errors.append(str(e)))
            pg2.goto(main_url + "/", wait_until="networkidle", timeout=30000)

            pg2.get_by_role("button", name="项目总控").first.click()
            proj_sel = pg2.get_by_label("选择科研项目")
            proj_sel.wait_for(state="visible", timeout=15000)
            proj_sel.select_option(e3_pid)

            pg2.get_by_role("button", name="方案编排").first.click()
            pg2.get_by_text("F3 便携包并发编排方案").first.wait_for(state="visible", timeout=15000)
            pg2.get_by_role("button", name="导出看板").click()

            board_root = pg2.get_by_test_id("research-board")
            board_root.wait_for(state="visible", timeout=15000)
            board_root.get_by_text("并行任务A · 基线特征核验").first.wait_for(state="visible", timeout=15000)

            def _card(scope, title):
                return scope.locator('[data-testid="board-card"]').filter(has_text=title).first

            assert _card(board_root, "下游独立盲审门控 (--isolated)").get_by_role("button", name="启动执行").is_disabled()

            board_root.get_by_test_id("open-run-ready-btn").click()
            modal = pg2.get_by_test_id("run-ready-modal")
            modal.wait_for(state="visible", timeout=10000)
            modal.get_by_role("button", name="确认派发 (2 项)").click()
            modal.wait_for(state="hidden", timeout=15000)

            review_col = board_root.get_by_test_id("board-col-review")
            todo_col = board_root.get_by_test_id("board-col-todo")
            done_col = board_root.get_by_test_id("board-col-done")

            card_a_rev = _card(review_col, "并行任务A · 基线特征核验")
            card_b_rev = _card(review_col, "并行任务B · 消融误差统计")
            card_a_rev.wait_for(state="visible", timeout=30000)
            card_b_rev.wait_for(state="visible", timeout=30000)
            assert mock_state.board_barrier_passed and mock_state.board_max_in_flight >= 2

            # Rework Task A, approve Task B -> review still gated -> retry Task A -> approve A -> run blind review C
            card_a_rev.get_by_role("button", name="打回返工").click()
            card_a_rev.get_by_label("返工意见").fill(f"请补充多种子区间 {REWORK_TOKEN_A2}")
            card_a_rev.get_by_role("button", name="确认打回返工").click()

            card_a_todo = _card(todo_col, "并行任务A · 基线特征核验")
            card_a_todo.wait_for(state="visible", timeout=15000)
            card_b_rev.get_by_role("button", name="审阅通过").click()
            _card(done_col, "并行任务B · 消融误差统计").wait_for(state="visible", timeout=15000)
            assert _card(todo_col, "下游独立盲审门控 (--isolated)").get_by_role("button", name="启动执行").is_disabled()

            card_a_todo.get_by_role("button", name="重试执行").click()
            card_a_rev2 = _card(review_col, "并行任务A · 基线特征核验")
            card_a_rev2.wait_for(state="visible", timeout=30000)
            assert mock_state.rework_prompt_saw_feedback is True

            card_a_rev2.get_by_role("button", name="审阅通过").click()
            _card(done_col, "并行任务A · 基线特征核验").wait_for(state="visible", timeout=15000)

            rev_unlocked = _card(todo_col, "下游独立盲审门控 (--isolated)")
            rev_unlocked.get_by_text("就绪", exact=True).wait_for(state="visible", timeout=15000)
            rev_unlocked.get_by_role("button", name="启动执行").click()
            rev_in_review = _card(review_col, "下游独立盲审门控 (--isolated)")
            rev_in_review.wait_for(state="visible", timeout=30000)
            assert mock_state.review_prompt_checks == {
                "has_a_round2_final": True,
                "has_b_round1_final": True,
                "excludes_a_round1_stale": True,
            }, mock_state.review_prompt_checks

            rev_in_review.get_by_role("button", name="审阅通过").click()
            _card(done_col, "下游独立盲审门控 (--isolated)").wait_for(state="visible", timeout=15000)
            browser2.close()

        assert not console_errors, f"Console errors in Edge (E3 part): {console_errors}"
        assert not page_errors, f"Page errors in Edge (E3 part): {page_errors}"

        # Restart unpacked 2.1.0-rc.1 ProbeLab.exe -> verify persistence with ZERO auto-replay!
        req_count_before_restart = mock_state.total_requests
        _stop_portable(proc, main_port)
        active_procs.pop()

        proc2 = _start_portable(f3_exe, main_port, main_data, tmp_dir)
        active_procs.append((proc2, main_port))
        health2 = _wait_health(main_url, proc2)
        assert health2["version"] == EXPECTED_VERSION and health2["frozen"] is True
        time.sleep(0.8)
        assert mock_state.total_requests == req_count_before_restart, "Restart replayed historical LLM calls!"
        code, plan_after = _http_req(f"{main_url}/api/plans/{plan_id}")
        assert code == 200
        statuses = {b["id"]: b["status"] for b in plan_after["plan"]["blocks"]}
        assert statuses == {"blk_a": "passed", "blk_b": "passed", "blk_review": "passed"}, statuses

        # Mission Sprint -> signed contract -> incomplete review rejected (0 KB) -> valid review approved (KB written, dup 409)
        code, m_res = _http_req(
            f"{main_url}/api/missions",
            method="POST",
            payload={
                "project_id": e3_pid,
                "title": "F3 冲刺验收",
                "objective": f"[{TASK_TAG_MISSION}] 验证盲审门控与知识库入库",
                "template": "custom",
            },
        )
        assert code == 200, m_res
        mid = m_res["mission"]["id"]
        sid = m_res["mission"]["sprints"][0]["id"]

        code, c_res = _http_req(
            f"{main_url}/api/missions/sprints/{sid}/contract",
            method="PUT",
            payload={
                "status": "agreed",
                "note": "F3 验收签署契约",
                "criteria": [
                    {"id": "c1", "label": "定量指标与显著性", "check": "汇报 MAE 与 p 值", "threshold": "含均值与 p 值", "required": True},
                    {"id": "c2", "label": "明确局限性披露", "check": "列出 Limitations", "threshold": "含局限分析", "required": True},
                ],
            },
        )
        assert code == 200 and c_res["contract"]["status"] == "agreed", c_res

        def _wait_sprint(min_att: int):
            def _check():
                c, d = _http_req(f"{main_url}/api/missions/{mid}")
                if c != 200:
                    return None
                sp = next(s for s in d["mission"]["sprints"] if s["id"] == sid)
                att = sp.get("latest_attempt")
                if att and int(att.get("attempt_number") or 0) >= min_att and att.get("status") == "completed":
                    return sp
                return None
            return _poll_until(_check, timeout_s=30.0, label=f"Mission sprint attempt #{min_att}")

        # Attempt 1 + incomplete review -> rejected & 0 KB cards
        code, _ = _http_req(
            f"{main_url}/api/missions/sprints/{sid}/run",
            method="POST",
            payload={"extra_instruction": f"请带上 {TASK_TAG_MISSION} 执行第 1 轮"},
        )
        assert code == 200
        _wait_sprint(1)
        mock_state.mission_eval_mode = "incomplete"
        code, ev_bad = _http_req(f"{main_url}/api/missions/sprints/{sid}/evaluate", method="POST", payload={"mode": "auto"})
        assert code == 200 and ev_bad["evaluation"]["overall_passed"] is False, ev_bad
        code, kb0 = _http_req(f"{main_url}/api/projects/{e3_pid}/knowledge")
        assert code == 200
        assert not [c for c in kb0.get("cards", []) if "mission_passed" in (c.get("tags") or [])]

        # Attempt 2 + valid review -> passed & 1 confirmed verified_finding card; duplicate evaluate -> HTTP 409
        code, _ = _http_req(
            f"{main_url}/api/missions/sprints/{sid}/run",
            method="POST",
            payload={"extra_instruction": f"请带上 {TASK_TAG_MISSION} 执行第 2 轮"},
        )
        assert code == 200
        _wait_sprint(2)
        mock_state.mission_eval_mode = "valid"
        code, ev_ok = _http_req(f"{main_url}/api/missions/sprints/{sid}/evaluate", method="POST", payload={"mode": "auto"})
        assert code == 200 and ev_ok["evaluation"]["overall_passed"] is True, ev_ok
        code, kb1 = _http_req(f"{main_url}/api/projects/{e3_pid}/knowledge")
        assert code == 200
        mc = [c for c in kb1.get("cards", []) if c.get("card_type") == "verified_finding" and "mission_passed" in (c.get("tags") or [])]
        assert len(mc) == 1 and mc[0]["review_state"] == "confirmed" and mc[0]["verification_source"] == "mission_llm_blind"

        code, ev_dup = _http_req(f"{main_url}/api/missions/sprints/{sid}/evaluate", method="POST", payload={"mode": "auto"})
        assert code == 409, f"Expected 409 on duplicate passed evaluation, got {code}: {ev_dup}"

        summary["checks"]["e3_multiagent_parity"] = {
            "board_barrier_passed": mock_state.board_barrier_passed,
            "board_max_in_flight": mock_state.board_max_in_flight,
            "rework_prompt_saw_feedback": mock_state.rework_prompt_saw_feedback,
            "blind_review_clean_evidence": mock_state.review_prompt_checks,
            "restart_zero_replay": True,
            "mission_incomplete_rejected": True,
            "mission_valid_kb_written": True,
            "mission_duplicate_rejected_409": True,
            "total_loopback_mock_requests": mock_state.total_requests,
        }

        summary["ok"] = True
        summary["console_errors"] = 0
        summary["page_errors"] = 0
        out_json = F3_DIR / "f3_portable_acceptance.json"
        out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return summary
    finally:
        for pr, pt in reversed(active_procs):
            try:
                _stop_portable(pr, pt)
            except Exception:
                pass
        mock_srv.shutdown()
        mock_srv.server_close()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    run_f3_acceptance()
