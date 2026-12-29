"""Round 5C: Alma-Inspired Long-Horizon Scientific Missions (Sprint Contracts & Independent Blind Evaluation).

Solves the core self-grading failure mode of autonomous research agents:
1. Every Mission breaks a multi-step scientific objective into ordered Sprints.
2. Before running, each Sprint signs a versioned verifiable Contract (criteria, thresholds, required checks).
3. The Generator runs in its own thread with the signed Contract + any previous rejection feedback.
4. An independent Evaluator grades the Generator's actual output & workspace files under --isolated
   (zero project prior bias!), supporting both Privacy-Shielded LLM grading and offline deterministic
   scientific auditing, feeding failures cleanly into rework attempts and promoting passed sprints
   directly into Project Knowledge Metabolism!
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .. import storage
from ..config import load_config, resolve_model_profile
from ..sse.bus import event_bus
from . import cli_agents, infra, project_hub
from .llm_client import complete_chat
from .privacy import PrivacyBlockedError, is_local_url
from .runtime import execute_conversation_turn


class MissionStateConflictError(ValueError):
    """Raised when a sprint action conflicts with current execution or contract state."""


class MissionLaunchError(RuntimeError):
    """Raised when launching a sprint generator run fails after recording the attempt."""


class _InvalidModelEvaluationError(ValueError):
    """Internal error for malformed or schema-violating blind evaluator JSON."""


_SPRINT_RUN_LOCK = threading.RLock()
_LAUNCHING_SPRINTS: set[str] = set()

_SENSITIVE_EXTS = {
    ".key",
    ".pem",
    ".p12",
    ".pfx",
    ".jks",
    ".kdbx",
    ".crt",
    ".der",
    ".ppk",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".db-wal",
    ".db-shm",
}
_SENSITIVE_NAME_TOKENS = (
    "id_rsa",
    "id_ed25519",
    "id_dsa",
    "id_ecdsa",
    "secret",
    "credential",
    "apikey",
    "api_key",
    "private_key",
    "vault",
    "passwd",
    "shadow",
    "netrc",
)
_SKIP_WORKSPACE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".probelab",
    ".ssh",
}


def _is_safe_relpath_parts(parts: tuple[str, ...]) -> bool:
    if not parts:
        return False
    for seg in parts:
        if not seg or seg in {".", ".."} or seg.startswith("."):
            return False
        if seg.lower() in _SKIP_WORKSPACE_DIRS:
            return False
    fname = parts[-1].lower()
    if fname == "env" or fname.startswith(".env") or fname.endswith(".env"):
        return False
    if Path(fname).suffix.lower() in _SENSITIVE_EXTS:
        return False
    if any(tok in fname for tok in _SENSITIVE_NAME_TOKENS):
        return False
    if fname in {"token.json", "tokens.json", "auth.json", "cookies.txt"}:
        return False
    return True


def _resolve_safe_attempt_artifact(cwd: str, raw_path: str) -> str | None:
    if not cwd or not isinstance(raw_path, str):
        return None
    cleaned = raw_path.strip().replace("\\", "/")
    if not cleaned:
        return None
    if cleaned.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", cleaned):
        return None
    if Path(cleaned).is_absolute():
        return None
    raw_parts = tuple(p for p in cleaned.split("/") if p and p != ".")
    if not _is_safe_relpath_parts(raw_parts):
        return None
    try:
        root = Path(cwd).resolve()
        if not root.is_dir():
            return None
        cur = root
        for seg in raw_parts:
            cur = cur / seg
            if cur.is_symlink():
                return None
        resolved = cur.resolve()
        if not resolved.is_relative_to(root) or not resolved.is_file():
            return None
        rel_parts = resolved.relative_to(root).parts
        if not _is_safe_relpath_parts(rel_parts):
            return None
        return resolved.relative_to(root).as_posix()
    except Exception:
        return None


def _snapshot_workspace_files(cwd: str, max_files: int = 2000) -> dict[str, list[int]]:
    if not cwd:
        return {}
    try:
        root = Path(cwd).resolve()
    except Exception:
        return {}
    if not root.is_dir():
        return {}
    snap: dict[str, list[int]] = {}
    stack = [root]
    while stack and len(snap) < max_files:
        cur_dir = stack.pop()
        try:
            entries = list(cur_dir.iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                rel_parts = entry.relative_to(root).parts
                if entry.is_dir():
                    if rel_parts and not rel_parts[-1].startswith(".") and rel_parts[-1].lower() not in _SKIP_WORKSPACE_DIRS:
                        stack.append(entry)
                elif entry.is_file():
                    if not _is_safe_relpath_parts(rel_parts):
                        continue
                    st = entry.stat()
                    snap[entry.relative_to(root).as_posix()] = [int(st.st_mtime_ns), int(st.st_size)]
                    if len(snap) >= max_files:
                        break
            except OSError:
                continue
    return snap


def _collect_attempt_artifacts(cwd: str, msg: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Collect ONLY artifacts declared by this attempt's message OR modified/created during this attempt."""
    found: set[str] = set()
    meta = msg.get("metadata") or {}
    raw_declared: list[str] = []
    for item in (meta.get("artifacts") or []):
        if isinstance(item, str):
            raw_declared.append(item)
        elif isinstance(item, dict) and isinstance(item.get("path"), str):
            raw_declared.append(item["path"])
    for part in (msg.get("parts") or []):
        if not isinstance(part, dict):
            continue
        ptype = part.get("type")
        if ptype == "artifact" and isinstance(part.get("path"), str):
            raw_declared.append(part["path"])
        elif (
            ptype == "tool"
            and part.get("name") in {"write_file", "edit_file"}
            and not part.get("error")
            and isinstance(part.get("input"), dict)
            and isinstance(part["input"].get("path"), str)
        ):
            raw_declared.append(part["input"]["path"])
    for raw in raw_declared:
        safe_rel = _resolve_safe_attempt_artifact(cwd, raw)
        if safe_rel:
            found.add(safe_rel)

    current_snap = _snapshot_workspace_files(cwd)
    base = baseline if isinstance(baseline, dict) else {}
    for rel, sig in current_snap.items():
        if rel not in base or base.get(rel) != sig:
            found.add(rel)
    return sorted(found)[:40]


def _contract_snapshot(contract: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(contract.get("id") or ""),
        "version": int(contract.get("version") or 1),
        "revision": int(contract.get("revision") or 1),
        "contract_hash": str(contract.get("contract_hash") or ""),
        "status": str(contract.get("status") or "draft"),
        "criteria": list(contract.get("criteria") or []),
        "updated_at": float(contract.get("updated_at") or 0),
    }


def _attempt_matches_contract(attempt: dict[str, Any] | None, contract: dict[str, Any] | None) -> bool:
    if not attempt or not contract:
        return False
    return (
        str(attempt.get("contract_id") or "") == str(contract.get("id") or "")
        and int(attempt.get("contract_version") or 0) == int(contract.get("version") or 1)
        and int(attempt.get("contract_revision") or 0) == int(contract.get("revision") or 1)
        and str(attempt.get("contract_hash") or "") == str(contract.get("contract_hash") or "")
    )


def _is_bound_active_run(run_state: Any, attempt: dict[str, Any]) -> bool:
    if run_state is None:
        return False
    att_run_id = str(attempt.get("run_id") or "").strip()
    if not att_run_id or str(getattr(run_state, "run_id", "") or "") != att_run_id:
        return False
    att_msg_id = str(attempt.get("assistant_message_id") or "").strip()
    if att_msg_id and str(getattr(run_state, "assistant_message_id", "") or "") != att_msg_id:
        return False
    return True


