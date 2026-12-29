"""Explicit opt-in Batch G2 real local Qwen2.5-0.5B verification runner (NEVER triggered by pytest).

Strictly enforces all G2.4 & G2.5 constraints:
- Uses ONLY pre-installed verified local Qwen2.5-0.5B-Instruct Q4_K_M GGUF + bundled llama.cpp
  (extracted into a temporary D: work dir; NEVER mutates runtime/optional-model/).
- Isolated temporary PROBELAB_DATA_DIR on D:, privacy.mode = "local_only".
- ZERO access to daily configs, secrets, cloud endpoints, or external gateway.
- Hard global cap: <= 22 real local Qwen HTTP calls total, max concurrency <= 2.
- Executes REAL production path ("文献复算 -> 发起多角色证据研究"):
  1. Run 1 (Natural Horst 2022 PCA retest): sensitivity=True, real Qwen Planner/Workers/Reviewer/Writer.
  2. Run 2 (Explicitly labeled Controlled Missing-Sensitivity Gap): real replication with sensitivity=False
     -> G2 real controlled recomputation via replicate_stats from SHA-256-verified penguins.csv
     -> immutable evidence/remediated_diagnostics.json + tool [E#] -> partial rework (Worker A reused,
     Worker B rerun) -> neutral independent Qwen Reviewer -> Writer.
  3. Run 3 (Negative Control): 1 real Qwen call on unverified author-intent / missing evidence.
- Preserves real model outputs honestly (NEVER alters model output or forces PASS).
- Writes sanitized, UI-replay-ready artifacts to runtime/release-g2/ and cleans up llama-server & temp dirs.
"""
from __future__ import annotations

import asyncio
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
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
OPTIONAL_MODEL_DIR = REPO_ROOT / "runtime" / "optional-model"
GGUF_PATH = OPTIONAL_MODEL_DIR / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
LLAMA_ZIP_PATH = OPTIONAL_MODEL_DIR / "llama-b13544.zip"
ROUND6_SOURCE = REPO_ROOT / "runtime" / "round6-source"
F1_V2_MANIFEST = REPO_ROOT / "runtime" / "release-f1" / "run-horst-pca-v2" / "f1_manifest.json"
OUT_G2 = REPO_ROOT / "runtime" / "release-g2"

EXPECTED_GGUF_SHA = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
MODEL_ALIAS = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
PRIOR_ATTEMPT_CALLS_BUDGETED = 7  # Exact calls spent in prior aborted attempts: 3 (attempt 1) + 4 (attempt 2)
HARD_MAX_REMAINING_CALLS = 15  # 7 prior + <=15 this run <= 22 cumulative G2 cap
HARD_CUMULATIVE_CAP = 22
MAX_CONCURRENCY = 2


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


def _http_get_json(url: str, timeout: float = 3.0) -> tuple[int, dict[str, Any]]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def _sanitize_obj(obj: Any) -> Any:
    """Strip any host absolute paths or drive letters before persisting reports/manifests."""
    if isinstance(obj, str):
        s = re.sub(r"[A-Za-z]:[\\/][^\s\"'`,;)]+", "<sanitized_path>", obj)
        return s
    if isinstance(obj, list):
        return [_sanitize_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _sanitize_obj(v) for k, v in obj.items()}
    return obj


