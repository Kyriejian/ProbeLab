"""Repeatable E3 end-to-end integration test for ProbeLab Windows x64 Portable Candidate.

Proves that the UNPACKED frozen ProbeLab.exe (from E2 ProbeLab-Windows-x64.zip, zero patches,
sanitized PATH, isolated D: PROBELAB_DATA_DIR, ephemeral loopback ports) executes a REAL
multi-agent scheduling + rework + blind review + restart + Mission LLM review + Knowledge
workflow through its REAL production HTTP OpenAI-compatible model client and REAL Edge UI.

Strictly enforced boundaries:
- Unpacks E2 candidate zip untouched into D: runtime/release-e3/_verify_work/
- Starts a temporary in-process deterministic OpenAI-compatible HTTP server on 127.0.0.1:0
- Configures ProbeLab via public PUT /api/config with fake dummy credentials pointing ONLY at
  the temporary loopback mock server (never touches real user config/keys/external network)
- Never writes ProbeLab's SQLite DB directly, never monkeypatches frozen internals
- Quantifies real concurrent overlap using a threading.Barrier(2) + unique task identifiers
  and monotonic timestamps (no sleep guessing)
- Cleans up all test processes and temporary work dirs cleanly on exit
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
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[3]
E2_CANDIDATE_DIR = REPO_ROOT / "runtime" / "release-e2" / "candidate-v2.0.0"
ZIP_PATH = E2_CANDIDATE_DIR / "ProbeLab-Windows-x64.zip"
SHA_PATH = E2_CANDIDATE_DIR / "ProbeLab-Windows-x64.zip.sha256"
OUT_E3 = REPO_ROOT / "runtime" / "release-e3"

DUMMY_API_KEY = "sk-e3-loopback-synthetic-only"
MOCK_MODEL = "mock-e3-deterministic-v1"

TASK_TAG_A = "E3_TASK_ALPHA_9101"
TASK_TAG_B = "E3_TASK_BETA_9102"
TASK_TAG_REVIEW = "E3_TASK_BLIND_REVIEW_9103"
TASK_TAG_MISSION = "E3_MISSION_SPRINT_9201"

EVIDENCE_A_R1_STALE = "EVIDENCE_A_R1_STALE_4401"
EVIDENCE_A_R2_FINAL = "EVIDENCE_A_R2_FINAL_4402"
EVIDENCE_B_R1_FINAL = "EVIDENCE_B_R1_FINAL_4501"
EVIDENCE_REVIEW_FINAL = "EVIDENCE_BLIND_REVIEW_4601"
REWORK_TOKEN_A2 = "REWORK_REQ_SEED_CI_7702"
EVIDENCE_MISSION_FINAL = "EVIDENCE_MISSION_VALID_8801"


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
    raise RuntimeError("Microsoft Edge / Google Chrome executable not found.")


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
    timeout: float = 25.0,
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
    fake_home = tmp_dir / "_isolated_user_home"
    fake_local = fake_home / "AppData" / "Local"
    fake_local.mkdir(parents=True, exist_ok=True)
    return {
        "SystemRoot": sys_root,
        "WINDIR": sys_root,
        "SystemDrive": os.environ.get("SystemDrive", "C:"),
        "COMSPEC": os.environ.get("COMSPEC", os.path.join(sys_root, "System32", "cmd.exe")),
        "PATHEXT": os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD"),
        "PATH": clean_path,
        "USERPROFILE": str(fake_home),
        "HOME": str(fake_home),
        "LOCALAPPDATA": str(fake_local),
        "PROBELAB_DATA_DIR": str(data_dir),
        "TMP": str(tmp_dir),
        "TEMP": str(tmp_dir),
        "PYTHONUTF8": "1",
    }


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


def _wait_health(base_url: str, proc: subprocess.Popen, timeout_s: float = 40.0) -> dict[str, Any]:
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
    deadline = time.time() + 10.0
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return
            except OSError:
                time.sleep(0.2)
    raise RuntimeError(f"Port {port} stayed occupied after stopping ProbeLab.exe.")


class DeterministicLoopbackModelState:
    """Thread-safe recorder & barrier controller for the loopback OpenAI-compatible server."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.barrier = threading.Barrier(2, timeout=15.0)
        self.barrier_passed = False
        self.barrier_error = ""
        self.in_flight = 0
        self.max_in_flight = 0
        self.total_chat_requests = 0
        self.counts_by_tag: dict[str, int] = {}
        self.records: list[dict[str, Any]] = []
        self.review_prompt_checks: dict[str, bool] = {}
        self.rework_prompt_saw_feedback = False
        self.mission_eval_mode = "incomplete"  # switched to "valid" for second pass

    def classify_and_reply(self, body: dict[str, Any]) -> tuple[str, str, int]:
        messages = body.get("messages") or []
        combined = "\n".join(str(m.get("content") or "") for m in messages if isinstance(m, dict))
        sys_text = "\n".join(
            str(m.get("content") or "") for m in messages if isinstance(m, dict) and m.get("role") == "system"
        )

        # Classify request tag deterministically
        if "科研冲刺盲审验收官" in sys_text:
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

        t_enter = time.monotonic()
        with self.lock:
            self.total_chat_requests += 1
            self.in_flight += 1
            if self.in_flight > self.max_in_flight:
                self.max_in_flight = self.in_flight
            attempt_n = self.counts_by_tag.get(tag, 0) + 1
            self.counts_by_tag[tag] = attempt_n
            eval_mode = self.mission_eval_mode

        try:
            # Deterministic concurrency barrier ONLY for round-1 parallel dispatch of blk_a + blk_b!
            if tag in ("blk_a", "blk_b") and attempt_n == 1:
                try:
                    self.barrier.wait()
                    # Hold briefly AFTER both threads crossed the barrier so overlap duration is cleanly measurable
                    time.sleep(0.18)
                    with self.lock:
                        self.barrier_passed = True
                except threading.BrokenBarrierError as exc:
                    with self.lock:
                        self.barrier_error = f"Barrier failed for {tag}: {exc}"

            if tag == "blk_a":
                if attempt_n == 1:
                    reply = (
                        f"【模拟输出·任务A第1轮】已完成虚构基线特征初查：MAE = 0.041 eV，"
                        f"初步记录标识 {EVIDENCE_A_R1_STALE}（尚未补充多种子误差区间）。"
                    )
                else:
                    saw_fb = REWORK_TOKEN_A2 in combined
                    with self.lock:
                        self.rework_prompt_saw_feedback = saw_fb
                    reply = (
                        f"【模拟输出·任务A返工第{attempt_n}轮】已按审阅意见补充 5 组随机种子置信区间："
                        f"MAE = 0.032 ± 0.001 eV（95% CI [0.030, 0.034]），最终确认标识 {EVIDENCE_A_R2_FINAL}。"
                    )
            elif tag == "blk_b":
                reply = (
                    f"【模拟输出·任务B第{attempt_n}轮】已完成虚构消融误差统计："
                    f"主方法 MAE = 0.019 ± 0.002 eV，Wilcoxon p = 0.002，最终确认标识 {EVIDENCE_B_R1_FINAL}。"
                )
            elif tag == "blk_review":
                checks = {
                    "has_a_round2_final": EVIDENCE_A_R2_FINAL in combined,
                    "has_b_round1_final": EVIDENCE_B_R1_FINAL in combined,
                    "excludes_a_round1_stale": EVIDENCE_A_R1_STALE not in combined,
                }
                with self.lock:
                    self.review_prompt_checks = checks
                reply = (
                    f"【模拟输出·下游独立盲审】已独立核对上游两项最终通过成果并排除已打回旧证据，"
                    f"统计显著性与边界限制核验完成，裁定标识 {EVIDENCE_REVIEW_FINAL}。"
                )
            elif tag == "mission_generator":
                reply = (
                    f"【模拟输出·冲刺执行第{attempt_n}轮】虚构催化基准测试完成（DOI: 10.1000/e3-synthetic）："
                    f"主方法 MAE = 0.021 ± 0.002 eV，基线 0.035 ± 0.004 eV，paired Wilcoxon p = 0.004，"
                    f"标识 {EVIDENCE_MISSION_FINAL}。局限性（Limitations）：仅覆盖虚构测试集，未做真实实验验证。"
                )
            elif tag == "mission_evaluator":
                if eval_mode == "incomplete":
                    # Intentionally incomplete JSON: missing required criterion c2 -> MUST be rejected!
                    reply = json.dumps(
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
                            "feedback_summary": "不完整盲审测试输出（故意遗漏必选条款 c2）",
                        },
                        ensure_ascii=False,
                    )
                else:
                    reply = json.dumps(
                        {
                            "grades": [
                                {
                                    "criterion_id": "c1",
                                    "label": "定量指标与显著性",
                                    "score": 8.8,
                                    "passed": True,
                                    "evidence": f"本轮产出包含 MAE=0.021±0.002、p=0.004 及 {EVIDENCE_MISSION_FINAL}",
                                    "critique": "满足定量验收门槛",
                                },
                                {
                                    "criterion_id": "c2",
                                    "label": "局限性披露",
                                    "score": 8.6,
                                    "passed": True,
                                    "evidence": "明确披露仅覆盖虚构测试集且未做真实实验验证",
                                    "critique": "局限性说明清晰",
                                },
                            ],
                            "overall_passed": True,
                            "feedback_summary": f"独立模型盲审通过（基于本次尝试证据 {EVIDENCE_MISSION_FINAL}，未放水）。",
                        },
                        ensure_ascii=False,
                    )
            else:
                reply = "OK"
            return tag, reply, attempt_n
        finally:
            t_exit = time.monotonic()
            with self.lock:
                self.in_flight -= 1
                self.records.append(
                    {
                        "seq": len(self.records) + 1,
                        "tag": tag,
                        "attempt": attempt_n,
                        "stream": bool(body.get("stream", False)),
                        "t_enter": round(t_enter, 4),
                        "t_exit": round(t_exit, 4),
                        "duration_ms": round((t_exit - t_enter) * 1000.0, 1),
                    }
                )


