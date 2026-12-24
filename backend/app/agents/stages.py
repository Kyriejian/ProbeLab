"""Choose research stages and preserve review decisions in a per-run report."""
from __future__ import annotations

import re

from .pipelines import NOVIX_FIVE_AGENTS


def stages(paper_action: str | None) -> list[dict[str, str]]:
    plan = [dict(stage) for stage in NOVIX_FIVE_AGENTS]
    if paper_action:
        editing = paper_action == "adapt"
        roles = [
            ("材料核对", "阅读原稿" if editing else "梳理材料",
             "列出材料并使用 read_file 读取用户的手稿、数据与引用。列明实际读取的范围、已有证据和缺失项。"),
            ("结构规划", "梳理论文结构",
             "依目标会场要求给出原稿到目标结构的逐节映射，标记需要压缩或补充的内容。" if editing else
             "根据材料与会场要求规划标题、摘要、章节、图表和证据位置。缺失数据用待补标记。"),
            ("稿件编辑", "改排原稿" if editing else "起草论文",
             "在 paper 目录编辑 main.tex 和必要的 references.bib，保留作者原意和原数据。不得修改上传的原件。"
             "没有官方模板时明确标注通用排版，不得宣称满足全部投稿要求。"),
            ("稿件审阅", "核对引文、数据与匿名要求",
             "读取修改稿，逐项对照原始证据、引文、图表、匿名和篇幅。写入 paper/review.md。列出未核验项。"),
            ("稿件交付", "提交修改说明",
             "检查实际生成的文件，写入 paper/checklist.md，说明改动、证据出处和待作者确认项。不要代替用户对外投稿。"),
        ]
        for stage, (name, title, instruction) in zip(plan, roles):
            stage.update(name=name, label_zh=title, instruction=instruction)
    plan[3]["instruction"] += (
        "\n最后单独一行给出 VERDICT: PASS、VERDICT: REVISE 或 VERDICT: BLOCKED。"
        "有可修复的关键问题时选 REVISE。缺少必要数据或授权时选 BLOCKED，交付时列明限制。"
    )
    return plan


def needs_revision(text: str) -> bool:
    return bool(re.search(r"(?:^|\n)\s*VERDICT:\s*REVISE\s*$", text, re.I))


def report(steps: list[tuple[str, str]], state) -> str:
    lines = ["# 研究过程记录", "", f"运行编号　{state.run_id}", "", f"模型　{state.model}", "",
             "以下各阶段为模型输出，工具执行状态单独列出。", "", "## 工具与文件", ""]
    for part in state.parts:
        if part["type"] == "tool":
            lines.append(f"- {part['name']} · {part['status']}")
        elif part["type"] == "artifact":
            lines.append("- " + part["path"])
    for heading, body in steps:
        lines.extend(["", "## " + heading, "", body])
    return "\n".join(lines)