def _is_valid_finite_score(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    num = float(value)
    return math.isfinite(num) and 0.0 <= num <= 10.0


def _normalize_contract_criteria(criteria: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, c in enumerate(criteria):
        if not isinstance(c, dict):
            raise ValueError(f"契约第 {idx + 1} 条条款格式无效。")
        cid = str(c.get("id") or f"c{idx + 1}").strip()
        if not cid:
            raise ValueError(f"契约第 {idx + 1} 条条款缺少有效 ID。")
        if cid in seen_ids:
            raise ValueError(f"验收契约中存在重复条款 ID：{cid}。")
        seen_ids.add(cid)
        normalized.append(
            {
                "id": cid,
                "label": str(c.get("label") or f"条款 {idx + 1}").strip() or f"条款 {idx + 1}",
                "check": str(c.get("check") or "").strip(),
                "threshold": str(c.get("threshold") or "").strip(),
                "required": bool(c.get("required", True)),
            }
        )
    if not normalized:
        raise ValueError("该 Sprint 缺少验收契约条款，无法执行验收。")
    return normalized


def _build_failed_contract_grades(
    criteria: list[dict[str, Any]],
    critique: str,
) -> list[dict[str, Any]]:
    return [
        {
            "criterion_id": c["id"],
            "label": c["label"],
            "score": 0.0,
            "passed": False,
            "required": bool(c["required"]),
            "evidence": "",
            "critique": critique[:400],
        }
        for c in criteria
    ]


def _validate_llm_blind_response(
    raw_text: str,
    criteria: list[dict[str, Any]],
    *,
    model_name: str,
) -> tuple[list[dict[str, Any]], float, bool, str]:
    """Strictly validate blind LLM evaluator JSON against the signed Sprint Contract."""
    raw_json = _extract_json_object(raw_text or "")
    if not isinstance(raw_json, dict):
        raise _InvalidModelEvaluationError("模型未返回合法 JSON 对象")

    if "overall_passed" not in raw_json or type(raw_json.get("overall_passed")) is not bool:
        raise _InvalidModelEvaluationError("overall_passed 缺失或不是布尔值")
    raw_overall_passed: bool = raw_json["overall_passed"]

    raw_grades = raw_json.get("grades")
    if not isinstance(raw_grades, list) or len(raw_grades) == 0:
        raise _InvalidModelEvaluationError("grades 缺失或不是非空列表")

    contract_by_id = {c["id"]: c for c in criteria}
    required_ids = [c["id"] for c in criteria if c["required"]]

    parsed_by_id: dict[str, dict[str, Any]] = {}
    raw_score_by_id: dict[str, float] = {}
    missing_evidence_on_claimed_pass = False
    for idx, g in enumerate(raw_grades):
        if not isinstance(g, dict):
            raise _InvalidModelEvaluationError(f"第 {idx + 1} 条评分项不是对象")
        raw_cid = g.get("criterion_id")
        if not isinstance(raw_cid, str) or not raw_cid.strip():
            raise _InvalidModelEvaluationError(f"第 {idx + 1} 条评分项缺少合法的 criterion_id")
        cid = raw_cid.strip()
        if cid not in contract_by_id:
            raise _InvalidModelEvaluationError(f"包含契约之外的未知条款 ID：{cid}")
        if cid in parsed_by_id:
            raise _InvalidModelEvaluationError(f"条款 ID 重复：{cid}")

        raw_passed = g.get("passed")
        if type(raw_passed) is not bool:
            raise _InvalidModelEvaluationError(f"条款 {cid} 的 passed 不是布尔值")

        raw_score = g.get("score")
        if not _is_valid_finite_score(raw_score):
            raise _InvalidModelEvaluationError(f"条款 {cid} 的 score 不是 0~10 范围内的有限数值")
        raw_num = float(raw_score)
        raw_score_by_id[cid] = raw_num
        score = math.floor(raw_num * 100.0) / 100.0 if (raw_num < 7.0 and round(raw_num, 1) >= 7.0) else round(raw_num, 1)

        raw_evidence = g.get("evidence")
        if raw_evidence is not None and not isinstance(raw_evidence, str):
            raise _InvalidModelEvaluationError(f"条款 {cid} 的 evidence 不是文本")
        evidence = (raw_evidence or "").strip()[:400]

        raw_critique = g.get("critique")
        if raw_critique is not None and not isinstance(raw_critique, str):
            raise _InvalidModelEvaluationError(f"条款 {cid} 的 critique 不是文本")
        critique = (raw_critique or "").strip()[:400]

        contract_item = contract_by_id[cid]
        effective_passed = raw_passed
        if effective_passed and not evidence:
            effective_passed = False
            missing_evidence_on_claimed_pass = True
            critique = (f"{critique}；" if critique else "") + "缺少可核验证据，不得判为通过。"
        if effective_passed and raw_num < 7.0:
            effective_passed = False
            critique = (f"{critique}；" if critique else "") + "原始评分低于通过门槛（7.0），不得判为通过。"

        parsed_by_id[cid] = {
            "criterion_id": cid,
            "label": contract_item["label"],
            "score": score,
            "passed": effective_passed,
            "required": bool(contract_item["required"]),
            "evidence": evidence,
            "critique": critique[:400],
        }

    missing_required = [cid for cid in required_ids if cid not in parsed_by_id]
    if missing_required:
        raise _InvalidModelEvaluationError(f"缺失必选契约条款：{', '.join(missing_required)}")

    # Preserve signed contract ordering for graded criteria; evaluate threshold strictly on unrounded scores
    grades = [parsed_by_id[c["id"]] for c in criteria if c["id"] in parsed_by_id]
    raw_avg = sum(raw_score_by_id[x["criterion_id"]] for x in grades) / len(grades)
    avg_score = math.floor(raw_avg * 100.0) / 100.0 if (raw_avg < 7.0 and round(raw_avg, 2) >= 7.0) else round(raw_avg, 2)

    req_grades = [x for x in grades if x["required"]]
    check_pool = req_grades if req_grades else grades
    req_ok = bool(check_pool) and all(
        x["passed"] and raw_score_by_id[x["criterion_id"]] >= 7.0 and bool(x["evidence"].strip()) for x in check_pool
    )
    all_passed_have_evidence = (not missing_evidence_on_claimed_pass) and all(
        bool(x["evidence"].strip()) for x in grades if x["passed"]
    )
    overall_passed = bool(raw_overall_passed is True and req_ok and all_passed_have_evidence and raw_avg >= 7.0)

    raw_summary = raw_json.get("feedback_summary")
    if raw_summary is not None and not isinstance(raw_summary, str):
        raise _InvalidModelEvaluationError("feedback_summary 不是文本")
    feedback_summary = (raw_summary or "").strip()
    if not feedback_summary:
        feedback_summary = f"独立盲审模型（{model_name}）评分 {avg_score}/10。"
    if raw_overall_passed and not overall_passed:
        reasons: list[str] = []
        if not req_ok:
            reasons.append("存在未达标或缺少证据的必选条款")
        if raw_avg < 7.0:
            reasons.append(f"原始均分 {raw_avg:.3f}/10 低于 7.0 门槛")
        if not all_passed_have_evidence:
            reasons.append("存在无证据支撑的通过项")
        feedback_summary = f"{feedback_summary}（系统复核未通过：{'、'.join(reasons) or '不满足自动通过条件'}）"
    return grades, avg_score, overall_passed, feedback_summary


def _assert_sprint_not_running(sprint: dict[str, Any]) -> None:
    sid = str(sprint.get("id") or "")
    with _SPRINT_RUN_LOCK:
        if sid in _LAUNCHING_SPRINTS:
            raise MissionStateConflictError("执行器正在启动中，请等待本轮执行结束后再发起验收。")
    latest_att = sprint.get("latest_attempt")
    if latest_att:
        if latest_att.get("status") in {"launching", "running"}:
            raise MissionStateConflictError("执行器仍在运行中，请等待本轮执行结束后再发起验收。")
        att_cid = str(latest_att.get("conversation_id") or "")
        if att_cid and _is_bound_active_run(event_bus.get_run(att_cid), latest_att):
            raise MissionStateConflictError("执行器仍在运行中，请等待本轮执行结束后再发起验收。")
        return
    gen_cid = sprint.get("generator_conversation_id") or ""
    if gen_cid and event_bus.get_run(gen_cid) is not None and sprint.get("status") == "running":
        raise MissionStateConflictError("执行器仍在运行中，请等待本轮执行结束后再发起验收。")
    if sprint.get("status") == "running":
        raise MissionStateConflictError("冲刺仍处于运行状态，请等待执行完成后再验收。")

MISSION_TEMPLATES: dict[str, dict[str, Any]] = {
    "full_research": {
        "label": "完整实验验证与投稿冲刺 (4 阶段)",
        "sprints": [
            {
                "title": "Sprint 1 · 文献基线与缺口核实",
                "description": "检索近 3 年高相关基线论文，确认核心对比方法、公开数据集与可量化 SOTA 指标。",
                "criteria": [
                    {"id": "c1", "label": "真实文献溯源", "check": "至少核验 3 篇可追溯 DOI/arXiv 基线论文，无编造引用", "threshold": ">= 3 篇核验文献", "required": True},
                    {"id": "c2", "label": "量化对比表", "check": "形成包含数据集、指标与局限性的基线对比汇总", "threshold": "含具体数值指标", "required": True},
                ],
            },
            {
                "title": "Sprint 2 · 核心方法与基线对照实验",
                "description": "编写可复现脚本，在相同划分下运行主方法与至少 2 个强基线并导出原始结果表。",
                "criteria": [
                    {"id": "c1", "label": "可复现实验脚本", "check": "在工作区生成可执行脚本并记录真实运行输出", "threshold": "脚本与输出落盘", "required": True},
                    {"id": "c2", "label": "强基线与消融对比", "check": "报告主方法 vs 基线的定量指标差异与方差/置信区间", "threshold": "含定量均值±标准差", "required": True},
                ],
            },
            {
                "title": "Sprint 3 · 统计显著性与红队鲁棒性检验",
                "description": "补充统计显著性检验（p 值 / 置信区间）、边界失效分析与潜在数据泄露排查。",
                "criteria": [
                    {"id": "c1", "label": "统计检验完备", "check": "给出统计检验方法与合理 p 值 / 效应量，无统计学越界", "threshold": "0 < p < 1 且方法明确", "required": True},
                    {"id": "c2", "label": "局限与负结果披露", "check": "明确列出至少 2 条边界条件或失败案例", "threshold": ">= 2 条局限分析", "required": True},
                ],
            },
            {
                "title": "Sprint 4 · 发表级图表与手稿组装",
                "description": "整理高分辨率图表与原始 CSV，撰写图文一致的 Results & Discussion 并通过审稿核验。",
                "criteria": [
                    {"id": "c1", "label": "图表与数据闭环", "check": "产出清晰图表或 LaTeX 章节且正文数值与原始数据一致", "threshold": "零无依据数值", "required": True},
                    {"id": "c2", "label": "投稿就绪总结", "check": "提供可直接提交审阅的完整结论与复现说明", "threshold": "结构完整可复现", "required": True},
                ],
            },
        ],
    },
    "repro_ablation": {
        "label": "论文复现与消融核验冲刺 (3 阶段)",
        "sprints": [
            {
                "title": "Sprint 1 · 原文指标与实验设置拆解",
                "description": "抽取目标论文的数据集、预处理、超参数与声称核心指标，标记缺失细节。",
                "criteria": [
                    {"id": "c1", "label": "复现参数清单", "check": "明确列出数据集、评价指标与所有关键超参数", "threshold": "参数表完整", "required": True},
                    {"id": "c2", "label": "差异与风险标注", "check": "标注原文未披露的随机种子或预处理模糊项", "threshold": "含风险提示", "required": True},
                ],
            },
            {
                "title": "Sprint 2 · 独立复算与误差归因",
                "description": "在沙箱中独立运行复现脚本，逐项比对复算数值与论文宣称数值。",
                "criteria": [
                    {"id": "c1", "label": "实测复算数据落盘", "check": "在工作区产出复现脚本与定量对比表（CSV/MD）", "threshold": "含实测数值对比", "required": True},
                    {"id": "c2", "label": "偏差分析", "check": "对超出 2% 偏差的指标给出可验证原因排查", "threshold": "定量误差说明", "required": True},
                ],
            },
            {
                "title": "Sprint 3 · 消融实验与结论核准",
                "description": "逐一移除核心组件验证贡献度，输出最终独立复现裁定报告。",
                "criteria": [
                    {"id": "c1", "label": "消融定量证据", "check": "至少包含 2 组消融对照并量化性能变化", "threshold": ">= 2 组消融", "required": True},
                    {"id": "c2", "label": "可复现裁定结论", "check": "给出支持/部分支持/不支持原结论的客观裁定", "threshold": "明确证据链", "required": True},
                ],
            },
        ],
    },
    "custom": {
        "label": "自定义单冲刺起步",
        "sprints": [
            {
                "title": "Sprint 1 · 首轮核心验证",
                "description": "围绕总目标执行第一阶段定量实验、分析或文献证据核查。",
                "criteria": [
                    {"id": "c1", "label": "可核验证据输出", "check": "结论基于真实工具执行、文献引用或工作区数据", "threshold": "零编造证据", "required": True},
                    {"id": "c2", "label": "明确局限与下一步", "check": "指出尚未验证的边界与后续改进建议", "threshold": "含局限说明", "required": True},
                ],
            }
        ],
    },
}


def _reconcile_single_attempt(attempt: dict[str, Any], *, active_runs: dict[str, Any], is_launching: bool) -> tuple[dict[str, Any], bool, int]:
    """Reconcile a single persisted attempt against event_bus and its exact bound assistant message."""
    now = time.time()
    st = str(attempt.get("status") or "")
    if st not in {"launching", "running"}:
        return attempt, False, 0
    if is_launching:
        return attempt, True, max(0, int(now - float(attempt.get("started_at") or now)))

    cid = str(attempt.get("conversation_id") or "")
    live_run = active_runs.get(cid) if cid else None
    if _is_bound_active_run(live_run, attempt):
        return attempt, True, max(0, int(now - float(getattr(live_run, "started_at", now) or now)))

    msg_id = str(attempt.get("assistant_message_id") or "").strip()
    bound_msg = storage.get_message(msg_id) if msg_id else None
    if not bound_msg or bound_msg.get("conversation_id") != cid or bound_msg.get("role") != "assistant":
        updated = storage.update_sprint_attempt(
            attempt["id"],
            status="missing_record",
            error_detail="未找到本次执行绑定的助手回复记录，不可自动验收，请重新运行。",
            result_summary="",
            artifacts=[],
            finished_at=now,
        )
        return (updated or attempt), False, 0

    meta = bound_msg.get("metadata") or {}
    msg_status = str(meta.get("status") or "").strip()
    content = str(bound_msg.get("content") or "").strip()
    conv = storage.get_conversation(cid) if cid else None

    if msg_status == "completed":
        artifacts = _collect_attempt_artifacts(conv["cwd"], bound_msg, attempt.get("workspace_baseline") or {}) if conv else []
        if not content and not artifacts:
            updated = storage.update_sprint_attempt(
                attempt["id"],
                status="failed",
                error_detail="本次执行未产生正文回复或工作区产物，不可自动通过，请重新运行。",
                result_summary="",
                artifacts=[],
                finished_at=now,
            )
            return (updated or attempt), False, 0
        updated = storage.update_sprint_attempt(
            attempt["id"],
            status="completed",
            error_detail="",
            result_summary=" ".join(content.split())[:600],
            artifacts=artifacts,
            finished_at=now,
        )
        return (updated or attempt), False, 0

    if msg_status == "stopped":
        term_st = "stopped"
        err_msg = "本轮执行已中止，未形成可复核终态，可重新发起执行。"
    elif msg_status == "needs_api_key":
        term_st = "needs_api_key"
        err_msg = "对话模型尚未配置密钥或本地端点，本轮未产生有效实验结果，请配置后重试。"
    elif msg_status in {"interrupted", "running"}:
        term_st = "interrupted"
        err_msg = "本轮执行因中断或服务重启未落盘终态，可重新发起尝试。"
    else:
        term_st = "failed"
        raw_err = str(meta.get("error") or "").strip()
        err_msg = raw_err[:400] if raw_err else (content[:240] or f"本轮执行异常结束（{msg_status or 'error'}），请重试。")

    updated = storage.update_sprint_attempt(
        attempt["id"],
        status=term_st,
        error_detail=err_msg,
        result_summary="",
        artifacts=[],
        finished_at=now,
    )
    return (updated or attempt), False, 0


def _public_attempt(attempt: dict[str, Any], *, active_contract: dict[str, Any] | None, evals: list[dict[str, Any]], passed_attempt_id: str) -> dict[str, Any]:
    out = {k: v for k, v in attempt.items() if k != "workspace_baseline"}
    att_evals = [e for e in evals if e.get("attempt_id") == attempt["id"]]
    latest_att_ev = att_evals[-1] if att_evals else None
    out["contract_matches_current"] = _attempt_matches_contract(attempt, active_contract)
    out["evaluation_count"] = len(att_evals)
    out["latest_evaluation_id"] = latest_att_ev["id"] if latest_att_ev else ""
    out["latest_evaluator_mode"] = latest_att_ev["evaluator_mode"] if latest_att_ev else ""
    out["latest_evaluation_passed"] = bool(latest_att_ev["overall_passed"]) if latest_att_ev else False
    out["latest_evaluation_score"] = latest_att_ev["overall_score"] if latest_att_ev else None
    out["is_passed_attempt"] = bool(passed_attempt_id and passed_attempt_id == attempt["id"])
    return out


def _sync_mission_runtime(mission: dict[str, Any]) -> dict[str, Any]:
    """Reconcile persisted sprint attempts against event_bus and strictly scope preview & artifacts to bound attempts."""
    active_runs = {r.conversation_id: r for r in event_bus.list_runs()}
    with _SPRINT_RUN_LOCK:
        launching_ids = set(_LAUNCHING_SPRINTS)

    enriched_sprints: list[dict[str, Any]] = []
    for sp in mission.get("sprints") or []:
        s = dict(sp)
        sid = s["id"]
        active_contract = s.get("active_contract")
        evals = list(s.get("evaluations") or [])
        raw_attempts = list(s.get("attempts") or [])
        reconciled_attempts: list[dict[str, Any]] = []
        running_flag = False
        elapsed_s = 0

        for idx, att in enumerate(raw_attempts):
            is_latest = idx == len(raw_attempts) - 1
            rec_att, att_running, att_elapsed = _reconcile_single_attempt(
                att,
                active_runs=active_runs,
                is_launching=(is_latest and sid in launching_ids),
            )
            reconciled_attempts.append(rec_att)
            if is_latest and att_running:
                running_flag = True
                elapsed_s = att_elapsed

        latest_att = reconciled_attempts[-1] if reconciled_attempts else None
        if latest_att and not running_flag and s["status"] == "running":
            next_st = "evaluating" if latest_att["status"] == "completed" else "failed"
            updated = storage.update_mission_sprint(sid, status=next_st)
            if updated:
                s.update(updated)
        elif not latest_att and s["status"] == "running":
            gen_cid = s.get("generator_conversation_id") or ""
            gen_run = active_runs.get(gen_cid) if gen_cid else None
            if gen_run is not None:
                running_flag = True
                elapsed_s = max(0, int(time.time() - gen_run.started_at))
            elif sid not in launching_ids:
                updated = storage.update_mission_sprint(sid, status="failed")
                if updated:
                    s.update(updated)

        passed_aid = str(s.get("passed_attempt_id") or "")
        pub_attempts = [
            _public_attempt(a, active_contract=active_contract, evals=evals, passed_attempt_id=passed_aid)
            for a in reconciled_attempts
        ]
        pub_latest = pub_attempts[-1] if pub_attempts else None
        legacy_unbound = bool(int(s.get("attempt_count") or 0) > 0 and len(pub_attempts) == 0)
        contract_stale = bool(pub_latest is not None and not pub_latest["contract_matches_current"])

        s["attempts"] = pub_attempts
        s["latest_attempt"] = pub_latest
        s["legacy_unbound"] = legacy_unbound
        s["contract_stale"] = contract_stale
        s["generator_running"] = running_flag
        s["generator_elapsed_s"] = elapsed_s

        # STRICT SCOPING: preview & workspace_files come ONLY from the latest bound completed attempt!
        if pub_latest and pub_latest["status"] == "completed":
            s["generator_preview"] = pub_latest.get("result_summary") or ""
            s["workspace_files"] = list(pub_latest.get("artifacts") or [])
        else:
            s["generator_preview"] = ""
            s["workspace_files"] = []

        passed_att_obj = next((a for a in pub_attempts if a["id"] == passed_aid), None) if passed_aid else None
        s["passed_attempt_number"] = passed_att_obj["attempt_number"] if passed_att_obj else None

        # Server-computed action eligibility & human-friendly explanations
        has_criteria = bool(active_contract and active_contract.get("criteria"))
        is_signed = bool(active_contract and active_contract.get("status") == "agreed")
        auto_ok = True
        auto_reason = ""
        if running_flag or s["status"] == "running":
            auto_ok = False
            auto_reason = "本轮仍在执行中，完成后才可发起复核。"
        elif not has_criteria:
            auto_ok = False
            auto_reason = "请先完善验收契约条款。"
        elif not is_signed:
            auto_ok = False
            auto_reason = "请先签署当前验收契约，再执行自动复核。"
        elif legacy_unbound:
            auto_ok = False
            auto_reason = "旧版记录未绑定单次运行，无法自动猜测历史回复；请重新执行一轮，或由研究者人工裁定。"
        elif pub_latest is not None and pub_latest["status"] != "completed":
            auto_ok = False
            auto_reason = "最近一次执行未正常完成，不可自动通过，请重新发起执行。"
        elif contract_stale:
            auto_ok = False
            auto_reason = "契约已修改或重新签署，上一次产出绑定于旧契约，请按当前契约重新执行。"
        elif s["status"] == "passed" and pub_latest and passed_aid == pub_latest["id"]:
            auto_ok = False
            auto_reason = f"第 {pub_latest['attempt_number']} 次尝试已通过验收，无需重复提交。"

        s["can_auto_evaluate"] = auto_ok
        s["auto_evaluate_disabled_reason"] = auto_reason
        s["can_manual_verdict"] = bool(not running_flag and s["status"] != "running" and has_criteria)
        enriched_sprints.append(s)

    passed = sum(1 for x in enriched_sprints if x["status"] == "passed")
    total = len(enriched_sprints)
    m_out = {
        **mission,
        "sprints": enriched_sprints,
        "progress": {
            "total": total,
            "passed": passed,
            "percent": int(round((passed / total) * 100)) if total else 0,
        },
    }
    if total > 0 and passed == total and m_out["status"] == "active":
        storage.update_mission(m_out["id"], status="completed")
        m_out["status"] = "completed"
    elif passed < total and m_out["status"] == "completed":
        storage.update_mission(m_out["id"], status="active")
        m_out["status"] = "active"
    return m_out


def list_missions_synced(project_id: str | None = None) -> list[dict[str, Any]]:
    pid = project_hub.resolve_project_id(project_id, strict=False) if project_id and project_id != "all" else None
    return [_sync_mission_runtime(m) for m in storage.list_missions(project_id=pid)]


def get_mission_synced(mission_id: str) -> dict[str, Any]:
    m = storage.get_mission(mission_id)
    if not m:
        raise LookupError("找不到该科研冲刺任务（Mission）。")
    return _sync_mission_runtime(m)


def create_mission_from_template(
    *,
    project_id: str = "default",
    title: str,
    objective: str = "",
    template: str = "full_research",
    generator_runtime_kind: str = "native",
    generator_engine_id: str = "primary",
    evaluator_runtime_kind: str = "native",
    evaluator_engine_id: str = "primary",
) -> dict[str, Any]:
    pid = project_hub.resolve_project_id(project_id, strict=False)
    mission = storage.create_mission(
        project_id=pid,
        title=title,
        objective=objective,
        generator_runtime_kind=generator_runtime_kind,
        generator_engine_id=generator_engine_id,
        evaluator_runtime_kind=evaluator_runtime_kind,
        evaluator_engine_id=evaluator_engine_id,
    )
    tpl = MISSION_TEMPLATES.get(template) or MISSION_TEMPLATES["custom"]
    for sp in tpl["sprints"]:
        storage.create_mission_sprint(
            mission_id=mission["id"],
            title=sp["title"],
            description=sp["description"],
            criteria=sp["criteria"],
            contract_status="draft",
        )
    return get_mission_synced(mission["id"])


async def run_sprint_generator(
    sprint_id: str,
    *,
    extra_instruction: str = "",
    permission_mode: str = "workspace",
) -> dict[str, Any]:
    with _SPRINT_RUN_LOCK:
        if sprint_id in _LAUNCHING_SPRINTS:
            raise MissionStateConflictError("该冲刺阶段正在启动执行，请勿重复提交。")
        sprint = storage.get_mission_sprint(sprint_id)
        if not sprint:
            raise LookupError("找不到该冲刺阶段（Sprint）。")
        mission = storage.get_mission(sprint["mission_id"])
        if not mission:
            raise LookupError("找不到所属科研冲刺（Mission）。")

        # Reconcile any stale in-flight attempt before deciding whether launch conflicts
        synced_m = _sync_mission_runtime(mission)
        synced_sp = next((x for x in synced_m["sprints"] if x["id"] == sprint_id), None)
        if synced_sp and (synced_sp.get("generator_running") or synced_sp.get("status") == "running"):
            raise MissionStateConflictError("该冲刺阶段正在执行中，请勿重复启动。")

        sprint = storage.get_mission_sprint(sprint_id) or sprint
        contract = sprint.get("active_contract")
        if not contract or not contract.get("criteria"):
            raise ValueError("该 Sprint 尚未定义验收契约条款，请先编辑并签署契约。")
        criteria = _normalize_contract_criteria(contract["criteria"])
        if contract.get("status") != "agreed":
            contract = storage.save_sprint_contract(
                sprint_id=sprint_id,
                criteria=criteria,
                status="agreed",
                note="启动执行时自动签署生效",
            )
        contract_snap = _contract_snapshot(contract)

        cid = sprint.get("generator_conversation_id") or ""
        if cid and event_bus.get_run(cid) is not None:
            raise MissionStateConflictError("执行会话当前正有运行中的任务，请等待其结束后再启动本冲刺。")
        conv = storage.get_conversation(cid) if cid else None
        if not conv:
            rk = mission["generator_runtime_kind"]
            eid = mission["generator_engine_id"]
            conv = storage.create_conversation(
                project_id=mission["project_id"],
                title=f"冲刺 S{sprint['sprint_number']} · {sprint['title']}",
                workspace_mode="focused",
                workflow_mode="auto_pilot",
                execution_style="task",
                topology="single",
                metadata={
                    "mission_id": mission["id"],
                    "sprint_id": sprint_id,
                    "runtime_kind": rk,
                    "cli_agent_id": eid if rk == "cli" else "",
                    "model_profile_id": eid if rk == "native" and eid != "primary" else "",
                },
            )
            cid = conv["id"]

        existing_attempts = sprint.get("attempts") or []
        max_att_num = max([int(a.get("attempt_number") or 0) for a in existing_attempts] + [int(sprint["attempt_count"] or 0)])
        next_attempt = max_att_num + 1
        baseline = _snapshot_workspace_files(conv["cwd"])

        attempt = storage.create_sprint_attempt(
            project_id=mission["project_id"],
            mission_id=mission["id"],
            sprint_id=sprint_id,
            attempt_number=next_attempt,
            contract_snapshot=contract_snap,
            conversation_id=cid,
            workspace_baseline=baseline,
            extra_instruction=extra_instruction,
            status="launching",
        )
        storage.update_mission_sprint(
            sprint_id,
            generator_conversation_id=cid,
            attempt_count=next_attempt,
            latest_attempt_id=attempt["id"],
            status="running",
        )
        if mission.get("status") == "completed":
            storage.update_mission(mission["id"], status="active")
        _LAUNCHING_SPRINTS.add(sprint_id)

    criteria_lines = "\n".join(
        f"- [{c.get('id', idx+1)}] **{c.get('label', '验收项')}**：{c.get('check', '')}（门槛：{c.get('threshold', '明确达标')}）"
        for idx, c in enumerate(contract_snap["criteria"])
    )
    prompt_parts = [
        f"【科研冲刺执行 · {mission['title']} / Sprint {sprint['sprint_number']} (第 {next_attempt} 轮尝试 · 契约 v{contract_snap['version']})】",
        f"总研究目标：{mission['objective'] or mission['title']}",
        f"本阶段目标：{sprint['title']} — {sprint['description']}",
        "\n### 已签署验收契约（后续将由独立盲审 Evaluator 逐条核验）\n" + criteria_lines,
    ]
    prev_eval = sprint.get("latest_evaluation")
    if prev_eval and not prev_eval.get("overall_passed"):
        failed_items = [
            f"- {g.get('label')}: {g.get('critique') or '未达标'}"
            for g in (prev_eval.get("grades") or [])
            if not g.get("passed")
        ]
        prompt_parts.append(
            "\n### 上一轮独立验收未通过反馈（请逐条定向修复）\n"
            + (prev_eval.get("feedback_summary") or "")
            + ("\n" + "\n".join(failed_items) if failed_items else "")
        )
    if extra_instruction.strip():
        prompt_parts.append(f"\n### 研究者补充要求\n{extra_instruction.strip()}")

    rk = mission["generator_runtime_kind"]
    eid = mission["generator_engine_id"]
    mode_params: dict[str, Any] = {"permission_mode": permission_mode}
    if rk == "cli" and eid:
        mode_params.update({"runtime_kind": "cli", "cli_agent_id": eid, "cli_permission": permission_mode})
    elif eid and eid != "primary":
        mode_params["model_profile_id"] = eid

    try:
        run_res = await execute_conversation_turn(
            conversation_id=cid,
            user_text="\n".join(prompt_parts),
            mode_params=mode_params,
        )
    except Exception as exc:
        now = time.time()
        err_msg = str(exc).strip() or type(exc).__name__
        storage.update_sprint_attempt(
            attempt["id"],
            status="launch_failed",
            error_detail=f"启动执行器失败：{err_msg}"[:600],
            finished_at=now,
        )
        storage.update_mission_sprint(sprint_id, status="failed")
        if isinstance(exc, ValueError):
            raise
        raise MissionLaunchError(f"启动冲刺执行器失败：{err_msg}") from exc
    finally:
        with _SPRINT_RUN_LOCK:
            _LAUNCHING_SPRINTS.discard(sprint_id)

    run_id = str((run_res or {}).get("run_id") or "").strip()
    user_msg_id = str(((run_res or {}).get("user_message") or {}).get("id") or "").strip()
    asst_msg_id = str(((run_res or {}).get("assistant_message") or {}).get("id") or "").strip()
    storage.update_sprint_attempt(
        attempt["id"],
        run_id=run_id,
        user_message_id=user_msg_id,
        assistant_message_id=asst_msg_id,
        status="running",
    )
    synced_after = get_mission_synced(mission["id"])
    synced_sprint = next((x for x in synced_after["sprints"] if x["id"] == sprint_id), None)
    synced_attempt = synced_sprint.get("latest_attempt") if synced_sprint else storage.get_sprint_attempt(attempt["id"])
    return {
        "mission": synced_after,
        "sprint_id": sprint_id,
        "attempt": synced_attempt,
        "conversation_id": cid,
        "run_id": run_id or None,
    }


def _deterministic_grade_contract(
    *,
    criteria: list[dict[str, Any]],
    output_text: str,
    workspace_files: list[str],
) -> tuple[list[dict[str, Any]], float, bool, str]:
    """Zero-key deterministic scientific grader checking real evidence, numbers, citations, files, and limitations."""
    txt = (output_text or "").strip()
    low = txt.lower()
    has_numbers = len(re.findall(r"\b\d+(?:\.\d+)?\b", txt)) >= 3
    has_stats = bool(re.search(r"(?:p\s*[<=>]\s*0?\.\d+|±|ci|置信区间|标准差|std|rmse|mae|f1|accuracy|auc|r2|r²)", low))
    has_citations = bool(re.search(r"(?:10\.\d{4,9}/|arxiv[:.\s]?\d{4}\.\d{4,5}|doi|\[\d+\])", low))
    has_limits = bool(re.search(r"(?:局限|不足|边界|风险|失败|limitation|caveat|failure|future work)", low))
    has_files = len(workspace_files) > 0

    grades: list[dict[str, Any]] = []
    required_all_passed = True
    for idx, c in enumerate(criteria):
        cid = str(c.get("id") or f"c{idx+1}")
        label = str(c.get("label") or f"条款 {idx+1}")
        chk = f"{label} {c.get('check', '')} {c.get('threshold', '')}".lower()
        required = bool(c.get("required", True))

        score = 4.0 if len(txt) >= 120 else (2.0 if txt else 0.0)
        ev_bits: list[str] = []
        crit_bits: list[str] = []

        if len(txt) < 60:
            crit_bits.append("尚未生成足够详实的冲刺产出文本。")
        else:
            ev_bits.append(f"产出正文 {len(txt)} 字符")

        if any(k in chk for k in ("文献", "doi", "arxiv", "引用", "citation", "paper")):
            if has_citations:
                score += 4.5
                ev_bits.append("检测到可追溯文献/DOI/arXiv 标识")
            else:
                crit_bits.append("缺少可核验的 DOI / arXiv / 编号文献溯源。")
        elif any(k in chk for k in ("脚本", "文件", "csv", "落盘", "代码", "复现", "图表", "latex")):
            if has_files:
                score += 4.5
                ev_bits.append(f"工作区已生成 {len(workspace_files)} 个产物文件 ({', '.join(workspace_files[:3])})")
            else:
                crit_bits.append("工作区尚未检测到脚本/数据/图表落盘文件。")
        elif any(k in chk for k in ("统计", "p 值", "显著", "定量", "指标", "数值", "消融", "对比", "基线")):
            if has_stats or has_numbers:
                score += 4.5 if has_stats else 3.2
                ev_bits.append("包含定量实验指标或统计显著性表达")
            else:
                crit_bits.append("缺少定量对比指标或统计检验数值。")
        elif any(k in chk for k in ("局限", "负结果", "风险", "边界", "失败", "limitation")):
            if has_limits:
                score += 4.5
                ev_bits.append("明确披露了边界条件、局限性或潜在风险")
            else:
                crit_bits.append("未明确披露方法局限性或失败边界。")
        else:
            if has_numbers or has_files or has_citations:
                score += 4.0
                ev_bits.append("具备可核验数据/文件/文献支撑")
            elif len(txt) >= 200:
                score += 3.0
                ev_bits.append("论述较完整，建议补充量化证据")

        score = round(min(10.0, score), 1)
        passed = score >= 7.0
        if required and not passed:
            required_all_passed = False
        grades.append(
            {
                "criterion_id": cid,
                "label": label,
                "score": score,
                "passed": passed,
                "required": required,
                "evidence": "；".join(ev_bits) if ev_bits else "无明显证据",
                "critique": "；".join(crit_bits) if crit_bits else "已满足本项验收要求。",
            }
        )

    avg = round(sum(g["score"] for g in grades) / len(grades), 2) if grades else 0.0
    overall_passed = bool(grades) and required_all_passed and avg >= 7.0
    if overall_passed:
        summary = f"独立确定性核验通过（均分 {avg}/10），各项必选契约条款均有可核验产出支撑。"
    else:
        failed_labels = [g["label"] for g in grades if not g["passed"]]
        summary = f"独立验收未通过（均分 {avg}/10），以下条款需补充证据后返工：{'、'.join(failed_labels)}。"
    return grades, avg, overall_passed, summary


async def evaluate_sprint_independent(
    sprint_id: str,
    *,
    evaluator_model_id: str = "",
    manual_note: str = "",
    force_verdict: str = "",
    mode: str = "",
    expected_contract_id: str = "",
    expected_contract_revision: int | None = None,
    expected_attempt_id: str = "",
) -> dict[str, Any]:
    """Run an independent --isolated blind Evaluator, offline precheck, or manual verdict strictly bound to one attempt."""
    raw_sprint = storage.get_mission_sprint(sprint_id)
    if not raw_sprint:
        raise LookupError("找不到该冲刺阶段（Sprint）。")
    mission = storage.get_mission(raw_sprint["mission_id"])
    if not mission:
        raise LookupError("找不到所属科研冲刺（Mission）。")

    if force_verdict not in {"", "pass", "rework"}:
        raise ValueError("不支持的裁定类型，仅支持 pass 或 rework。")
    if mode not in {"", "auto", "offline_precheck"}:
        raise ValueError("不支持的复核模式，仅支持 auto 或 offline_precheck。")

    synced_m = _sync_mission_runtime(mission)
    sprint = next((x for x in synced_m["sprints"] if x["id"] == sprint_id), None)
    if not sprint:
        raise LookupError("找不到该冲刺阶段（Sprint）。")

    _assert_sprint_not_running(sprint)

    contract = sprint.get("active_contract")
    if not contract or not contract.get("criteria"):
        raise ValueError("该 Sprint 缺少验收契约条款，无法执行验收。")
    criteria = _normalize_contract_criteria(contract["criteria"])
    contract_snap = _contract_snapshot(contract)

    latest_att = sprint.get("latest_attempt")
    latest_att_id = str(latest_att["id"]) if latest_att else ""

    if expected_contract_id and expected_contract_id != contract_snap["id"]:
        raise MissionStateConflictError("验收契约版本已更新，请刷新页面后按最新契约操作。")
    if expected_contract_revision is not None and int(expected_contract_revision) != int(contract_snap["revision"]):
        raise MissionStateConflictError("验收契约已被修改或重新签署，请刷新页面后再提交。")
    if expected_attempt_id and expected_attempt_id != latest_att_id:
        raise MissionStateConflictError("冲刺已产生新的执行尝试，请刷新页面后再对最新尝试复核。")

    # 1. Explicit researcher manual verdict ("pass" or "rework")
    if force_verdict in {"pass", "rework"}:
        passed = force_verdict == "pass"
        bound_att = (
            latest_att
            if (latest_att and latest_att.get("status") == "completed" and _attempt_matches_contract(latest_att, contract))
            else None
        )
        bound_aid = str(bound_att["id"]) if bound_att else ""
        bound_att_num = int(bound_att["attempt_number"]) if bound_att else max(1, int(sprint["attempt_count"]) or 1)
        bound_cid = str(bound_att["conversation_id"]) if bound_att else str(sprint.get("generator_conversation_id") or "")
        bound_run_id = str(bound_att.get("run_id") or "") if bound_att else ""
        bound_msg_id = str(bound_att.get("assistant_message_id") or "") if bound_att else ""
        bound_artifacts = list(bound_att.get("artifacts") or []) if bound_att else []

        grades = [
            {
                "criterion_id": c["id"],
                "label": c["label"],
                "score": 9.0 if passed else 5.0,
                "passed": passed,
                "required": bool(c["required"]),
                "evidence": manual_note.strip() or ("研究者人工核验通过" if passed else "研究者人工要求返工"),
                "critique": "" if passed else (manual_note.strip() or "请按研究者反馈补充修订"),
            }
            for c in criteria
        ]
        try:
            ev = storage.commit_sprint_evaluation_atomic(
                sprint_id=sprint_id,
                mission_id=mission["id"],
                expected_contract_id=contract_snap["id"],
                expected_contract_version=contract_snap["version"],
                expected_contract_revision=contract_snap["revision"],
                expected_contract_hash=contract_snap["contract_hash"],
                expected_attempt_id=bound_aid,
                require_attempt_unchanged=bool(bound_aid),
                contract_snapshot=contract_snap,
                attempt_number=bound_att_num,
                generator_conversation_id=bound_cid,
                run_id=bound_run_id,
                assistant_message_id=bound_msg_id,
                artifacts=bound_artifacts,
                grades=grades,
                overall_score=9.0 if passed else 5.0,
                overall_passed=passed,
                can_promote=passed,
                next_sprint_status="passed" if passed else "needs_rework",
                feedback_summary=manual_note.strip() or ("研究者已人工裁定通过本冲刺。" if passed else "研究者打回返工。"),
                evaluator_mode="manual_verdict",
            )
        except storage.SprintCommitConflictError as exc:
            raise MissionStateConflictError(str(exc)) from exc

        if passed:
            _promote_passed_evaluation(mission, sprint, ev, attempt=bound_att)
            await _run_sprint_pass_hooks(mission, sprint, ev, attempt=bound_att)
        return {"evaluation": ev, "mission": get_mission_synced(mission["id"])}

    # 2. Automatic evaluation (blind LLM review or offline keyword precheck) requires signed contract
    if contract.get("status") != "agreed":
        raise ValueError("验收契约尚未签署生效（当前为草案/修订态），请先签署契约后再执行自动验收。")

    if sprint.get("legacy_unbound"):
        raise MissionStateConflictError(
            "该冲刺属于旧版未绑定单次执行的记录，系统不会猜测历史对话作为新证据；请重新运行一轮，或由研究者人工核验裁定。"
        )

    bound_att: dict[str, Any] | None = None
    output_text = ""
    workspace_files: list[str] = []
    if latest_att is not None:
        if latest_att["status"] != "completed":
            raise MissionStateConflictError(
                f"最近一次尝试未正常完成（状态：{latest_att['status']}），不可自动通过或自动盲审，请重新发起执行。"
            )
        if not _attempt_matches_contract(latest_att, contract):
            raise MissionStateConflictError(
                "验收契约已修改或重新签署，最近一次执行绑定于旧契约，请按当前契约重新运行后再自动复核。"
            )
        if mode != "offline_precheck" and sprint.get("status") == "passed" and sprint.get("passed_attempt_id") == latest_att["id"]:
            raise MissionStateConflictError("本次冲刺尝试已通过验收，无需重复提交自动验收。")

        bound_msg_id = str(latest_att.get("assistant_message_id") or "").strip()
        bound_msg = storage.get_message(bound_msg_id) if bound_msg_id else None
        if not bound_msg or bound_msg.get("conversation_id") != latest_att.get("conversation_id"):
            storage.update_sprint_attempt(
                latest_att["id"],
                status="missing_record",
                error_detail="复核前校验发现本次执行绑定的助手消息已缺失，不可自动通过，请重新执行。",
                finished_at=time.time(),
            )
            storage.update_mission_sprint(sprint_id, status="failed")
            raise MissionStateConflictError("本次执行绑定的助手消息已缺失，不可自动通过，请重新执行。")
        bound_att = latest_att
        output_text = str(bound_msg.get("content") or "").strip()
        workspace_files = list(latest_att.get("artifacts") or [])

    bound_aid = str(bound_att["id"]) if bound_att else ""
    attempt_num = int(bound_att["attempt_number"]) if bound_att else max(1, int(sprint["attempt_count"]) or 1)
    bound_cid = str(bound_att["conversation_id"]) if bound_att else ""
    bound_run_id = str(bound_att.get("run_id") or "") if bound_att else ""
    bound_msg_id = str(bound_att.get("assistant_message_id") or "") if bound_att else ""

    cfg = load_config()
    eval_eid = evaluator_model_id or mission.get("evaluator_engine_id") or "primary"
    pair = resolve_model_profile(cfg, eval_eid) if eval_eid and eval_eid != "primary" else None
    chat_cfg = pair[0] if pair else cfg.chat
    model_configured = bool(chat_cfg.api_key.strip() or is_local_url(chat_cfg.base_url))
    run_offline_precheck = (mode == "offline_precheck") or (not model_configured)

    grades: list[dict[str, Any]]
    avg_score: float
    overall_passed: bool
    feedback_summary: str
    eval_mode: str
    next_sprint_status: str

    if not run_offline_precheck:
        # 2A. Independent --isolated Blind LLM Evaluator (strictly bound to THIS attempt's message & artifacts)
        if not output_text.strip() and not workspace_files:
            reason = "尚未产生绑定于当前契约的执行正文或本轮产物文件，缺少可核验证据，无法通过独立盲审验收。"
            grades = _build_failed_contract_grades(criteria, reason)
            avg_score = 0.0
            overall_passed = False
            feedback_summary = reason
            eval_mode = f"llm_blind:{chat_cfg.model}"
            next_sprint_status = "needs_rework"
        else:
            sys_prompt = (
                "你是独立的科研冲刺盲审验收官（Independent Blind Evaluator，--isolated 模式）。\n"
                "你与执行者完全隔离，没有任何项目先验偏见。请严格对照「启动时签署的验收契约条款」，"
                "仅依据本次尝试提交的真实产出文本与本轮验证产物清单逐条客观打分（0-10 分，>=7.0 视为通过）。\n"
                "必须逐条覆盖契约中的每一项必选条款，不得遗漏、重复或新增未知 criterion_id，passed 与 overall_passed 必须为严格布尔值，每条通过项必须提供非空 evidence。\n"
                "严禁放水：若缺乏真实数据、引用或落盘证据必须判为不通过并给出具体返工指引。\n"
                "必须只输出合法 JSON 对象，格式：\n"
                '{"grades":[{"criterion_id":"c1","label":"...","score":8.5,"passed":true,"evidence":"...","critique":"..."}],'
                '"overall_passed":true,"feedback_summary":"一句话总结验收裁定与核心返工点"}'
            )
            user_payload = (
                f"【冲刺阶段】Sprint {sprint['sprint_number']} · {sprint['title']} (第 {attempt_num} 次尝试 · 契约 v{contract_snap['version']})\n"
                f"【已签署验收契约条款 JSON】\n{json.dumps(criteria, ensure_ascii=False)}\n\n"
                f"【本轮产生并核验的工作区产物】\n{json.dumps(workspace_files, ensure_ascii=False)}\n\n"
                f"【本轮执行产出正文】\n{output_text[:6000]}"
                + (f"\n\n【研究者补充审查关注点】{manual_note.strip()}" if manual_note.strip() else "")
            )
            try:
                resp = await complete_chat(
                    cfg=chat_cfg,
                    messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_payload}],
                    tools=None,
                    stream=False,
                    max_tokens=1800,
                )
            except PrivacyBlockedError:
                raise
            except Exception as exc:
                reason = f"独立盲审模型（{chat_cfg.model}）调用异常，已拒绝降级通过：{exc or type(exc).__name__}"
                grades = _build_failed_contract_grades(criteria, reason)
                avg_score = 0.0
                overall_passed = False
                feedback_summary = reason
                eval_mode = f"llm_blind_error:{chat_cfg.model}"
                next_sprint_status = "needs_rework"
            else:
                try:
                    grades, avg_score, overall_passed, feedback_summary = _validate_llm_blind_response(
                        resp.text or "",
                        criteria,
                        model_name=chat_cfg.model,
                    )
                    eval_mode = f"llm_blind:{chat_cfg.model}"
                    next_sprint_status = "passed" if overall_passed else "needs_rework"
                except _InvalidModelEvaluationError as exc:
                    reason = f"独立盲审模型（{chat_cfg.model}）输出校验未通过，已拒绝降级通过：{exc}"
                    grades = _build_failed_contract_grades(criteria, reason)
                    avg_score = 0.0
                    overall_passed = False
                    feedback_summary = reason
                    eval_mode = f"llm_blind_error:{chat_cfg.model}"
                    next_sprint_status = "needs_rework"
    else:
        # 2B. Offline keyword precheck: advisory only, NEVER writes verified_finding, triggers hooks, or passes sprint!
        grades, avg_score, precheck_met, _ = _deterministic_grade_contract(
            criteria=criteria, output_text=output_text, workspace_files=workspace_files
        )
        eval_mode = "offline_precheck"
        overall_passed = False
        if precheck_met:
            feedback_summary = (
                f"离线关键词预检达标（参考均分 {avg_score}/10），仅作形式与证据预检，不会自动通过或写入已验证结论；"
                "请使用独立盲审模型自动验收，或由研究者人工裁定。"
            )
            next_sprint_status = "evaluating"
        else:
            failed_labels = [g["label"] for g in grades if not g["passed"]]
            feedback_summary = (
                f"离线关键词预检未达标（参考均分 {avg_score}/10），以下条款缺少明显证据：{'、'.join(failed_labels)}。"
            )
            next_sprint_status = "needs_rework"

    can_promote = _can_promote_evaluation({"overall_passed": overall_passed, "evaluator_mode": eval_mode})
    if next_sprint_status == "passed" and not can_promote:
        next_sprint_status = "evaluating"

    try:
        ev = storage.commit_sprint_evaluation_atomic(
            sprint_id=sprint_id,
            mission_id=mission["id"],
            expected_contract_id=contract_snap["id"],
            expected_contract_version=contract_snap["version"],
            expected_contract_revision=contract_snap["revision"],
            expected_contract_hash=contract_snap["contract_hash"],
            expected_attempt_id=bound_aid,
            require_attempt_unchanged=True,
            contract_snapshot=contract_snap,
            attempt_number=attempt_num,
            generator_conversation_id=bound_cid,
            run_id=bound_run_id,
            assistant_message_id=bound_msg_id,
            artifacts=workspace_files,
            grades=grades,
            overall_score=avg_score,
            overall_passed=overall_passed,
            can_promote=can_promote,
            next_sprint_status=next_sprint_status,
            feedback_summary=feedback_summary,
            evaluator_mode=eval_mode,
        )
    except storage.SprintCommitConflictError as exc:
        raise MissionStateConflictError(str(exc)) from exc

    if can_promote:
        _promote_passed_evaluation(mission, sprint, ev, attempt=bound_att)
        await _run_sprint_pass_hooks(mission, sprint, ev, attempt=bound_att)
    return {"evaluation": ev, "mission": get_mission_synced(mission["id"])}