def _start_mock_openai_server(state: DeterministicLoopbackModelState) -> tuple[http.server.ThreadingHTTPServer, int]:
    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.rstrip("/").endswith("/models"):
                body = json.dumps(
                    {"object": "list", "data": [{"id": MOCK_MODEL, "object": "model", "owned_by": "e3-loopback"}]}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            if not self.path.rstrip("/").endswith("/chat/completions"):
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            body = json.loads(raw.decode("utf-8"))
            want_stream = bool(body.get("stream", False))
            _tag, reply_text, _attempt = state.classify_and_reply(body)

            if want_stream:
                mid = max(1, len(reply_text) // 2)
                c1 = {
                    "id": "chatcmpl-e3",
                    "object": "chat.completion.chunk",
                    "model": MOCK_MODEL,
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": reply_text[:mid]}, "finish_reason": None}],
                }
                c2 = {
                    "id": "chatcmpl-e3",
                    "object": "chat.completion.chunk",
                    "model": MOCK_MODEL,
                    "choices": [{"index": 0, "delta": {"content": reply_text[mid:]}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 60, "total_tokens": 180},
                }
                payload = (
                    f"data: {json.dumps(c1, ensure_ascii=False)}\n\n"
                    f"data: {json.dumps(c2, ensure_ascii=False)}\n\n"
                    "data: [DONE]\n\n"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                self.wfile.flush()
            else:
                resp_obj = {
                    "id": "chatcmpl-e3",
                    "object": "chat.completion",
                    "model": MOCK_MODEL,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": reply_text},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 60, "total_tokens": 180},
                }
                payload = json.dumps(resp_obj, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


def _card_by_title(scope, title: str):
    return scope.locator('[data-testid="board-card"]').filter(has_text=title).first


def _wait_sprint_attempt_completed(base_url: str, mission_id: str, sprint_id: str, min_attempt: int, timeout_s: float = 30.0) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        code, data = _http_req(f"{base_url}/api/missions/{mission_id}")
        assert code == 200, data
        sp = next(s for s in data["mission"]["sprints"] if s["id"] == sprint_id)
        att = sp.get("latest_attempt")
        if att and int(att.get("attempt_number") or 0) >= min_attempt and att.get("status") == "completed":
            return sp
        time.sleep(0.25)
    raise RuntimeError(f"Sprint {sprint_id} attempt #{min_attempt} did not complete within {timeout_s}s.")


def main() -> None:
    assert ZIP_PATH.is_file(), f"Missing E2 portable zip: {ZIP_PATH}"
    assert SHA_PATH.is_file(), f"Missing E2 sha256 file: {SHA_PATH}"
    actual_sha = _sha256_file(ZIP_PATH)
    expected_sha = SHA_PATH.read_text(encoding="utf-8").strip().split()[0]
    assert actual_sha == expected_sha, f"E2 zip SHA-256 mismatch: {actual_sha} != {expected_sha}"

    browser_exe = _find_browser_executable()
    OUT_E3.mkdir(parents=True, exist_ok=True)

    verify_work = OUT_E3 / "_verify_work"
    if verify_work.exists():
        shutil.rmtree(verify_work)
    verify_work.mkdir(parents=True, exist_ok=True)

    tmp_d = verify_work / "tmp"
    data_dir = verify_work / "E3 便携多智能体 数据"
    unpack_dir = verify_work / "E3 解压验证目录"
    for d in (tmp_d, data_dir, unpack_dir):
        d.mkdir(parents=True, exist_ok=True)

    mock_state = DeterministicLoopbackModelState()
    mock_srv, mock_port = _start_mock_openai_server(mock_state)
    mock_base_url = f"http://127.0.0.1:{mock_port}/v1"

    try:
        # Unpack E2 portable zip untouched into D: directory
        with zipfile.ZipFile(ZIP_PATH) as zf:
            zf.extractall(unpack_dir)
        exe_path = unpack_dir / "ProbeLab-Windows-x64" / "ProbeLab.exe"
        assert exe_path.is_file()

        port1 = _find_free_port()
        base_url = f"http://127.0.0.1:{port1}"
        proc1 = _start_portable(exe_path, port1, data_dir, tmp_d)

        console_errors: list[str] = []
        page_errors: list[str] = []
        unexpected_http_errors: list[str] = []
        expected_4xx_seen = {"n": 0}

        try:
            health1 = _wait_health(base_url, proc1)
            assert health1["app"] == "probelab" and health1["frozen"] is True

            # 1. Configure frozen ProbeLab via PUBLIC PUT /api/config (zero DB writes!)
            code, cfg_res = _http_req(
                f"{base_url}/api/config",
                method="PUT",
                payload={
                    "theme": "light",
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
            assert cfg_res["config"]["chat"]["has_api_key"] is True
            assert cfg_res["config"]["chat"]["model"] == MOCK_MODEL

            # 2. Create project + 3-block DAG plan via PUBLIC REST API
            code, proj_res = _http_req(
                f"{base_url}/api/projects",
                method="POST",
                payload={"name": "E3 便携多智能体调度项目", "description": "虚构催化任务用于验证打包后真实 HTTP 调度与盲审"},
            )
            assert code == 200, proj_res
            project_id = proj_res["project"]["id"]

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
                f"{base_url}/api/plans",
                method="POST",
                payload={
                    "project_id": project_id,
                    "title": "E3 并行消融与盲审方案",
                    "goal": "验证两项就绪块并行执行、依赖门控、返工隔离与下游盲审",
                    "blocks": plan_blocks,
                },
            )
            assert code == 200, plan_res
            plan_id = plan_res["plan"]["id"]

            # Premature execution of dependent block MUST be rejected (HTTP 400)
            pre_code, _pre_body = _http_req(
                f"{base_url}/api/plans/{plan_id}/blocks/blk_review/execute",
                method="POST",
                payload={"permission_mode": "workspace"},
            )
            assert pre_code == 400, f"Dependent block should be rejected before deps pass, got {pre_code}"

            # 3. Drive Edge UI: select project -> Plan Weave -> Export to Board -> Confirm batch dispatch (2 ready)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_exe, headless=True)
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()

                def _on_resp(r):
                    if r.status >= 400:
                        unexpected_http_errors.append(f"{r.status} {r.url}")

                page.on("response", _on_resp)
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                page.goto(base_url + "/", wait_until="networkidle")
                skip_btn = page.get_by_role("button", name="跳过")
                if skip_btn.count() > 0:
                    try:
                        skip_btn.first.click(timeout=1200)
                    except Exception:
                        pass

                # Select project via ProjectHub
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=15000)
                proj_select.select_option(project_id)

                # Open Plan Weave -> Export Board
                page.get_by_role("button", name="方案编排").first.click()
                page.get_by_text("E3 并行消融与盲审方案").first.wait_for(state="visible", timeout=15000)
                page.get_by_role("button", name="导出看板").click()

                board_root = page.get_by_test_id("research-board")
                board_root.wait_for(state="visible", timeout=15000)
                board_root.get_by_text("并行任务A · 基线特征核验").first.wait_for(state="visible", timeout=15000)
                assert board_root.locator('[data-testid="board-card"]').count() == 3

                # Verify dependent review card is disabled before prerequisites pass
                rev_card = _card_by_title(board_root, "下游独立盲审门控 (--isolated)")
                assert rev_card.get_by_role("button", name="启动执行").is_disabled()

                # Open "运行就绪任务" modal and confirm batch dispatch of the 2 ready blocks!
                board_root.get_by_test_id("open-run-ready-btn").click()
                modal = page.get_by_test_id("run-ready-modal")
                modal.wait_for(state="visible", timeout=10000)
                modal.get_by_text("预计本次派发（2 项）").wait_for(state="visible", timeout=10000)
                modal.get_by_role("button", name="确认派发 (2 项)").click()
                modal.wait_for(state="hidden", timeout=15000)

                review_col = board_root.get_by_test_id("board-col-review")
                todo_col = board_root.get_by_test_id("board-col-todo")
                done_col = board_root.get_by_test_id("board-col-done")

                # Wait for BOTH parallel tasks to finish via real HTTP & land in Review column!
                card_a_rev = _card_by_title(review_col, "并行任务A · 基线特征核验")
                card_b_rev = _card_by_title(review_col, "并行任务B · 消融误差统计")
                card_a_rev.wait_for(state="visible", timeout=30000)
                card_b_rev.wait_for(state="visible", timeout=30000)

                # Assert REAL HTTP concurrency barrier passed & requests overlapped!
                assert mock_state.barrier_passed is True, f"Parallel barrier did NOT pass: {mock_state.barrier_error}"
                assert mock_state.max_in_flight >= 2, f"Expected max_in_flight >= 2, got {mock_state.max_in_flight}"
                assert mock_state.counts_by_tag.get("blk_a") == 1
                assert mock_state.counts_by_tag.get("blk_b") == 1
                assert mock_state.counts_by_tag.get("blk_review", 0) == 0

                # Duplicate execute on already in_review block MUST be rejected (HTTP 409) & trigger 0 model calls
                dup_code, _ = _http_req(
                    f"{base_url}/api/plans/{plan_id}/blocks/blk_a/execute",
                    method="POST",
                    payload={"permission_mode": "workspace"},
                )
                assert dup_code == 409, f"Duplicate execute on in_review block should return 409, got {dup_code}"
                assert mock_state.counts_by_tag.get("blk_a") == 1

                # Rework Task A -> rerun -> verify only Round-2 evidence enters downstream blind review!
                card_a_rev.get_by_role("button", name="打回返工").click()
                card_a_rev.get_by_label("返工意见").fill(f"请补充 5 种子误差区间与确认标识 {REWORK_TOKEN_A2}")
                card_a_rev.get_by_role("button", name="确认打回返工").click()

                card_a_todo = _card_by_title(todo_col, "并行任务A · 基线特征核验")
                card_a_todo.wait_for(state="visible", timeout=15000)
                # While Task A is in rework, Task B passes, yet downstream review STILL stays gated!
                card_b_rev.get_by_role("button", name="审阅通过").click()
                _card_by_title(done_col, "并行任务B · 消融误差统计").wait_for(state="visible", timeout=15000)
                assert _card_by_title(todo_col, "下游独立盲审门控 (--isolated)").get_by_role("button", name="启动执行").is_disabled()

                # Retry Task A via Edge UI
                card_a_todo.get_by_role("button", name="重试执行").click()
                card_a_rev2 = _card_by_title(review_col, "并行任务A · 基线特征核验")
                card_a_rev2.wait_for(state="visible", timeout=30000)
                assert mock_state.counts_by_tag.get("blk_a") == 2
                assert mock_state.rework_prompt_saw_feedback is True

                # Pass Task A -> downstream blind review unlocks automatically!
                card_a_rev2.get_by_role("button", name="审阅通过").click()
                _card_by_title(done_col, "并行任务A · 基线特征核验").wait_for(state="visible", timeout=15000)

                rev_unlocked = _card_by_title(todo_col, "下游独立盲审门控 (--isolated)")
                rev_unlocked.get_by_text("就绪", exact=True).wait_for(state="visible", timeout=15000)
                assert not rev_unlocked.get_by_role("button", name="启动执行").is_disabled()

                # Execute downstream blind review via Edge UI!
                rev_unlocked.get_by_role("button", name="启动执行").click()
                rev_in_review = _card_by_title(review_col, "下游独立盲审门控 (--isolated)")
                rev_in_review.wait_for(state="visible", timeout=30000)
                assert mock_state.counts_by_tag.get("blk_review") == 1
                assert mock_state.review_prompt_checks == {
                    "has_a_round2_final": True,
                    "has_b_round1_final": True,
                    "excludes_a_round1_stale": True,
                }, f"Downstream blind review prompt evidence mismatch: {mock_state.review_prompt_checks}"

                # Pass downstream blind review -> all 3 cards in Done column!
                rev_in_review.get_by_role("button", name="审阅通过").click()
                _card_by_title(done_col, "下游独立盲审门控 (--isolated)").wait_for(state="visible", timeout=15000)
                assert done_col.locator('[data-testid="board-card"]').count() == 3

                page.wait_for_timeout(200)
                page.screenshot(path=str(OUT_E3 / "01-wide-e3-board-passed-light.png"), full_page=False)
                browser.close()

            # Record total HTTP model calls BEFORE restart!
            calls_before_restart = mock_state.total_chat_requests
        finally:
            _stop_portable(proc1, port1)

        # 4. Restart unpacked ProbeLab.exe on a fresh port with SAME data_dir -> verify persistence & ZERO auto-replay!
        port2 = _find_free_port()
        base_url2 = f"http://127.0.0.1:{port2}"
        proc2 = _start_portable(exe_path, port2, data_dir, tmp_d)
        try:
            health2 = _wait_health(base_url2, proc2)
            assert health2["frozen"] is True
            time.sleep(1.0)
            assert mock_state.total_chat_requests == calls_before_restart, (
                f"Auto-replay detected after restart! {mock_state.total_chat_requests} != {calls_before_restart}"
            )

            code, plan_after = _http_req(f"{base_url2}/api/plans/{plan_id}")
            assert code == 200
            statuses = {b["id"]: b["status"] for b in plan_after["plan"]["blocks"]}
            assert statuses == {"blk_a": "passed", "blk_b": "passed", "blk_review": "passed"}, statuses

            # 5. Independent Mission path: incomplete model review MUST NOT enter knowledge base;
            # valid model review WRITES 1 verified_finding card AND rejects duplicate review/write!
            code, m_res = _http_req(
                f"{base_url2}/api/missions",
                method="POST",
                payload={
                    "project_id": project_id,
                    "title": "E3 冲刺模型盲审与知识入库验证",
                    "objective": f"[{TASK_TAG_MISSION}] 验证模型盲审不完整拒入库、有效裁定可入库且不可重复写入",
                    "template": "custom",
                },
            )
            assert code == 200, m_res
            mission_id = m_res["mission"]["id"]
            sprint_id = m_res["mission"]["sprints"][0]["id"]

            # Sign contract via public PUT /api/missions/sprints/{sprint_id}/contract
            criteria = [
                {"id": "c1", "label": "定量指标与显著性", "check": "汇报 MAE 均值±标准差与 p 值", "threshold": "含均值与 p 值", "required": True},
                {"id": "c2", "label": "局限性披露", "check": "明确列出实验局限性", "threshold": "含局限分析", "required": True},
            ]
            code, c_res = _http_req(
                f"{base_url2}/api/missions/sprints/{sprint_id}/contract",
                method="PUT",
                payload={"criteria": criteria, "status": "agreed", "note": "E3 验收签署契约"},
            )
            assert code == 200 and c_res["contract"]["status"] == "agreed", c_res

            # Attempt #1 -> run generator via real HTTP
            code, run1_res = _http_req(
                f"{base_url2}/api/missions/sprints/{sprint_id}/run",
                method="POST",
                payload={"extra_instruction": f"请带上 {TASK_TAG_MISSION} 执行第 1 轮冲刺"},
            )
            assert code == 200, run1_res
            sp_att1 = _wait_sprint_attempt_completed(base_url2, mission_id, sprint_id, min_attempt=1)
            assert sp_att1["latest_attempt"]["status"] == "completed"

            # Path A: Incomplete model review (missing required c2) -> MUST NOT pass or enter knowledge base!
            mock_state.mission_eval_mode = "incomplete"
            code, ev_inc = _http_req(
                f"{base_url2}/api/missions/sprints/{sprint_id}/evaluate",
                method="POST",
                payload={"mode": "auto"},
            )
            assert code == 200, ev_inc
            assert ev_inc["evaluation"]["overall_passed"] is False
            assert str(ev_inc["evaluation"]["evaluator_mode"]).startswith("llm_blind_error:")
            code, kb_after_inc = _http_req(f"{base_url2}/api/projects/{project_id}/knowledge")
            assert code == 200
            mission_cards_inc = [
                c for c in kb_after_inc.get("cards", [])
                if c.get("card_type") == "verified_finding" and "mission_passed" in (c.get("tags") or [])
            ]
            assert len(mission_cards_inc) == 0, f"Incomplete model review leaked into knowledge base: {mission_cards_inc}"

            # Path B: Re-run attempt #2 -> valid model review -> WRITES 1 confirmed verified_finding card!
            code, run2_res = _http_req(
                f"{base_url2}/api/missions/sprints/{sprint_id}/run",
                method="POST",
                payload={"extra_instruction": f"请带上 {TASK_TAG_MISSION} 执行第 2 轮冲刺"},
            )
            assert code == 200, run2_res
            sp_att2 = _wait_sprint_attempt_completed(base_url2, mission_id, sprint_id, min_attempt=2)
            assert sp_att2["latest_attempt"]["status"] == "completed"

            mock_state.mission_eval_mode = "valid"
            code, ev_ok = _http_req(
                f"{base_url2}/api/missions/sprints/{sprint_id}/evaluate",
                method="POST",
                payload={"mode": "auto"},
            )
            assert code == 200, ev_ok
            assert ev_ok["evaluation"]["overall_passed"] is True
            assert ev_ok["evaluation"]["evaluator_mode"] == f"llm_blind:{MOCK_MODEL}"

            code, kb_after_ok = _http_req(f"{base_url2}/api/projects/{project_id}/knowledge")
            assert code == 200
            mission_cards_ok = [
                c for c in kb_after_ok.get("cards", [])
                if c.get("card_type") == "verified_finding" and "mission_passed" in (c.get("tags") or [])
            ]
            assert len(mission_cards_ok) == 1, f"Expected 1 verified mission card, got {len(mission_cards_ok)}"
            assert mission_cards_ok[0]["review_state"] == "confirmed"
            assert mission_cards_ok[0]["verification_source"] == "mission_llm_blind"

            # Duplicate automatic evaluation on already-passed attempt MUST be rejected (HTTP 409) & not duplicate card!
            dup_ev_code, _ = _http_req(
                f"{base_url2}/api/missions/sprints/{sprint_id}/evaluate",
                method="POST",
                payload={"mode": "auto"},
            )
            assert dup_ev_code == 409, f"Duplicate sprint evaluation should return 409, got {dup_ev_code}"
            code, kb_after_dup = _http_req(f"{base_url2}/api/projects/{project_id}/knowledge")
            assert code == 200
            mission_cards_dup = [
                c for c in kb_after_dup.get("cards", [])
                if c.get("card_type") == "verified_finding" and "mission_passed" in (c.get("tags") or [])
            ]
            assert len(mission_cards_dup) == 1

            # 6. Verify authoritative UI state after restart in Edge (ResearchBoard + MissionsStudio + ProjectHub Knowledge)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_exe, headless=True)
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                page.on("response", lambda r: unexpected_http_errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                page.goto(base_url2 + "/", wait_until="networkidle")
                page.get_by_role("button", name="项目总控").first.click()
                proj_select = page.get_by_label("选择科研项目")
                proj_select.wait_for(state="visible", timeout=15000)
                proj_select.select_option(project_id)

                # Verify confirmed knowledge card visible in ProjectHub (authoritative state)
                page.get_by_text("冲刺验收通过：E3 冲刺模型盲审与知识入库验证").first.wait_for(state="visible", timeout=15000)
                page.wait_for_timeout(200)
                page.screenshot(path=str(OUT_E3 / "03-wide-e3-knowledge-verified-light.png"), full_page=False)

                # Verify MissionsStudio shows passed sprint & blind model review history
                page.get_by_role("button", name="科研冲刺").first.click()
                page.get_by_text("E3 冲刺模型盲审与知识入库验证").first.wait_for(state="visible", timeout=15000)
                page.get_by_text("已通过").first.wait_for(state="visible", timeout=10000)
                page.wait_for_timeout(200)
                page.screenshot(path=str(OUT_E3 / "02-wide-e3-mission-passed-light.png"), full_page=False)

                # Verify ResearchBoard still shows all 3 passed cards after restart
                page.get_by_role("button", name="科研看板").first.click()
                board_root = page.get_by_test_id("research-board")
                board_root.wait_for(state="visible", timeout=15000)
                board_select = board_root.get_by_label("选择科研看板")
                page.wait_for_function(
                    "() => {"
                    " const el = document.querySelector('[aria-label=\"选择科研看板\"]');"
                    " return Boolean(el && Array.from(el.options).some(o => o.text.includes('E3 并行消融与盲审方案')));"
                    "}",
                    timeout=10000,
                )
                val = board_select.evaluate(
                    "el => { const o = Array.from(el.options).find(x => x.text.includes('E3 并行消融与盲审方案')); return o ? o.value : ''; }"
                )
                assert val
                board_select.select_option(val)
                assert board_root.get_by_test_id("board-col-done").locator('[data-testid="board-card"]').count() == 3

                browser.close()

            assert not unexpected_http_errors, f"Unexpected HTTP >=400: {unexpected_http_errors}"
            assert not console_errors, f"Browser console errors: {console_errors}"
            assert not page_errors, f"Browser page errors: {page_errors}"
            assert not (tmp_d / "_isolated_user_home" / "AppData" / "Local" / "ProbeLab").exists()
        finally:
            _stop_portable(proc2, port2)

        # Compute exact overlap duration between Round-1 blk_a and blk_b requests
        r_a1 = next(r for r in mock_state.records if r["tag"] == "blk_a" and r["attempt"] == 1)
        r_b1 = next(r for r in mock_state.records if r["tag"] == "blk_b" and r["attempt"] == 1)
        overlap_ms = round(max(0.0, min(r_a1["t_exit"], r_b1["t_exit"]) - max(r_a1["t_enter"], r_b1["t_enter"])) * 1000.0, 1)
        assert overlap_ms > 50.0, f"Expected measurable concurrent overlap, got {overlap_ms} ms"

        result = {
            "ok": True,
            "browser": Path(browser_exe).name,
            "verified_zip": "runtime/release-e2/candidate-v2.0.0/ProbeLab-Windows-x64.zip",
            "verified_zip_sha256": actual_sha,
            "verified_zip_bytes": ZIP_PATH.stat().st_size,
            "concurrency": {
                "barrier_passed": mock_state.barrier_passed,
                "max_in_flight_model_requests": mock_state.max_in_flight,
                "round1_overlap_ms": overlap_ms,
                "blk_a_round1_duration_ms": r_a1["duration_ms"],
                "blk_b_round1_duration_ms": r_b1["duration_ms"],
            },
            "request_counts_by_tag": mock_state.counts_by_tag,
            "total_chat_requests": mock_state.total_chat_requests,
            "calls_before_restart": calls_before_restart,
            "zero_auto_replay_on_restart": True,
            "rework_prompt_saw_feedback": mock_state.rework_prompt_saw_feedback,
            "downstream_blind_review_checks": mock_state.review_prompt_checks,
            "mission_checks": {
                "incomplete_review_blocked_from_knowledge": True,
                "valid_review_wrote_single_verified_card": True,
                "duplicate_evaluate_rejected_409_no_dup_card": True,
            },
            "request_timeline": mock_state.records,
            "screenshots": [
                "runtime/release-e3/01-wide-e3-board-passed-light.png",
                "runtime/release-e3/02-wide-e3-mission-passed-light.png",
                "runtime/release-e3/03-wide-e3-knowledge-verified-light.png",
            ],
        }
        (OUT_E3 / "e3-verify-result.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(json.dumps(result, ensure_ascii=False))
    finally:
        mock_srv.shutdown()
        mock_srv.server_close()
        shutil.rmtree(verify_work, ignore_errors=True)


if __name__ == "__main__":
    main()
