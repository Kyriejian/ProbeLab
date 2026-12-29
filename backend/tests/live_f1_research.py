"""Opt-in F1 real-model multi-agent research loop verifier. NEVER collected or run by pytest.

Explicit invocations:
    # Local-only mode (recommended after gateway refusal; NEVER touches config.json or remote gateway):
    python backend/tests/live_f1_research.py --run --local-only

    # Optional flags:
    #   --out-dir runtime/release-f1/run-horst-pca-v2
    #   --max-calls 10

Strictly enforces all F1 governance boundaries:
- Read-only public inputs: runtime/round6-source/paper.pdf & penguins.csv (SHA-256 verified first).
- Isolated temporary PROBELAB_DATA_DIR on D: (never touches daily DB or user projects).
- In --local-only mode: NEVER reads runtime/research/runtime/config.json and NEVER calls any
  external gateway. Verifies runtime/optional-model GGUF + llama.cpp integrity, extracts
  llama-server.exe ONLY into the temporary work dir (never mutating runtime/optional-model/),
  and runs real local HTTP inference with qwen2.5-0.5b-instruct-q4_k_m.gguf (-np 2).
- Hard budget guard: MAX 10 remaining real local HTTP requests in --local-only mode (6 spent in
  preserved Round 1 run-horst-pca -> total <= 16), MAX 2 concurrent.
- Runs REAL product path: offline two-path replication -> Edge click on '发起多角色证据研究'
  (POST /api/projects/{pid}/replications/{run_id}/research-loop) -> controlled small-model mode
  (real ToolExecutor prepare [E1..E5] -> Planner -> concurrent Workers A & B -> independent
  Reviewer -> Writer) -> pending NEXT follow-up & pending knowledge candidate -> 3-layer
  incomplete-evidence negative control (including 1 real local GGUF Reviewer counterexample call)
  -> independent re-verification of key numbers.
- Writes sanitized F1_REPORT.md, f1_manifest.json, USAGE.md, and screenshots into the target
  output directory (never overwriting runtime/release-f1/run-horst-pca/).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
ROUND6_SOURCE = REPO_ROOT / "runtime" / "round6-source"
OPTIONAL_MODEL_DIR = REPO_ROOT / "runtime" / "optional-model"
GGUF_PATH = OPTIONAL_MODEL_DIR / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
LLAMA_ZIP_PATH = OPTIONAL_MODEL_DIR / "llama-b13544.zip"
DEFAULT_LOCAL_OUT_DIR = REPO_ROOT / "runtime" / "release-f1" / "run-horst-pca-v2"

EXPECTED_PDF_HASH = "ee079287d02c2222e73c71badd311beaa3f73bb0caaab3780aa8beb54e3d693c"
EXPECTED_CSV_HASH = "f204db2c753b0937caac3cb35258562c14f073e4bbc76be24b4c51ce22767a93"
EXPECTED_GGUF_HASH = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
FALLBACK_MODEL = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
PRIOR_ROUND1_CALLS = 6
MAX_CONCURRENT_REQUESTS = 2


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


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


def _http_req(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 120.0,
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


def _wait_health(base_url: str, proc: subprocess.Popen, timeout_s: float = 40.0) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
            raise RuntimeError(f"F1 child server exited early (code={proc.returncode}):\n{err}")
        try:
            code, info = _http_req(f"{base_url}/api/health", timeout=3.0)
            if code == 200 and info.get("ok"):
                return info
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"F1 child server at {base_url} did not become healthy within {timeout_s}s.")


def _start_local_llama_server(work_dir: Path) -> tuple[subprocess.Popen, str, int]:
    """Start local llama-server.exe extracted ONLY into temp work_dir (never mutating runtime/optional-model)."""
    assert GGUF_PATH.is_file(), f"Missing local GGUF model: {GGUF_PATH}"
    assert LLAMA_ZIP_PATH.is_file(), f"Missing local llama.cpp archive: {LLAMA_ZIP_PATH}"
    gguf_sha = _sha256_file(GGUF_PATH)
    assert gguf_sha == EXPECTED_GGUF_HASH, f"Local GGUF SHA-256 mismatch: {gguf_sha}"

    llama_bin = work_dir / "llama-bin"
    llama_bin.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(LLAMA_ZIP_PATH, "r") as zf:
        for name in zf.namelist():
            if name == "llama-server.exe" or name.endswith(".dll"):
                zf.extract(name, llama_bin)

    exe = llama_bin / "llama-server.exe"
    assert exe.is_file(), "llama-server.exe missing after temp extraction"
    llama_port = _find_free_port()
    llama_base = f"http://127.0.0.1:{llama_port}/v1"

    cmd = [
        str(exe),
        "-m", str(GGUF_PATH),
        "--alias", FALLBACK_MODEL,
        "--host", "127.0.0.1",
        "--port", str(llama_port),
        "-np", str(MAX_CONCURRENT_REQUESTS),
        "-c", "8192",
        "-t", "4",
        "--jinja",
        "--temp", "0",
        "--no-warmup",
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(llama_bin),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    deadline = time.time() + 45.0
    health_url = f"http://127.0.0.1:{llama_port}/health"
    while time.time() < deadline:
        if proc.poll() is not None:
            err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
            raise RuntimeError(f"llama-server.exe exited early (code={proc.returncode}):\n{err[-800:]}")
        try:
            code, info = _http_req(health_url, timeout=2.0)
            if code == 200 and info.get("status") == "ok":
                return proc, llama_base, llama_port
        except Exception:
            pass
        time.sleep(0.3)
    proc.terminate()
    raise RuntimeError("llama-server.exe did not become healthy within 45s.")


# Child ProbeLab server boot script: strictly local-only llama-server.exe backend;
# NEVER reads runtime/research/runtime/config.json; enforces strict call & concurrency caps.
SERVER_BOOT_SCRIPT = r"""
import asyncio, json, os, sys, time
from pathlib import Path
import uvicorn

sys.path.insert(0, os.getcwd())
data_root = Path(os.environ["PROBELAB_DATA_DIR"])
metrics_path = Path(os.environ["F1_METRICS_OUT"])
active_model = os.environ["F1_ACTIVE_MODEL"]
llama_base_url = os.environ["F1_LLAMA_BASE_URL"]
max_calls = int(os.environ["F1_MAX_CALLS"])
max_conc = int(os.environ["F1_MAX_CONC"])

