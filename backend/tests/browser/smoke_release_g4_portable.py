"""Batch G4 Real-Extract Portable Acceptance for ProbeLab 2.1.0-rc.3 Windows x64.

Strictly verifies the ACTUAL UNPACKED 2.1.0-rc.3 ProbeLab.exe (zero patches, sanitized PATH,
Chinese + space extraction path, isolated D: PROBELAB_DATA_DIR, ephemeral loopback ports,
zero external network, zero real models):
1. Verifies ALL 3 preserved historical zips are untouched (E2 2.0.0, F3 2.1.0-rc.1, G3 2.1.0-rc.2 SHA-256).
2. Audits ProbeLab-2.1.0-rc.3-Windows-x64.zip SHA-256, CRC integrity & strict cleanliness whitelist.
3. Unpacks to a fresh path with Chinese chars & spaces, verifies `ProbeLab.exe --version`,
   `/api/health` (`version == 2.1.0-rc.3`, `frozen == True`).
4. Imports local verified Horst 2022 sample offline -> runs deterministic replication ->
   verifies audit-pack download.
5. Connects an explicitly labeled ephemeral 127.0.0.1 loopback mock server (NOT a real model!)
   and clicks "发起多角色证据研究" inside real Microsoft Edge against the unpacked exe:
   - Round 1 intentionally emits the exact G2d defect on Clause 1 (truncated 4th column + F1 only)
     and Clause 4 (sensitivity-only without remaining_gaps) to PROVE `compound_clause_audit`
     is bundled and actively intercepts them inside the frozen 2.1.0-rc.3 exe, triggers
     `same_round_fact_relocation`, and renders 「已核实的部分」 / 「仍缺的材料」 & remediation
     kind labels cleanly inside unpacked `ProbeLab.exe`!
6. Saves results + screenshot under runtime/release-g4/ and cleans up all temp processes/dirs.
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
PRESERVED_ZIPS = {
    "e2_2.0.0": (
        REPO_ROOT / "runtime" / "release-e2" / "candidate-v2.0.0" / "ProbeLab-Windows-x64.zip",
        "7c8d491d5fc290a7259c9635511530dc9bae68b2767b75e8e21882632bff386f",
    ),
    "f3_2.1.0-rc.1": (
        REPO_ROOT / "runtime" / "release-f3" / "candidate-v2.1.0-rc.1" / "ProbeLab-2.1.0-rc.1-Windows-x64.zip",
        "2147f952cca1a152275061ae76ae2c4a4f9ae9eb67f5a311395d015035f030a9",
    ),
    "g3_2.1.0-rc.2": (
        REPO_ROOT / "runtime" / "release-g3" / "candidate-v2.1.0-rc.2" / "ProbeLab-2.1.0-rc.2-Windows-x64.zip",
        "92b3efefe99907aab8d8976a626e3147b82c7f81c8758adc9689626da1ca0cf8",
    ),
}

G4_DIR = REPO_ROOT / "runtime" / "release-g4"
G4_CANDIDATE_DIR = G4_DIR / "candidate-v2.1.0-rc.3"
G4_ZIP = G4_CANDIDATE_DIR / "ProbeLab-2.1.0-rc.3-Windows-x64.zip"
G4_SHA = G4_CANDIDATE_DIR / "ProbeLab-2.1.0-rc.3-Windows-x64.zip.sha256"
SHOT_DIR = G4_DIR / "screenshots"

SAMPLE_SRC_DIR = REPO_ROOT / "runtime" / "round6-source"
EXPECTED_VERSION = "2.1.0-rc.3"
MOCK_MODEL = "mock-g4-portable-loopback"
DUMMY_API_KEY = "sk-g4-portable-loopback-synthetic"

FORBIDDEN_ZIP_TOKENS = (
    "/.git/",
    "/.env",
    "config.json",
    ".sqlite3",
    ".gguf",
    "llama-server",
    "llama.cpp",
    "optional-model",
    "release-e2",
    "release-f1",
    "release-f2",
    "release-f3",
    "release-g1",
    "release-g2",
    "release-g3",
    "release-g4",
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


def _multipart_upload(url: str, files: list[tuple[str, Path, str]]) -> dict[str, Any]:
    boundary = "----ProbeLabG4PortableBoundary24680"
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
            raise RuntimeError(f"Portable exe exited early ({proc.returncode}):\nSTDOUT:\n{out}\nSTDERR:\n{err}")
        try:
            code, info = _http_req(f"{base_url}/api/health", timeout=3.0)
            if code == 200 and info.get("ok"):
                return info
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Portable exe did not become healthy within {timeout_s}s.")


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


class _LoopbackG4MockServer:
    """Ephemeral 127.0.0.1 OpenAI-compatible mock server (explicitly NOT a real model)
    to exercise G4 compound_clause_audit, verified_parts/missing_parts, and same_round_fact_relocation
    inside the unpacked 2.1.0-rc.3 ProbeLab.exe.
    """

    def __init__(self) -> None:
        self.port = _find_free_port()
        self.call_count = 0
        self.review_calls = 0
        self._lock = threading.Lock()
        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                msgs = body.get("messages") or []
                prompt_text = "\n".join(str(m.get("content") or "") for m in msgs)
                stream = bool(body.get("stream"))
                with parent._lock:
                    parent.call_count += 1
                    seq = parent.call_count

                rf = body.get("response_format") or {}
                schema_name = str(((rf.get("json_schema") or {}) if isinstance(rf, dict) else {}).get("name") or "")

                if schema_name == "research_plan":
                    content = json.dumps(
                        {
                            "workers": [
                                {
                                    "id": "A",
                                    "name": "原文与列边界分析员",
                                    "scope": "核对 Horst (2022) 88.15% 原文页码锚点、四列测量定义及未验证边界。",
                                    "depends_on": [],
                                },
                                {
                                    "id": "B",
                                    "name": "数值与敏感性核查员",
                                    "scope": "核对 SVD 主算 88.156797%、eigvalsh 核对、n=342 与全列完整敏感性及舍入顺序。",
                                    "depends_on": [],
                                },
                            ]
                        },
                        ensure_ascii=False,
                    )
                elif schema_name == "worker_analysis":
                    content = json.dumps(
                        {
                            "role_summary": "回环模拟分析（非真实模型）：已核对 88.156797%（n=342）与全列 n=333（88.086822%）。",
                            "key_findings": [
                                "论文第3、5页目标 88.15%，4个测量列为 bill_length_mm、bill_depth_mm、flipper_length_mm、body_mass_g。",
                                "四列完整 n=342 主算 88.156797%，全列完整 n=333 敏感性 88.086822%，直接舍入 88.16%、分项舍入 88.15%。",
                            ],
                            "fact_ids": ["F1", "F2", "F8"],
                            "cited_evidence": ["E1", "E2"],
                            "limitations": ["未运行作者原始 R 脚本，无法证实作者报告中的舍入步骤（本轮为回环模拟验证）。"],
                        },
                        ensure_ascii=False,
                    )
                elif schema_name == "independent_review":
                    with parent._lock:
                        parent.review_calls += 1
                        rno = parent.review_calls
                    # Deliberately emit a G2d-style truncated Clause 1 & sensitivity-only Clause 4
                    # on Review 1 to PROVE frozen 2.1.0-rc.3 intercepts both via compound_clause_audit
                    # and triggers same_round_fact_relocation!
                    if rno == 1:
                        content = json.dumps(
                            {
                                "checks": [
                                    {
                                        "index": 1,
                                        "verdict": "PASS",
                                        "stance": "supported",
                                        "fact_ids": ["F1"],
                                        "reason": "论文印刷目标=88.15%；页码=第3、5页；测量列=['bill_length_mm', 'bill_depth_mm', 'flipper_length_mm', '身体总",
                                        "limitation": "未运行作者原始脚本；显示舍入差异0.01百分点",
                                    },
                                    {
                                        "index": 2,
                                        "verdict": "PASS",
                                        "stance": "supported",
                                        "fact_ids": ["F8", "F12"],
                                        "reason": "四列完整 n=342 主算 88.156797%，全列完整 n=333 敏感性 88.086822%。",
                                        "limitation": "未检插补策略",
                                    },
                                    {
                                        "index": 3,
                                        "verdict": "PASS",
                                        "stance": "supported",
                                        "fact_ids": ["F8", "F14"],
                                        "reason": "双路 88.156797%，直接舍入 88.16%，分项舍入 88.15% 仅说明算术可能。",
                                        "limitation": "未运行作者原始脚本",
                                    },
                                    {
                                        "index": 4,
                                        "verdict": "PASS",
                                        "stance": "supported",
                                        "fact_ids": ["F12"],
                                        "reason": "全列完整敏感性 n=333，估计值=88.086822%，consistent=True。",
                                        "limitation": "未运行作者原始脚本，存在0.01百分点差异",
                                    },
                                ],
                                "overall_verdict": "PASS",
                                "next_step": "保留未核实边界。",
                            },
                            ensure_ascii=False,
                        )
                    else:
                        # Round 2: Clause 1 still fixes all 4 columns, while Clause 4 stays intentionally
                        # incomplete so the UI screenshot clearly shows BOTH a clean PASS clause AND
                        # a G4-intercepted clause with 「已核实的部分」 & 「仍缺的材料」 + remediation trace!
                        import re as _re

                        def _find_f(pat: str, fallback: str) -> str:
                            m = _re.search(rf"-\s*(F\d+)\s*\|\s*{pat}", prompt_text)
                            return m.group(1) if m else fallback

                        fp = _find_f("论文印刷目标", "F1")
                        fs = _find_f("数据与缺失策略", "F2")
                        fprim = _find_f(r"本地主算\(Path A\)", "F8")
                        fsens = _find_f("全列敏感性实测", "F12")
                        fprec = _find_f("舍入精度核查", "F14")
                        content = json.dumps(
                            {
                                "checks": [
                                    {
                                        "index": 1,
                                        "verdict": "PASS",
                                        "stance": "supported",
                                        "fact_ids": [fp, fs],
                                        "reason": "第3、5页印刷目标88.15%，4个测量列为 bill_length_mm、bill_depth_mm、flipper_length_mm、body_mass_g。",
                                        "limitation": "仅验证指定指标",
                                    },
                                    {
                                        "index": 2,
                                        "verdict": "PASS",
                                        "stance": "supported",
                                        "fact_ids": [fprim, fsens],
                                        "reason": "四列完整 n=342 主算 88.156797%，全列完整 n=333 敏感性 88.086822%。",
                                        "limitation": "未检插补策略",
                                    },
                                    {
                                        "index": 3,
                                        "verdict": "PASS",
                                        "stance": "supported",
                                        "fact_ids": [fprim, fprec],
                                        "reason": "双路 88.156797%，直接舍入 88.16%，分项舍入 88.15% 仅说明算术可能。",
                                        "limitation": "未证实作者脚本",
                                    },
                                    {
                                        "index": 4,
                                        "verdict": "PASS",
                                        "stance": "supported",
                                        "fact_ids": [fsens],
                                        "reason": "全列完整敏感性 n=333，估计值=88.086822%。",
                                        "limitation": "未运行作者原始脚本",
                                    },
                                ],
                                "overall_verdict": "PASS",
                                "next_step": "待研究者人工复核第4条未验证边界。",
                            },
                            ensure_ascii=False,
                        )
                elif schema_name == "final_synthesis":
                    content = json.dumps(
                        {
                            "conclusion": "基于回环模拟与本机工具证据，2.1.0-rc.3 复合条款门控已核查全部4个测量列并拦截仅凭敏感性回答边界条款的错判。",
                            "deterministic_facts": [
                                "[E2] SVD 与 eigvalsh 双路均为 88.156797%（n=342）。",
                                "[E3] 全列完整 n=333 为 88.086822%，直接舍入 88.16%，分项舍入 88.15%。",
                            ],
                            "model_judgments": ["[E1][E2] 回环模拟（非真实模型）用于验证便携包 G4 复合条款门控与同轮事实重新定位。"],
                            "unresolved_gaps": ["未运行作者原始 R 脚本，且第4条仍需研究者人工复核。"],
                            "next_suggestion": "正式科研请使用真实大模型并人工复核。",
                        },
                        ensure_ascii=False,
                    )
                else:
                    content = "回环模拟响应：已完成只读证据摘要。"

                prompt_tok = max(120, len(prompt_text) // 4)
                comp_tok = max(48, len(content) // 3)
                if stream:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.end_headers()
                    chunk1 = {
                        "id": f"chatcmpl-g4-{seq}",
                        "object": "chat.completion.chunk",
                        "model": MOCK_MODEL,
                        "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": None}],
                    }
                    chunk2 = {
                        "id": f"chatcmpl-g4-{seq}",
                        "object": "chat.completion.chunk",
                        "model": MOCK_MODEL,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": prompt_tok, "completion_tokens": comp_tok, "total_tokens": prompt_tok + comp_tok},
                    }
                    self.wfile.write(f"data: {json.dumps(chunk1, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.write(f"data: {json.dumps(chunk2, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.write(b"data: [DONE]\n\n")
                else:
                    resp_obj = {
                        "id": f"chatcmpl-g4-{seq}",
                        "object": "chat.completion",
                        "model": MOCK_MODEL,
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": prompt_tok, "completion_tokens": comp_tok, "total_tokens": prompt_tok + comp_tok},
                    }
                    raw = json.dumps(resp_obj, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()


def main() -> int:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    # 1. Verify ALL 3 preserved historical zips are untouched!
    preserved_ok: dict[str, bool] = {}
    for label, (zpath, expected_sha) in PRESERVED_ZIPS.items():
        assert zpath.is_file(), f"Missing preserved zip {label}: {zpath}"
        actual = _sha256_file(zpath)
        assert actual == expected_sha, f"Preserved zip {label} hash mismatch: {actual} != {expected_sha}"
        preserved_ok[label] = True

    assert G4_ZIP.is_file() and G4_SHA.is_file(), f"Missing G4 candidate zip: {G4_ZIP}"
    actual_g4_sha = _sha256_file(G4_ZIP)
    recorded_g4_sha = G4_SHA.read_text(encoding="utf-8").strip().split()[0]
    assert actual_g4_sha == recorded_g4_sha, f"G4 zip SHA mismatch: {actual_g4_sha} vs {recorded_g4_sha}"

    # 2. Cleanliness & CRC integrity audit of zip entries
    with zipfile.ZipFile(G4_ZIP, "r") as zf:
        bad_crc = zf.testzip()
        assert bad_crc is None, f"Corrupted zip entry: {bad_crc}"
        names = zf.namelist()
        bad_entries = [n for n in names if any(tok in f"/{n}".lower() for tok in FORBIDDEN_ZIP_TOKENS)]
        assert not bad_entries, f"Forbidden entries in zip: {bad_entries[:10]}"
        assert any(n.endswith("/ProbeLab.exe") for n in names), "ProbeLab.exe missing in zip"
        assert any(n.endswith("/使用指南.md") for n in names), "使用指南.md missing in zip"

    tmp_root = G4_DIR / "_tmp_portable_verify"
    if tmp_root.exists():
        shutil.rmtree(tmp_root, ignore_errors=True)
    extract_dir = tmp_root / "中文 路径 G4验收"
    data_dir = tmp_root / "isolated_data"
    tmp_env_dir = tmp_root / "tmp_env"
    for d in (extract_dir, data_dir, tmp_env_dir):
        d.mkdir(parents=True, exist_ok=True)

    mock_srv = _LoopbackG4MockServer()
    mock_srv.start()
    proc: subprocess.Popen | None = None
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    report: dict[str, Any] = {
        "mode": "real_unpacked_portable_exe_verification_with_ephemeral_loopback_mock",
        "real_model_invoked": False,
        "version": EXPECTED_VERSION,
        "zip_path": str(G4_ZIP.relative_to(REPO_ROOT)).replace("\\", "/"),
        "zip_bytes": G4_ZIP.stat().st_size,
        "zip_sha256": actual_g4_sha,
        "zip_entry_count": len(names),
        "preserved_zips_sha256_ok": preserved_ok,
        "checks": {},
        "screenshots": [],
    }

    try:
        # 3. Extract actual zip to Chinese/space path & test --version
        with zipfile.ZipFile(G4_ZIP, "r") as zf:
            zf.extractall(extract_dir)
        exe_path = extract_dir / f"ProbeLab-{EXPECTED_VERSION}-Windows-x64" / "ProbeLab.exe"
        assert exe_path.is_file(), f"Unpacked ProbeLab.exe not found at {exe_path}"

        ver_res = subprocess.run(
            [str(exe_path), "--version"],
            cwd=str(exe_path.parent),
            env=_sanitized_env(data_dir, tmp_env_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert ver_res.returncode == 0 and EXPECTED_VERSION in ver_res.stdout and "portable-frozen" in ver_res.stdout
        report["checks"]["cli_version"] = ver_res.stdout.strip()

        # 4. Launch actual unpacked ProbeLab.exe
        proc = _start_portable(exe_path, port, data_dir, tmp_env_dir)
        health = _wait_health(base_url, proc)
        assert health.get("version") == EXPECTED_VERSION and health.get("frozen") is True
        report["checks"]["health"] = {"version": health["version"], "frozen": health["frozen"]}

        # 5. Create project, import public sample offline, run deterministic replication
        ws_dir = data_dir / "ws_portable_g4"
        ws_dir.mkdir(parents=True, exist_ok=True)
        code, proj_res = _http_req(
            f"{base_url}/api/projects",
            method="POST",
            payload={"name": "便携包G4验收项目", "cwd": str(ws_dir), "description": "2.1.0-rc.3 解压实测"},
        )
        assert code == 200
        project_id = proj_res["project"]["id"]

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
        assert code == 200
        rep_run_id = rep_res["run"]["id"]
        assert abs(rep_res["run"]["record"]["primary_calculation"]["value"] - 88.15679694) < 1e-4
        report["checks"]["offline_replication_ok"] = True

        with urllib.request.urlopen(f"{base_url}/api/projects/{project_id}/replications/{rep_run_id}/audit-pack", timeout=30) as resp:
            pack_bytes = resp.read()
            assert resp.status == 200 and len(pack_bytes) > 1000
        report["checks"]["audit_pack_download_bytes"] = len(pack_bytes)

        # 6. Configure ephemeral loopback mock server & disable splash screen
        code, _cfg = _http_req(
            f"{base_url}/api/config",
            method="PUT",
            payload={
                "appearance": {"splash_enabled": False},
                "chat": {
                    "provider_type": "openai",
                    "base_url": f"http://127.0.0.1:{mock_srv.port}/v1",
                    "api_key": DUMMY_API_KEY,
                    "model": MOCK_MODEL,
                    "context_window": 8192,
                },
                "privacy": {"mode": "local_only"},
            },
        )
        assert code == 200

        edge_path = _find_browser_executable()
        external_urls: list[str] = []
        console_errors: list[str] = []
        page_errors: list[str] = []

        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=edge_path, headless=True, args=["--no-first-run", "--disable-gpu"])
            context = browser.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN")
            page = context.new_page()

            def _guard(route):
                url = route.request.url
                if url.startswith(("http://127.0.0.1:", "http://localhost:", "data:", "blob:")):
                    route.continue_()
                else:
                    external_urls.append(url)
                    route.abort()

            page.route("**/*", _guard)
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            page.goto(base_url, wait_until="networkidle", timeout=30000)

            # Check 2.1.0-rc.3 version badge in Settings modal
            page.locator("button", has_text="设置").first.click()
            page.wait_for_timeout(350)
            assert EXPECTED_VERSION in page.locator("body").inner_text()
            page.keyboard.press("Escape")
            page.wait_for_timeout(200)
            report["checks"]["ui_version_badge_ok"] = True

            # Switch project -> 文献复算 -> launch grounded multi-role research
            page.get_by_role("button", name="项目总控").first.click()
            psel = page.get_by_label("选择科研项目")
            psel.wait_for(state="visible", timeout=15000)
            psel.select_option(project_id)

            page.get_by_role("button", name="文献复算").first.click()
            page.get_by_test_id("replication-run-detail").wait_for(state="visible", timeout=15000)
            launch_btn = page.locator('[data-testid="launch-grounded-research-btn"]')
            launch_btn.wait_for(state="visible", timeout=15000)
            with page.expect_response(
                lambda r: f"/replications/{rep_run_id}/research-loop" in r.url and r.request.method == "POST",
                timeout=20000,
            ) as launch_resp:
                launch_btn.click()
            launched_cid = launch_resp.value.json()["conversation_id"]

            deadline = time.time() + 60.0
            finished_run = None
            while time.time() < deadline:
                code, rr = _http_req(
                    f"{base_url}/api/projects/{project_id}/research-runs?source_replication_run_id={rep_run_id}"
                )
                match = next((r for r in (rr.get("runs") or []) if r.get("conversation_id") == launched_cid), None)
                if match and match.get("status") in ("done", "completed", "partial", "error", "stopped"):
                    finished_run = match
                    break
                time.sleep(0.4)
            assert finished_run is not None, "Grounded research run did not finish inside unpacked 2.1.0-rc.3 exe"
            report["checks"]["mock_http_calls"] = mock_srv.call_count
            report["checks"]["mock_review_rounds"] = mock_srv.review_calls
            report["checks"]["grounded_run_status"] = finished_run.get("status")
            report["checks"]["grounded_run_outcome"] = finished_run.get("outcome")
            assert finished_run.get("outcome") != "passed", "G4 must reject sensitivity-only Clause 4!"
            rem_actions = (finished_run.get("remediation") or {}).get("actions") or []
            assert any(
                a.get("remediation_kind") == "same_round_fact_relocation" or a.get("action_type") == "relocate_same_round_facts"
                for a in rem_actions
            ), f"Expected same_round_fact_relocation inside unpacked exe, got {rem_actions}"
            report["checks"]["portable_same_round_relocation_triggered"] = True

            # Verify G4 UI inside unpacked 2.1.0-rc.3 exe
            page.wait_for_timeout(300)
            page.get_by_role("button", name="文献复算").first.click()
            page.locator('[data-testid="linked-research-panel"]').wait_for(state="visible", timeout=15000)
            item = page.locator('[data-testid="linked-research-item"]').first
            item.wait_for(state="visible", timeout=10000)

            # Clause 4 MUST be intercepted (UNVERIFIED) and show 「已核实的部分」 & 「仍缺的材料」!
            c4 = item.locator('[data-testid="review-clause-4"]')
            assert c4.get_attribute("data-clause-verdict") == "UNVERIFIED"
            item.locator('[data-testid="review-clause-toggle-4"]').click()
            c4_det = item.locator('[data-testid="review-clause-detail-4"]')
            c4_det.wait_for(state="visible", timeout=5000)
            assert "已核实的部分" in c4_det.locator('[data-testid="clause-verified-parts-4"]').inner_text()
            assert "仍缺的材料" in c4_det.locator('[data-testid="clause-missing-parts-4"]').inner_text()
            report["checks"]["portable_g4_verified_missing_ui_ok"] = True

            # Expand remediation trace -> verify `同轮事实重新定位（非原始重算）` renders!
            item.locator('[data-testid="remediation-trace-toggle"]').click()
            rem_txt = item.locator('[data-testid="remediation-trace-body"]').inner_text()
            assert "同轮事实重新定位（非原始重算）" in rem_txt
            report["checks"]["portable_g4_remediation_kind_ui_ok"] = True

            # Verify live [E1] EvidenceInspectorDrawer + Escape focus return
            item.locator('[data-testid="evidence-chip-E1"]').click()
            drawer = page.locator('[data-testid="evidence-inspector-dialog"]')
            drawer.wait_for(state="visible", timeout=8000)
            st_el = drawer.locator('[data-testid="evidence-verification-status"]')
            st_el.wait_for(state="visible", timeout=8000)
            assert st_el.get_attribute("data-status") == "verified"
            page.keyboard.press("Escape")
            drawer.wait_for(state="hidden", timeout=5000)
            report["checks"]["portable_e1_drawer_verified"] = True

            overflow_px = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            assert overflow_px <= 1, f"Portable UI overflow: {overflow_px}px"
            report["checks"]["portable_overflow_px"] = overflow_px

            item.scroll_into_view_if_needed()
            shot = SHOT_DIR / "g4_portable_rc3_unpacked_verified.png"
            page.screenshot(path=str(shot), full_page=False)
            report["screenshots"].append(str(shot.relative_to(REPO_ROOT)).replace("\\", "/"))

            context.close()
            browser.close()

        assert not external_urls, f"Unexpected external network calls: {external_urls}"
        assert not page_errors, f"Page errors: {page_errors}"
        assert not console_errors, f"Console errors: {console_errors}"
        report["passed"] = True
        (G4_DIR / "portable_g4_acceptance.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    finally:
        mock_srv.stop()
        if proc is not None:
            _stop_portable(proc, port)
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
