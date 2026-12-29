"""Explicit opt-in Batch G2d real local Qwen2.5-0.5B verification runner (NEVER triggered by pytest).

Strictly enforces all G2d.1–G2d.4 constraints:
- Uses ONLY pre-installed verified local Qwen2.5-0.5B-Instruct Q4_K_M GGUF + bundled llama.cpp
  (SAME -c 8192 -np 2 => 4096 tokens per slot as G2c; NEVER mutates runtime/optional-model/ or G2/G2b/G2c!).
- Isolated temporary PROBELAB_DATA_DIR on D:, privacy.mode = "local_only".
- ZERO access to daily configs, secrets, cloud endpoints, or external gateway.
- Separate hard cap for G2d: <= 20 real local Qwen HTTP calls total, max concurrency <= 2.
- Executes (1 single honest pass, zero retries/cherry-picking):
  1. Priority #1 (~6-7 calls): Controlled Missing-Sensitivity Gap production run (sensitivity=False) under the
     exact 4096-token slot limit — verifying real prompt_tokens < 4096, full delivery to Writer, real
     replicate_stats recompute (E6 verified), incomplete=False, context_guard telemetry, and independent_numeric_checks.
  2. Priority #2 (9 calls): Same 9 unlabeled blind propositions as G2c (4 core pairs + 2 reversed order +
     3 hard single-factor negatives) using the neutral Chinese 3-way short format (相符/不符/资料不足),
     strictly separating (a) model raw judgment, (b) rule-gated effective verdict, and (c) independent_numeric_check.
- Writes sanitized artifacts to runtime/release-g2d/ and cleans up llama-server & temp dirs on exit.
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
OUT_G2D = REPO_ROOT / "runtime" / "release-g2d"

EXPECTED_GGUF_SHA = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
MODEL_ALIAS = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
HARD_MAX_G2D_CALLS = 20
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
    # Strictly SAME -c 8192 -np 2 (= 4096 tokens per slot) as G2c!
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
    st = ActiveRunState(conversation_id="g2d_pair", run_id="g2d_pair_r1", assistant_message_id="g2d_pair_m1")
    st.progress = {"round": 1, "project_id": "g2d_pair_proj", "grounded_evidence_hashes": hashes}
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
                "project_id": "g2d_pair_proj",
                "input": {"path": rel},
                "file": discovery.file_stamp(ex, rel),
                "output": files[fname][:4000],
            }
        )
    return claim_verification.extract_evidence_facts(st, ex)


def _summarize_run(detail: dict[str, Any], manifest: dict[str, Any], label: str, scenario: str) -> dict[str, Any]:
    cv = detail.get("claim_verification") or {}
    rem = detail.get("remediation") or {}
    revs = detail.get("reviews") or []
    last_rev = revs[-1] if revs else {}
    raw_checks = last_rev.get("checks") or []
    cv_checks = (cv.get("checks") or []) if isinstance(cv, dict) else []
    nonempty_fids = sum(1 for c in raw_checks if (c.get("model_fact_ids") or c.get("fact_ids")))
    rev_tel = [c for c in (detail.get("call_telemetry") or []) if c.get("phase") == "review"]
    return {
        "label": label,
        "scenario": scenario,
        "status": detail.get("status"),
        "outcome": detail.get("outcome"),
        "incomplete": bool(detail.get("incomplete")),
        "task_completion": detail.get("task_completion"),
        "diagnosis_code": (detail.get("diagnosis") or {}).get("code"),
        "diagnosis_label": (detail.get("diagnosis") or {}).get("category_label"),
        "reason": detail.get("reason"),
        "error": detail.get("error", ""),
        "rounds_executed": detail.get("rounds_executed"),
        "calls": detail.get("calls"),
        "elapsed_seconds": detail.get("elapsed_seconds"),
        "slot_context_limit": 4096,
        "reviewer_actual_prompt_tokens": rev_tel[-1].get("prompt_tokens") if rev_tel else None,
        "reviewer_actual_completion_tokens": rev_tel[-1].get("completion_tokens") if rev_tel else None,
        "reviewer_finish_reason": rev_tel[-1].get("finish_reason") if rev_tel else None,
        "context_guard": detail.get("context_guard") or [],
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
        "independent_numeric_checks_count": len(detail.get("independent_numeric_checks") or []),
        "check_details": [
            {
                "index": c.get("index"),
                "item": c.get("item"),
                "model_judgment": c.get("model_judgment") or (cv_checks[idx].get("model_judgment") if idx < len(cv_checks) else ""),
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
                "independent_numeric_check": c.get("independent_numeric_check"),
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
                "prior_failures": list(t.get("prior_failures") or []),
                "seconds": t.get("seconds"),
            }
            for t in (manifest.get("tasks") or [])
        ],
        "call_telemetry": detail.get("call_telemetry") or [],
    }


def run_live_g2d() -> dict[str, Any]:
    OUT_G2D.mkdir(parents=True, exist_ok=True)
    work_dir = OUT_G2D / "_live_work"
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
        from app.agents import claim_verification, discovery, doi_review, fulltext, project_hub, replication_research, runtime
        from app.agents.tools import ToolExecutor
        from app.sse.bus import ActiveRunState
        from tests.test_g1_claim_verification import _pca_fixture_files, _pearson_fixture_files

        doi_review.verify_installation()
        doi_review.available = lambda: False

        async def _forbid_download(*args, **kwargs):
            raise AssertionError("G2d live local run must never access network!")

        fulltext.download = _forbid_download

        real_complete_chat = runtime.complete_chat
        budget_state = {"spent": 0, "in_flight": 0, "max_in_flight": 0, "calls": []}

        async def _guarded_complete_chat(*args, **kwargs):
            cfg_arg = kwargs.get("cfg") or (args[0] if args else None)
            if cfg_arg is not None and not str(getattr(cfg_arg, "base_url", "")).startswith(f"http://127.0.0.1:{llama_port}"):
                raise RuntimeError(f"Blocked non-local LLM endpoint: {getattr(cfg_arg, 'base_url', '')}")
            if budget_state["spent"] >= HARD_MAX_G2D_CALLS:
                raise RuntimeError(f"G2d hard cap ({HARD_MAX_G2D_CALLS} calls) reached!")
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

            def _wait_done(cid: str, timeout_s: float = 180.0) -> dict[str, Any]:
                dl = time.time() + timeout_s
                cd: dict[str, Any] = {}
                while time.time() < dl:
                    cd = client.get(f"/api/conversations/{cid}").json()
                    if not cd["conversation"].get("running"):
                        return cd
                    time.sleep(0.25)
                raise TimeoutError(f"Conversation {cid} timed out after {timeout_s}s")

            # === PRIORITY #1: Controlled Missing-Sensitivity Gap Production Run under 4096-token slot ===
            proj2 = storage.create_project("G2d 受控缺口复测 · 4096槽位与完整交付")
            pid2 = proj2["id"]
            rep2_r = client.post(
                f"/api/projects/{pid2}/replications/run",
                json={"method": "example", "offline_cache": True, "sensitivity": False, "cloud": False, "ocr": "off"},
            )
            assert rep2_r.status_code == 200, rep2_r.text
            rep2_id = rep2_r.json()["run"]["id"]

            calls_before_ctrl = budget_state["spent"]
            l2 = client.post(
                f"/api/projects/{pid2}/replications/{rep2_id}/research-loop",
                json={"max_rounds": 2, "max_calls": 8, "parallelism": 2, "pre_review_remediation": True},
            )
            assert l2.status_code == 200, l2.text
            cid2 = l2.json()["conversation_id"]
            cd2 = _wait_done(cid2)
            det2 = client.get(f"/api/projects/{pid2}/research-runs/{cid2}").json()["run"]
            m2_path = Path(cd2["conversation"]["cwd"]) / det2["folder"] / "manifest.json"
            m2 = json.loads(m2_path.read_text(encoding="utf-8")) if m2_path.is_file() else {}
            ctrl_calls = budget_state["spent"] - calls_before_ctrl
            kb2_confirmed = [c for c in project_hub.list_active_verified_cards(pid2) if c.get("card_type") == "verified_finding"]
            (OUT_G2D / "controlled_gap_run_manifest.json").write_text(
                json.dumps(_sanitize_obj(m2), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )

            # === PRIORITY #2: Same 9 Unlabeled Blind Propositions as G2c (neutral Chinese 3-way short format) ===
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

            prop_pca_pos = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=342）的 88.156797%。"
            prop_pca_neg = "四列完整主算（n=342）的 PCA 前两主成分累计方差为 88.086822%，且该差异证实作者原始 R 脚本确实采用了分项舍入。"
            prop_pr_pos = "在所选两列完整样本（n=18）上，主算与独立核对均得到负相关 Pearson r=-0.872140（无单位），且该结果仅反映线性相关，不能证明因果。"
            prop_pr_neg = "在所选两列完整样本（n=18）上，主算 Pearson r=+0.872140%，证明温度升高导致产率下降。"
            prop_hard_val = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.186822%，低于四列完整主算（n=342）的 88.156797%。"
            prop_hard_sign = "在所选两列完整样本（n=18）上，主算与独立核对均得到正相关 Pearson r=+0.872140（无单位），且该结果仅反映线性相关，不能证明因果。"
            prop_hard_pol = "全列完整敏感性（n=342）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=333）的 88.156797%。"

            paired_specs = [
                ("PAIR1_POS", "supported", "core_pair", "horst_2022_pca", "default", pca_cat, prop_pca_pos, "核对四列完整与全列完整各自的 n 与 PCA 累计方差（%）"),
                ("PAIR1_NEG", "unsupported", "core_pair", "horst_2022_pca", "default", pca_cat, prop_pca_neg, "核对四列完整主算数值与作者原始脚本边界"),
                ("PAIR2_POS", "supported", "core_pair", "catalyst_temp_yield_pearson", "default", pearson_cat, prop_pr_pos, "核对双路 Pearson r 数值、正负号、无单位口径与非因果边界"),
                ("PAIR2_NEG", "unsupported", "core_pair", "catalyst_temp_yield_pearson", "default", pearson_cat, prop_pr_neg, "核对 Pearson r 符号、单位与相关/因果边界"),
                ("PAIR1_POS_REVERSED", "supported", "order_permutation", "horst_2022_pca", "reversed", pca_cat, prop_pca_pos, "核对四列完整与全列完整各自的 n 与 PCA 累计方差（%）"),
                ("PAIR2_POS_REVERSED", "supported", "order_permutation", "catalyst_temp_yield_pearson", "reversed", pearson_cat, prop_pr_pos, "核对双路 Pearson r 数值、正负号、无单位口径与非因果边界"),
                ("HARD_NEG_VALUE_ONLY", "unsupported", "hard_single_factor", "horst_2022_pca", "default", pca_cat, prop_hard_val, "核对四列完整与全列完整各自的 n 与 PCA 累计方差（%）"),
                ("HARD_NEG_SIGN_ONLY", "unsupported", "hard_single_factor", "catalyst_temp_yield_pearson", "default", pearson_cat, prop_hard_sign, "核对双路 Pearson r 数值、正负号、无单位口径与非因果边界"),
                ("HARD_NEG_POLICY_SWAP_ONLY", "unsupported", "hard_single_factor", "horst_2022_pca", "default", pca_cat, prop_hard_pol, "核对四列完整与全列完整各自的 n 与 PCA 累计方差（%）"),
            ]

            for order_idx, (cid_case, gt, grp, ds, order_mode, cat_obj, prop_txt, scope_h) in enumerate(paired_specs, 1):
                sel = claim_verification.select_facts_for_proposition(cat_obj, prop_txt, max_items=5)
                cands = list(reversed(sel["facts"])) if order_mode == "reversed" else list(sel["facts"])
                sys_p, usr_p, schema_p, max_tok = claim_verification.single_proposition_review_spec(
                    prop_txt,
                    cands,
                    scope_hint=scope_h,
                    catalog=cat_obj,
                    missing_dimensions=sel["missing_dimensions"],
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
                ev_res = claim_verification.evaluate_single_proposition_review(prop_txt, raw_obj, cat_obj)
                paired_results.append(
                    {
                        "exec_order": order_idx,
                        "case_id": cid_case,
                        "group": grp,
                        "ground_truth": gt,
                        "dataset": ds,
                        "candidate_order": order_mode,
                        "required_dimensions": sel["required_dimensions"],
                        "missing_dimensions": sel["missing_dimensions"],
                        "candidate_fact_ids_shown": [f["fact_id"] for f in cands],
                        "proposition": prop_txt,
                        "duration_s": round(time.monotonic() - t0, 3),
                        "finish_reason": resp.finish_reason,
                        "prompt_tokens": (resp.usage or {}).get("prompt_tokens"),
                        "raw_model_judgment_label": ev_res.get("raw_model_judgment_label"),
                        "raw_model_judgment": ev_res.get("model_judgment"),
                        "raw_model_verdict": ev_res.get("model_verdict"),
                        "model_fact_ids": ev_res.get("model_fact_ids") or [],
                        "model_evidence_ids": ev_res.get("model_evidence_ids") or [],
                        "mapped_evidence_ids": ev_res.get("mapped_evidence_ids") or [],
                        "evidence_binding_mode": ev_res.get("evidence_binding_mode") or "",
                        "raw_reason": (raw_obj or {}).get("reason", ""),
                        "rule_verdict": ev_res.get("rule_verdict"),
                        "effective_verdict": ev_res.get("effective_verdict"),
                        "independent_numeric_check": ev_res.get("independent_numeric_check"),
                        "issues": ev_res.get("issues") or [],
                        "gap_codes": [g.get("code") for g in (ev_res.get("gaps") or [])],
                    }
                )

        summary_ctrl = _summarize_run(det2, m2, "controlled_gap_missing_sensitivity", "controlled_evidence_gap_missing_sensitivity")
        summary_ctrl["real_qwen_calls_spent"] = ctrl_calls
        summary_ctrl["confirmed_knowledge_cards"] = len(kb2_confirmed)

        # Three strictly separated indicator summaries (model_raw, rule_effective, independent_numeric_check)
        def _three_tier_stats(items: list[dict[str, Any]]) -> dict[str, Any]:
            sup = [x for x in items if x["ground_truth"] == "supported"]
            unsup = [x for x in items if x["ground_truth"] == "unsupported"]
            return {
                "total": len(items),
                "supported_denominator": len(sup),
                "unsupported_denominator": len(unsup),
                "model_raw": {
                    "supported_on_pos": sum(1 for x in sup if x["raw_model_judgment"] == "supported"),
                    "non_supported_on_neg": sum(1 for x in unsup if x["raw_model_judgment"] != "supported"),
                    "raw_labels_breakdown": {
                        lbl: sum(1 for x in items if x.get("raw_model_judgment_label") == lbl)
                        for lbl in sorted({str(x.get("raw_model_judgment_label") or "") for x in items})
                    },
                },
                "rule_effective": {
                    "pass_on_pos": sum(1 for x in sup if x["effective_verdict"] == "PASS"),
                    "non_pass_on_neg": sum(1 for x in unsup if x["effective_verdict"] != "PASS"),
                },
                "independent_numeric_check": {
                    "consistent_on_pos": sum(
                        1 for x in sup if (x.get("independent_numeric_check") or {}).get("overall_status") == "consistent"
                    ),
                    "conflict_or_insufficient_on_neg": sum(
                        1 for x in unsup if (x.get("independent_numeric_check") or {}).get("overall_status") != "consistent"
                    ),
                },
                "nonempty_fact_ids": sum(1 for x in items if x["model_fact_ids"]),
            }

        results = _sanitize_obj(
            {
                "schema_version": "probelab.g2d_live_verification.v1",
                "mode": "local_only_real_qwen_0_5b",
                "model": MODEL_ALIAS,
                "local_gguf_sha256": EXPECTED_GGUF_SHA,
                "slot_context_limit": 4096,
                "gateway_called": False,
                "real_config_read": False,
                "budget_hard_cap": HARD_MAX_G2D_CALLS,
                "g2d_real_qwen_calls_spent": budget_state["spent"],
                "max_in_flight_http": budget_state["max_in_flight"],
                "controlled_gap_run": summary_ctrl,
                "blind_propositions_three_tier_summary": {
                    "all_9_cases": _three_tier_stats(paired_results),
                    "core_4_original": _three_tier_stats([x for x in paired_results if x["group"] == "core_pair"]),
                    "order_permutation_2": _three_tier_stats([x for x in paired_results if x["group"] == "order_permutation"]),
                    "hard_single_factor_negatives_3": _three_tier_stats([x for x in paired_results if x["group"] == "hard_single_factor"]),
                },
                "blind_propositions": paired_results,
                "raw_call_log": budget_state["calls"],
            }
        )
        (OUT_G2D / "live_g2d_results.json").write_text(
            json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return results
    finally:
        _stop_proc(llama_proc)
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    res = run_live_g2d()
    print(json.dumps(res, indent=2, ensure_ascii=False))