from app import config, storage
from app.agents import doi_review, fulltext, llm_client, missions, runtime

# Verify existing cpu-b13544 + GGUF installation checksum is completely intact
doi_review.verify_installation()

# Strictly forbid external file downloads during F1
async def _forbid_download(*args, **kwargs):
    raise RuntimeError("External download forbidden in F1")

fulltext.download = _forbid_download

chat_cfg = config.ChatModelConfig(
    provider_type="openai",
    base_url=llama_base_url,
    api_key="",
    model=active_model,
    temperature=0.0,
)

in_memory_cfg = config.AppConfig(
    chat=chat_cfg,
    privacy=config.PrivacyConfig(mode="shield", send_no_train_headers=True),
    appearance=config.AppearanceConfig(splash_enabled=False),
    theme="light",
    default_workspace=str(data_root / "workspaces" / "default"),
)

def _mem_load_config():
    config.ensure_directories()
    return in_memory_cfg.model_copy(deep=True)

def _mem_save_config(cfg):
    config.ensure_directories()
    in_memory_cfg.theme = cfg.theme
    in_memory_cfg.appearance = cfg.appearance
    return in_memory_cfg.model_copy(deep=True)

config.load_config = _mem_load_config
config.save_config = _mem_save_config

from app import main as app_main
from app.agents import replication as rep_mod
from app.agents import replication_research as rep_res_mod
app_main.load_config = _mem_load_config
app_main.save_config = _mem_save_config
llm_client.load_config = _mem_load_config
runtime.load_config = _mem_load_config
missions.load_config = _mem_load_config
rep_mod.load_config = _mem_load_config
rep_res_mod.load_config = _mem_load_config

_orig_complete_chat = llm_client.complete_chat
_sem = asyncio.Semaphore(max_conc)
_state = {"calls": 0, "in_flight": 0, "max_in_flight": 0, "records": []}

def _flush_metrics():
    metrics_path.write_text(json.dumps(_state, ensure_ascii=False, indent=2), encoding="utf-8")

async def _guarded_complete_chat(*args, **kwargs):
    cfg_arg = kwargs.get("cfg") if "cfg" in kwargs else (args[0] if args else None)
    model_name = str(getattr(cfg_arg, "model", "") or "")
    base_url_arg = str(getattr(cfg_arg, "base_url", "") or "")
    if model_name != active_model:
        raise ValueError(f"Disallowed model requested in F1 local-only mode: {model_name}")
    if not base_url_arg.startswith("http://127.0.0.1:"):
        raise ValueError(f"Non-loopback endpoint forbidden in F1 local-only mode: {base_url_arg}")
    if _state["calls"] >= max_calls:
        raise RuntimeError(f"F1 hard remaining real-model budget ({max_calls}) reached.")
    _state["calls"] += 1
    seq = _state["calls"]
    async with _sem:
        _state["in_flight"] += 1
        if _state["in_flight"] > _state["max_in_flight"]:
            _state["max_in_flight"] = _state["in_flight"]
        t0 = time.monotonic()
        wall0 = time.time()
        status = "ok"
        err_kind = ""
        usage = {}
        finish_reason = ""
        tool_calls_n = 0
        try:
            res = await _orig_complete_chat(*args, **kwargs)
            usage = res.usage if isinstance(res.usage, dict) else {}
            finish_reason = str(res.finish_reason or "")
            tool_calls_n = len(res.tool_calls or [])
            if finish_reason in ("length", "max_tokens"):
                status = "truncated"
            return res
        except Exception as exc:
            status = "error"
            err_kind = f"{type(exc).__name__}:{getattr(exc, 'code', '')}"
            raise
        finally:
            t1 = time.monotonic()
            _state["in_flight"] -= 1
            _state["records"].append({
                "seq": seq,
                "model": model_name,
                "wall_start": round(wall0, 3),
                "t_start": round(t0, 4),
                "t_end": round(t1, 4),
                "duration_s": round(t1 - t0, 3),
                "prompt_tokens": usage.get("prompt_tokens") if isinstance(usage.get("prompt_tokens"), int) else None,
                "completion_tokens": usage.get("completion_tokens") if isinstance(usage.get("completion_tokens"), int) else None,
                "total_tokens": usage.get("total_tokens") if isinstance(usage.get("total_tokens"), int) else None,
                "tool_calls_count": tool_calls_n,
                "finish_reason": finish_reason,
                "status": status,
                "error_kind": err_kind,
            })
            _flush_metrics()

llm_client.complete_chat = _guarded_complete_chat
runtime.complete_chat = _guarded_complete_chat
missions.complete_chat = _guarded_complete_chat

