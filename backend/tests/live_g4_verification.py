"""Explicit opt-in Batch G4 real local Qwen2.5-0.5B verification runner (NEVER triggered by pytest).

Strictly enforces all G4 constraints:
- Uses ONLY pre-installed verified local Qwen2.5-0.5B-Instruct Q4_K_M GGUF + bundled llama.cpp
  in the EXACT SAME 4096-token slot (-c 8192 -np 2).
- Hard cap: <= 10 real local Qwen HTTP calls total, max concurrency <= 2.
- Isolated temporary PROBELAB_DATA_DIR on D:, privacy.mode = "local_only".
- ZERO access to daily configs, secrets, cloud endpoints, or external gateway.
- Executes:
  1. Read-only production replay of runtime/release-g2d/controlled_gap_run_manifest.json
     (never mutates original; verifies SHA-256 untouched; records exact before/after per-clause
     verdicts, verified_parts, missing_parts, and gap codes).
  2. ONE live controlled-gap production run (sensitivity=False, max_rounds=2, max_calls=10)
     on public runtime/round6-source/ (paper.pdf + penguins.csv) under the 4096-token slot.
- Writes sanitized artifacts to runtime/release-g4/ and stops/cleans up llama-server & temp dirs.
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
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
OPTIONAL_MODEL_DIR = REPO_ROOT / "runtime" / "optional-model"
GGUF_PATH = OPTIONAL_MODEL_DIR / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
LLAMA_ZIP_PATH = OPTIONAL_MODEL_DIR / "llama-b13544.zip"
ROUND6_SOURCE = REPO_ROOT / "runtime" / "round6-source"
G2D_MANIFEST = REPO_ROOT / "runtime" / "release-g2d" / "controlled_gap_run_manifest.json"
OUT_G4 = REPO_ROOT / "runtime" / "release-g4"

EXPECTED_GGUF_SHA = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
MODEL_ALIAS = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
HARD_MAX_G4_CALLS = 10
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
    if isinstance(obj, str):
        return re.sub(r"[A-Za-z]:[\\/][^\s\"'`,;)]+", "<sanitized_path>", obj)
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


def run_g2d_defect_replay() -> dict[str, Any]:
    """Read-only production replay of G2d manifest recording exact before/after per-clause verdicts."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.agents import claim_verification, compound_clause_audit

    sha_before = _sha256_file(G2D_MANIFEST)
    manifest = json.loads(G2D_MANIFEST.read_text(encoding="utf-8"))
    cat = manifest["fact_catalog"]
    rev = manifest["reviews"][-1]
    cv_checks = rev["claim_verification"]["checks"]

    clauses = []
    for c in cv_checks:
        res = claim_verification.verify_claim_against_facts(
            {
                "claim_id": c["claim_id"],
                "statement": c["statement"],
                "limitation": c["limitation"],
                "fact_ids": c["model_fact_ids"],
                "verdict": c["model_verdict"],
                "judgment": c["model_judgment"],
            },
            cat,
            clause_text=c["item"],
            check_index=c["check_index"],
            require_primary_source=True,
            require_fact_ids=True,
        )
        clauses.append(
            {
                "check_index": c["check_index"],
                "item": c["item"],
                "model_verdict": c["model_verdict"],
                "model_fact_ids": c["model_fact_ids"],
                "statement": c["statement"],
                "limitation": c["limitation"],
                "before_g4_saved_verdict": c["effective_verdict"],
                "before_g4_rule_verdict": c["rule_verdict"],
                "after_g4_verdict": res["effective_verdict"],
                "after_g4_rule_verdict": res["rule_verdict"],
                "changed": res["effective_verdict"] != c["effective_verdict"],
                "gap_codes": [g["code"] for g in res["gaps"]],
                "issues": res["issues"],
                "verified_parts": res.get("verified_parts") or [],
                "missing_parts": res.get("missing_parts") or [],
                "independent_numeric_check_status": (c.get("independent_numeric_check") or {}).get("overall_status"),
            }
        )

    ra = compound_clause_audit.reaudit_historical_review(rev, cat)
    sha_after = _sha256_file(G2D_MANIFEST)
    assert sha_before == sha_after, "G2d manifest was mutated!"

    payload = {
        "schema_version": "probelab.g4_g2d_defect_replay.v1",
        "source_manifest": "runtime/release-g2d/controlled_gap_run_manifest.json",
        "source_manifest_sha256": sha_before,
        "source_manifest_unmodified": sha_before == sha_after,
        "changed_clause_count": ra["changed_clause_count"],
        "clauses": clauses,
    }
    OUT_G4.mkdir(parents=True, exist_ok=True)
    (OUT_G4 / "g2d_defect_replay.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return payload


def run_live_g4() -> dict[str, Any]:
    OUT_G4.mkdir(parents=True, exist_ok=True)
    replay_summary = run_g2d_defect_replay()

    work_dir = OUT_G4 / "_live_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    data_dir = work_dir / "probelab_data"
    data_dir.mkdir(parents=True, exist_ok=True)

    os.environ["PROBELAB_DATA_DIR"] = str(data_dir)
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    llama_proc: subprocess.Popen | None = None
    try:
        llama_proc, llama_base_url, llama_port = _start_local_llama_server(work_dir)

        from fastapi.testclient import TestClient
        from app import config, main, storage
        from app.agents import doi_review, fulltext, project_hub, runtime

        doi_review.verify_installation()
        doi_review.available = lambda: False

        async def _forbid_download(*args, **kwargs):
            raise AssertionError("G4 live local run must never access network!")

        fulltext.download = _forbid_download

        real_complete_chat = runtime.complete_chat
        budget_state = {"spent": 0, "in_flight": 0, "max_in_flight": 0, "calls": []}

        async def _guarded_complete_chat(*args, **kwargs):
            cfg_arg = kwargs.get("cfg") or (args[0] if args else None)
            if cfg_arg is not None and not str(getattr(cfg_arg, "base_url", "")).startswith(f"http://127.0.0.1:{llama_port}"):
                raise RuntimeError(f"Blocked non-local LLM endpoint: {getattr(cfg_arg, 'base_url', '')}")
            if budget_state["spent"] >= HARD_MAX_G4_CALLS:
                raise RuntimeError(f"G4 hard cap ({HARD_MAX_G4_CALLS} calls) reached!")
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

        pdf_bytes = (ROUND6_SOURCE / "paper.pdf").read_bytes()
        csv_bytes = (ROUND6_SOURCE / "penguins.csv").read_bytes()

        with TestClient(main.app) as client:
            if not client.get("/api/replication/cache-status").json().get("available"):
                imp_r = client.post(
                    "/api/replication/cache/import",
                    files={
                        "paper_pdf": ("paper.pdf", pdf_bytes, "application/pdf"),
                        "penguins_csv": ("penguins.csv", csv_bytes, "text/csv"),
                    },
                )
                assert imp_r.status_code in (200, 409), imp_r.text

            cfg = config.load_config()
            cfg.chat.provider_type = "openai"
            cfg.chat.base_url = llama_base_url
            cfg.chat.api_key = ""
            cfg.chat.model = MODEL_ALIAS
            cfg.privacy.mode = "local_only"
            config.save_config(cfg)

            proj = storage.create_project("G4 受控缺口复测 · 复合条款与针对性补证")
            pid = proj["id"]
            rep_r = client.post(
                f"/api/projects/{pid}/replications/run",
                json={"method": "example", "offline_cache": True, "sensitivity": False, "cloud": False, "ocr": "off"},
            )
            assert rep_r.status_code == 200, rep_r.text
            rep_id = rep_r.json()["run"]["id"]

            launch_r = client.post(
                f"/api/projects/{pid}/replications/{rep_id}/research-loop",
                json={"max_rounds": 2, "max_calls": HARD_MAX_G4_CALLS, "parallelism": 2, "pre_review_remediation": True},
            )
            assert launch_r.status_code == 200, launch_r.text
            cid = launch_r.json()["conversation_id"]

            deadline = time.time() + 240.0
            cd: dict[str, Any] = {}
            while time.time() < deadline:
                cd = client.get(f"/api/conversations/{cid}").json()
                if not cd["conversation"].get("running"):
                    break
                time.sleep(0.3)

            det = client.get(f"/api/projects/{pid}/research-runs/{cid}").json()["run"]
            m_path = Path(cd["conversation"]["cwd"]) / det["folder"] / "manifest.json"
            manifest = json.loads(m_path.read_text(encoding="utf-8")) if m_path.is_file() else {}
            kb_confirmed = [c for c in project_hub.list_active_verified_cards(pid) if c.get("card_type") == "verified_finding"]

        (OUT_G4 / "live_g4_manifest.json").write_text(
            json.dumps(_sanitize_obj(manifest), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

        revs = det.get("reviews") or []
        last_rev = revs[-1] if revs else {}
        rem = det.get("remediation") or {}
        rev_tel = [c for c in (det.get("call_telemetry") or []) if c.get("phase") == "review"]

        live_summary = _sanitize_obj(
            {
                "schema_version": "probelab.g4_live_verification.v1",
                "mode": "local_only_real_qwen_0_5b",
                "model": MODEL_ALIAS,
                "local_gguf_sha256": EXPECTED_GGUF_SHA,
                "slot_context_limit": 4096,
                "gateway_called": False,
                "real_config_read": False,
                "budget_hard_cap": HARD_MAX_G4_CALLS,
                "real_qwen_calls_spent": budget_state["spent"],
                "max_in_flight_http": budget_state["max_in_flight"],
                "g2d_defect_replay": {
                    "changed_clause_count": replay_summary["changed_clause_count"],
                    "source_manifest_unmodified": replay_summary["source_manifest_unmodified"],
                },
                "controlled_gap_run": {
                    "status": det.get("status"),
                    "outcome": det.get("outcome"),
                    "incomplete": bool(det.get("incomplete")),
                    "rounds_executed": det.get("rounds_executed"),
                    "calls": det.get("calls"),
                    "elapsed_seconds": det.get("elapsed_seconds"),
                    "reviewer_prompt_tokens": [c.get("prompt_tokens") for c in rev_tel],
                    "reviewer_completion_tokens": [c.get("completion_tokens") for c in rev_tel],
                    "reviewer_finish_reasons": [c.get("finish_reason") for c in rev_tel],
                    "context_guard": det.get("context_guard") or [],
                    "evidence_ids": [e.get("id") for e in (det.get("evidence") or [])],
                    "confirmed_knowledge_cards": len(kb_confirmed),
                    "reviews_per_round": [
                        {
                            "round": r.get("round"),
                            "verdict": r.get("verdict"),
                            "model_verdict": r.get("model_verdict"),
                            "rule_verdict": r.get("rule_verdict"),
                            "checks": [
                                {
                                    "index": c.get("index"),
                                    "item": c.get("item"),
                                    "model_verdict": c.get("model_verdict"),
                                    "rule_verdict": c.get("rule_verdict"),
                                    "effective_verdict": c.get("verdict"),
                                    "fact_ids": c.get("fact_ids") or [],
                                    "evidence": c.get("evidence") or [],
                                    "statement": c.get("statement") or "",
                                    "limitation": c.get("limitation") or "",
                                    "verified_parts": c.get("verified_parts") or [],
                                    "missing_parts": c.get("missing_parts") or [],
                                    "issues": c.get("issues") or [],
                                    "independent_numeric_check_status": (c.get("independent_numeric_check") or {}).get("overall_status"),
                                }
                                for c in (r.get("checks") or [])
                            ],
                        }
                        for r in revs
                    ],
                    "remediation": {
                        "triggered": bool(rem.get("triggered")),
                        "extra_rounds_used": rem.get("extra_rounds_used", 0),
                        "stop_reason": rem.get("stop_reason") or "",
                        "reused_workers": rem.get("reused_workers") or [],
                        "rerun_workers": rem.get("rerun_workers") or [],
                        "actions": rem.get("actions") or [],
                        "researcher_todo": rem.get("researcher_todo") or [],
                        "before_after_reviews": rem.get("before_after_reviews") or [],
                    },
                },
                "raw_call_log": budget_state["calls"],
            }
        )
        (OUT_G4 / "live_g4_qwen_results.json").write_text(
            json.dumps(live_summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return live_summary
    finally:
        _stop_proc(llama_proc)
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    out = run_live_g4()
    print(json.dumps(out, indent=2, ensure_ascii=False))