def _can_promote_evaluation(ev: dict[str, Any]) -> bool:
    mode = str(ev.get("evaluator_mode") or "")
    if not ev.get("overall_passed"):
        return False
    if mode in {"offline_precheck", "deterministic_audit"} or mode.startswith("llm_blind_error:"):
        return False
    return mode.startswith("llm_blind:") or mode == "manual_verdict"


async def _run_sprint_pass_hooks(
    mission: dict[str, Any],
    sprint: dict[str, Any],
    ev: dict[str, Any],
    *,
    attempt: dict[str, Any] | None = None,
) -> None:
    try:
        await infra.run_lifecycle_hooks(
            "post_sprint_pass",
            payload={
                "event": "post_sprint_pass",
                "project_id": mission["project_id"],
                "mission_id": mission["id"],
                "sprint_id": sprint["id"],
                "attempt_id": attempt["id"] if attempt else ev.get("attempt_id", ""),
                "attempt_number": ev.get("attempt_number", 1),
                "evaluation_id": ev.get("id", ""),
                "contract_id": ev.get("contract_id", ""),
                "contract_version": ev.get("contract_version", 1),
                "score": ev["overall_score"],
                "evaluator_mode": ev["evaluator_mode"],
            },
            match_target=sprint["title"],
        )
    except Exception:
        pass