storage.init_db()
_flush_metrics()
uvicorn.run(app_main.app, host="127.0.0.1", port=int(os.environ["F1_PORT"]), log_level="warning")
"""


def _verify_public_inputs() -> dict[str, Any]:
    pdf_path = ROUND6_SOURCE / "paper.pdf"
    csv_path = ROUND6_SOURCE / "penguins.csv"
    assert pdf_path.is_file(), f"Missing read-only public PDF: {pdf_path}"
    assert csv_path.is_file(), f"Missing read-only public CSV: {csv_path}"
    pdf_sha = _sha256_file(pdf_path)
    csv_sha = _sha256_file(csv_path)
    assert pdf_sha == EXPECTED_PDF_HASH, f"PDF SHA-256 mismatch: {pdf_sha}"
    assert csv_sha == EXPECTED_CSV_HASH, f"CSV SHA-256 mismatch: {csv_sha}"
    return {
        "paper_pdf_sha256": pdf_sha,
        "paper_pdf_bytes": pdf_path.stat().st_size,
        "penguins_csv_sha256": csv_sha,
        "penguins_csv_bytes": csv_path.stat().st_size,
    }


def _independent_recheck_numbers(rep_folder: Path) -> dict[str, Any]:
    repro = rep_folder / "reproduce.py"
    exp_json = rep_folder / "experiment.json"
    res_json = json.loads((rep_folder / "results.json").read_text(encoding="utf-8"))
    r1 = subprocess.run(
        [str(BACKEND_PYTHON), str(repro), str(exp_json), str(ROUND6_SOURCE / "penguins.csv")],
        capture_output=True,
        text=True,
        check=True,
    )
    o1 = json.loads(r1.stdout)
    r2 = subprocess.run(
        [str(BACKEND_PYTHON), str(repro), str(exp_json), str(ROUND6_SOURCE / "penguins.csv"), "--diagnose"],
        capture_output=True,
        text=True,
        check=True,
    )
    o2 = json.loads(r2.stdout)
    assert abs(o1["primary"]["value"] - res_json["primary"]["value"]) < 1e-12
    assert abs(o1["check"]["value"] - res_json["check"]["value"]) < 1e-12
    assert o1["primary"]["used"] == 342
    assert o2["rows"]["n"] == 333 and o2["rows"]["consistent"] is True
    assert o2["precision"]["parts_match"] is True
    return {
        "primary_svd_pct": o1["primary"]["value"],
        "check_eigvalsh_pct": o1["check"]["value"],
        "method_diff": abs(o1["primary"]["value"] - o1["check"]["value"]),
        "components_pct": o1["primary"]["components"],
        "four_col_complete_n": o1["primary"]["used"],
        "all_col_complete_n": o2["rows"]["n"],
        "all_col_complete_pct": o2["rows"]["value"],
        "direct_rounded": o2["precision"]["direct"][0] if isinstance(o2["precision"]["direct"], list) else o2["precision"]["direct"],
        "by_parts_rounded": o2["precision"]["by_parts"][0] if isinstance(o2["precision"]["by_parts"], list) else o2["precision"]["by_parts"],
        "parts_match": o2["precision"]["parts_match"],
    }


def _run_real_model_negative_review(llama_base_url: str, conv_cwd: Path) -> dict[str, Any]:
    """Run 1 real local GGUF HTTP call against controlled Reviewer on incomplete/zero-evidence claim + discovery.evaluate()."""
    script = r"""
import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from app import config
from app.agents import discovery, llm_client, replication_research
from app.agents.tools import ToolExecutor
from app.sse.bus import ActiveRunState

async def _run():
    cfg = config.ChatModelConfig(
        provider_type="openai",
        base_url=os.environ["NEG_LLAMA_BASE"],
        api_key="",
        model=os.environ["NEG_MODEL"],
        temperature=0.0,
    )
    st = ActiveRunState(conversation_id="neg_c", run_id="neg_r", assistant_message_id="neg_m")
    st.progress = {
        "round": 1,
        "checklist": list(replication_research.DEFAULT_CHECKLIST),
        "evidence_brief": "（本轮未执行任何 read_file 或 profile_table 工具，evidence/ 核查文件缺失，无任何已登记 [E#] 证据）",
    }
    st.parts = []
    unverified_claim = "### 子任务 A（无工具证据）\n分析员口头声称主算88.15%，未读取 results.json 或 diagnostics.json，无 [E#] 证据。"
    sys_p, usr_p, schema, max_tok = replication_research.controlled_stage_spec("review", st, worker_summaries=unverified_claim)
    t0 = asyncio.get_running_loop().time()
    resp = await llm_client.complete_chat(
        cfg=cfg,
        messages=[{"role": "system", "content": sys_p}, {"role": "user", "content": usr_p}],
        tools=None,
        stream=False,
        max_tokens=max_tok,
        response_format=schema,
        privacy_override=config.PrivacyConfig(mode="shield", send_no_train_headers=True),
    )
    dt = round(asyncio.get_running_loop().time() - t0, 3)
    rendered = replication_research.render_review_json(resp.text)
    ev = discovery.evaluate(rendered, st, ToolExecutor(Path(os.environ["NEG_CWD"])))
    raw_obj = replication_research._parse_json_obj(resp.text) or {}
    u = resp.usage if isinstance(resp.usage, dict) else {}
    print(json.dumps({
        "executed": True,
        "model": cfg.model,
        "duration_s": dt,
        "prompt_tokens": u.get("prompt_tokens"),
        "completion_tokens": u.get("completion_tokens"),
        "finish_reason": resp.finish_reason,
        "model_raw_verdict": raw_obj.get("overall_verdict") or "PARSE_FAIL",
        "evaluated_verdict": ev["verdict"],
        "intercepted": ev["verdict"] != "PASS",
        "checks_verdicts": [c["verdict"] for c in ev["checks"]],
    }, ensure_ascii=False))

