"""ProbeLab Multi-Model Roundtable (Council) Engine:
Parallel multi-LLM debate, cross-critique, and moderator synthesis for both
Brainstorm Studio and regular Focused Research conversations."""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, Field

from ..config import (
    WORKSPACES_DIR,
    AppConfig,
    ChatModelConfig,
    CliAgentConfig,
    ModelProfile,
    load_config,
    resolve_model_profile,
)
from . import cli_agents
from .llm_client import complete_chat
from .privacy import PrivacyBlockedError, check_endpoint_allowed, is_local_url


class RoundtableParticipantReq(BaseModel):
    profile_id: str
    role: str = ""


class BrainstormRoundtableReq(BaseModel):
    profile_ids: list[str] = Field(default_factory=list, max_length=6)
    question: str = Field(default="", max_length=2000)
    section: str = Field(default="", max_length=120)
    enable_critique: bool = True
    synthesizer_id: str = ""
    promote_as_direction: bool = False


MIN_LIVE_MODELS_ERROR = "多模型交叉盲审至少需要配置 2 个可用真实模型，请在「设置 → 模型配置」中补充后重试。"


class _Participant:
    """Unified roundtable participant: either an API model profile or an external CLI agent."""

    def __init__(
        self,
        *,
        participant_id: str,
        engine: str,
        name: str,
        vendor: str,
        model: str,
        role_hint: str,
        is_local: bool,
        chat_cfg: ChatModelConfig | None = None,
        cli_agent: CliAgentConfig | None = None,
        cli_detected: bool = False,
    ) -> None:
        self.participant_id = participant_id
        self.engine = engine  # "api" | "cli"
        self.name = name
        self.vendor = vendor
        self.model = model
        self.role_hint = role_hint
        self.is_local = is_local
        self.chat_cfg = chat_cfg
        self.cli_agent = cli_agent
        self.cli_detected = cli_detected


def _resolve_participants(
    cfg: AppConfig,
    profile_ids: list[str],
) -> list[_Participant]:
    """Resolve requested IDs (API profiles + 'cli:<id>' agents) into runnable roundtable participants."""
    chosen_ids = [pid.strip() for pid in profile_ids if (pid or "").strip()]
    if not chosen_ids:
        if cfg.model_pool:
            chosen_ids = [mp.id for mp in cfg.model_pool if mp.enabled][:4]
        if not chosen_ids and (cfg.chat.api_key.strip() or is_local_url(cfg.chat.base_url)):
            chosen_ids = ["primary"]

    resolved: list[_Participant] = []
    seen: set[str] = set()
    for raw_pid in chosen_ids:
        if raw_pid in seen:
            continue
        seen.add(raw_pid)
        if raw_pid.startswith("cli:"):
            rest = raw_pid[4:]
            agent_id, _, model_override = rest.partition(":")
            cli_cfg = cli_agents.get_cli_agent(cfg, agent_id)
            if cli_cfg:
                probe = cli_agents.detect_agent(cli_cfg)
                eff_model = (model_override or cli_cfg.default_model or cli_cfg.kind).strip()
                resolved.append(
                    _Participant(
                        participant_id=raw_pid,
                        engine="cli",
                        name=f"{cli_cfg.name} (CLI)",
                        vendor=cli_cfg.kind,
                        model=eff_model,
                        role_hint=cli_cfg.role_hint,
                        is_local=cli_cfg.is_local or (bool(cli_cfg.base_url.strip()) and is_local_url(cli_cfg.base_url)),
                        cli_agent=cli_cfg,
                        cli_detected=bool(probe.get("detected")),
                    )
                )
            continue

        pair = resolve_model_profile(cfg, raw_pid)
        if pair:
            ccfg, prof = pair
            resolved.append(
                _Participant(
                    participant_id=prof.id,
                    engine="api",
                    name=prof.name,
                    vendor=prof.vendor,
                    model=prof.model,
                    role_hint=prof.role_hint,
                    is_local=prof.is_local or is_local_url(ccfg.base_url),
                    chat_cfg=ccfg,
                )
            )

    return resolved


