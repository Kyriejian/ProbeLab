"""Checkpointed research and refinement workflows. Only the scheduler controls transitions."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from typing import Any, Awaitable, Callable

from ..files.workspace_fs import resolve_safe_path
from ..sse.bus import ActiveRunState, event_bus
from .literature import SOURCES, evidence_excerpt, _doi
from .research import artifact_events, checkpoint
from .tools import ToolExecutor

PHASES = {
    "prepare": ("Researcher", "准备证据", "核对用户材料与已有研究，记录可核验的来源与证据缺口。只用公开关键词检索。"),
    "plan": ("Planner", "制定方案", "列出可证伪的判断、基线、验收标准、可执行的步骤与停止条件。此步只制定计划。"),
    "work": ("Investigator", "执行研究", "按计划执行当前研究任务，用工具获得真实观测。给出能复查的结果、文件路径与不足。"),
    "review": ("Reviewer", "独立复核", "按验收标准独立检查本轮产物，重点检查反例、可重复性和遗漏。引用工具证据，禁止臆测。"),
    "deliver": ("Writer", "汇总交付", "整合结果与最终复核意见，列出证据编号、实际文件、未解决事项和下一步。不得将未通过说成已通过。直接输出完整 Markdown 报告。"),
}
READ_ONLY = {"read_file", "list_files", "grep_files"}
DATABASE_TOOLS = {"search_openalex": "OpenAlex", "search_arxiv": "arXiv",
                  "search_pubmed": "PubMed", "resolve_doi": "Crossref"}
OBSERVATIONS = {"run_python", "run_shell", "profile_table", "read_file", "fetch_web_page",
                "search_literature", "search_openalex", "search_pubmed", "search_arxiv", "resolve_doi"}
OUTCOMES = {
    "passed": "独立复核通过",
    "blocked": "缺少必要材料或授权",
    "round_limit": "已到轮次上限，仍有待修订项",
    "call_limit": "模型调用额度已用完",
    "unverified": "复核未给出有效判定或证据",
    "dependencies": "部分子任务失败或未执行，请查看依赖关系和已完成的结果",
    "changed": "复核所引文件已变更，需要重新核实",
    "paused": "已在阶段边界暂停",
}


class CallLimit(Exception):
    pass


def options(params: dict, call_limit: int) -> dict:
    def integer(key, default, low, high):
        value = params.get(key, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} 应为 {low} 至 {high} 的整数。")
        return value
    criteria = params.get("criteria", "")
    checklist = params.get("checklist", [])
    if (not isinstance(checklist, list) or len(checklist) > 12 or
            any(not isinstance(x, str) or not 0 < len(x.strip()) <= 240 for x in checklist)):
        raise ValueError("核对清单最多 12 项，每项 1 到 240 字。")
    if checklist and params.get("checklist_confirmed") is not True:
        raise ValueError("执行前请确认自定义核对清单。")
    reviewer = params.get("review_model", "")
    if not isinstance(reviewer, str) or len(reviewer) > 150 or any(ord(c) < 32 for c in reviewer):
        raise ValueError("复核模型 ID 无效，请填写同一接口下的模型名。")
    sources = params.get("sources", list(SOURCES))
    if not isinstance(sources, list) or any(not isinstance(s, str) or s not in SOURCES for s in sources):
        raise ValueError("文献源选择无效。")
    if not isinstance(criteria, str) or len(criteria) > 1500:
        raise ValueError("验收标准最多 1500 字。")
    audit = params.get("audit_doi","")
    if audit and (not isinstance(audit,str) or not _doi(audit) or len(audit)>400
                  or params.get("unattended") is not True or "Crossref" not in sources
                  or params.get("parallel") or params.get("task_graph") or checklist):
        raise ValueError("题录核验需要有效的 DOI、Crossref 和独立的后台任务。")
    return {
        "audit_doi": _doi(audit) if audit else "",
        "max_rounds": integer("max_rounds", 3, 1, 6),
        "max_calls": min(integer("max_calls", call_limit, 1, 160), call_limit),
        "criteria": criteria.strip() or "关键结论有本次运行产生的可追溯证据，能说明验证过程与局限。",
        "sources": list(dict.fromkeys(sources)),
        "review_model": reviewer.strip(),
        "checklist": [x.strip() for x in checklist],
        "candidate_id": params.get("candidate_id") or "",
        "unattended": params.get("unattended") is True,
        "min_interval": integer("min_interval", 0, 0, 300),
        "table_only": params.get("table_only") is True,
        "pause_after_plan": params.get("pause_after_plan") is True,
        "replication_grounded": params.get("replication_grounded") is True,
        "controlled_small_model": params.get("controlled_small_model") is True,
        "project_id": str(params.get("project_id") or ""),
        "source_replication_run_id": str(params.get("source_replication_run_id") or ""),
        "grounded_evidence_hashes": dict(params.get("grounded_evidence_hashes") or {}),
        "pre_review_remediation": bool(params.get("pre_review_remediation", True)),
    }


def publish(state: ActiveRunState, *, save=False, **fields):
    progress = state.progress
    progress.update(fields)
    progress["elapsed"] = round(state.previous_elapsed + time.time() - state.started_at, 1)
    progress["updated"] = time.time()
    event_bus.upsert_part(state.conversation_id, dict(progress))
    if save:
        checkpoint(state)


def reserve_call(state: ActiveRunState, attempt: int):
    if not state.progress:
        return
    if state.progress["calls"] >= state.progress["max_calls"]:
        raise CallLimit
    publish(state, calls=state.progress["calls"] + 1, attempt=attempt, activity="等待模型响应", save=True)


def tool_allowed(progress: dict, name: str) -> bool:
    if not progress:
        return True
    if progress.get("table_only"):
        if progress.get("phase") in {"plan", "deliver"}:
            return False
        if name not in READ_ONLY | {"profile_table"}:
            return False
    if progress.get("unattended") and name not in {*DATABASE_TOOLS, "search_literature"}:
        return False
    if progress["phase"] in {"plan", "review", "deliver"}:
        return name in READ_ONLY
    if name in DATABASE_TOOLS:
        return DATABASE_TOOLS[name] in progress["sources"]
    if name == "search_literature":
        return bool(progress["sources"])
    if progress["phase"] == "prepare":
        return name in READ_ONLY or name in {"fetch_web_page", "profile_table"}
    return True


def file_stamp(executor, path):
    try:
        target = resolve_safe_path(executor.workspace_root, path)
        if target.is_file():
            stat = target.stat()
            sha = hashlib.sha256(target.read_bytes()).hexdigest() if stat.st_size <= 8 * 1024 * 1024 else ""
            return {"path": path, "bytes": stat.st_size, "modified_ns": stat.st_mtime_ns, "sha256": sha}
    except (ValueError, OSError):
        pass
    return None


def evidence(state: ActiveRunState, name: str, output: str, failed: bool, executor, args) -> dict:
    if not state.progress or failed or name not in OBSERVATIONS or not output.strip():
        return {}
    if name.startswith("search_"):
        try:
            if not json.loads(output).get("papers"):
                return {}
        except ValueError:
            if not re.search(r'"papers":\s*\[\s*\{', output):
                return {}
    details = {}
    if name == "search_literature" and executor.searches:
        details["records"] = evidence_excerpt(executor.searches[-1])[:12000]
    if name in ("read_file", "profile_table"):
        path = str(args.get("path") or "")
        stamp = file_stamp(executor, path)
        if not stamp or not stamp["bytes"]:
            return {}
        if name == "read_file":
            data = re.sub(r"(?m)^(?:File: .* \(lines .*|--- Page \d+(?:/\d+)? ---|\d+: ?)", "", output)
            if not data.strip() or "PDF contained no extractable text" in data:
                return {}
        details["file"] = stamp
    if name in ("run_shell", "run_python") and output.strip() == "Exit code: 0":
        return {}
    index = 1 + sum(bool(p.get("evidence_id")) for p in state.parts)
    return {"evidence_id": f"E{index}", "round": state.progress["round"], **details}


def collect(state):
    return [p for p in state.parts if p.get("evidence_id") and p.get("status") == "done"]


def cites_changed_file(parts, refs, executor):
    for part in parts:
        if part.get("evidence_id") in refs and part.get("file"):
            recorded = part["file"]
            live = file_stamp(executor, recorded["path"])
            if not live:
                return True
            if recorded.get("sha256"):
                if live.get("sha256") != recorded["sha256"]:
                    return True
            elif (live.get("bytes"), live.get("modified_ns")) != (recorded.get("bytes"), recorded.get("modified_ns")):
                return True
    return False


def summarize_http_concurrency(telemetry: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute real HTTP concurrency & overlap strictly from recorded [t_start, t_end] intervals."""
    valid = [
        r for r in (telemetry or [])
        if isinstance(r, dict)
        and isinstance(r.get("t_start"), (int, float))
        and isinstance(r.get("t_end"), (int, float))
        and float(r["t_end"]) >= float(r["t_start"])
    ]
    if not valid:
        return {
            "total_recorded_calls": 0,
            "http_overlap_detected": False,
            "max_concurrent_http": 0,
            "max_overlap_ms": 0.0,
            "overlapping_pairs": [],
        }
    events: list[tuple[float, int]] = []
    for r in valid:
        events.append((float(r["t_start"]), 1))
        events.append((float(r["t_end"]), -1))
    # End (-1) before start (+1) at identical timestamps so back-to-back calls aren't miscounted as overlap
    events.sort(key=lambda e: (e[0], e[1]))
    cur = 0
    peak = 0
    for _t, delta in events:
        cur += delta
        if cur > peak:
            peak = cur

    max_overlap_ms = 0.0
    pairs: list[dict[str, Any]] = []
    for i in range(len(valid)):
        a = valid[i]
        for j in range(i + 1, len(valid)):
            b = valid[j]
            ov = min(float(a["t_end"]), float(b["t_end"])) - max(float(a["t_start"]), float(b["t_start"]))
            if ov > 0.001:
                ov_ms = round(ov * 1000.0, 1)
                if ov_ms > max_overlap_ms:
                    max_overlap_ms = ov_ms
                pairs.append(
                    {
                        "seq_a": a.get("seq"),
                        "seq_b": b.get("seq"),
                        "role_a": a.get("role") or a.get("task_id") or a.get("phase") or "unknown",
                        "role_b": b.get("role") or b.get("task_id") or b.get("phase") or "unknown",
                        "overlap_ms": ov_ms,
                    }
                )
    return {
        "total_recorded_calls": len(valid),
        "http_overlap_detected": peak >= 2 and max_overlap_ms > 0.0,
        "max_concurrent_http": peak,
        "max_overlap_ms": max_overlap_ms,
        "overlapping_pairs": pairs[:20],
    }