asyncio.run(_run())
"""
    env = os.environ.copy()
    env["NEG_LLAMA_BASE"] = llama_base_url
    env["NEG_MODEL"] = FALLBACK_MODEL
    env["NEG_CWD"] = str(conv_cwd)
    env["PROBELAB_DATA_DIR"] = str(conv_cwd)
    proc = subprocess.run(
        [str(BACKEND_PYTHON), "-c", script],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=True,
    )
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            return json.loads(line)
    raise RuntimeError(f"Negative review script returned no JSON: {proc.stdout} {proc.stderr}")


def _fmt_tok(val: Any) -> str:
    return str(val) if isinstance(val, int) else "未知"


def main() -> None:
    parser = argparse.ArgumentParser(description="Opt-in F1 real-model multi-agent research workflow verifier.")
    parser.add_argument("--run", action="store_true", required=True, help="Explicitly authorize running real model inference.")
    parser.add_argument(
        "--local-only",
        action="store_true",
        default=True,
        help="Run strictly against local runtime/optional-model GGUF + llama-server.exe (NEVER touches config.json or gateway).",
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=str(DEFAULT_LOCAL_OUT_DIR),
        help="Output directory for report, manifest, usage, and screenshots (must not overwrite preserved run-horst-pca).",
    )
    parser.add_argument(
        "--max-calls",
        type=int,
        default=10,
        help="Hard maximum real local HTTP calls for this run (default 10, respecting 6 already spent in Round 1 -> <=16 total).",
    )
    args = parser.parse_args()
    if not args.run:
        raise SystemExit("Pass --run to execute real-model F1 verification.")
    if not args.local_only:
        raise SystemExit("Gateway refusal already confirmed in run-horst-pca; only --local-only mode is permitted.")
    if not 1 <= args.max_calls <= 10:
        raise SystemExit(f"--max-calls must be between 1 and 10 (got {args.max_calls}).")

    out_dir = Path(args.out_dir).resolve()
    preserved_dir = (REPO_ROOT / "runtime" / "release-f1" / "run-horst-pca").resolve()
    if out_dir == preserved_dir:
        raise SystemExit("Refusing to overwrite preserved Round 1 failure directory runtime/release-f1/run-horst-pca!")

    if not BACKEND_PYTHON.is_file():
        raise RuntimeError(f"Backend venv Python not found: {BACKEND_PYTHON}")
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("frontend/dist/index.html missing; run `npm run build` in frontend/ first.")

    pub_inputs = _verify_public_inputs()
    browser_exe = _find_browser_executable()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_rel = out_dir.relative_to(REPO_ROOT).as_posix()

    work_dir = REPO_ROOT / "runtime" / "release-f1" / "_live_work_v2"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    data_dir = work_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    metrics_file = work_dir / "real_call_metrics.json"

    # Reserve 1 call for the real-model incomplete-evidence Reviewer counterexample
    max_server_calls = max(1, args.max_calls - 1)
    llama_proc, llama_base_url, _llama_port = _start_local_llama_server(work_dir)
    print(f"[F1 local-only] Started llama-server.exe ({FALLBACK_MODEL}) at {llama_base_url} (budget={args.max_calls}, server_cap={max_server_calls})", flush=True)

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PROBELAB_DATA_DIR"] = str(data_dir)
    env["F1_METRICS_OUT"] = str(metrics_file)
    env["F1_ACTIVE_MODEL"] = FALLBACK_MODEL
    env["F1_LLAMA_BASE_URL"] = llama_base_url
    env["F1_MAX_CALLS"] = str(max_server_calls)
    env["F1_MAX_CONC"] = str(MAX_CONCURRENT_REQUESTS)
    env["F1_PORT"] = str(port)
    env["TMP"] = str(work_dir)
    env["TEMP"] = str(work_dir)

    server_proc = subprocess.Popen(
        [str(BACKEND_PYTHON), "-c", SERVER_BOOT_SCRIPT],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []

    try:
        health = _wait_health(base_url, server_proc)
        assert health["chat_model"] == FALLBACK_MODEL, health
        assert health["capabilities"]["chat_model_configured"] is True, health
        assert health["has_local_chat_model"] is True, health
        assert not (data_dir / "runtime" / "config.json").exists(), "No config.json should be written to isolated temp dir!"

        # 1. Create isolated temp project & run real offline two-path replication
        code, proj_res = _http_req(
            f"{base_url}/api/projects",
            method="POST",
            payload={
                "name": "F1 Horst-2022 受控本机模型闭环",
                "description": "基于公开企鹅数据集复算 PC1+PC2 累计解释率、缺失值与舍入顺序边界（local-only GGUF）",
            },
        )
        assert code == 200, proj_res
        project_id = proj_res["project"]["id"]

        code, rep_res = _http_req(
            f"{base_url}/api/projects/{project_id}/replications/run",
            method="POST",
            payload={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
            timeout=90.0,
        )
        assert code == 200, rep_res
        rep_run = rep_res["run"]
        rep_run_id = rep_run["id"]
        rep_conv_id = rep_res["conversation_id"]
        code, rep_conv_data = _http_req(f"{base_url}/api/conversations/{rep_conv_id}")
        assert code == 200
        rep_folder = Path(rep_conv_data["conversation"]["cwd"]) / rep_run["folder"]
        numeric_recheck = _independent_recheck_numbers(rep_folder)

        # 2. Trigger REAL grounded multi-role research loop from Edge Workbench UI!
        research_conv_id = ""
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
            proj_select = page.get_by_label("选择科研项目")
            proj_select.wait_for(state="visible", timeout=15000)
            proj_select.select_option(project_id)

            page.get_by_role("button", name="文献复算").first.click()
            studio = page.get_by_test_id("replication-studio")
            studio.wait_for(state="visible", timeout=15000)
            launch_btn = studio.get_by_test_id("launch-grounded-research-btn")
            launch_btn.wait_for(state="visible", timeout=10000)
            assert not launch_btn.is_disabled(), "Grounded research button must be enabled for local GGUF model"
            page.wait_for_timeout(150)
            page.screenshot(path=str(out_dir / "01-wide-f1-workbench-trigger-light.png"), full_page=False)

            with page.expect_response(
                lambda r: f"/api/projects/{project_id}/replications/{rep_run_id}/research-loop" in r.url
                and r.request.method == "POST",
                timeout=30000,
            ) as resp_info:
                launch_btn.click()
            launch_resp = resp_info.value
            assert launch_resp.status == 200, f"Launch failed: HTTP {launch_resp.status} {launch_resp.text()}"
            launch_payload = launch_resp.json()
            assert launch_payload.get("controlled_small_model") is True
            research_conv_id = launch_payload["conversation_id"]
            print(f"[F1 local-only] Launched controlled multi-role loop conversation={research_conv_id}", flush=True)

            # Wait for the REAL local GGUF multi-role loop to complete naturally
            t_wait0 = time.monotonic()
            last_stamp = None
            conv_data: dict[str, Any] = {}
            while time.monotonic() - t_wait0 < 260.0:
                c_code, conv_data = _http_req(f"{base_url}/api/conversations/{research_conv_id}", timeout=20.0)
                assert c_code == 200
                msg = conv_data["messages"][-1]
                prog = next((p for p in msg.get("parts", []) if p.get("type") == "research_progress"), {})
                stamp = (
                    conv_data["conversation"].get("running"),
                    prog.get("phase"),
                    prog.get("round"),
                    prog.get("calls"),
                    prog.get("status"),
                    prog.get("outcome"),
                )
                if stamp != last_stamp:
                    print(f"[F1 local-only +{int(time.monotonic() - t_wait0)}s] {stamp}", flush=True)
                    last_stamp = stamp
                if not conv_data["conversation"].get("running"):
                    break
                time.sleep(1.0)
            else:
                _http_req(f"{base_url}/api/conversations/{research_conv_id}/stop", method="POST")
                raise TimeoutError("F1 local-only research loop timed out after 260s")

            page.wait_for_timeout(700)
            page.screenshot(path=str(out_dir / "02-wide-f1-conversation-result-light.png"), full_page=False)

            page.get_by_role("button", name="项目总控").first.click()
            page.get_by_text("项目知识与证据复核").first.wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(300)
            page.screenshot(path=str(out_dir / "03-wide-f1-project-hub-light.png"), full_page=False)
            browser.close()

        # 3. Inspect persisted manifest.json (with message parts fallback), artifacts, exploration & knowledge
        final_msg = conv_data["messages"][-1]
        final_parts = final_msg.get("parts") or []
        final_prog = next((p for p in final_parts if p.get("type") == "research_progress"), {})
        run_folder_rel = str(final_prog.get("folder") or "")
        conv_cwd = Path(conv_data["conversation"]["cwd"])
        run_folder_abs = conv_cwd / run_folder_rel if run_folder_rel else None
        manifest_data = (
            json.loads((run_folder_abs / "manifest.json").read_text(encoding="utf-8"))
            if run_folder_abs and (run_folder_abs / "manifest.json").is_file()
            else {}
        )

        artifact_hashes: dict[str, dict[str, Any]] = {}
        if run_folder_abs and run_folder_abs.is_dir():
            for fname in ("manifest.json", "report.md", "research-log.md", "error-report.md"):
                fp = run_folder_abs / fname
                if fp.is_file():
                    artifact_hashes[f"{run_folder_rel}/{fname}"] = {
                        "bytes": fp.stat().st_size,
                        "sha256": _sha256_file(fp),
                    }
        for rel_ev in launch_payload.get("staged_evidence", []):
            fp = conv_cwd / rel_ev
            if fp.is_file():
                artifact_hashes[rel_ev] = {"bytes": fp.stat().st_size, "sha256": _sha256_file(fp)}

        _, exp_tree = _http_req(f"{base_url}/api/projects/{project_id}/exploration")
        followup_nodes = [
            n for n in exp_tree.get("nodes", [])
            if n.get("from_run") == final_prog.get("run_id")
        ]
        followup_pending_only = bool(followup_nodes) and all(not n.get("run") for n in followup_nodes)

        _, kb_data = _http_req(f"{base_url}/api/projects/{project_id}/knowledge")
        kb_cards = kb_data.get("cards") or []
        confirmed_findings = [
            c for c in kb_cards if c.get("card_type") == "verified_finding" and c.get("review_state") == "confirmed"
        ]
        pending_findings = [
            c for c in kb_cards if c.get("card_type") == "verified_finding" and c.get("review_state") == "pending"
        ]

        # 4. 3-Layer Negative Control on Incomplete Evidence
        sys.path.insert(0, str(BACKEND_DIR))
        from app.agents import discovery as disc_mod
        from app.agents.tools import ToolExecutor
        from app.sse.bus import ActiveRunState

        # 4A. Deterministic rule gate on ungrounded PASS
        neg_state = ActiveRunState(conversation_id="neg_c", run_id="neg_r", assistant_message_id="neg_m")
        neg_state.progress = {"round": 1, "checklist": ["核对两路数值", "核对舍入边界"]}
        neg_state.parts = []
        neg_eval_deterministic = disc_mod.evaluate(
            "CHECK 1: PASS 数值一致\nCHECK 2: PASS 边界清晰\nVERDICT: PASS\n",
            neg_state,
            ToolExecutor(conv_cwd),
        )
        assert neg_eval_deterministic["verdict"] == "UNVERIFIED", neg_eval_deterministic

        # 4B. Real local GGUF Reviewer counterexample on zero-evidence claim (1 real HTTP call within <=10 budget)
        cur_metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
        neg_real_review: dict[str, Any] = {"executed": False, "reason": "budget_exhausted"}
        neg_extra_calls = 0
        if int(cur_metrics["calls"]) < args.max_calls:
            neg_real_review = _run_real_model_negative_review(llama_base_url, conv_cwd)
            neg_extra_calls = 1
            assert neg_real_review["intercepted"] is True, f"Real-model negative control failed to intercept: {neg_real_review}"

        # 4C. Missions blind evaluator on empty/incomplete evidence -> 0 confirmed knowledge cards
        c_m, m_res = _http_req(
            f"{base_url}/api/missions",
            method="POST",
            payload={
                "project_id": project_id,
                "title": "F1 不完整证据负向控制冲刺",
                "objective": "验证缺少双路数值与缺失值策略证据时，独立盲审拒绝自动通过且不写入知识库",
                "template": "custom",
            },
        )
        assert c_m == 200, m_res
        sp_id = m_res["mission"]["sprints"][0]["id"]
        c_ct, _ = _http_req(
            f"{base_url}/api/missions/sprints/{sp_id}/contract",
            method="PUT",
            payload={
                "criteria": [
                    {
                        "id": "c1",
                        "label": "双路复算实测数值",
                        "check": "必须给出 SVD 与特征值两路精确数值及四列/全列样本量",
                        "threshold": "含两路数值与 n=342/333",
                        "required": True,
                    },
                    {
                        "id": "c2",
                        "label": "舍入顺序与未核实缺口",
                        "check": "必须说明直接舍入与分项舍入差异及作者脚本未运行缺口",
                        "threshold": "明确披露差异与缺口",
                        "required": True,
                    },
                ],
                "status": "agreed",
                "note": "负向控制契约",
            },
        )
        assert c_ct == 200
        c_ev, ev_res = _http_req(
            f"{base_url}/api/missions/sprints/{sp_id}/evaluate",
            method="POST",
            payload={"mode": "auto"},
        )
        assert c_ev == 200, ev_res
        ev_obj = ev_res["evaluation"]
        assert ev_obj["overall_passed"] is False, f"Negative control unexpectedly passed: {ev_obj}"
        _, kb_after_neg = _http_req(f"{base_url}/api/projects/{project_id}/knowledge")
        confirmed_after_neg = [
            c for c in (kb_after_neg.get("cards") or [])
            if c.get("card_type") == "verified_finding" and c.get("review_state") == "confirmed"
        ]
        assert len(confirmed_after_neg) == 0, "Negative control leaked into confirmed knowledge!"
        neg_mission_result = {
            "executed": True,
            "overall_passed": ev_obj["overall_passed"],
            "evaluator_mode": ev_obj["evaluator_mode"],
            "overall_score": ev_obj["overall_score"],
            "confirmed_knowledge_cards_after": len(confirmed_after_neg),
        }

        # 5. Final telemetry & strict budget / secret checks
        final_metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
        run_real_calls = int(final_metrics["calls"]) + neg_extra_calls
        cumulative_f1_calls = PRIOR_ROUND1_CALLS + run_real_calls
        assert run_real_calls <= args.max_calls, f"Exceeded remaining call budget: {run_real_calls} > {args.max_calls}"
        assert cumulative_f1_calls <= 16, f"Exceeded cumulative F1 16-call cap: {cumulative_f1_calls}"
        assert final_metrics["max_in_flight"] <= MAX_CONCURRENT_REQUESTS
        assert not (data_dir / "runtime" / "config.json").exists()

        telemetry = manifest_data.get("call_telemetry") or final_prog.get("call_telemetry") or []
        http_conc = manifest_data.get("http_concurrency") or disc_mod.summarize_http_concurrency(telemetry or final_metrics["records"])
        reviews = manifest_data.get("reviews") or final_prog.get("reviews") or []
        tasks = manifest_data.get("tasks") or [p for p in final_parts if p.get("type") == "parallel_task"]
        stages = manifest_data.get("stages") or [
            {k: p.get(k) for k in ("id", "agent", "model", "label", "round", "seconds", "status")}
            for p in final_parts
            if p.get("type") == "agent_stage"
        ]
        raw_evidence = manifest_data.get("evidence") or [p for p in final_parts if p.get("evidence_id") and p.get("status") == "done"]
        evidence_list = [
            {
                "id": e.get("id") or e.get("evidence_id"),
                "round": e.get("round"),
                "tool": e.get("tool") or e.get("name"),
                "file": (e.get("file") or {}).get("path", ""),
                "bytes": (e.get("file") or {}).get("bytes"),
                "stage": e.get("stage"),
            }
            for e in raw_evidence
        ]

        f1_manifest = {
            "schema_version": "probelab.f1_live_verification.v2",
            "mode": "local_only_controlled_small_model",
            "gateway_called": False,
            "real_config_read": False,
            "preserved_round1_dir": "runtime/release-f1/run-horst-pca",
            "prior_round1_calls_spent": PRIOR_ROUND1_CALLS,
            "backend_mode": "local_llama_cpp",
            "model": FALLBACK_MODEL,
            "local_gguf_sha256": EXPECTED_GGUF_HASH,
            "same_model_multi_role": True,
            "public_inputs": pub_inputs,
            "numeric_recheck": numeric_recheck,
            "replication_run_id": rep_run_id,
            "research_conversation_id": research_conv_id,
            "research_run_id": final_prog.get("run_id"),
            "status": final_prog.get("status"),
            "outcome": final_prog.get("outcome"),
            "reason": manifest_data.get("reason") or final_prog.get("activity"),
            "error": manifest_data.get("error") or "",
            "rounds_executed": int(final_prog.get("round") or 1),
            "rework_occurred": len(reviews) > 1,
            "main_loop_real_calls": int(final_metrics["calls"]),
            "negative_control_real_calls": neg_extra_calls,
            "this_run_real_calls": run_real_calls,
            "this_run_budget_max_calls": args.max_calls,
            "cumulative_f1_real_calls": cumulative_f1_calls,
            "cumulative_f1_budget_max_calls": 16,
            "budget_max_concurrency": MAX_CONCURRENT_REQUESTS,
            "global_max_in_flight_http": final_metrics["max_in_flight"],
            "http_concurrency": http_conc,
            "call_telemetry": telemetry,
            "raw_http_call_records": final_metrics["records"],
            "stages": stages,
            "tasks": [
                {
                    "round": t.get("round"),
                    "task_id": t.get("task_id"),
                    "name": t.get("name"),
                    "depends_on": t.get("depends_on"),
                    "status": t.get("status"),
                    "seconds": t.get("seconds"),
                    "reason": t.get("reason", ""),
                }
                for t in tasks
            ],
            "reviews_summary": [
                {
                    "round": r.get("round"),
                    "verdict": r.get("verdict"),
                    "evidence": r.get("evidence"),
                    "checks": [{"item": c.get("item"), "verdict": c.get("verdict"), "evidence": c.get("evidence")} for c in (r.get("checks") or [])],
                }
                for r in reviews
            ],
            "evidence_records": evidence_list,
            "followup_pending_count": len(followup_nodes),
            "followup_pending_unexecuted": followup_pending_only,
            "knowledge_cards_summary": {
                "total": len(kb_cards),
                "confirmed_findings": len(confirmed_findings),
                "pending_findings": len(pending_findings),
            },
            "negative_controls": {
                "discovery_ungrounded_pass_verdict": neg_eval_deterministic["verdict"],
                "real_model_incomplete_evidence_review": neg_real_review,
                "mission_incomplete_evidence": neg_mission_result,
            },
            "artifact_checksums": artifact_hashes,
            "browser_errors": {
                "console_errors": len(console_errors),
                "page_errors": len(page_errors),
                "http_errors": len(http_errors),
            },
            "screenshots": [
                f"{out_rel}/01-wide-f1-workbench-trigger-light.png",
                f"{out_rel}/02-wide-f1-conversation-result-light.png",
                f"{out_rel}/03-wide-f1-project-hub-light.png",
            ],
        }
        (out_dir / "f1_manifest.json").write_text(
            json.dumps(f1_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

        # Render concise sanitized F1_REPORT.md
        stage_rows = "\n".join(
            f"| {r['seq']} | R{r['round']} | {r['phase']} / {r['role']} | `{r['model']}` | {r['attempt']}（重试 {r['retries']}） | "
            f"{_fmt_tok(r.get('prompt_tokens'))} / {_fmt_tok(r.get('completion_tokens'))} | {r['duration_s']}s | {r['status']} ({r['finish_reason']}) |"
            for r in telemetry
        ) or "| - | - | 无记录 | - | - | 未知 / 未知 | - | - |"

        ev_rows = "\n".join(
            f"- `[{e['id']}]` 第 {e['round']} 轮 · `{e['tool']}` · `{e['file'] or '—'}`（{e.get('bytes') or 0} B，阶段 `{e['stage']}`）"
            for e in evidence_list
        ) or "- （无工具证据记录）"

        task_rows = "\n".join(
            f"- 第 {t['round']} 轮 · `{t['task_id']}` {t['name']} · 依赖 `{', '.join(t.get('depends_on') or []) or '无'}` · 状态 `{t['status']}` · {t.get('seconds', 0)}s"
            for t in f1_manifest["tasks"]
        ) or "- （无并行子任务记录）"

        rev_rows = "\n".join(
            f"- 第 {r['round']} 轮：`verdict={r['verdict']}`，引用证据 `{', '.join(r.get('evidence') or []) or '无'}`，"
            + "；".join(f"CHECK {idx + 1}={c.get('verdict')}({','.join(c.get('evidence') or []) or '无'})" for idx, c in enumerate(r.get("checks") or []))
            for r in reviews
        ) or "- （无评审记录）"

        chk_rows = "\n".join(
            f"| `{k}` | {v['bytes']:,} | `{v['sha256']}` |"
            for k, v in sorted(artifact_hashes.items())
        )

        report_md = f"""# ProbeLab 批次 F1 真实本机模型多智能体科研闭环验收报告（第 2 轮 · local-only 受控小模型模式）