def _promote_passed_evaluation(
    mission: dict[str, Any],
    sprint: dict[str, Any],
    ev: dict[str, Any],
    *,
    attempt: dict[str, Any] | None = None,
) -> None:
    """Promote verified blind LLM review or explicit manual verdict into Project Knowledge Metabolism with attempt provenance."""
    if not _can_promote_evaluation(ev):
        return
    try:
        mode = str(ev.get("evaluator_mode") or "")
        is_manual = mode == "manual_verdict"
        source_tag = "manual_verdict" if is_manual else "llm_blind"
        vsrc = "mission_manual_verdict" if is_manual else "mission_llm_blind"
        reviewer = "researcher" if is_manual else mode
        att_num = int(ev.get("attempt_number") or 1)
        att_id = (attempt["id"] if attempt else ev.get("attempt_id") or "").strip()
        ctr_ver = int(ev.get("contract_version") or 1)
        source_label = (
            f"Mission {mission['title']} · 第 {att_num} 次尝试 (人工裁定)"
            if is_manual
            else f"Mission {mission['title']} · 第 {att_num} 次尝试 (独立模型盲审)"
        )
        artifacts = list(ev.get("artifacts") or [])
        provenance_bits = [f"尝试 #{att_num} ({att_id or 'legacy'}) · 契约 v{ctr_ver}"]
        if ev.get("run_id"):
            provenance_bits.append(f"运行 {ev['run_id']}")
        if artifacts:
            provenance_bits.append("产物：" + ", ".join(artifacts[:6]))
        grade_lines = [
            f"- {g['label']} ({g['score']}/10): {g.get('evidence', '')}" for g in (ev.get("grades") or [])
        ]
        evidence_text = ("溯源：" + " | ".join(provenance_bits) + "\n" + "\n".join(grade_lines))[:1400]
        source_cid = str(ev.get("generator_conversation_id") or sprint.get("generator_conversation_id") or "")
        fp = f"mission_sprint_pass:{sprint['id']}"
        tags = ["mission_passed", source_tag, f"sprint_{sprint['sprint_number']}", f"attempt_{att_num}"]
        if att_id:
            tags.append(f"attempt_id:{att_id}")
        storage.upsert_knowledge_card(
            project_id=mission["project_id"],
            card_type="verified_finding",
            title=f"冲刺验收通过：{mission['title']} · S{sprint['sprint_number']} {sprint['title']}"[:200],
            summary=ev["feedback_summary"][:1200],
            evidence=evidence_text,
            source_type="conversation" if source_cid else "mission",
            source_id=source_cid or mission["id"],
            source_label=source_label,
            confidence=min(0.98, max(0.75, ev["overall_score"] / 10.0)),
            status="active",
            tags=tags,
            fingerprint=fp,
            verification_source=vsrc,
            review_state="confirmed",
            reviewed_by=reviewer,
            reviewed_at=time.time(),
            review_note=ev["feedback_summary"][:600],
        )
        project_hub.sync_project_knowledge_ledger(mission["project_id"])
    except Exception:
        pass


def _extract_json_object(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    m = re.search(r"\{.*\}", cleaned, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None