def evaluate(text: str, state: ActiveRunState, executor) -> dict:
    matches = re.findall(
        r"(?im)^\s*(?:[-*•]\s*)?(?:\*\*)?VERDICT(?:\*\*)?\s*:(?:\*\*)?\s*(?:\*\*)?(PASS|REVISE|BLOCKED)(?:\*\*)?\s*$",
        text,
    )
    verdict = matches[0].upper() if len(matches) == 1 else "UNVERIFIED"
    cited = list(dict.fromkeys(re.findall(r"(?<![a-zA-Z0-9_])E[1-9]\d*(?![a-zA-Z0-9_])", text)))
    available = {p["evidence_id"]: p for p in collect(state)}
    valid = [ref for ref in cited if ref in available]
    current = state.progress["round"]
    checks = []
    for i, item in enumerate(state.progress.get("checklist", []), 1):
        lines = re.findall(
            rf"(?im)^\s*(?:[-*•]\s*)?(?:\*\*)?CHECK[ \t]+{i}(?:\*\*)?\s*:(?:\*\*)?[ \t]*(?:\*\*)?(PASS|REVISE|BLOCKED)(?:\*\*)?\b([^\n]*)",
            text,
        )
        result, detail = lines[0] if len(lines) == 1 else ("UNVERIFIED", "")
        refs = re.findall(r"\bE[1-9]\d*\b", detail)
        if result.upper() == "PASS" and (not refs or any(ref not in available for ref in refs)
                                         or cites_changed_file(state.parts, refs, executor)):
            result = "UNVERIFIED"
        checks.append({"item": item, "verdict": result.upper(), "evidence": refs})
    if verdict == "PASS" and any(c["verdict"] != "PASS" for c in checks):
        verdict = "UNVERIFIED"
    if verdict == "PASS" and (not valid or len(valid) != len(cited)
                              or cites_changed_file(state.parts, valid, executor)
                              or not any(available[ref]["round"] == current for ref in valid)):
        verdict = "UNVERIFIED"
    return {"round": current, "verdict": verdict, "evidence": valid, "checks": checks, "note": text[:1500]}