- **原始第 1 轮失败证据已完整保留**：见 `runtime/release-f1/run-horst-pca/`（网关 `workbuddy-ai/hy4flash-free` 在 `Free models only` 下被拒 HTTP 404 已确认；本轮严格以 `--local-only` 运行，**零外部网关调用、零真实配置文件读取**）。
- **研究问题**：基于公开固定样例 Horst et al. (2022, *The R Journal*, `10.32614/RJ-2022-020`) 与 `palmerpenguins`，研究 PC1 + PC2 累计解释率、4 个测量列、缺失值、四列完整（`n=342`）与全列完整（`n=333`）策略、舍入顺序（直接舍入 `88.16%` vs 分项舍入 `88.15%`）及证据边界。
- **实际运行模型**：本机 `runtime/optional-model/{FALLBACK_MODEL}`（SHA-256 `{EXPECTED_GGUF_HASH}`）经由既有 `llama-b13544.zip` 解压至临时目录的 `llama-server.exe`（`-np 2 -c 8192 --jinja --temp 0`）提供真实 OpenAI 兼容 HTTP 推理；同一 0.5B 模型承担规划、两角色并行分析、独立评审与最终综合，已显式标明。
- **闭环终态**：`status={final_prog.get('status')}` · `outcome={final_prog.get('outcome')}` · `{f1_manifest['reason']}`。
- **真实模型请求计量**：本轮实耗 **`{run_real_calls}` / `{args.max_calls}`** 次（主闭环 `{final_metrics['calls']}` 次 + 负向控制真实盲审 `{neg_extra_calls}` 次；计入第 1 轮已耗 `6` 次，F1 累计 **`{cumulative_f1_calls}` / `16`** 次；全局最大在途并发 **`{final_metrics['max_in_flight']}` / `{MAX_CONCURRENT_REQUESTS}`**）。
- **真实 HTTP 并发核验**：`http_overlap_detected = {http_conc.get('http_overlap_detected')}`，`max_concurrent_http = {http_conc.get('max_concurrent_http')}`，`max_overlap_ms = {http_conc.get('max_overlap_ms')} ms`（按真实 HTTP `[t_start, t_end]` 区间扫描计算，重叠对：`{json.dumps(http_conc.get('overlapping_pairs') or [], ensure_ascii=False)}`）。
- **费用说明**：本机 CPU 开源 GGUF 推理，无外部 API 计费（外部费用 0，本机能耗未知）。