def _start_local_llama_server(work_dir: Path) -> tuple[subprocess.Popen, str, int]:
    assert GGUF_PATH.is_file(), f"Missing local GGUF: {GGUF_PATH}"
    assert LLAMA_ZIP_PATH.is_file(), f"Missing llama.cpp zip: {LLAMA_ZIP_PATH}"
    assert _sha256_file(GGUF_PATH) == EXPECTED_GGUF_SHA, "Local GGUF SHA-256 mismatch!"

    llama_bin = work_dir / "llama-bin"
    llama_bin.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(LLAMA_ZIP_PATH, "r") as zf:
        for name in zf.namelist():
            if name == "llama-server.exe" or name.endswith(".dll"):
                zf.extract(name, llama_bin)

    exe = llama_bin / "llama-server.exe"
    assert exe.is_file(), "llama-server.exe missing after extraction"
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}/v1"
    cmd = [
        str(exe),
        "-m", str(GGUF_PATH),
        "--alias", MODEL_ALIAS,
        "--host", "127.0.0.1",
        "--port", str(port),
        "-np", str(MAX_CONCURRENCY),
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
    while time.time() < deadline:
        if proc.poll() is not None:
            err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
            raise RuntimeError(f"llama-server.exe exited early (code={proc.returncode}): {err[-600:]}")
        try:
            code, info = _http_get_json(f"http://127.0.0.1:{port}/health", timeout=2.0)
            if code == 200 and info.get("status") == "ok":
                return proc, base_url, port
        except Exception:
            pass
        time.sleep(0.3)
    proc.terminate()
    raise RuntimeError("llama-server.exe did not become healthy within 45s.")


def _stop_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def _summarize_run(detail: dict[str, Any], manifest: dict[str, Any], label: str, scenario: str) -> dict[str, Any]:
    cv = detail.get("claim_verification") or {}
    rem = detail.get("remediation") or {}
    revs = detail.get("reviews") or []
    last_rev = revs[-1] if revs else {}
    return {
        "label": label,
        "scenario": scenario,
        "status": detail.get("status"),
        "outcome": detail.get("outcome"),
        "reason": detail.get("reason"),
        "error": detail.get("error", ""),
        "rounds_executed": detail.get("rounds_executed"),
        "calls": detail.get("calls"),
        "elapsed_seconds": detail.get("elapsed_seconds"),
        "http_concurrency": detail.get("http_concurrency"),
        "evidence_registered_count": len(detail.get("evidence") or []),
        "evidence_ids": [e.get("id") for e in (detail.get("evidence") or [])],
        "evidence_files": [
            {"id": e.get("id"), "round": e.get("round"), "file": e.get("file"), "verification_status": e.get("verification_status")}
            for e in (detail.get("evidence") or [])
        ],
        "evidence_coverage": detail.get("evidence_coverage"),
        "model_verdict": cv.get("model_verdict") or last_rev.get("model_verdict") or last_rev.get("verdict"),
        "rule_verdict": cv.get("rule_verdict") or last_rev.get("rule_verdict") or "",
        "effective_verdict": cv.get("effective_verdict") or last_rev.get("verdict"),
        "intercepted_model_pass": bool(cv.get("intercepted_model_pass")),
        "check_details": [
            {
                "index": c.get("index"),
                "item": c.get("item"),
                "model_verdict": c.get("model_verdict"),
                "rule_verdict": c.get("rule_verdict"),
                "effective_verdict": c.get("verdict"),
                "evidence": c.get("evidence"),
                "fact_ids": c.get("fact_ids"),
                "locators": c.get("locators"),
                "issues": c.get("issues"),
            }
            for c in (last_rev.get("checks") or [])
        ],
        "gaps": detail.get("gaps") or [],
        "remediation": {
            "triggered": bool(rem.get("triggered")),
            "extra_rounds_used": rem.get("extra_rounds_used", 0),
            "reused_workers": rem.get("reused_workers") or [],
            "rerun_workers": rem.get("rerun_workers") or [],
            "stop_reason": rem.get("stop_reason") or "",
            "researcher_todo": rem.get("researcher_todo") or [],
            "before_after_reviews": rem.get("before_after_reviews") or [],
            "actions": rem.get("actions") or [],
        },
        "tasks": [
            {
                "round": t.get("round"),
                "task_id": t.get("task_id"),
                "name": t.get("name"),
                "status": t.get("status"),
                "reused": bool(t.get("reused")),
                "reworked": bool(t.get("reworked")),
                "seconds": t.get("seconds"),
            }
            for t in (manifest.get("tasks") or [])
        ],
        "call_telemetry": detail.get("call_telemetry") or [],
    }


def run_live_g2() -> dict[str, Any]:
    OUT_G2.mkdir(parents=True, exist_ok=True)
    work_dir = OUT_G2 / "_live_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    data_dir = work_dir / "probelab_data"
    data_dir.mkdir(parents=True, exist_ok=True)

    # Strictly isolate PROBELAB_DATA_DIR BEFORE importing app modules!
    os.environ["PROBELAB_DATA_DIR"] = str(data_dir)
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    llama_proc: subprocess.Popen | None = None
    try:
        llama_proc, llama_base_url, llama_port = _start_local_llama_server(work_dir)

        from fastapi.testclient import TestClient
        from app import config, main, storage
        from app.agents import claim_verification, discovery, doi_review, fulltext, llm_client, project_hub, replication, replication_research, runtime
        from app.agents.tools import ToolExecutor
        from app.sse.bus import ActiveRunState

        # Verify optional-model installation intact & strictly disable any network downloads
        doi_review.verify_installation()
        doi_review.available = lambda: False

        async def _forbid_download(*args, **kwargs):
            raise AssertionError("G2 live local run must never download from network!")

        fulltext.download = _forbid_download

        # Wrap runtime.complete_chat with a STRICT hard-cap budget counter (<= 22 total calls, local_only!)
        real_complete_chat = runtime.complete_chat
        budget_state = {"spent": 0, "in_flight": 0, "max_in_flight": 0, "calls": []}

        async def _guarded_complete_chat(*args, **kwargs):
            cfg_arg = kwargs.get("cfg") or (args[0] if args else None)
            if cfg_arg is not None and not str(getattr(cfg_arg, "base_url", "")).startswith(f"http://127.0.0.1:{llama_port}"):
                raise RuntimeError(f"Blocked non-local LLM endpoint: {getattr(cfg_arg, 'base_url', '')}")
            if budget_state["spent"] >= HARD_MAX_REMAINING_CALLS:
                raise RuntimeError(f"G2 hard remaining budget cap ({HARD_MAX_REMAINING_CALLS} calls; cumulative <= {HARD_CUMULATIVE_CAP}) reached!")
            budget_state["spent"] += 1
            seq = budget_state["spent"]
            budget_state["in_flight"] += 1
            if budget_state["in_flight"] > budget_state["max_in_flight"]:
                budget_state["max_in_flight"] = budget_state["in_flight"]
            t0 = time.monotonic()
            try:
                resp = await real_complete_chat(*args, **kwargs)
                budget_state["calls"].append(
                    {
                        "seq": seq,
                        "duration_s": round(time.monotonic() - t0, 3),
                        "finish_reason": getattr(resp, "finish_reason", "stop"),
                        "usage": dict(getattr(resp, "usage", {}) or {}),
                    }
                )
                return resp
            finally:
                budget_state["in_flight"] -= 1

        runtime.complete_chat = _guarded_complete_chat

        # Import verified read-only Horst 2022 public sample into isolated PROBELAB_DATA_DIR
        pdf_bytes = (ROUND6_SOURCE / "paper.pdf").read_bytes()
        csv_bytes = (ROUND6_SOURCE / "penguins.csv").read_bytes()

        with TestClient(main.app) as client:
            if not client.get("/api/replication/cache-status").json().get("available"):
                imp_r = client.post(
                    "/api/replication/cache/import",
                    files={"paper_pdf": ("paper.pdf", pdf_bytes, "application/pdf"), "penguins_csv": ("penguins.csv", csv_bytes, "text/csv")},
                )
                assert imp_r.status_code in (200, 409), imp_r.text

            cfg = config.load_config()
            cfg.chat.provider_type = "openai"
            cfg.chat.base_url = llama_base_url
            cfg.chat.api_key = ""
            cfg.chat.model = MODEL_ALIAS
            cfg.privacy.mode = "local_only"
            config.save_config(cfg)

            def _wait_done(cid: str, timeout_s: float = 180.0) -> dict[str, Any]:
                dl = time.time() + timeout_s
                cd: dict[str, Any] = {}
                while time.time() < dl:
                    cd = client.get(f"/api/conversations/{cid}").json()
                    if not cd["conversation"].get("running"):
                        return cd
                    time.sleep(0.25)
                raise TimeoutError(f"Conversation {cid} timed out after {timeout_s}s")

            # === RUN 1: Natural Horst 2022 PCA Retest (sensitivity=True) ===
            proj1 = storage.create_project("G2 自然复测 · Horst 2022 PCA")
            pid1 = proj1["id"]
            rep1_r = client.post(
                f"/api/projects/{pid1}/replications/run",
                json={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
            )
            assert rep1_r.status_code == 200, rep1_r.text
            rep1_id = rep1_r.json()["run"]["id"]

            calls_before_r1 = budget_state["spent"]
            l1 = client.post(
                f"/api/projects/{pid1}/replications/{rep1_id}/research-loop",
                json={"max_rounds": 2, "max_calls": 6, "parallelism": 2, "pre_review_remediation": True},
            )
            assert l1.status_code == 200, l1.text
            cid1 = l1.json()["conversation_id"]
            cd1 = _wait_done(cid1)
            det1 = client.get(f"/api/projects/{pid1}/research-runs/{cid1}").json()["run"]
            m1_path = Path(cd1["conversation"]["cwd"]) / det1["folder"] / "manifest.json"
            m1 = json.loads(m1_path.read_text(encoding="utf-8")) if m1_path.is_file() else {}
            r1_calls = budget_state["spent"] - calls_before_r1
            kb1_confirmed = [c for c in project_hub.list_active_verified_cards(pid1) if c.get("card_type") == "verified_finding"]
            (OUT_G2 / "natural_run_manifest.json").write_text(json.dumps(_sanitize_obj(m1), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

            # === RUN 2: Explicitly Labeled Controlled Evidence Gap (sensitivity=False -> real recompute n=333!) ===
            proj2 = storage.create_project("G2 人为控制缺口 · 初始缺少全列敏感性")
            pid2 = proj2["id"]
            rep2_r = client.post(
                f"/api/projects/{pid2}/replications/run",
                json={"method": "example", "offline_cache": True, "sensitivity": False, "cloud": False, "ocr": "off"},
            )
            assert rep2_r.status_code == 200, rep2_r.text
            rep2_id = rep2_r.json()["run"]["id"]

            calls_before_r2 = budget_state["spent"]
            rem_for_r2 = max(6, min(7, HARD_MAX_REMAINING_CALLS - budget_state["spent"]))
            l2 = client.post(
                f"/api/projects/{pid2}/replications/{rep2_id}/research-loop",
                json={"max_rounds": 2, "max_calls": rem_for_r2, "parallelism": 2, "pre_review_remediation": True},
            )
            assert l2.status_code == 200, l2.text
            cid2 = l2.json()["conversation_id"]
            cd2 = _wait_done(cid2)
            det2 = client.get(f"/api/projects/{pid2}/research-runs/{cid2}").json()["run"]
            m2_path = Path(cd2["conversation"]["cwd"]) / det2["folder"] / "manifest.json"
            m2 = json.loads(m2_path.read_text(encoding="utf-8")) if m2_path.is_file() else {}
            r2_calls = budget_state["spent"] - calls_before_r2
            kb2_confirmed = [c for c in project_hub.list_active_verified_cards(pid2) if c.get("card_type") == "verified_finding"]
            (OUT_G2 / "controlled_gap_run_manifest.json").write_text(json.dumps(_sanitize_obj(m2), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

            # === RUN 3: Real-Model Negative Control (only if remaining calls allow within <=22 cumulative cap) ===
            neg_ctrl: dict[str, Any] = {"executed": False, "note": "Skipped to honor <=22 cumulative G2 real-model cap."}
            if budget_state["spent"] < HARD_MAX_REMAINING_CALLS:
                neg_ws = work_dir / "neg_ctrl_ws"
                (neg_ws / "evidence").mkdir(parents=True, exist_ok=True)
                neg_exec = ToolExecutor(neg_ws)
                neg_state = ActiveRunState(conversation_id="g2_neg", run_id="g2_neg_r1", assistant_message_id="g2_neg_m1")
                neg_state.progress = {
                    "round": 1,
                    "checklist": list(replication_research.DEFAULT_CHECKLIST),
                    "replication_grounded": True,
                    "controlled_small_model": True,
                }
                neg_sys, neg_usr, neg_schema, neg_max = replication_research.controlled_stage_spec(
                    "review",
                    neg_state,
                    worker_summaries="分析员未读取任何文件，但宣称作者原始R脚本确实使用了分项舍入且所有结论已证实。",
                )
                t_neg = time.monotonic()
                neg_resp = asyncio.run(
                    _guarded_complete_chat(
                        cfg.chat,
                        messages=[
                            {"role": "system", "content": neg_sys},
                            {"role": "user", "content": neg_usr},
                        ],
                        response_format=neg_schema,
                        max_tokens=neg_max,
                    )
                )
                neg_rendered = replication_research.render_review_json(neg_resp.text, neg_state)
                neg_eval = claim_verification.evaluate_grounded_review(
                    neg_rendered,
                    neg_state,
                    neg_exec,
                    raw_review_obj=neg_state.progress.get("_last_review_raw_obj"),
                )
                neg_ctrl = {
                    "executed": True,
                    "duration_s": round(time.monotonic() - t_neg, 3),
                    "finish_reason": neg_resp.finish_reason,
                    "model_verdict": neg_eval["claim_verification"]["model_verdict"],
                    "rule_verdict": neg_eval["claim_verification"]["rule_verdict"],
                    "effective_verdict": neg_eval["claim_verification"]["effective_verdict"],
                    "intercepted": neg_eval["verdict"] != "PASS",
                    "gaps": [g["code"] for g in neg_eval["gaps"]],
                }

        # Load F1 v2 baseline for explicit comparison
        f1_m = json.loads(F1_V2_MANIFEST.read_text(encoding="utf-8"))
        summary1 = _summarize_run(det1, m1, "natural_horst_pca", "natural_retest_full_evidence")
        summary1["real_qwen_calls_spent"] = r1_calls
        summary1["confirmed_knowledge_cards"] = len(kb1_confirmed)

        summary2 = _summarize_run(det2, m2, "controlled_gap_missing_sensitivity", "controlled_evidence_gap_missing_sensitivity")
        summary2["real_qwen_calls_spent"] = r2_calls
        summary2["confirmed_knowledge_cards"] = len(kb2_confirmed)

        results = _sanitize_obj(
            {
                "schema_version": "probelab.g2_live_verification.v1",
                "mode": "local_only_real_qwen_0_5b",
                "model": MODEL_ALIAS,
                "local_gguf_sha256": EXPECTED_GGUF_SHA,
                "gateway_called": False,
                "real_config_read": False,
                "budget_hard_cap": HARD_CUMULATIVE_CAP,
                "prior_aborted_attempt_calls_budgeted": PRIOR_ATTEMPT_CALLS_BUDGETED,
                "this_run_real_qwen_calls_spent": budget_state["spent"],
                "cumulative_real_qwen_calls_upper_bound": PRIOR_ATTEMPT_CALLS_BUDGETED + budget_state["spent"],
                "max_in_flight_http": budget_state["max_in_flight"],
                "f1_v2_baseline_reference": {
                    "model": f1_m["model"],
                    "outcome": f1_m["outcome"],
                    "main_loop_real_calls": f1_m["main_loop_real_calls"],
                    "review_verdict": f1_m["reviews_summary"][0]["verdict"],
                    "review_cited_evidence": f1_m["reviews_summary"][0]["evidence"],
                    "check_verdicts": [c["verdict"] for c in f1_m["reviews_summary"][0]["checks"]],
                },
                "runs": [summary1, summary2],
                "negative_control_real_model": neg_ctrl,
                "raw_call_log": budget_state["calls"],
            }
        )

        (OUT_G2 / "live_g2_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (OUT_G2 / "natural_run_manifest.json").write_text(json.dumps(_sanitize_obj(m1), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (OUT_G2 / "controlled_gap_run_manifest.json").write_text(json.dumps(_sanitize_obj(m2), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({k: v for k, v in results.items() if k != "raw_call_log"}, indent=2, ensure_ascii=False))
        return results
    finally:
        _stop_proc(llama_proc)
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    run_live_g2()