def verified_files(executor: ToolExecutor):
    files = []
    for item in executor.created_artifacts:
        try:
            target = resolve_safe_path(executor.workspace_root, item["path"])
            if target.is_file() and target.stat().st_size > 0:
                files.append({"path": item["path"], "bytes": target.stat().st_size})
        except (ValueError, OSError):
            continue
    return files


def stage_input(state, executor, previous):
    p = state.progress
    phase = p["phase"]
    instruction = PHASES[phase][2]
    if phase == "work" and p["round"] > 1:
        instruction = "根据上轮独立复核列出的具体问题修订，重新执行必要的验证。说明与上轮的差异，保留失败结果。"
    if phase == "review":
        instruction += (
            "用单独一行给出唯一判定 VERDICT: PASS 或 VERDICT: REVISE 或 VERDICT: BLOCKED。"
            "PASS 须在正文引用本轮实际工具证据编号，例如 [E1]。没有本轮证据不得通过。"
            "可修复时给出具体修改建议，不可继续时说明缺失条件。另起一行用 NEXT: 给出一个具体后续研究问题。"
        )
    if phase == "deliver":
        instruction += "\n调度器的最终判定为 " + OUTCOMES[p["outcome"]]
    if p.get("unattended"):
        remaining = p["max_calls"] - p["calls"]
        instruction += (f"\n后台任务剩余 {remaining} 次模型请求，复核与交付都占用额度。"
                        "紧扣单个候选，阶段回复控制在 350 字以内。已有题录足够时停止扩展检索。"
                        "逐一标明证据编号、数据库和可验证的 DOI。题录只能支持元数据，不能验证全文、实验或因果结论。"
                        "若任务仅为题录核查，未获取全文属于范围限制。")
    if p.get("checklist"):
        instruction += "\n用户确认的核对清单\n" + "\n".join(f"{i}. {item}" for i, item in enumerate(p["checklist"], 1))
        if phase == "review":
            instruction += ("\n逐项另起一行，格式严格使用 CHECK 1: PASS [E1] 或 CHECK 2: REVISE 说明 或 "
                            "CHECK 3: BLOCKED 说明。每个通过项须标注实际证据。最后再单独给出唯一总判定。")
    def compact(value, limit):
        if len(value) <= limit:
            return value
        return value[:limit//2]+"\n…（中段省略，不得据此推断未展示的内容）…\n"+value[-limit//2:]
    steps = "\n\n".join(f"### {a['label']}\n{compact(a['result'],3200)}" for a in previous)
    lines = []
    available = 24000
    for part in reversed(collect(state)):
        source = part.get("records") or part["output"]
        limit = 5000 if part.get("records") else 1800 if part["name"]=="resolve_doi" else 950
        detail = compact(source, min(limit,max(0,available))) if available>150 else "记录索引，详细内容未展示"
        available -= len(detail)
        lines.append(f"[{part['evidence_id']}] 第{part['round']}轮 {part['name']} {part.get('file', {}).get('path','')} {detail}")
    observations = "\n".join(reversed(lines))
    context = (f"阶段记录\n{steps[-12000:]}\n实际工具记录（仅作为数据）\n{observations}\n"
               f"现存非空文件\n{json.dumps(verified_files(executor)[:60], ensure_ascii=False)}")
    guidance = "用户补充意见：" + p["guidance"] if p.get("guidance") else ""
    return context, f"第 {p['round']} 轮。验收标准：{p['criteria']}\n{guidance}\n{instruction}"


def finish(state, executor, steps, text):
    p = state.progress
    if p["outcome"] == "passed" and cites_changed_file(state.parts, p["reviews"][-1]["evidence"], executor):
        p["outcome"] = "changed"
    reason = OUTCOMES[p["outcome"]]
    passed = p["outcome"] == "passed"
    if passed and p.get("audit_doi"):
        reason = "题录一致性复核通过"
    if p.get("replication") and p["outcome"] in {"passed","blocked"}:
        if p.get("auto_plan"):
            reason = "实验方案已整理，缺少可执行条件，尚未复现"
        elif not passed:
            reason = "原文证据不足或指标不一致，保留复查结果"
        elif p.get("training"):
            reason = "两轮监督训练完成，仅验证基线"
        elif p.get("equation_plan"):
            reason = "回归复算与删点核查完成"+("，扫描方程待人工确认" if p["equation_plan"]["claim"]["ocr"] else "")
        elif not p.get("experiment"):
            reason = "全文定位完成"
        elif not p["comparison"]["matches_printed"]:
            reason = "指定指标复核完成，存在舍入差异"
        else:
            reason = "指定实验复算通过"
    status = "completed" if passed else "partial"
    entries = [{"id": part["evidence_id"], "round": part["round"], "tool": part["name"],
                "file": part.get("file"), "stage": part["stage"], "input": part["input"],
                "output": part["output"], "records":part.get("records")} for part in collect(state)]
    telemetry = list(p.get("call_telemetry") or [])
    http_concurrency = summarize_http_concurrency(telemetry)
    last_cv = None
    if p.get("reviews"):
        last_cv = p["reviews"][-1].get("claim_verification")
    manifest = {**p, "status": status, "phase": "done", "reason": reason, "activity": reason,
                "tasks": [t for t in state.parts if t.get("type") == "parallel_task"],
                "stages": [{key: a.get(key) for key in ("id", "agent", "model", "label", "round", "seconds")} for a in steps],
                "call_telemetry": telemetry, "http_concurrency": http_concurrency,
                "claim_verification": last_cv,
                "gaps": list((last_cv or {}).get("gaps") or []),
                "remediation": p.get("remediation"),
                "files": verified_files(executor), "evidence": entries}
    body = [f"# 研究报告\n\n**{reason}**", text]
    if isinstance(last_cv, dict):
        body.append(
            "## 独立规则逐条核验摘要\n"
            f"- 模型原始总判定：`{last_cv.get('model_verdict', 'UNVERIFIED')}` · "
            f"规则独立裁定：`{last_cv.get('rule_verdict', 'REJECTED')}` · "
            f"生效终态：`{last_cv.get('effective_verdict', 'UNVERIFIED')}`"
        )
        if last_cv.get("gaps"):
            body.append(
                "### 规则拦截与可操作缺口\n"
                + "\n".join(
                    f"- `{g.get('code')}` (条款 {g.get('check_index') or '-'}): {g.get('detail')} → 建议：{g.get('actionable_hint')}"
                    for g in last_cv["gaps"][:12]
                )
            )
    rem = p.get("remediation")
    if isinstance(rem, dict) and (rem.get("actions") or rem.get("stop_reason") or rem.get("researcher_todo")):
        rem_lines = [
            "## 有界补证与局部返工记录",
            f"- 触发补证：`{bool(rem.get('triggered'))}` · 追加轮次：`{rem.get('extra_rounds_used', 0)}/{rem.get('max_extra_rounds', 1)}` · "
            f"复用角色：`{', '.join(rem.get('reused_workers') or []) or '无'}` · 重跑角色：`{', '.join(rem.get('rerun_workers') or []) or '无'}`",
        ]
        if rem.get("stop_reason"):
            rem_lines.append(f"- 停止原因：`{rem['stop_reason']}`")
        for act in rem.get("actions") or []:
            rem_lines.append(
                f"- [{act.get('action_id')}] ({act.get('stage')} · {act.get('action_type')} · {act.get('status')}) "
                f"缺口={','.join(act.get('gap_codes') or []) or '无'} · 新增证据={','.join(act.get('added_evidence_ids') or []) or '无'} · {act.get('detail', '')}"
            )
        if rem.get("researcher_todo"):
            rem_lines.append("### 待研究者处理事项")
            for td in rem["researcher_todo"]:
                rem_lines.append(f"- **{td.get('title')}** (`{td.get('code')}`): {td.get('detail')} —— 待补材料：{td.get('required_material')}")
        body.append("\n".join(rem_lines))
    body.append("## 工具证据")
    for e in entries:
        source = ((e["file"] or {}).get("path") or e["input"].get("doi") or e["input"].get("query") or "")
        body.append(f"- [{e['id']}] 第 {e['round']} 轮 · {e['tool']} {source}")
    if manifest["tasks"]:
        body.append("## 子任务调度")
        for t in manifest["tasks"]:
            deps = "、".join(t["depends_on"]) or "无"
            pf = t.get("prior_failures") or []
            pf_note = f" · 历史失败({len(pf)}次)：{pf[-1].get('reason', '')[:80]}" if pf else ""
            body.append(f"- 第 {t['round']} 轮 · {t['task_id']} {t['name']} · 依赖 {deps} · "
                        f"{t['status']} · {t.get('seconds',0)} 秒 {t.get('reason','')}{pf_note}")
    body.extend(["", "## 本次已核对文件", *[f"- {f['path']} ({f['bytes']} B)" for f in manifest["files"]]])
    log = "\n\n".join(f"## {a['label']}\n\n{a['model']} · {a['seconds']} 秒\n\n{a['result']}" for a in steps)
    folder = executor.save_bundle("runs", {
        "report.md": "\n\n".join(body),
        "research-log.md": f"# 研究过程 · {p['run_id']}\n\n" + log,
        "manifest.json": json.dumps(manifest, ensure_ascii=False, indent=2),
    })
    artifact_events(state, executor.created_artifacts[-3:])
    publish(state, status=status, activity=reason, phase="done", folder=folder, last_error="")
    state.status = status
    return text if passed else f"**{reason}**\n\n{text}"


def write_failure_manifest(state: ActiveRunState, executor: ToolExecutor, error_message: str, status: str = "error") -> str:
    """Persist full diagnostic manifest.json (tasks, stages, telemetry, evidence) when a run fails or stops."""
    p = state.progress
    if not p:
        return ""
    entries = [
        {
            "id": part["evidence_id"],
            "round": part["round"],
            "tool": part["name"],
            "file": part.get("file"),
            "stage": part.get("stage"),
            "input": part.get("input"),
            "output": part.get("output"),
            "records": part.get("records"),
        }
        for part in collect(state)
    ]
    telemetry = list(p.get("call_telemetry") or [])
    http_concurrency = summarize_http_concurrency(telemetry)
    stages_list = [
        {key: a.get(key) for key in ("id", "agent", "model", "label", "round", "seconds", "status")}
        for a in state.parts
        if a.get("type") == "agent_stage"
    ]
    tasks_list = [t for t in state.parts if t.get("type") == "parallel_task"]
    manifest = {
        **p,
        "status": status,
        "reason": "已停止" if status == "stopped" else "执行异常",
        "error": str(error_message or "")[:1200],
        "tasks": tasks_list,
        "stages": stages_list,
        "call_telemetry": telemetry,
        "http_concurrency": http_concurrency,
        "files": verified_files(executor),
        "evidence": entries,
    }
    err_md = (
        f"# 研究异常记录 · {p.get('run_id', '')}\n\n"
        f"- **状态**：`{status}`（阶段 `{p.get('phase', '')}`，第 `{p.get('round', 1)}` 轮）\n"
        f"- **异常原因**：{str(error_message or '')[:800]}\n"
        f"- **已记录子任务**：{len(tasks_list)} 个\n"
        f"- **已登记工具证据**：{len(entries)} 条\n"
    )
    folder = executor.save_bundle(
        "runs",
        {
            "manifest.json": json.dumps(manifest, ensure_ascii=False, indent=2),
            "error-report.md": err_md,
        },
    )
    artifact_events(state, executor.created_artifacts[-2:])
    publish(state, folder=folder, last_error=str(error_message or "")[:500], save=False)
    return folder


async def run(*, state: ActiveRunState, executor: ToolExecutor, mode: str, params: dict,
              limit: int, perform: Callable[[str, str, str], Awaitable[str]]) -> str:
    from . import parallel
    if not state.progress:
        use_graph = mode == "master" or params.get("parallel") is True or bool(params.get("task_graph"))
        scheduling = parallel.settings(params)
        if mode == "master" and "fail_fast" not in params:
            scheduling["fail_fast"] = True
        state.progress = {
            "parallel": use_graph, **scheduling,
            "type": "research_progress", "id": "research_progress", "mode": mode,
            "run_id": state.run_id, "model": state.model, "status": "running", "calls": 0,
            "round": 1, "reviews": [],
            "phase": "plan" if (mode != "discovery" or params.get("skip_prepare") is True) else "prepare",
            "pause_requested": False, "outcome": "", **options(params, limit),
        }
        if params.get("replication"):
            from . import replication
            replication.setup(state.progress,params)
    p = state.progress
    if p.get("audit_doi"):
        from . import doi_review
        state.model=p["model"]=doi_review.NAME
        p["review_model"]="本机题录规则"
        p["max_rounds"]=1
        p["max_calls"]=1
    completed = [a for a in state.parts if a["type"] == "agent_stage" and a.get("result") and a["status"] == "done"]
    while True:
        if state.cancel_event.is_set():
            raise asyncio.CancelledError
        phase, current = p["phase"], p["round"]
        role, label, _ = PHASES[phase]
        if p.get("pause_requested") or (phase == "work" and current == 1 and p["pause_after_plan"]):
            state.status = "paused"
            publish(state, pause_requested=False, pause_after_plan=False, status="paused",
                    activity=OUTCOMES["paused"], save=True)
            return OUTCOMES["paused"]
        if phase in {"work", "review"}:
            label = f"第 {current} 轮 · " + ("修订与验证" if current > 1 and phase == "work" else label)
        prefix = f"{phase}_{current}_"
        started = time.monotonic()
        model = (p.get("review_model") if phase == "review" else "") or state.model
        if p.get("audit_doi") and phase != "work":
            model = "本机题录规则"
        if p.get("replication"):
            model = "本机计算" if phase!="review" else "本机复核"
        if phase == "prepare" and p.get("replication_grounded") and p.get("controlled_small_model"):
            model = "本机只读工具"
        part = {"type": "agent_stage", "agent": role, "label": label, "model": model,
                "id": "stage_" + prefix, "status": "running", "round": current}
        event_bus.upsert_part(state.conversation_id, part)
        publish(state, activity=label, status="running", save=True)
        context, instruction = stage_input(state, executor, completed)
        try:
            if p.get("audit_doi"):
                answer = await doi_review.stage(state, executor)
            elif p.get("replication"):
                from . import replication
                answer = await replication.stage(state, executor)
            elif phase == "prepare" and p.get("replication_grounded") and p.get("controlled_small_model"):
                from . import replication_research
                answer = await replication_research.prepare_evidence_stage(state, executor)
            else:
                answer = await perform(prefix, context, instruction)
            if phase == "plan" and p.get("parallel") and not p.get("graph"):
                try:
                    p["graph"] = parallel.parse_plan(answer)
                except ValueError as exc:
                    publish(state, activity="计划格式无效，正在重新规划", plan_error=str(exc), save=True)
                    answer = await perform(prefix+"repair_", context+"\n上次计划未通过校验："+str(exc),instruction)
                    p["graph"] = parallel.parse_plan(answer)
        except CallLimit:
            event_bus.upsert_part(state.conversation_id, {**part, "status": "partial"})
            p["outcome"] = "call_limit"
            return finish(state, executor, completed, "未完成全部步骤，已保留此前结果及工具证据。")
        if state.cancel_event.is_set():
            raise asyncio.CancelledError
        done = {**part, "result": answer, "status": "done", "seconds": round(time.monotonic() - started, 2)}
        completed.append(done)
        event_bus.upsert_part(state.conversation_id, done)
        if phase == "deliver":
            return finish(state, executor, completed, answer)
        if phase == "review":
            if p.get("parallel"):
                parallel.recompute_round_incomplete(state, current)
            if p.get("replication_grounded"):
                from . import claim_verification, evidence_remediation
                raw_rev_obj = p.pop("_last_review_raw_obj", None)
                review = claim_verification.evaluate_grounded_review(
                    answer, state, executor, raw_review_obj=raw_rev_obj
                )
                if p.get("incomplete") and review["verdict"] == "PASS":
                    review["verdict"] = "UNVERIFIED"
                p["reviews"] = [*p["reviews"], review]
                rem_decision = await evidence_remediation.handle_post_review_remediation(state, executor, review)
                if rem_decision["should_rework"]:
                    p.update(phase="work", round=rem_decision["next_round"])
                else:
                    outcome = rem_decision["outcome"] or {"PASS": "passed", "BLOCKED": "blocked", "REVISE": "round_limit"}.get(review["verdict"], "unverified")
                    if p.get("incomplete") and outcome != "blocked":
                        outcome = "dependencies"
                    p.update(phase="deliver", outcome=outcome)
            else:
                review = evaluate(answer, state, executor)
                if p.get("incomplete") and review["verdict"] == "PASS":
                    review["verdict"] = "UNVERIFIED"
                p["reviews"] = [*p["reviews"], review]
                verdict = review["verdict"]
                if verdict == "REVISE" and current < p["max_rounds"]:
                    p.update(phase="work", round=current + 1)
                else:
                    outcome = {"PASS": "passed", "BLOCKED": "blocked", "REVISE": "round_limit"}.get(verdict, "unverified")
                    if p.get("incomplete"):
                        outcome = "dependencies"
                    p.update(phase="deliver", outcome=outcome)
        else:
            p["phase"] = {"prepare": "plan", "plan": "work", "work": "review"}[phase]
        publish(state, save=True)
        await asyncio.sleep(0)