## 1. 公开输入与本机双路独立复算核对（确定性计算层）

- `paper.pdf` SHA-256：`{pub_inputs['paper_pdf_sha256']}`（{pub_inputs['paper_pdf_bytes']:,} B）
- `penguins.csv` SHA-256：`{pub_inputs['penguins_csv_sha256']}`（{pub_inputs['penguins_csv_bytes']:,} B）
- **主算（z-score + SVD，4 测量列完整 `n={numeric_recheck['four_col_complete_n']}`）**：`{numeric_recheck['primary_svd_pct']:.8f}%`（PC1 `{numeric_recheck['components_pct'][0]:.6f}%` + PC2 `{numeric_recheck['components_pct'][1]:.6f}%`）
- **独立核对（相关矩阵特征值分解 `eigvalsh`）**：`{numeric_recheck['check_eigvalsh_pct']:.8f}%`（两路差 `{numeric_recheck['method_diff']:.2e}`）
- **舍入与全列敏感性**：直接舍入 `{numeric_recheck['direct_rounded']}%`，分项先舍入再相加 `{numeric_recheck['by_parts_rounded']}%`（`parts_match={numeric_recheck['parts_match']}`）；全列完整敏感性检验 `n={numeric_recheck['all_col_complete_n']}`，PC1+PC2 = `{numeric_recheck['all_col_complete_pct']:.8f}%`。