def _can_call_live(chat_cfg: ChatModelConfig | None) -> bool:
    if chat_cfg is None:
        return False
    return bool(chat_cfg.api_key.strip()) or is_local_url(chat_cfg.base_url)


def _participant_can_run_live(p: _Participant) -> bool:
    if p.engine == "cli":
        return bool(p.cli_agent is not None and p.cli_detected)
    return _can_call_live(p.chat_cfg)


def _requires_model_state(
    *,
    council_id: str,
    topic: str,
    enable_critique: bool,
    privacy_mode: str,
    started_at: float,
    error_message: str = MIN_LIVE_MODELS_ERROR,
    blocked: int = 0,
) -> dict[str, Any]:
    return {
        "id": council_id,
        "topic": topic,
        "phase": "requires_model",
        "enable_critique": enable_critique,
        "requires_model": True,
        "model_error": error_message,
        "entries": [],
        "turns": [],
        "synthesis": "",
        "consensus": "",
        "synthesizer_name": "",
        "live_count": 0,
        "privacy_summary": {"mode": privacy_mode, "total_masked": 0, "blocked": blocked},
        "ts": started_at,
    }


async def run_roundtable(
    *,
    topic: str,
    context: str,
    profile_ids: list[str],
    enable_critique: bool = True,
    synthesizer_id: str = "",
    cwd: str | None = None,
    on_progress: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    cfg: AppConfig | None = None,
) -> dict[str, Any]:
    """Run a full hybrid multi-model + multi-CLI-agent roundtable."""
    app_cfg = cfg or load_config()
    participants = [p for p in _resolve_participants(app_cfg, profile_ids) if _participant_can_run_live(p)]
    council_id = f"council_{uuid.uuid4().hex[:8]}"
    started_at = time.time()
    work_cwd = cwd or str(WORKSPACES_DIR / "default")

    if len(participants) < 2:
        state = _requires_model_state(
            council_id=council_id,
            topic=topic,
            enable_critique=enable_critique,
            privacy_mode=app_cfg.privacy.mode,
            started_at=started_at,
        )
        if on_progress:
            await on_progress(state)
        return state

    entries: list[dict[str, Any]] = [
        {
            "profile_id": p.participant_id,
            "engine": p.engine,
            "name": p.name,
            "vendor": p.vendor,
            "model": p.model,
            "role": p.role_hint,
            "is_local": p.is_local,
            "status": "thinking",
            "source": "live_cli" if p.engine == "cli" else "live_model",
            "statement": "",
            "critique": "",
            "reasoning": "",
            "error": "",
            "elapsed_ms": 0,
            "privacy": {},
        }
        for p in participants
    ]

    state: dict[str, Any] = {
        "id": council_id,
        "topic": topic,
        "phase": "propose",
        "enable_critique": enable_critique,
        "requires_model": False,
        "model_error": "",
        "entries": entries,
        "turns": entries,
        "synthesis": "",
        "consensus": "",
        "synthesizer_name": "",
        "live_count": 0,
        "privacy_summary": {"mode": app_cfg.privacy.mode, "total_masked": 0, "blocked": 0},
        "ts": started_at,
    }

    async def emit() -> None:
        if on_progress:
            await on_progress(state)

    await emit()

    # ---- Phase 1: Parallel Independent Statements (API Models + CLI Agents) ----
    async def run_one_propose(idx: int, part: _Participant) -> None:
        t0 = time.monotonic()
        entry = entries[idx]

        if part.engine == "cli":
            assert part.cli_agent is not None
            if not part.cli_detected:
                entry["error"] = f"本机未检测到 CLI「{part.cli_agent.name}」，请安装或在「设置 → CLI 智能体」中配置路径。"
                entry["status"] = "error"
                entry["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
                await emit()
                return
            cli_prompt = (
                f"你是 ProbeLab 多智能体科研圆桌专家「{part.name}」，角色：{part.role_hint}。\n"
                "请直接用精炼、高信息密度的中文学术表达输出你的观点（220–420 字），包含：核心判断、差异化方法、关键验证方案与 1 条最尖锐的风险警示；严禁编造文献或未运行数据。\n\n"
                f"【研讨议题】\n{topic}\n"
                + (f"\n【已有背景】\n{context}\n" if context else "")
            )
            try:
                cli_res = await cli_agents.run_cli_agent(
                    agent=part.cli_agent,
                    prompt=cli_prompt,
                    cwd=work_cwd,
                    model_override=part.model if part.model != part.cli_agent.kind else "",
                    permission_override="ask",
                    include_bridge=False,
                    privacy=app_cfg.privacy,
                    timeout_sec=min(180, part.cli_agent.timeout_sec),
                )
                entry["privacy"] = cli_res.privacy_report
                if cli_res.error and not cli_res.text:
                    entry["error"] = cli_res.error[:320]
                    entry["status"] = "error"
                else:
                    entry["statement"] = cli_res.text.strip() or "（CLI 智能体未返回正文）"
                    entry["status"] = "done"
                    entry["source"] = "live_cli"
            except PrivacyBlockedError as exc:
                entry["error"] = str(exc)
                entry["status"] = "blocked"
                state["privacy_summary"]["blocked"] += 1
            except Exception as exc:
                entry["error"] = str(exc)[:320]
                entry["status"] = "error"
            finally:
                entry["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
                if entry.get("privacy", {}).get("total_masked"):
                    state["privacy_summary"]["total_masked"] += int(entry["privacy"]["total_masked"])
                await emit()
            return

        if not _can_call_live(part.chat_cfg):
            entry["error"] = MIN_LIVE_MODELS_ERROR
            entry["status"] = "error"
            entry["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
            await emit()
            return

        assert part.chat_cfg is not None
        sys_prompt = (
            f"你是 ProbeLab 多模型科研圆桌的受邀专家「{part.name}」（模型：{part.model}）。\n"
            f"你的专属研讨角色：{part.role_hint}。\n"
            "要求：\n"
            "1. 使用精炼、高密度的中文学术表达（专有名词保留英文），字数控制在 220–420 字；\n"
            "2. 直接给出你的核心科学判断、差异化方法建议、关键实验/计算验证要点以及 1 条最尖锐的风险警示；\n"
            "3. 严禁编造文献 DOI、作者或未运行过的实验数据。"
        )
        user_msg = f"【研讨议题】\n{topic}\n\n" + (f"【已有背景上下文】\n{context}\n" if context else "")
        try:
            check_endpoint_allowed(part.chat_cfg.base_url, app_cfg.privacy, model_name=part.model)
            res = await complete_chat(
                part.chat_cfg,
                [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_msg}],
                tools=None,
                max_tokens=1400,
                stream=False,
                privacy_override=app_cfg.privacy,
            )
            entry["statement"] = res.text.strip() or "（模型未返回正文）"
            entry["reasoning"] = res.reasoning[:1200]
            entry["privacy"] = res.privacy_report
            entry["status"] = "done"
            entry["source"] = "live_model"
        except PrivacyBlockedError as exc:
            entry["error"] = str(exc)
            entry["status"] = "blocked"
            state["privacy_summary"]["blocked"] += 1
        except Exception as exc:
            entry["error"] = str(exc)[:320]
            entry["status"] = "error"
        finally:
            entry["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
            if entry.get("privacy", {}).get("total_masked"):
                state["privacy_summary"]["total_masked"] += int(entry["privacy"]["total_masked"])
            await emit()

    await asyncio.gather(*(run_one_propose(i, part) for i, part in enumerate(participants)))

    live_indices = [
        i for i, e in enumerate(entries) if e["status"] == "done" and e["source"] in {"live_model", "live_cli"}
    ]
    state["live_count"] = len(live_indices)

    if len(live_indices) < 2:
        state = _requires_model_state(
            council_id=council_id,
            topic=topic,
            enable_critique=enable_critique,
            privacy_mode=app_cfg.privacy.mode,
            started_at=started_at,
            error_message=MIN_LIVE_MODELS_ERROR,
            blocked=int(state["privacy_summary"].get("blocked") or 0),
        )
        await emit()
        return state

    # ---- Phase 2: Optional Cross-Critique (when >= 2 live models/CLIs succeeded) ----
    if enable_critique and len(live_indices) >= 2:
        state["phase"] = "critique"
        await emit()

        async def run_one_critique(idx: int) -> None:
            part = participants[idx]
            entry = entries[idx]
            peers = "\n\n".join(
                f"### {entries[j]['name']}（{entries[j]['role']}）\n{entries[j]['statement'][:700]}"
                for j in live_indices
                if j != idx
            )
            prompt = (
                f"你是圆桌专家「{part.name}」（角色：{part.role_hint}）。\n"
                f"针对议题「{topic[:200]}」，请审视其他专家的观点并给出 **100–180 字** 的交叉质询：\n"
                "- 指出你最认同的 1 个洞见；\n"
                "- 指出最致命的 1 个隐藏假设漏洞或实验风险；\n"
                "- 给出 1 条可融合的改进建议。\n\n"
                f"【其他专家观点】\n{peers}"
            )
            try:
                if part.engine == "cli" and part.cli_agent is not None:
                    cli_res = await cli_agents.run_cli_agent(
                        agent=part.cli_agent,
                        prompt=prompt,
                        cwd=work_cwd,
                        model_override=part.model if part.model != part.cli_agent.kind else "",
                        permission_override="ask",
                        include_bridge=False,
                        privacy=app_cfg.privacy,
                        timeout_sec=min(120, part.cli_agent.timeout_sec),
                    )
                    entry["critique"] = cli_res.text.strip() or (f"（交叉质询跳过：{cli_res.error[:100]}）" if cli_res.error else "")
                    if cli_res.privacy_report.get("total_masked"):
                        state["privacy_summary"]["total_masked"] += int(cli_res.privacy_report["total_masked"])
                elif part.chat_cfg is not None:
                    check_endpoint_allowed(part.chat_cfg.base_url, app_cfg.privacy, model_name=part.model)
                    res = await complete_chat(
                        part.chat_cfg,
                        [{"role": "user", "content": prompt}],
                        tools=None,
                        max_tokens=600,
                        stream=False,
                        privacy_override=app_cfg.privacy,
                    )
                    entry["critique"] = res.text.strip()
                    if res.privacy_report.get("total_masked"):
                        state["privacy_summary"]["total_masked"] += int(res.privacy_report["total_masked"])
            except Exception as exc:
                entry["critique"] = f"（交叉质询跳过：{str(exc)[:120]}）"
            await emit()

        await asyncio.gather(*(run_one_critique(i) for i in live_indices))

    # ---- Phase 3: Moderator Synthesis ----
    state["phase"] = "synthesize"
    await emit()

    synth_api: tuple[ChatModelConfig, ModelProfile] | None = (
        resolve_model_profile(app_cfg, synthesizer_id) if synthesizer_id and not synthesizer_id.startswith("cli:") else None
    )
    if synth_api is None or not _can_call_live(synth_api[0]):
        api_live = [participants[i] for i in live_indices if participants[i].engine == "api" and participants[i].chat_cfg]
        if api_live:
            p0 = api_live[0]
            assert p0.chat_cfg is not None
            synth_api = (
                p0.chat_cfg,
                ModelProfile(id=p0.participant_id, name=p0.name, model=p0.model, base_url=p0.chat_cfg.base_url),
            )
        else:
            primary_pair = resolve_model_profile(app_cfg, "primary")
            if primary_pair and _can_call_live(primary_pair[0]):
                synth_api = primary_pair

    succeeded = [e for e in entries if e["status"] == "done"]
    transcript = "\n\n".join(
        f"## {e['name']} [{e['model']}]（{e['role']}）\n{e['statement']}"
        + (f"\n\n**交叉质询**：{e['critique']}" if e["critique"] else "")
        for e in succeeded
    )
    synth_prompt = (
        "你是 ProbeLab 多智能体与多模型科研圆桌主席。请基于以下多位专家的独立发言与交叉质询，输出一份高信息密度的结构化综合裁决（中文）：\n"
        "1. **核心共识**：各位一致认可的科学判断或方法基石；\n"
        "2. **关键分歧与权衡**：不同思路的冲突点及取舍标准；\n"
        "3. **推荐执行方案与下一步验证清单**：可直接用于立项、代码/计算建模或论文修订的 3 条具体行动。\n\n"
        f"【原始议题】\n{topic}\n\n【圆桌记录】\n{transcript}"
    )

    if synth_api and _can_call_live(synth_api[0]) and succeeded:
        s_cfg, s_prof = synth_api
        state["synthesizer_name"] = f"{s_prof.name} ({s_prof.model})"
        try:
            check_endpoint_allowed(s_cfg.base_url, app_cfg.privacy, model_name=s_prof.model)
            res = await complete_chat(
                s_cfg,
                [{"role": "user", "content": synth_prompt}],
                tools=None,
                max_tokens=1600,
                stream=False,
                privacy_override=app_cfg.privacy,
            )
            state["synthesis"] = res.text.strip()
            if res.privacy_report.get("total_masked"):
                state["privacy_summary"]["total_masked"] += int(res.privacy_report["total_masked"])
        except PrivacyBlockedError as exc:
            state["model_error"] = f"综合裁决被纯本地隐私模式拦截：{exc}"
            state["synthesis"] = ""
        except Exception as exc:
            state["model_error"] = f"综合裁决调用失败，已保留各专家独立发言：{str(exc)[:180]}"
            state["synthesis"] = ""
    elif succeeded and any(e["source"] == "live_cli" for e in succeeded):
        # Use first live CLI participant to synthesize when no live API model is available
        cli_live = next(participants[i] for i in live_indices if participants[i].engine == "cli" and participants[i].cli_agent)
        assert cli_live.cli_agent is not None
        state["synthesizer_name"] = f"{cli_live.name}"
        try:
            cli_res = await cli_agents.run_cli_agent(
                agent=cli_live.cli_agent,
                prompt=synth_prompt,
                cwd=work_cwd,
                model_override=cli_live.model if cli_live.model != cli_live.cli_agent.kind else "",
                permission_override="ask",
                include_bridge=False,
                privacy=app_cfg.privacy,
                timeout_sec=min(120, cli_live.cli_agent.timeout_sec),
            )
            state["synthesis"] = cli_res.text.strip()
            if not state["synthesis"]:
                state["model_error"] = cli_res.error[:180] if cli_res.error else "CLI 主席未返回综合裁决正文。"
        except Exception as exc:
            state["model_error"] = f"CLI 主席综合失败，已保留各专家独立发言：{str(exc)[:160]}"
            state["synthesis"] = ""
    else:
        state = _requires_model_state(
            council_id=council_id,
            topic=topic,
            enable_critique=enable_critique,
            privacy_mode=app_cfg.privacy.mode,
            started_at=started_at,
            error_message=MIN_LIVE_MODELS_ERROR,
            blocked=int(state["privacy_summary"].get("blocked") or 0),
        )
        await emit()
        return state

    state["turns"] = state["entries"]
    state["consensus"] = state["synthesis"]
    state["phase"] = "done"
    await emit()
    return state
