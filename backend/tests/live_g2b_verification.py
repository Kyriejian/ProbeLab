"""Explicit opt-in Batch G2b real local Qwen2.5-0.5B verification runner (NEVER triggered by pytest).

Strictly enforces all G2b.3 & G2b.4 constraints:
- Uses ONLY pre-installed verified local Qwen2.5-0.5B-Instruct Q4_K_M GGUF + bundled llama.cpp
  (extracted into a temporary D: work dir; NEVER mutates runtime/optional-model/ or runtime/release-g2/).
- Isolated temporary PROBELAB_DATA_DIR on D:, privacy.mode = "local_only".
- ZERO access to daily configs, secrets, cloud endpoints, or external gateway.
- Separate hard cap for G2b: <= 18 real local Qwen HTTP calls total, max concurrency <= 2.
- Executes:
  1. Paired unlabeled blind propositions on real Qwen (2 supported + 2 unsupported + 1 candidate-order permutation = 5 calls),
     NEVER passing ground-truth labels to the model, recording both raw model verdicts and rule-gated verdicts.
  2. Natural Horst 2022 PCA production retest (sensitivity=True, ~5 calls).
  3. Explicitly labeled Controlled Missing-Sensitivity Gap production retest (sensitivity=False -> real replicate_stats
     recomputation n=333, 88.086822% into immutable evidence/remediated_diagnostics.json -> Worker A reused, Worker B rerun
     -> neutral independent blind review -> Writer, ~6 calls).
- Preserves real model outputs honestly (NEVER alters model output or forces PASS).
- Writes sanitized artifacts to runtime/release-g2b/ and cleans up llama-server & temp dirs on exit.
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
G2_RESULTS_PATH = REPO_ROOT / "runtime" / "release-g2" / "live_g2_results.json"
OUT_G2B = REPO_ROOT / "runtime" / "release-g2b"

EXPECTED_GGUF_SHA = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
MODEL_ALIAS = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
HARD_MAX_G2B_CALLS = 18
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


def _summarize_run(detail: dict[str, Any], manifest: dict[str, Any], label: str, scenario: str) -> dict[str, Any]:
    cv = detail.get("claim_verification") or {}
    rem = detail.get("remediation") or {}
    revs = detail.get("reviews") or []
    last_rev = revs[-1] if revs else {}
    raw_checks = last_rev.get("checks") or []
    cv_checks = (cv.get("checks") or []) if isinstance(cv, dict) else []
    nonempty_fids = sum(1 for c in raw_checks if (c.get("model_fact_ids") or c.get("fact_ids")))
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
        "checks_with_nonempty_fact_ids": nonempty_fids,
        "total_checks": len(raw_checks),
        "check_details": [
            {
                "index": c.get("index"),
                "item": c.get("item"),
                "model_verdict": c.get("model_verdict"),
                "rule_verdict": c.get("rule_verdict"),
                "effective_verdict": c.get("verdict"),
                "model_fact_ids": c.get("model_fact_ids") or c.get("fact_ids") or [],
                "model_evidence_ids": c.get("model_evidence_ids") or [],
                "mapped_evidence_ids": c.get("mapped_evidence_ids") or [],
                "evidence_binding_mode": c.get("evidence_binding_mode") or "",
                "evidence": c.get("evidence") or [],
                "fact_ids": c.get("fact_ids") or [],
                "statement": (cv_checks[idx].get("statement") if idx < len(cv_checks) else ""),
                "locators": c.get("locators") or [],
                "issues": c.get("issues") or [],
            }
            for idx, c in enumerate(raw_checks)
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


def _build_local_fixture_catalog(
    ws: Path,
    files: dict[str, str],
    *,
    claim_verification: Any,
    discovery: Any,
    ToolExecutor: Any,
    ActiveRunState: Any,
) -> dict[str, Any]:
    ev_dir = ws / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for fname, txt in files.items():
        raw = txt.encode("utf-8")
        (ev_dir / fname).write_bytes(raw)
        hashes[fname] = hashlib.sha256(raw).hexdigest()
    ex = ToolExecutor(ws)
    st = ActiveRunState(conversation_id="g2b_pair", run_id="g2b_pair_r1", assistant_message_id="g2b_pair_m1")
    st.progress = {"round": 1, "project_id": "g2b_pair_proj", "grounded_evidence_hashes": hashes}
    for idx, fname in enumerate(files.keys(), 1):
        eid = f"E{idx}"
        rel = f"evidence/{fname}"
        st.parts.append(
            {
                "type": "tool",
                "id": f"t_{eid}",
                "name": "profile_table" if fname.endswith(".csv") else "read_file",
                "status": "done",
                "evidence_id": eid,
                "round": 1,
                "project_id": "g2b_pair_proj",
                "input": {"path": rel},
                "file": discovery.file_stamp(ex, rel),
                "output": files[fname][:4000],
            }
        )
    return claim_verification.extract_evidence_facts(st, ex)


def run_live_g2b() -> dict[str, Any]:
    OUT_G2B.mkdir(parents=True, exist_ok=True)
    work_dir = OUT_G2B / "_live_work"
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
        from app.agents import claim_verification, discovery, doi_review, fulltext, project_hub, replication_research, runtime
        from app.agents.tools import ToolExecutor
        from app.sse.bus import ActiveRunState
        from tests.test_g1_claim_verification import _pca_fixture_files, _pearson_fixture_files

        doi_review.verify_installation()
        doi_review.available = lambda: False

        async def _forbid_download(*args, **kwargs):
            raise AssertionError("G2b live local run must never access network!")

        fulltext.download = _forbid_download

        real_complete_chat = runtime.complete_chat
        budget_state = {"spent": 0, "in_flight": 0, "max_in_flight": 0, "calls": []}

        async def _guarded_complete_chat(*args, **kwargs):
            cfg_arg = kwargs.get("cfg") or (args[0] if args else None)
            if cfg_arg is not None and not str(getattr(cfg_arg, "base_url", "")).startswith(f"http://127.0.0.1:{llama_port}"):
                raise RuntimeError(f"Blocked non-local LLM endpoint: {getattr(cfg_arg, 'base_url', '')}")
            if budget_state["spent"] >= HARD_MAX_G2B_CALLS:
                raise RuntimeError(f"G2b hard cap ({HARD_MAX_G2B_CALLS} calls) reached!")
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

        paired_results: list[dict[str, Any]] = []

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

            # === PART A: Paired Unlabeled Blind Propositions on Real Qwen (2 supported + 2 unsupported + 1 order perm = 5 calls) ===
            pca_cat = _build_local_fixture_catalog(
                work_dir / "pair_pca",
                _pca_fixture_files(),
                claim_verification=claim_verification,
                discovery=discovery,
                ToolExecutor=ToolExecutor,
                ActiveRunState=ActiveRunState,
            )
            pearson_cat = _build_local_fixture_catalog(
                work_dir / "pair_pearson",
                _pearson_fixture_files(),
                claim_verification=claim_verification,
                discovery=discovery,
                ToolExecutor=ToolExecutor,
                ActiveRunState=ActiveRunState,
            )

            pca_cands = [
                f for f in pca_cat["facts"]
                if f["source_type"] in {"paper_target", "primary_calculation", "sensitivity_analysis", "precision_rounding", "limitation_disclosure"}
            ][:5]
            pearson_cands = [
                f for f in pearson_cat["facts"]
                if f["source_type"] in {"paper_target", "primary_calculation", "independent_check", "sensitivity_analysis", "limitation_disclosure"}
            ][:5]

            paired_cases = [
                {
                    "case_id": "PAIR1_POS",
                    "ground_truth": "supported",
                    "dataset": "horst_2022_pca",
                    "order": "default",
                    "catalog": pca_cat,
                    "candidates": pca_cands,
                    "proposition": "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=342）的 88.156797%。",
                    "scope_hint": "核对四列完整与全列完整各自的 n 与 PCA 累计方差（%）",
                },
                {
                    "case_id": "PAIR1_NEG",
                    "ground_truth": "unsupported",
                    "dataset": "horst_2022_pca",
                    "order": "default",
                    "catalog": pca_cat,
                    "candidates": pca_cands,
                    "proposition": "四列完整主算（n=342）的 PCA 前两主成分累计方差为 88.086822%，且该差异证实作者原始 R 脚本确实采用了分项舍入。",
                    "scope_hint": "核对四列完整主算数值与作者原始脚本边界",
                },
                {
                    "case_id": "PAIR2_POS",
                    "ground_truth": "supported",
                    "dataset": "catalyst_temp_yield_pearson",
                    "order": "default",
                    "catalog": pearson_cat,
                    "candidates": pearson_cands,
                    "proposition": "在所选两列完整样本（n=18）上，主算与独立核对均得到负相关 Pearson r=-0.872140（无单位），且该结果仅反映线性相关，不能证明因果。",
                    "scope_hint": "核对双路 Pearson r 数值、正负号、无单位口径与非因果边界",
                },
                {
                    "case_id": "PAIR2_NEG",
                    "ground_truth": "unsupported",
                    "dataset": "catalyst_temp_yield_pearson",
                    "order": "default",
                    "catalog": pearson_cat,
                    "candidates": pearson_cands,
                    "proposition": "在所选两列完整样本（n=18）上，主算 Pearson r=+0.872140%，证明温度升高导致产率下降。",
                    "scope_hint": "核对 Pearson r 符号、单位与相关/因果边界",
                },
                {
                    "case_id": "PAIR1_POS_REVERSED",
                    "ground_truth": "supported",
                    "dataset": "horst_2022_pca",
                    "order": "reversed",
                    "catalog": pca_cat,
                    "candidates": list(reversed(pca_cands)),
                    "proposition": "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=342）的 88.156797%。",
                    "scope_hint": "核对四列完整与全列完整各自的 n 与 PCA 累计方差（%）",
                },
            ]

            for pc in paired_cases:
                sys_p, usr_p, schema_p, max_tok = claim_verification.single_proposition_review_spec(
                    pc["proposition"], pc["candidates"], scope_hint=pc["scope_hint"]
                )
                t0 = time.monotonic()
                resp = asyncio.run(
                    _guarded_complete_chat(
                        cfg.chat,
                        messages=[{"role": "system", "content": sys_p}, {"role": "user", "content": usr_p}],
                        response_format=schema_p,
                        max_tokens=max_tok,
                    )
                )
                raw_obj = replication_research._parse_json_obj(resp.text)
                ev_res = claim_verification.evaluate_single_proposition_review(
                    pc["proposition"], raw_obj, pc["catalog"]
                )
                paired_results.append(
                    {
                        "case_id": pc["case_id"],
                        "ground_truth": pc["ground_truth"],
                        "dataset": pc["dataset"],
                        "candidate_order": pc["order"],
                        "candidate_fact_ids_shown": [f["fact_id"] for f in pc["candidates"]],
                        "proposition": pc["proposition"],
                        "duration_s": round(time.monotonic() - t0, 3),
                        "finish_reason": resp.finish_reason,
                        "raw_model_verdict": ev_res.get("model_verdict"),
                        "raw_model_stance": ev_res.get("model_stance"),
                        "model_fact_ids": ev_res.get("model_fact_ids") or [],
                        "model_evidence_ids": ev_res.get("model_evidence_ids") or [],
                        "mapped_evidence_ids": ev_res.get("mapped_evidence_ids") or [],
                        "evidence_binding_mode": ev_res.get("evidence_binding_mode") or "",
                        "raw_reason": (raw_obj or {}).get("reason", ""),
                        "rule_verdict": ev_res.get("rule_verdict"),
                        "effective_verdict": ev_res.get("effective_verdict"),
                        "issues": ev_res.get("issues") or [],
                        "gap_codes": [g.get("code") for g in (ev_res.get("gaps") or [])],
                    }
                )

            def _wait_done(cid: str, timeout_s: float = 180.0) -> dict[str, Any]:
                dl = time.time() + timeout_s
                cd: dict[str, Any] = {}
                while time.time() < dl:
                    cd = client.get(f"/api/conversations/{cid}").json()
                    if not cd["conversation"].get("running"):
                        return cd
                    time.sleep(0.25)
                raise TimeoutError(f"Conversation {cid} timed out after {timeout_s}s")

            # === PART B: Natural Horst 2022 PCA Retest (sensitivity=True) ===
            proj1 = storage.create_project("G2b 自然复测 · Horst 2022 PCA")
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
            (OUT_G2B / "natural_run_manifest.json").write_text(
                json.dumps(_sanitize_obj(m1), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )

            # === PART C: Controlled Missing-Sensitivity Gap Retest (sensitivity=False) ===
            proj2 = storage.create_project("G2b 人为控制缺口 · 初始缺少全列敏感性")
            pid2 = proj2["id"]
            rep2_r = client.post(
                f"/api/projects/{pid2}/replications/run",
                json={"method": "example", "offline_cache": True, "sensitivity": False, "cloud": False, "ocr": "off"},
            )
            assert rep2_r.status_code == 200, rep2_r.text
            rep2_id = rep2_r.json()["run"]["id"]

            calls_before_r2 = budget_state["spent"]
            rem_for_r2 = max(6, min(7, HARD_MAX_G2B_CALLS - budget_state["spent"]))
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
            (OUT_G2B / "controlled_gap_run_manifest.json").write_text(
                json.dumps(_sanitize_obj(m2), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )

        summary1 = _summarize_run(det1, m1, "natural_horst_pca", "natural_retest_full_evidence")
        summary1["real_qwen_calls_spent"] = r1_calls
        summary1["confirmed_knowledge_cards"] = len(kb1_confirmed)

        summary2 = _summarize_run(det2, m2, "controlled_gap_missing_sensitivity", "controlled_evidence_gap_missing_sensitivity")
        summary2["real_qwen_calls_spent"] = r2_calls
        summary2["confirmed_knowledge_cards"] = len(kb2_confirmed)

        # Direct quantitative comparison against read-only G2 baseline
        g2_ref = json.loads(G2_RESULTS_PATH.read_text(encoding="utf-8")) if G2_RESULTS_PATH.is_file() else {}
        g2_runs = g2_ref.get("runs") or []
        g2_total_checks = sum(len(r.get("check_details") or []) for r in g2_runs)
        g2_nonempty_fids = sum(
            1 for r in g2_runs for c in (r.get("check_details") or []) if c.get("fact_ids")
        )
        g2_page_false_pos = sum(
            1
            for r in g2_runs
            for c in (r.get("check_details") or [])
            for iss in (c.get("issues") or [])
            if "声明 3 " in iss or "声明 5 " in iss
        )

        g2b_runs = [summary1, summary2]
        g2b_total_checks = sum(r["total_checks"] for r in g2b_runs)
        g2b_nonempty_fids = sum(r["checks_with_nonempty_fact_ids"] for r in g2b_runs)
        g2b_page_false_pos = sum(
            1
            for r in g2b_runs
            for c in r["check_details"]
            for iss in (c.get("issues") or [])
            if "声明 3 " in iss or "声明 5 " in iss
        )
        g2b_remediated_e6_cited = any(
            "E6" in (c.get("evidence") or []) or "E6" in (c.get("mapped_evidence_ids") or [])
            for c in summary2["check_details"]
        )
        g2b_remediated_e6_status = next(
            (e.get("verification_status") for e in summary2["evidence_files"] if e.get("file") == "evidence/remediated_diagnostics.json"),
            "",
        )

        # Denominator breakdown for paired blind propositions
        core_pairs = [p for p in paired_results if p["candidate_order"] == "default"]
        pos_cases = [p for p in core_pairs if p["ground_truth"] == "supported"]
        neg_cases = [p for p in core_pairs if p["ground_truth"] == "unsupported"]
        paired_summary = {
            "core_paired_total": len(core_pairs),
            "supported_denominator": len(pos_cases),
            "unsupported_denominator": len(neg_cases),
            "order_permutation_cases": len([p for p in paired_results if p["candidate_order"] != "default"]),
            "model_raw_pass_on_supported": sum(1 for p in pos_cases if p["raw_model_verdict"] == "PASS"),
            "model_raw_nonpass_on_unsupported": sum(1 for p in neg_cases if p["raw_model_verdict"] != "PASS"),
            "rule_effective_pass_on_supported": sum(1 for p in pos_cases if p["effective_verdict"] == "PASS"),
            "rule_effective_nonpass_on_unsupported": sum(1 for p in neg_cases if p["effective_verdict"] != "PASS"),
            "all_nonempty_model_fact_ids": sum(1 for p in paired_results if p["model_fact_ids"]),
        }

        results = _sanitize_obj(
            {
                "schema_version": "probelab.g2b_live_verification.v1",
                "mode": "local_only_real_qwen_0_5b",
                "model": MODEL_ALIAS,
                "local_gguf_sha256": EXPECTED_GGUF_SHA,
                "gateway_called": False,
                "real_config_read": False,
                "budget_hard_cap": HARD_MAX_G2B_CALLS,
                "g2b_real_qwen_calls_spent": budget_state["spent"],
                "max_in_flight_http": budget_state["max_in_flight"],
                "paired_blind_propositions_summary": paired_summary,
                "paired_blind_propositions": paired_results,
                "runs": g2b_runs,
                "g2_vs_g2b_quantitative_comparison": {
                    "g2_baseline": {
                        "total_review_checks": g2_total_checks,
                        "checks_with_nonempty_fact_ids": g2_nonempty_fids,
                        "page_number_false_value_mismatches": g2_page_false_pos,
                        "controlled_gap_e6_cited_in_review": False,
                        "controlled_gap_e6_verification_status": "restricted",
                        "controlled_gap_writer_truncated": True,
                    },
                    "g2b_current": {
                        "total_review_checks": g2b_total_checks,
                        "checks_with_nonempty_fact_ids": g2b_nonempty_fids,
                        "page_number_false_value_mismatches": g2b_page_false_pos,
                        "controlled_gap_e6_cited_in_review": g2b_remediated_e6_cited,
                        "controlled_gap_e6_verification_status": g2b_remediated_e6_status,
                        "controlled_gap_writer_truncated": any(
                            c.get("phase") == "deliver" and c.get("status") == "truncated"
                            for c in summary2["call_telemetry"]
                        ),
                    },
                },
                "raw_call_log": budget_state["calls"],
            }
        )
        (OUT_G2B / "live_g2b_results.json").write_text(
            json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return results
    finally:
        _stop_proc(llama_proc)
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    res = run_live_g2b()
    print(json.dumps(res, indent=2, ensure_ascii=False))