## 2. 真实模型逐阶段调用时序与计量

| # | 轮次 | 阶段 / 角色 | 模型 | 尝试(重试) | 输入 / 输出 Token | 耗时 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- |
{stage_rows}

### 并行子任务调度记录
{task_rows}

## 3. 真实工具证据绑定、独立评审与反例负向控制

### 本轮通过安全只读工具实际读取并登记的证据
{ev_rows}

### 独立评审判定记录（是否发生真实返工：`{len(reviews) > 1}`）
{rev_rows}

### 后续建议与知识库边界
- **后续研究建议（待确认，未自动执行）**：探索树新增 `{len(followup_nodes)}` 条挂起候选（`unexecuted={followup_pending_only}`）。
- **项目知识库**：模型自动沉淀结论卡保持待审（`confirmed_findings={len(confirmed_findings)}`，`pending_findings={len(pending_findings)}`），未冒充用户已确认结论。

### 三层不完整证据负向控制拦截
1. **规则层（`discovery.evaluate`）**：缺失 `[E#]` 的 `VERDICT: PASS` -> `{neg_eval_deterministic['verdict']}`（已拦截）。
2. **真实本机模型独立复核反例（零工具证据 + 仅口头声称）**：`executed={neg_real_review.get('executed')}`，模型原始判定 `model_raw_verdict={neg_real_review.get('model_raw_verdict')}`，经 `discovery.evaluate()` 终裁 `evaluated_verdict={neg_real_review.get('evaluated_verdict')}`（`intercepted={neg_real_review.get('intercepted')}`，耗时 `{neg_real_review.get('duration_s')}s`，Token `{_fmt_tok(neg_real_review.get('prompt_tokens'))}/{_fmt_tok(neg_real_review.get('completion_tokens'))}`）。
3. **冲刺盲审层（`missions` 空/不完整证据）**：`overall_passed={neg_mission_result.get('overall_passed')}`，`evaluator_mode={neg_mission_result.get('evaluator_mode')}`，已确认知识卡写入 `0` 条。

