"""Bounded evidence remediation, partial worker rework, and independent re-review (Batch G2).

Strictly wired into ProbeLab's real "文献复算 -> 发起多角色证据研究" Discovery workflow:
- Classifies structured G1 gaps into bounded, auditable actions:
  1) `stop_for_researcher`: explicit BLOCKED, tampered/corrupted evidence, cross-project
     violation, unverified author intent, or missing external materials -> stops honestly
     with concrete `researcher_todo` (never auto-upgrades non-PASS).
  2) `recompute_controlled_evidence`: when computable primary evidence (e.g. all-column
     sensitivity `diagnostics.json` or `results.json`) is missing from `evidence/`, loads
     the same-project SHA-256-verified `experiment.json` & original CSV and invokes the
     registered deterministic `replicate_stats` calculator (NEVER model-generated code,
     arbitrary paths, or network), saves the traceable artifact, and registers a real
     `ToolExecutor` read_file `[E#]` observation with live SHA-256.
  3) `relocate_readonly_evidence`: stages missing allowlisted primary files from the
     same-project verified source replication (SHA-256 checked) or re-reads primary
     `evidence/` files in the new round. NEVER wraps derived summaries as independent proof.
- Enforces strict incremental progress, deduplication `(input_sha256, gap_codes, action)`,
  at most 1 extra round, `max_rounds` & `max_calls` budgets (including re-review + deliver),
  pause/stop/resume safety, and partial worker reuse with live SHA-256 verification.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .. import storage
from ..files.workspace_fs import resolve_safe_path
from ..sse.bus import ActiveRunState, event_bus
from . import claim_verification, discovery, parallel, replicate_stats as stats, replication, replication_audit
from .research import checkpoint
from .tools import ToolExecutor

HARD_STOP_GAP_CODES = frozenset(
    {
        "source_file_corrupted",
        "cross_project_evidence",
        "unverified_author_intent",
        "needs_external_material",
    }
)
RECOMPUTABLE_GAP_CODES = frozenset({"missing_all_col_sensitivity"})
RELOCATABLE_GAP_CODES = frozenset(
    {
        "missing_page_anchor",
        "wrong_page_anchor",
        "irrelevant_citation",
        "derived_evidence_only",
        "stale_evidence",
        "wrong_citation",
    }
)
CONTRADICTION_OR_INCOMPLETE_CODES = frozenset(
    {
        "sign_mismatch",
        "unit_mismatch",
        "sample_policy_mismatch",
        "sample_size_mismatch",
        "column_or_metric_mismatch",
        "missing_vs_zero_confusion",
        "value_mismatch",
        "correlation_as_causation",
        "missing_checklist_item",
        "duplicate_checklist_item",
        "truncated_or_malformed_output",
        "unverified_free_text",
        "citation_contradiction",
        "duplicate_citation",
        "insufficient_facts",
        "title_echo_or_off_topic",
    }
)
COMPOUND_RELOCATABLE_GAP_CODES = frozenset(
    {
        "missing_column_coverage",
        "truncated_column_name",
        "wrong_column_name",
        "duplicate_column_name",
        "missing_column_spec_fact",
        "missing_boundary_disclosure_fact",
        "statement_off_topic_for_boundary",
        "missing_rounding_evidence",
        "rounding_diff_mismatch",
        "unverified_limitation_claim",
    }
)

MAX_EXTRA_ROUNDS = 1


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def ensure_state(progress: dict[str, Any]) -> dict[str, Any]:
    """Initialize or return the checkpointed remediation audit record inside state.progress."""
    rem = progress.get("remediation")
    if not isinstance(rem, dict):
        rem = {
            "schema_version": "probelab.evidence_remediation.v1",
            "triggered": False,
            "extra_rounds_used": 0,
            "max_extra_rounds": MAX_EXTRA_ROUNDS,
            "seen_keys": [],
            "actions": [],
            "before_after_reviews": [],
            "stop_reason": "",
            "researcher_todo": [],
            "reused_workers": [],
            "rerun_workers": [],
        }
        progress["remediation"] = rem
    return rem


def _todo_item(code: str, title: str, detail: str, required_material: str) -> dict[str, str]:
    return {
        "code": code,
        "title": title,
        "detail": detail,
        "required_material": required_material,
    }


def build_researcher_todos(
    gaps: list[dict[str, Any]],
    *,
    stop_reason: str = "",
    model_verdict: str = "",
) -> list[dict[str, str]]:
    """Produce actionable, honest researcher TODO items whenever automation stops."""
    todos: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(code: str, title: str, detail: str, mat: str) -> None:
        if code in seen:
            return
        seen.add(code)
        todos.append(_todo_item(code, title, detail, mat))

    for g in gaps:
        code = str(g.get("code") or "")
        detail = str(g.get("detail") or "")
        if code == "source_file_corrupted":
            _add(code, "核验或重新生成受损证据文件", detail, "请重新执行离线文献复算以恢复通过 SHA-256 校验的 evidence/ 文件。")
        elif code == "cross_project_evidence":
            _add(code, "修正跨项目证据隔离违规", detail, "请仅在当前所属项目的工作区内重新发起复算与研究。")
        elif code in {"unverified_author_intent", "needs_external_material"}:
            _add(code, "向研究者请求外部原始材料（如作者源码）", detail, "如需确认论文印刷值的舍入实现或未披露步骤，请提供作者原始脚本或补充材料。")
        elif code in {"missing_page_anchor", "wrong_page_anchor"}:
            _add(code, "人工核对论文原文页码锚点", detail, "请在原文 PDF 中确认目标数值所在物理页码并重新登记复算目标。")
        elif code == "missing_all_col_sensitivity":
            _add(code, "补充全列完整敏感性原始数据", detail, "请确认源复算记录包含校验通过的原始 CSV 与 experiment.json。")
        elif code in {"truncated_column_name", "missing_column_coverage", "wrong_column_name", "duplicate_column_name", "missing_column_spec_fact"}:
            _add(code, "核对并完整列出全部测量/分析列", detail, "请核对 audit_record.json#inputs_and_method 并完整列出所有适用测量列（无截断、无错名、无重复）。")
        elif code in {"missing_boundary_disclosure_fact", "statement_off_topic_for_boundary"}:
            _add(code, "补充核对未核实缺口与边界披露依据", detail, "请核对 audit_record.json#comparison_summary.remaining_gaps 并在正文直接说明未核实边界。")
        elif code in {"missing_rounding_evidence", "rounding_diff_mismatch", "unverified_limitation_claim"}:
            _add(code, "补充核对精度与舍入差异依据", detail, "请核对 results.json#comparison 与 diagnostics#precision，区分未舍入差与显示舍入差，并为限制说明中的数字附证。")

    if stop_reason == "explicit_blocked" or (model_verdict == "BLOCKED" and not todos):
        _add(
            "explicit_blocked",
            "模型独立复核明确判为受阻（BLOCKED）",
            "系统严格保留模型原始 BLOCKED 判定，不自动升级为通过，请研究者逐条检查证据与缺口。",
            "补充缺失材料或改用更强模型并人工复核。",
        )
    elif stop_reason == "no_new_evidence":
        _add(
            "no_new_evidence",
            "受控只读范围内无新增独立证据",
            "当前已获授权的本项目只读证据已全部核查，无法通过程序再产生新证据，已停止避免无效重复。",
            "如需继续验证，请补充新的原始数据、论文页码或外部脚本，或人工审查模型分歧。",
        )
    elif stop_reason == "budget_insufficient":
        _add(
            "budget_insufficient",
            "剩余模型调用额度不足以完成返工与独立复审",
            "遵循任务 max_calls 预算上限（含局部返工、独立复审与综合报告），已安全停止。",
            "可在审阅现有证据后手动发起新任务并调整预算。",
        )
    elif stop_reason == "duplicate_or_no_progress":
        _add(
            "duplicate_or_no_progress",
            "相同输入与缺口已尝试补证但无新增进展",
            "命中输入+缺口+动作去重护栏，已停止防止无限重试。",
            "请研究者介入查看前后差异与缺口说明。",
        )
    elif stop_reason == "round_limit_reached":
        _add(
            "round_limit_reached",
            "已达到最大追加返工轮次上限",
            "已完成至多 1 轮受控补证与局部返工，保留当前原始与规则核验结论。",
            "请研究者复核最终报告中的前后差异与剩余缺口。",
        )
    return todos


def _load_same_project_source_context(
    progress: dict[str, Any],
) -> tuple[dict[str, Any] | None, Path | None, str, dict[str, dict[str, Any]]]:
    """Return (source_run, src_workspace_root, src_folder, manifest_by_name) ONLY if same project."""
    pid = str(progress.get("project_id") or "")
    src_run_id = str(progress.get("source_replication_run_id") or "")
    if not pid or not src_run_id:
        return None, None, "", {}
    run = replication_audit.get_project_replication(pid, src_run_id)
    if not run:
        return None, None, "", {}
    src_conv = storage.get_conversation(run.get("conversation_id") or "")
    if not src_conv or src_conv.get("project_id") != pid:
        return None, None, "", {}
    folder = str(run.get("folder") or "").strip()
    if not folder:
        return None, None, "", {}
    rec = run.get("record") or {}
    manifest_by_name = {
        str(it.get("name")): it for it in (rec.get("artifacts_manifest") or []) if it.get("name")
    }
    return run, Path(src_conv["cwd"]), folder, manifest_by_name


async def _register_tool_read_evidence(
    state: ActiveRunState,
    executor: ToolExecutor,
    rel_path: str,
    *,
    stage_prefix: str,
    end_line: int = 160,
    origin: str = "remediation",
) -> dict[str, Any] | None:
    """Execute a genuine read_file ToolExecutor call and register its [E#] observation."""
    args = {"path": rel_path, "start_line": 1, "end_line": end_line}
    part_id = f"{stage_prefix}tool_{Path(rel_path).name.replace('.', '_')}"
    base_part = {
        "id": part_id,
        "type": "tool",
        "name": "read_file",
        "input": args,
        "stage": stage_prefix,
        "project_id": str(state.progress.get("project_id") or ""),
        "origin": origin,
    }
    event_bus.upsert_part(state.conversation_id, {**base_part, "status": "running", "output": ""})
    output_text, is_error, _artifacts = await executor.execute("read_file", args)
    obs = discovery.evidence(state, "read_file", output_text, is_error, executor, args)
    done_part = {
        **base_part,
        "status": "error" if is_error else "done",
        "output": output_text[:12000],
        **obs,
    }
    event_bus.upsert_part(state.conversation_id, done_part)
    checkpoint(state)
    return done_part if obs.get("evidence_id") else None


async def _execute_controlled_recompute(
    state: ActiveRunState,
    executor: ToolExecutor,
    *,
    stage_prefix: str,
) -> tuple[bool, list[str], str]:
    """Independently compute missing diagnostics.json from SHA-256-verified original CSV via replicate_stats.

    Zero arbitrary code, zero external network, strictly same-project verified inputs.
    """
    p = state.progress
    run, src_root, src_folder, manifest_by_name = _load_same_project_source_context(p)
    if not run or not src_root:
        return False, [], "缺少同项目源复算上下文，无法执行受控重算。"

    # 1. Load & verify experiment.json from the same-project source replication folder
    exp_item = manifest_by_name.get("experiment.json")
    if not exp_item:
        return False, [], "源复算记录缺少已登记的 experiment.json，拒绝重算。"
    try:
        exp_path = resolve_safe_path(src_root, f"{src_folder}/experiment.json")
        if not exp_path.is_file():
            return False, [], "源复算 experiment.json 文件缺失。"
        exp_raw = exp_path.read_bytes()
        if exp_item.get("sha256") and _sha256(exp_raw) != exp_item["sha256"]:
            return False, [], "源复算 experiment.json 校验和不一致（可能已变更），拒绝重算。"
        plan = json.loads(exp_raw.decode("utf-8"))
    except (ValueError, OSError) as exc:
        return False, [], f"读取源复算 experiment.json 失败：{exc}"

    expected_data_sha = str(plan.get("data_sha256") or "")
    if not expected_data_sha:
        return False, [], "experiment.json 未登记原始数据 SHA-256，拒绝重算。"

    # 2. Locate SHA-256-verified original CSV ONLY inside same-project source folder or verified sample cache
    raw_csv: bytes | None = None
    candidates: list[Path] = []
    try:
        candidates.append(resolve_safe_path(src_root, f"{src_folder}/data.csv"))
    except ValueError:
        pass
    if plan.get("example"):
        try:
            cache_info = replication.cache_status()
            if cache_info.get("available"):
                csv_p = Path(str(cache_info.get("data_path") or ""))
                if csv_p.is_file():
                    candidates.append(csv_p)
        except Exception:
            pass
    # Also check same-project source conversation workspace root for registered data_label filename
    data_label = str((run.get("record") or {}).get("inputs_and_method", {}).get("data_label") or "")
    if data_label and "/" not in data_label and "\\" not in data_label and ".." not in data_label:
        try:
            candidates.append(resolve_safe_path(src_root, data_label))
        except ValueError:
            pass

    for cand in candidates:
        if cand.is_file():
            b = cand.read_bytes()
            if _sha256(b) == expected_data_sha:
                raw_csv = b
                break
    if raw_csv is None:
        return False, [], "无法在本项目受控只读路径中找到匹配 data_sha256 的原始数据表，需研究者提供原始输入。"

    # 3. Run registered deterministic replicate_stats with sensitivity=True
    plan_sens = {**plan, "sensitivity": True}
    try:
        primary = stats.compute(raw_csv, plan_sens, check=False)
        check = stats.compute(raw_csv, plan_sens, check=True)
        prec = stats.precision_audit(plan_sens, primary, check)
        rows_aud = stats.row_audit(raw_csv, plan_sens, primary)
    except Exception as exc:
        return False, [], f"受控独立复算执行失败：{exc}"

    diag_payload = {
        "precision": prec,
        "rows": rows_aud,
        "remediation_origin": {
            "source_replication_run_id": str(p.get("source_replication_run_id") or ""),
            "data_sha256": expected_data_sha,
            "calculator": "replicate_stats.compute+precision_audit+row_audit",
        },
    }
    diag_bytes = json.dumps(diag_payload, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    diag_sha = _sha256(diag_bytes)

    # Write to a NEW immutable artifact (never overwrite original round-1 diagnostics.json!)
    target_name = "remediated_diagnostics.json"
    target_rel = f"evidence/{target_name}"
    target_path = resolve_safe_path(executor.workspace_root, target_rel)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    # Check whether this actually adds new content compared to any existing remediated_diagnostics.json
    if target_path.is_file() and _sha256(target_path.read_bytes()) == diag_sha:
        return False, [], "独立重算结果与既有补证产物完全一致，无新增证据。"

    target_path.write_bytes(diag_bytes)
    hashes = dict(p.get("grounded_evidence_hashes") or {})
    hashes[target_name] = diag_sha
    p["grounded_evidence_hashes"] = hashes

    reg_part = await _register_tool_read_evidence(
        state, executor, target_rel, stage_prefix=stage_prefix, end_line=120, origin="controlled_recompute"
    )
    if not reg_part or not reg_part.get("evidence_id"):
        return False, [], "已写入 remediated_diagnostics.json，但工具读取登记未成功。"
    return (
        True,
        [reg_part["evidence_id"]],
        f"已按校验通过的原始数据（sha256={expected_data_sha[:12]}…）独立重算全列完整敏感性"
        f"（n={rows_aud.get('n', '未知')}）与十进制精度审计，保存至 {target_rel} 并登记为 [{reg_part['evidence_id']}]。",
    )


async def _execute_readonly_relocate(
    state: ActiveRunState,
    executor: ToolExecutor,
    *,
    stage_prefix: str,
    target_files: list[str] | None = None,
    allow_reread_existing: bool = False,
    include_derived_refresh: bool = False,
) -> tuple[bool, list[str], str]:
    """Stage missing allowlisted PRIMARY files from same-project source replication or re-read stale primary files.

    NEVER stages or re-wraps derived summaries (results_summary.csv / audit_report.md) as independent evidence!
    """
    p = state.progress
    current_round = int(p.get("round") or 1)
    run, src_root, src_folder, manifest_by_name = _load_same_project_source_context(p)
    hashes = dict(p.get("grounded_evidence_hashes") or {})
    wanted = target_files or ["audit_record.json", "results.json", "diagnostics.json"]
    allowed_set = (
        claim_verification.PRIMARY_EVIDENCE_FILES | {"audit_report.md"}
        if include_derived_refresh
        else claim_verification.PRIMARY_EVIDENCE_FILES
    )
    wanted_filtered = [fn for fn in wanted if fn in allowed_set]

    added_eids: list[str] = []
    notes: list[str] = []

    for fname in wanted_filtered:
        rel = f"evidence/{fname}"
        dst = resolve_safe_path(executor.workspace_root, rel)
        already_read_this_round = any(
            part.get("evidence_id")
            and part.get("status") == "done"
            and int(part.get("round") or 0) == current_round
            and str((part.get("file") or {}).get("path") or "").replace("\\", "/") == rel
            for part in state.parts
        )
        # Case A: primary file missing locally in evidence/, try staging verified primary copy from same-project source run
        if not dst.is_file() and fname in claim_verification.PRIMARY_EVIDENCE_FILES and run and src_root and fname in manifest_by_name:
            item = manifest_by_name[fname]
            expected_sha = str(item.get("sha256") or "")
            try:
                src_p = resolve_safe_path(src_root, f"{src_folder}/{fname}")
                if src_p.is_file():
                    raw = src_p.read_bytes()
                    if expected_sha and _sha256(raw) == expected_sha:
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(raw)
                        hashes[fname] = expected_sha
                        p["grounded_evidence_hashes"] = hashes
                        reg = await _register_tool_read_evidence(
                            state, executor, rel, stage_prefix=stage_prefix, origin="readonly_relocate"
                        )
                        if reg and reg.get("evidence_id"):
                            added_eids.append(reg["evidence_id"])
                            notes.append(f"从同项目已核验复算记录补齐主证据 {fname} -> [{reg['evidence_id']}]")
                            continue
            except (ValueError, OSError):
                pass
        # Case B: file exists locally (not tampered) and has NOT been read in current_round
        elif allow_reread_existing and dst.is_file() and not already_read_this_round:
            live_sha = _sha256(dst.read_bytes())
            if fname in hashes and hashes[fname] != live_sha:
                continue  # Never re-read a tampered file!
            reg = await _register_tool_read_evidence(
                state, executor, rel, stage_prefix=stage_prefix, origin="readonly_reread"
            )
            if reg and reg.get("evidence_id"):
                added_eids.append(reg["evidence_id"])
                notes.append(f"在当前轮重新只读核验 {fname} -> [{reg['evidence_id']}]")

    if not added_eids:
        return False, [], "同项目只读范围内无缺失或待补读的独立主证据文件。"
    return True, added_eids, "；".join(notes)


def _refresh_progress_catalog(state: ActiveRunState, executor: ToolExecutor) -> dict[str, Any]:
    """Rebuild state.progress['fact_catalog'] and ['evidence_brief'] from current live-verified parts."""
    p = state.progress
    catalog = claim_verification.extract_evidence_facts(state, executor)
    facts = catalog.get("facts") or []
    p["fact_catalog"] = {
        "round": catalog["round"],
        "context": catalog["context"],
        "evidence_index": catalog["evidence_index"],
        "facts": facts,
        "facts_by_id": catalog["facts_by_id"],
    }
    p["evidence_brief"] = claim_verification.format_candidate_facts_prompt(facts)
    eid_by_file: dict[str, str] = {}
    for eid, info in (catalog.get("evidence_index") or {}).items():
        if info.get("integrity") == "verified" and info.get("basename"):
            eid_by_file[info["basename"]] = eid
    p["evidence_id_map"] = eid_by_file
    return catalog


def _fact_signatures(catalog: dict[str, Any]) -> set[tuple[str, str, str]]:
    """Canonical identity of independent primary facts so we detect genuine evidence gain vs empty replay."""
    sigs: set[tuple[str, str, str]] = set()
    for f in catalog.get("facts") or []:
        if f.get("independence") == "primary_source":
            sigs.add((str(f.get("source_file") or ""), str(f.get("locator") or ""), str(f.get("evidence_sha256") or "")))
    return sigs


def _worker_matches_gaps(task: dict[str, Any], gap_codes: set[str], added_facts: list[dict[str, Any]]) -> bool:
    """Decide whether a specific worker role is affected by the gaps or newly acquired facts."""
    role_txt = f"{task.get('name', '')} {task.get('scope', '')}"
    role_tags = claim_verification._clause_topic_tags(role_txt)
    added_tags: set[str] = set()
    for f in added_facts:
        added_tags.update(f.get("tags") or [])

    # Sensitivity / numeric / rounding gaps map to numeric/sensitivity worker
    if gap_codes & {
        "missing_all_col_sensitivity",
        "sample_policy_mismatch",
        "sample_size_mismatch",
        "sign_mismatch",
        "unit_mismatch",
        "value_mismatch",
        "column_or_metric_mismatch",
        "missing_rounding_evidence",
        "rounding_diff_mismatch",
    }:
        if role_tags & {"sensitivity", "missing_policy", "sample_n", "primary_numeric", "check_numeric", "rounding", "diff"}:
            return True
    # Page / target / column / boundary anchor gaps map to paper-anchor & boundary worker
    if gap_codes & {
        "missing_page_anchor",
        "wrong_page_anchor",
        "missing_vs_zero_confusion",
        "truncated_column_name",
        "missing_column_coverage",
        "wrong_column_name",
        "duplicate_column_name",
        "missing_column_spec_fact",
        "missing_boundary_disclosure_fact",
        "statement_off_topic_for_boundary",
        "unverified_limitation_claim",
    }:
        if role_tags & {"paper_anchor", "columns", "target", "limitation", "gaps"}:
            return True
    # Newly added facts intersect this worker's role tags
    if added_tags and (role_tags & added_tags):
        return True
    # Generic citation/incomplete gaps without specific scope match -> affect all workers only if no narrower match
    return False


def build_targeted_clause_remediation(
    review: dict[str, Any],
    catalog: dict[str, Any],
) -> dict[str, Any]:
    """Relocate verified facts already in authorized same-round records to cover compound-clause gaps.

    Explicitly distinct from raw-input recomputation:
    - NEVER fabricates facts or auto-fills model `fact_ids`.
    - Pairs each missing sub-criterion's verified primary facts with neutral contrasting counter-evidence
      so independent re-review receives a bounded, balanced candidate set for affected clauses ONLY.
    """
    all_facts = list(catalog.get("facts") or [])
    by_type: dict[str, list[dict[str, Any]]] = {}
    for f in all_facts:
        by_type.setdefault(str(f.get("source_type") or ""), []).append(f)

    def _pick_best(source_type: str) -> dict[str, Any] | None:
        cands = list(by_type.get(source_type) or [])
        if not cands:
            return None
        cands.sort(
            key=lambda x: (
                1 if x.get("independence") == "primary_source" else 0,
                1 if "remediated_diagnostics" in str(x.get("source_file") or "") else 0,
                1 if str(x.get("locator") or "").endswith("#comparison") else 0,
                -int(str(x.get("fact_id") or "F999")[1:] or 999),
            ),
            reverse=True,
        )
        return cands[0]

    cv = review.get("claim_verification") if isinstance(review.get("claim_verification"), dict) else {}
    cv_checks = list(cv.get("checks") or [])
    if not cv_checks:
        cv_checks = list(review.get("checks") or [])

    affected_checks: list[int] = []
    relocated_facts: list[dict[str, Any]] = []
    seen_reloc_ids: set[str] = set()
    clause_candidates: dict[int, list[str]] = {}
    summary_notes: list[str] = []

    for pos, chk in enumerate(cv_checks, 1):
        if not isinstance(chk, dict):
            continue
        idx = int(chk.get("check_index") or chk.get("index") or pos)
        chk_gaps = list(chk.get("gaps") or [])
        chk_codes = {str(g.get("code") or "") for g in chk_gaps if isinstance(g, dict)}
        if not (chk_codes & COMPOUND_RELOCATABLE_GAP_CODES):
            continue
        cited_fids = {str(x).upper() for x in (chk.get("fact_ids") or chk.get("model_fact_ids") or [])}
        wanted_types: list[str] = []
        counter_types: list[str] = []

        if chk_codes & {"truncated_column_name", "missing_column_coverage", "wrong_column_name", "duplicate_column_name", "missing_column_spec_fact"}:
            wanted_types.extend(["input_dataset_spec", "paper_target"])
            counter_types.append("primary_calculation")
        if chk_codes & {"missing_boundary_disclosure_fact", "statement_off_topic_for_boundary"}:
            wanted_types.extend(["limitation_disclosure", "audit_report_limitation"])
            counter_types.append("sensitivity_analysis")
        if chk_codes & {"missing_rounding_evidence", "rounding_diff_mismatch", "unverified_limitation_claim"}:
            wanted_types.append("precision_rounding")
            if "limitation_disclosure" not in wanted_types:
                wanted_types.append("limitation_disclosure")
            counter_types.append("primary_calculation")

        clause_fids: list[str] = []
        gained_for_clause: list[dict[str, Any]] = []
        for st in dict.fromkeys(wanted_types):
            best = _pick_best(st)
            if not best:
                continue
            fid = str(best["fact_id"])
            if fid not in clause_fids:
                clause_fids.append(fid)
            if fid not in cited_fids:
                gained_for_clause.append(best)
                if fid not in seen_reloc_ids:
                    seen_reloc_ids.add(fid)
                    relocated_facts.append(
                        {
                            "fact_id": fid,
                            "evidence_id": best["evidence_id"],
                            "locator": best["locator"],
                            "source_type": best.get("source_type", ""),
                            "summary": best["summary"],
                            "tags": list(best.get("tags") or []),
                        }
                    )
        # Keep neutral contrasting counter-evidence in the bounded candidate pool too!
        for cst in dict.fromkeys(counter_types):
            if len(clause_fids) >= 4:
                break
            cbest = _pick_best(cst)
            if cbest and str(cbest["fact_id"]) not in clause_fids:
                clause_fids.append(str(cbest["fact_id"]))

        if gained_for_clause:
            affected_checks.append(idx)
            clause_candidates[idx] = clause_fids
            gained_labels = "、".join(f"{f['fact_id']}({f['locator']})" for f in gained_for_clause)
            summary_notes.append(f"条款 {idx} 同轮重新定位已授权事实：{gained_labels}")

    return {
        "affected_checks": affected_checks,
        "relocated_facts": relocated_facts,
        "clause_candidates": clause_candidates,
        "has_new_coverage": bool(relocated_facts),
        "summary": "；".join(summary_notes) if summary_notes else "同轮已授权资料中未发现可用于补齐受影响条款缺口的新事实。",
    }


def plan_partial_rework_workers(
    state: ActiveRunState,
    executor: ToolExecutor,
    *,
    gap_codes: set[str],
    added_facts: list[dict[str, Any]],
    source_round: int,
) -> tuple[list[str], list[str]]:
    """Split graph workers into (reused_worker_ids, rerun_worker_ids) with hash/integrity checks.

    A worker is reused ONLY when:
    1. Its prior-round status is 'done',
    2. Its own verified claim check had 0 rejections (if recorded),
    3. All evidence files it cited still pass live SHA-256 verification,
    4. Its role scope is NOT impacted by the gaps or newly acquired facts, and
    5. None of its upstream `depends_on` workers are being re-run.
    """
    graph = list((state.progress or {}).get("graph") or [])
    prior_by_id = {t["task_id"]: t for t in parallel.task_parts(state, source_round)}
    worker_checks = dict((state.progress or {}).get("worker_claim_checks") or {})

    rerun_set: set[str] = set()
    for item in graph:
        tid = item["task_id"]
        prev = prior_by_id.get(tid)
        if not prev or prev.get("status") != "done":
            rerun_set.add(tid)
            continue
        wchk = worker_checks.get(f"r{source_round}_{tid}")
        if isinstance(wchk, dict) and int(wchk.get("rejected_count") or 0) > 0:
            rerun_set.add(tid)
            continue
        # Verify cited files from this worker have not changed!
        cited_eids = list(dict.fromkeys(claim_verification._EID_RE.findall(str(prev.get("result") or ""))))
        if cited_eids and discovery.cites_changed_file(state.parts, cited_eids, executor):
            rerun_set.add(tid)
            continue
        if _worker_matches_gaps(item, gap_codes, added_facts):
            rerun_set.add(tid)

    # Propagate downstream dependencies: if upstream A is re-run, any dependent C must also re-run!
    changed = True
    while changed:
        changed = False
        for item in graph:
            tid = item["task_id"]
            if tid not in rerun_set and any(d in rerun_set for d in (item.get("depends_on") or [])):
                rerun_set.add(tid)
                changed = True

    # Safety: if new evidence arrived and NO worker matched by tags, re-run the last/numeric worker (never 0)
    if not rerun_set and graph:
        rerun_set.add(graph[-1]["task_id"])

    reused = [item["task_id"] for item in graph if item["task_id"] not in rerun_set]
    rerun = [item["task_id"] for item in graph if item["task_id"] in rerun_set]
    return reused, rerun


def seed_reused_workers_for_round(
    state: ActiveRunState,
    *,
    source_round: int,
    target_round: int,
    reused_worker_ids: list[str],
) -> None:
    """Copy verified unaffected workers into target_round as done/reused so parallel.dispatch skips re-running them."""
    prior_by_id = {t["task_id"]: t for t in parallel.task_parts(state, source_round)}
    for tid in reused_worker_ids:
        prev = prior_by_id.get(tid)
        if not prev:
            continue
        # Do not duplicate if already seeded (resume safety!)
        if any(t["task_id"] == tid for t in parallel.task_parts(state, target_round)):
            continue
        reused_part = {
            **prev,
            "id": f"worker_{target_round}_{tid}",
            "round": target_round,
            "prefix": f"worker_{target_round}_{tid}_",
            "status": "done",
            "reused": True,
            "reused_from_round": source_round,
            "activity": f"复用第 {source_round} 轮已核验结果",
        }
        event_bus.upsert_part(state.conversation_id, reused_part)
    checkpoint(state)


async def maybe_remediate_pre_review(
    state: ActiveRunState,
    executor: ToolExecutor,
    rerun_worker_fn: Any,
) -> dict[str, Any] | None:
    """Pre-review bounded remediation for missing computable/relocatable primary evidence in round 1.

    Checks whether the checklist requires sensitivity/primary facts that were NOT present in
    round-1 prepare (e.g., diagnostics.json absent), executes controlled recomputation/relocation,
    and if genuine NEW primary evidence is gained (and budget permits), re-runs ONLY the affected
    worker role(s) while reusing unaffected verified workers before independent Review runs!
    """
    p = state.progress
    if not p.get("replication_grounded") or not p.get("controlled_small_model"):
        return None
    if state.cancel_event.is_set() or p.get("pause_requested"):
        return None
    current = int(p.get("round") or 1)
    if current != 1:
        return None

    rem = ensure_state(p)
    before_cat = claim_verification.extract_evidence_facts(state, executor)
    before_sigs = _fact_signatures(before_cat)
    before_eids = sorted(before_cat.get("evidence_index", {}).keys())
    checklist = list(p.get("checklist") or [])
    ctx = before_cat.get("context") or {}

    # Detect genuine pre-review missing primary evidence gaps
    gap_codes: list[str] = []
    if any(re.search(r"全列完整|敏感性", cl) for cl in checklist) and not ctx.get("has_sensitivity"):
        gap_codes.append("missing_all_col_sensitivity")
    if before_cat.get("corrupted_evidence_ids"):
        rem["stop_reason"] = "source_file_corrupted"
        rem["researcher_todo"] = build_researcher_todos(
            [{"code": "source_file_corrupted", "detail": f"证据文件损坏：{before_cat['corrupted_evidence_ids']}"}],
            stop_reason="source_file_corrupted",
        )
        checkpoint(state)
        return None
    if not gap_codes:
        return None

    action_type = "recompute_controlled_evidence"
    input_sha = str(ctx.get("input_sha256") or "unknown")
    dedupe_key = f"{input_sha}|{','.join(sorted(set(gap_codes)))}|{action_type}"
    if dedupe_key in rem["seen_keys"]:
        return None

    # Reserve enough calls for at least 1 rerun worker + review + deliver (3 calls)
    remaining_calls = int(p.get("max_calls", 0)) - int(p.get("calls", 0))
    if remaining_calls < 3:
        rem["triggered"] = True
        rem["stop_reason"] = "budget_insufficient"
        rem["actions"].append(
            {
                "action_id": f"REM{len(rem['actions']) + 1}",
                "stage": "pre_review",
                "round": current,
                "gap_codes": gap_codes,
                "action_type": action_type,
                "dedupe_key": dedupe_key,
                "status": "skipped_budget",
                "detail": f"剩余预算 {remaining_calls} 次不足以执行预审补证返工+独立复审+交付。",
            }
        )
        checkpoint(state)
        return None

    rem["seen_keys"].append(dedupe_key)
    rem["triggered"] = True
    stage_prefix = f"remediate_pre_{current}_"
    ok, added_eids, note = await _execute_controlled_recompute(state, executor, stage_prefix=stage_prefix)
    if not ok:
        # Fallback: try staging verified primary diagnostics.json from same-project source run if present
        ok, added_eids, note = await _execute_readonly_relocate(
            state, executor, stage_prefix=stage_prefix, target_files=["diagnostics.json"]
        )

    after_cat = _refresh_progress_catalog(state, executor)
    after_sigs = _fact_signatures(after_cat)
    new_sigs = after_sigs - before_sigs
    added_facts = [
        {"fact_id": f["fact_id"], "evidence_id": f["evidence_id"], "locator": f["locator"], "summary": f["summary"]}
        for f in (after_cat.get("facts") or [])
        if (str(f.get("source_file") or ""), str(f.get("locator") or ""), str(f.get("evidence_sha256") or "")) in new_sigs
    ]

    if not ok or not added_facts:
        rem["actions"].append(
            {
                "action_id": f"REM{len(rem['actions']) + 1}",
                "stage": "pre_review",
                "round": current,
                "gap_codes": gap_codes,
                "action_type": action_type,
                "dedupe_key": dedupe_key,
                "status": "no_new_evidence",
                "before_evidence_ids": before_eids,
                "after_evidence_ids": sorted(after_cat.get("evidence_index", {}).keys()),
                "added_evidence_ids": [],
                "added_facts": [],
                "reused_workers": [],
                "rerun_workers": [],
                "detail": note or "预审补证未产生新增主证据。",
            }
        )
        checkpoint(state)
        return None

    # Plan partial rework: reuse unaffected workers, re-run ONLY affected worker(s)!
    reused, rerun = plan_partial_rework_workers(
        state, executor, gap_codes=set(gap_codes), added_facts=added_facts, source_round=current
    )
    # Check remaining budget covers rerun workers + review + deliver
    if int(p.get("max_calls", 0)) - int(p.get("calls", 0)) < len(rerun) + 2:
        rem["stop_reason"] = "budget_insufficient"
        rem["actions"].append(
            {
                "action_id": f"REM{len(rem['actions']) + 1}",
                "stage": "pre_review",
                "round": current,
                "gap_codes": gap_codes,
                "action_type": action_type,
                "dedupe_key": dedupe_key,
                "status": "skipped_budget",
                "added_evidence_ids": added_eids,
                "added_facts": added_facts,
                "reused_workers": reused,
                "rerun_workers": rerun,
                "detail": "已补证但剩余额度不足以完成受影响角色重跑与复审。",
            }
        )
        checkpoint(state)
        return None

    prior_by_id = {t["task_id"]: t for t in parallel.task_parts(state, current)}
    before_summaries = {tid: str((prior_by_id.get(tid) or {}).get("result") or "")[:400] for tid in rerun}
    after_summaries: dict[str, str] = {}
    incomplete_before = bool(p.get("incomplete"))
    failed_in_rework: set[str] = set()
    graph_deps = {
        str(item.get("task_id") or ""): [str(d) for d in (item.get("depends_on") or []) if d]
        for item in (p.get("graph") or [])
        if item.get("task_id")
    }

    for tid in rerun:
        if state.cancel_event.is_set() or p.get("pause_requested"):
            break
        t_part = prior_by_id.get(tid)
        if not t_part:
            continue
        prior_failures = list(t_part.get("prior_failures") or [])
        if t_part.get("status") in {"failed", "stopped", "skipped"}:
            prior_failures.append(
                {
                    "round": current,
                    "status": str(t_part.get("status") or ""),
                    "reason": str(t_part.get("reason") or "")[:300],
                }
            )
        blocked_by = [d for d in graph_deps.get(tid, []) if d in failed_in_rework]
        if blocked_by:
            parallel.task_event(
                state,
                t_part,
                "skipped",
                reason="前置返工失败：" + "、".join(blocked_by),
                prior_failures=prior_failures,
                reworked=True,
                rework_reason="前置角色返工失败导致跳过",
                activity="因前置返工失败已跳过",
            )
            failed_in_rework.add(tid)
            continue

        rework_prefix = f"worker_{current}_{tid}_rework_"
        local_exec = parallel.WorkerTools(executor, t_part.get("folder") or f"workers/{state.run_id}/r{current}/task_{tid}")
        try:
            new_res = await rerun_worker_fn(rework_prefix, t_part, local_exec)
        except (discovery.CallLimit, Exception) as exc:
            if isinstance(exc, discovery.CallLimit):
                raise
            err_msg = str(exc)[:350] or type(exc).__name__
            prior_failures.append({"round": current, "status": "failed", "reason": err_msg})
            parallel.task_event(
                state,
                t_part,
                "failed",
                reason=err_msg,
                prior_failures=prior_failures,
                reworked=True,
                rework_reason="预审补证后局部返工失败",
                activity="补证后局部返工失败",
            )
            failed_in_rework.add(tid)
            continue

        after_summaries[tid] = str(new_res or "")[:400]
        parallel.task_event(
            state,
            t_part,
            "done",
            result=new_res,
            reason="",
            prior_failures=prior_failures,
            reworked=True,
            rework_reason="预审补证后局部返工",
            activity="补证后局部返工完成",
        )

    completion_after = parallel.recompute_round_incomplete(state, current)
    action_rec = {
        "action_id": f"REM{len(rem['actions']) + 1}",
        "stage": "pre_review",
        "round": current,
        "gap_codes": gap_codes,
        "action_type": action_type,
        "remediation_kind": "raw_input_recomputation" if action_type == "recompute_controlled_evidence" else "same_project_file_relocation",
        "dedupe_key": dedupe_key,
        "status": "completed_with_new_evidence" if not failed_in_rework else "partial_rework_failed",
        "before_evidence_ids": before_eids,
        "after_evidence_ids": sorted(after_cat.get("evidence_index", {}).keys()),
        "added_evidence_ids": added_eids,
        "added_facts": added_facts,
        "reused_workers": reused,
        "rerun_workers": rerun,
        "failed_rework_workers": sorted(failed_in_rework),
        "incomplete_before": incomplete_before,
        "incomplete_after": bool(completion_after["incomplete"]),
        "before_worker_summaries": before_summaries,
        "after_worker_summaries": after_summaries,
        "detail": note,
    }
    rem["actions"].append(action_rec)
    rem["reused_workers"] = list(dict.fromkeys([*rem["reused_workers"], *reused]))
    rem["rerun_workers"] = list(dict.fromkeys([*rem["rerun_workers"], *rerun]))
    checkpoint(state)
    return action_rec


async def handle_post_review_remediation(
    state: ActiveRunState,
    executor: ToolExecutor,
    review: dict[str, Any],
) -> dict[str, Any]:
    """Decide and execute bounded post-review remediation after a non-PASS grounded Review.

    Returns {"should_rework": bool, "next_round": int, "outcome": str, "stop_reason": str}.
    Strict guarantees:
    - Never upgrades non-PASS to PASS.
    - Stops immediately on explicit BLOCKED, tampered/corrupted files, cross-project violations,
      unverified author intent, or missing external materials.
    - At most MAX_EXTRA_ROUNDS (1) additional round, strictly within `max_rounds` & `max_calls`.
    - Deduplicates by `(input_sha256, gap_codes, action_type)`.
    - Only triggers partial rework if genuine NEW primary evidence is obtained!
    """
    p = state.progress
    current = int(p.get("round") or 1)
    rem = ensure_state(p)
    cv = review.get("claim_verification") if isinstance(review.get("claim_verification"), dict) else {}
    model_v = str(cv.get("model_verdict") or review.get("model_verdict") or review.get("verdict") or "UNVERIFIED").upper()
    rule_v = str(cv.get("rule_verdict") or review.get("rule_verdict") or "REJECTED").upper()
    eff_v = str(review.get("verdict") or "UNVERIFIED").upper()
    gaps = list(review.get("gaps") or cv.get("gaps") or [])
    gap_codes = sorted({str(g.get("code") or "") for g in gaps if g.get("code")})
    gap_set = set(gap_codes)

    rem["before_after_reviews"].append(
        {
            "round": current,
            "model_verdict": model_v,
            "rule_verdict": rule_v,
            "effective_verdict": eff_v,
            "gap_codes": gap_codes,
        }
    )

    if eff_v == "PASS":
        checkpoint(state)
        return {"should_rework": False, "next_round": current, "outcome": "passed", "stop_reason": ""}

    def _stop(reason: str, default_outcome: str, action_status: str = "stopped", detail: str = "") -> dict[str, Any]:
        rem["stop_reason"] = reason
        rem["researcher_todo"] = build_researcher_todos(gaps, stop_reason=reason, model_verdict=model_v)
        if detail:
            rem["actions"].append(
                {
                    "action_id": f"REM{len(rem['actions']) + 1}",
                    "stage": "post_review",
                    "round": current,
                    "gap_codes": gap_codes,
                    "action_type": "stop_for_researcher",
                    "status": action_status,
                    "detail": detail,
                }
            )
        checkpoint(state)
        return {"should_rework": False, "next_round": current, "outcome": default_outcome, "stop_reason": reason}

    # 1. Explicit model BLOCKED (overall OR on any individual clause!) or hard non-inferable / integrity gaps -> MUST STOP!
    raw_checks_list = list(review.get("checks") or cv.get("checks") or [])
    has_clause_explicit_blocked = any(
        str(c.get("model_verdict") or "").upper() == "BLOCKED"
        for c in raw_checks_list
        if isinstance(c, dict)
    )
    if model_v == "BLOCKED" or has_clause_explicit_blocked:
        return _stop("explicit_blocked", "blocked", detail="独立复核模型明确判为 BLOCKED（含单条条款明确否决），系统严格保留先前否决并停下待研究者介入。")
    if gap_set & HARD_STOP_GAP_CODES:
        hard_code = next(c for c in ("source_file_corrupted", "cross_project_evidence", "unverified_author_intent", "needs_external_material") if c in gap_set)
        return _stop(hard_code, "blocked", detail=f"检测到不可由模型自行修复的硬缺口（{hard_code}），停止返工并交给研究者处理。")

    # 2. Check pause / cancel / round limits (at most 1 extra round and strictly < max_rounds)
    if state.cancel_event.is_set() or p.get("pause_requested"):
        return _stop("paused_or_stopped", "paused")
    if current >= int(p.get("max_rounds") or 1) or int(rem.get("extra_rounds_used") or 0) >= MAX_EXTRA_ROUNDS:
        out_code = "round_limit" if eff_v == "REVISE" else "unverified"
        return _stop("round_limit_reached", out_code, detail="已达到最大轮次或至多 1 轮追加返工上限。")

    # 3. Choose bounded remediation action strictly from structured gap codes
    before_cat = claim_verification.extract_evidence_facts(state, executor)
    before_sigs = _fact_signatures(before_cat)
    before_eids = sorted(before_cat.get("evidence_index", {}).keys())
    ctx = before_cat.get("context") or {}
    input_sha = str(ctx.get("input_sha256") or "unknown")

    targeted_plan = build_targeted_clause_remediation(review, before_cat)
    if (gap_set & RECOMPUTABLE_GAP_CODES) or (
        not ctx.get("has_sensitivity") and any(re.search(r"全列完整|敏感性", cl) for cl in (p.get("checklist") or []))
    ):
        action_type = "recompute_controlled_evidence"
        remediation_kind = "raw_input_recomputation"
    elif (gap_set & COMPOUND_RELOCATABLE_GAP_CODES) and targeted_plan["has_new_coverage"]:
        action_type = "relocate_same_round_facts"
        remediation_kind = "same_round_fact_relocation"
    elif gap_set & (RELOCATABLE_GAP_CODES | CONTRADICTION_OR_INCOMPLETE_CODES | COMPOUND_RELOCATABLE_GAP_CODES):
        action_type = "relocate_readonly_evidence"
        remediation_kind = "same_project_file_relocation"
    else:
        out_code = "round_limit" if eff_v == "REVISE" else "unverified"
        return _stop("no_new_evidence", out_code, detail="未识别出可自动补证的缺口类型，已停止交由研究者判断。")

    dedupe_key = f"{input_sha}|{','.join(gap_codes) or eff_v}|{action_type}"
    if dedupe_key in rem["seen_keys"]:
        out_code = "round_limit" if eff_v == "REVISE" else "unverified"
        return _stop("duplicate_or_no_progress", out_code, action_status="skipped_duplicate", detail="命中输入+缺口+动作去重，拒绝重复执行。")

    # 4. Budget check BEFORE mutating round or spending calls (need >= 1 worker + 1 re-review + 1 deliver = 3 calls)
    remaining_calls = int(p.get("max_calls") or 0) - int(p.get("calls") or 0)
    if remaining_calls < 3:
        out_code = "call_limit" if remaining_calls <= 0 else ("round_limit" if eff_v == "REVISE" else "unverified")
        return _stop("budget_insufficient", out_code, action_status="skipped_budget", detail=f"剩余调用额度 {remaining_calls} 次，不足以完成局部返工、独立复审与综合交付。")

    # 5. Execute bounded remediation action into next_round context (staging/recomputing BEFORE advancing round!)
    rem["triggered"] = True
    rem["seen_keys"].append(dedupe_key)
    next_round = current + 1
    # Temporarily tag newly registered tool evidence with next_round so round-2 review accepts them as fresh!
    p["round"] = next_round
    stage_prefix = f"remediate_r{next_round}_"
    relocated_facts_out: list[dict[str, Any]] = []

    if action_type == "recompute_controlled_evidence":
        ok, added_eids, note = await _execute_controlled_recompute(state, executor, stage_prefix=stage_prefix)
        if not ok:
            ok, added_eids, note = await _execute_readonly_relocate(
                state, executor, stage_prefix=stage_prefix, target_files=["diagnostics.json"]
            )
            remediation_kind = "same_project_file_relocation"
    elif action_type == "relocate_same_round_facts":
        # Distinct from raw recomputation: re-locate already-verified authorized facts for affected clauses!
        relocated_facts_out = list(targeted_plan["relocated_facts"])
        ok, added_eids, note = True, [], (
            f"同轮事实重新定位（非原始输入重算）：{targeted_plan['summary']}"
        )
        p["targeted_remediation_context"] = {
            "round": next_round,
            "remediation_kind": remediation_kind,
            "affected_checks": list(targeted_plan["affected_checks"]),
            "clause_candidates": dict(targeted_plan["clause_candidates"]),
            "relocated_fact_ids": [f["fact_id"] for f in relocated_facts_out],
        }
    else:
        # Try staging missing primary files from same-project source run ONLY (never fabricate gain from identical files!)
        ok, added_eids, note = await _execute_readonly_relocate(
            state,
            executor,
            stage_prefix=stage_prefix,
            allow_reread_existing=("stale_evidence" in gap_set),
        )

    after_cat = _refresh_progress_catalog(state, executor)
    after_sigs = _fact_signatures(after_cat)
    new_sigs = after_sigs - before_sigs
    added_facts = [
        {"fact_id": f["fact_id"], "evidence_id": f["evidence_id"], "locator": f["locator"], "summary": f["summary"], "tags": list(f.get("tags") or [])}
        for f in (after_cat.get("facts") or [])
        if (str(f.get("source_file") or ""), str(f.get("locator") or ""), str(f.get("evidence_sha256") or "")) in new_sigs
    ]

    # Genuine new evidence/coverage required to justify rework!
    has_genuine_gain = (
        bool(added_facts)
        or (action_type == "relocate_same_round_facts" and bool(relocated_facts_out))
        or (bool(added_eids) and "stale_evidence" in gap_set)
    )
    if not ok or not has_genuine_gain:
        p["round"] = current
        p.pop("targeted_remediation_context", None)
        _refresh_progress_catalog(state, executor)
        rem["actions"].append(
            {
                "action_id": f"REM{len(rem['actions']) + 1}",
                "stage": "post_review",
                "round": current,
                "gap_codes": gap_codes,
                "action_type": action_type,
                "remediation_kind": remediation_kind,
                "dedupe_key": dedupe_key,
                "status": "no_new_evidence",
                "before_evidence_ids": before_eids,
                "after_evidence_ids": sorted(after_cat.get("evidence_index", {}).keys()),
                "added_evidence_ids": [],
                "added_facts": [],
                "reused_workers": [],
                "rerun_workers": [],
                "detail": note or "未获得新增独立主证据，按原则停止而不重复空转。",
            }
        )
        out_code = "round_limit" if eff_v == "REVISE" else "unverified"
        return _stop("no_new_evidence", out_code)

    # Refresh remaining unmodified primary files (+ audit_report.md limitation disclosure) into next_round
    await _execute_readonly_relocate(
        state,
        executor,
        stage_prefix=f"refresh_r{next_round}_",
        target_files=["audit_record.json", "results.json", "diagnostics.json", "remediated_diagnostics.json", "audit_report.md"],
        allow_reread_existing=True,
        include_derived_refresh=True,
    )
    after_cat = _refresh_progress_catalog(state, executor)

    # 6. Plan partial worker rework & verify remaining calls cover len(rerun) + re-review + deliver
    reused, rerun = plan_partial_rework_workers(
        state,
        executor,
        gap_codes=gap_set,
        added_facts=(added_facts or relocated_facts_out),
        source_round=current,
    )
    remaining_calls_now = int(p.get("max_calls") or 0) - int(p.get("calls") or 0)
    if remaining_calls_now < len(rerun) + 2:
        p["round"] = current
        p.pop("targeted_remediation_context", None)
        _refresh_progress_catalog(state, executor)
        out_code = "round_limit" if eff_v == "REVISE" else "unverified"
        return _stop("budget_insufficient", out_code, action_status="skipped_budget", detail=f"局部返工需 {len(rerun) + 2} 次调用，剩余仅 {remaining_calls_now} 次。")

    seed_reused_workers_for_round(state, source_round=current, target_round=next_round, reused_worker_ids=reused)
    rem["extra_rounds_used"] = int(rem.get("extra_rounds_used") or 0) + 1
    rem["reused_workers"] = list(dict.fromkeys([*rem["reused_workers"], *reused]))
    rem["rerun_workers"] = list(dict.fromkeys([*rem["rerun_workers"], *rerun]))
    rem["actions"].append(
        {
            "action_id": f"REM{len(rem['actions']) + 1}",
            "stage": "post_review",
            "round": current,
            "target_round": next_round,
            "gap_codes": gap_codes,
            "action_type": action_type,
            "remediation_kind": remediation_kind,
            "dedupe_key": dedupe_key,
            "status": "completed_with_relocated_facts" if action_type == "relocate_same_round_facts" else "completed_with_new_evidence",
            "before_evidence_ids": before_eids,
            "after_evidence_ids": sorted(after_cat.get("evidence_index", {}).keys()),
            "added_evidence_ids": added_eids,
            "added_facts": added_facts,
            "relocated_facts": relocated_facts_out,
            "affected_checks": list(targeted_plan["affected_checks"]) if action_type == "relocate_same_round_facts" else [],
            "reused_workers": reused,
            "rerun_workers": rerun,
            "detail": note,
        }
    )
    checkpoint(state)
    return {"should_rework": True, "next_round": next_round, "outcome": "", "stop_reason": ""}