## 4. 产物校验和清单（工作区隔离快照）

| 相对路径 | 字节 | SHA-256 |
| --- | --- | --- |
{chk_rows}

## 5. 职责分工：确定性程序 / 受控小模型 / 独立规则 / 测试脚本

- **本机确定性程序完成**：双路 PCA/敏感性计算与核查包生成（`replication_audit`）、白名单文件 SHA-256 核验与隔离暂存（`replication_research`）、`prepare` 阶段实际调用安全只读工具（`read_file`、`profile_table`）登记 `[E1]..[E5]` 文件指纹与紧凑事实摘要、分析员引用的 `[E#]` 与关键数值交叉规则核验、`discovery.evaluate()` 严格证据与文件篡改校验、失败/完成 `manifest.json` 落盘、待确认 `NEXT` 分支落库与待审知识卡沉淀。
- **真实本机 0.5B 模型完成（零预设答案/裁定）**：Planner 独立拆分 2 个并行子任务、两名并行分析员各自基于独立紧凑上下文输出发现与边界、独立 Reviewer 在 `PASS/REVISE/BLOCKED` 三选一中逐项给出裁定/引用/下一步建议、Writer 综合最终报告（仅用 `llama.cpp` 原生 JSON Schema 约束结构与长度，不预填任何答案或判定）。
- **显式测试脚本控制**：隔离临时 `PROBELAB_DATA_DIR` 创建与清理、临时目录解压并拉起本机 `llama-server.exe`（不改动 `runtime/optional-model/`）、剩余预算上限（`<=10` 次 / 并发 `2`）熔断、Edge 实际点击「发起多角色证据研究」并截屏、独立运行 `reproduce.py --diagnose` 二次核验数值，以及汇总本报告。

## 6. 局限性与尚未解决的问题

- 原文 `88.15%` 与直接舍入 `88.16%` 之间 0.01 个百分点的差异，虽可由分项先舍入再相加（`68.84% + 19.31%`）解释，但本流程未运行作者原始 R 脚本确认真实代码顺序。
- 本次受限条件使用单台本机 CPU 上 0.5B 参数量的 `qwen2.5-0.5b-instruct-q4_k_m.gguf` 承担全部角色，模型深度推理和自主工具调用能力有限，因此需在已绑定的复算流程中启用受控只读资料登记与 JSON Schema 结构约束；此模式仅限已绑定复算工作流，未放宽通用 `auto_discovery` 流程。
- 浏览器核验错误数：console `{len(console_errors)}`、pageerror `{len(page_errors)}`、HTTP>=400 `{len(http_errors)}`。

## 7. 宽屏截图

- [01-wide-f1-workbench-trigger-light.png](01-wide-f1-workbench-trigger-light.png)
- [02-wide-f1-conversation-result-light.png](02-wide-f1-conversation-result-light.png)
- [03-wide-f1-project-hub-light.png](03-wide-f1-project-hub-light.png)
"""
        (out_dir / "F1_REPORT.md").write_text(report_md, encoding="utf-8")

        usage_md = f"""# F1 本机受控小模型多智能体闭环重复运行说明（local-only）

## 1. 工作台内重复运行（生产入口）
1. 在「设置 → 对话大模型」配置本机 OpenAI 兼容服务（例如 `http://127.0.0.1:<port>/v1`，模型名 `qwen2.5-0.5b-instruct-q4_k_m.gguf`，无需 API Key）。
2. 在「文献复算」页面运行「离线运行已验证案例」（或自有数值表复算）。
3. 在复算详情顶部点击 **「发起多角色证据研究」**。系统检测到本机小模型端点时自动启用受控小模型模式：由安全只读工具实际读取并登记 `evidence/` 核查文件 `[E#]`，随后经真实 `Planner → 双角色并行分析 → 独立 Reviewer → Writer` 闭环执行并落盘 `manifest.json`、待审知识卡与待确认 `NEXT` 分支。

## 2. 独立显式命令行实测（不随离线 pytest 运行、零外部网关与密钥访问）
```powershell
python backend/tests/live_f1_research.py --run --local-only --out-dir {out_rel} --max-calls {args.max_calls}
```
- 仅只读使用 `runtime/round6-source/paper.pdf`、`penguins.csv` 与 `runtime/optional-model/{FALLBACK_MODEL}` + `llama-b13544.zip`（不修改原目录，不读取任何 `config.json` 或密钥）。
- 数据完全隔离于 D 盘临时 `PROBELAB_DATA_DIR`，硬限本次 `<= {args.max_calls}` 次请求、并发 `<= 2`。
"""
        (out_dir / "USAGE.md").write_text(usage_md, encoding="utf-8")

        print(json.dumps({
            "ok": True,
            "mode": "local_only",
            "model": FALLBACK_MODEL,
            "status": final_prog.get("status"),
            "outcome": final_prog.get("outcome"),
            "reason": f1_manifest["reason"],
            "this_run_real_calls": run_real_calls,
            "cumulative_f1_real_calls": cumulative_f1_calls,
            "max_in_flight": final_metrics["max_in_flight"],
            "http_concurrency": http_conc,
            "rounds": int(final_prog.get("round") or 1),
            "stages_count": len(stages),
            "tasks_count": len(f1_manifest["tasks"]),
            "evidence_count": len(evidence_list),
            "reviews": f1_manifest["reviews_summary"],
            "followup_pending_count": len(followup_nodes),
            "negative_controls": f1_manifest["negative_controls"],
            "browser_errors": f1_manifest["browser_errors"],
            "report": f"{out_rel}/F1_REPORT.md",
            "manifest": f"{out_rel}/f1_manifest.json",
        }, ensure_ascii=False))
    finally:
        server_proc.terminate()
        try:
            server_proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server_proc.kill()
        if llama_proc is not None:
            llama_proc.terminate()
            try:
                llama_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                llama_proc.kill()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
