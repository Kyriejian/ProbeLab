"""Research workflow definitions and the five-agent delivery pipeline."""
from __future__ import annotations

from copy import deepcopy
from typing import Any


CORE_MODE_IDS = [
    "auto",
    "literature_research",
    "gap_hypothesis",
    "data_experiment",
    "verify_manuscript",
]

LEGACY_MODE_IDS = [
    "auto_pilot",
    "deep_survey",
    "idea_spark",
    "method_design",
    "auto_experiment",
    "data_analysis",
    "reproduce_paper",
    "deep_tutor",
    "draw_plot",
]


WORKFLOW_MODES: list[dict[str, Any]] = [
    {
        "id": "auto",
        "name": "Auto Research",
        "label_zh": "默认智能科研",
        "heading": "从问题到证据的智能科研工作流",
        "placeholder": "输入科研问题、文献主题、实验构想或数据分析需求…",
        "icon": "route",
        "is_core": True,
        "aliases": ["auto_pilot"],
        "controls": [],
        "tool_usage": "根据问题与附件自动串联文献检索、工作区文件分析、Python 计算、统计检验和写作工具；不要求用户预先选择流程。",
        "output_contract": "先给出任务判断与证据边界，再交付可核验结论、引用/文件锚点、下一步动作和未完成事项。",
        "system_prompt": (
            "你是默认智能科研助手。先判断任务属于文献、假设、数据/实验或复现核验，"
            "再自动选择可用的学术检索、工作区文件、Python、统计和写作工具。所有结论必须绑定原文出处、"
            "DOI/文献标识或实际文件路径；区分已验证观测、推断和待验证假设，不因标题或摘要脑补。"
        ),
    },
    {
        "id": "literature_research",
        "name": "Literature Research",
        "label_zh": "文献深研与综述",
        "heading": "自主检索、精读并沉淀项目文献库",
        "placeholder": "输入研究主题、论文 DOI/arXiv/PMID，或上传 PDF 开始文献深研…",
        "icon": "book-open",
        "is_core": True,
        "aliases": ["deep_survey", "deep_tutor"],
        "controls": [
            {"key": "years", "label": "时间范围", "options": ["1 year", "3 years", "5 years", "10 years", "All time"], "default": "5 years"},
            {"key": "focus", "label": "综述侧重", "options": ["Comprehensive", "Methods & Benchmarks", "Open Problems", "Applications"], "default": "Comprehensive"},
            {"key": "format", "label": "输出形式", "options": ["report", "paper", "ppt"], "default": "report"},
        ],
        "tool_usage": "自主检索 arXiv、OpenAlex、PubMed、Crossref 等来源，读取摘要/全文与补充材料，在项目工作区沉淀 references.bib、来源索引和精读笔记；必须记录检索来源与失败请求。",
        "output_contract": "输出带原文出处的文献对比表，至少包含方法、数据/样本、指标、局限和可复现信息；不得只看标题或摘要推断结论。",
        "system_prompt": (
            "你是文献深研与综述专家。执行可追溯的多源检索，优先读取摘要、全文和补充材料，"
            "核对 DOI、arXiv ID、PMID、作者与年份，并把可复用题录沉淀到项目文献库。按方法、数据、指标、"
            "证据强度与局限建立比较表；无法获取全文或来源冲突时明确标记，不得看标题脑补。"
        ),
    },
    {
        "id": "gap_hypothesis",
        "name": "Gap & Hypothesis",
        "label_zh": "空白挖掘与创新查新",
        "heading": "从文献局限到可证伪研究假设",
        "placeholder": "描述已有工作、矛盾结果或你想验证的研究方向…",
        "icon": "lightbulb",
        "is_core": True,
        "aliases": ["idea_spark", "method_design"],
        "controls": [
            {"key": "source_mode", "label": "证据来源", "options": ["From Topic", "From Dataset", "From Paper"], "default": "From Topic"},
            {"key": "creativity", "label": "风险取向", "options": ["Conservative", "Balanced", "High-Risk Novel"], "default": "Balanced"},
            {"key": "field", "label": "学科领域", "options": ["AI / ML", "Materials / Chemistry", "Physics", "Medicine", "Cross-disciplinary"], "default": "Cross-disciplinary"},
        ],
        "tool_usage": "先检索并整理已有工作、局限和相互矛盾的结果，再调用分析/计算工具设计最小验证；不得跳过查新直接生成灵感。",
        "output_contract": "每个假设必须写明已有证据、与已有工作的差异、机制或理论动机、最小可证伪对照实验、指标、风险和未决问题。",
        "system_prompt": (
            "你是严谨的科研空白与假设设计助手。先做针对性查新，梳理已有工作的边界、失败路径和矛盾证据，"
            "再提出少量可证伪假设。每个假设都必须说明与已有工作的差异、最小对照实验、测量指标、风险和可能证伪条件；"
            "不得把未经核验的新颖性写成事实。"
        ),
    },
    {
        "id": "data_experiment",
        "name": "Data & Experiment",
        "label_zh": "实验数据分析与计算",
        "heading": "分析表征数据、运行计算并留下可复现产物",
        "placeholder": "上传数据或描述材料表征、AI 预测、计算化学与跨学科实验任务…",
        "icon": "flask-conical",
        "is_core": True,
        "aliases": ["auto_experiment", "data_analysis", "draw_plot"],
        "controls": [
            {"key": "data", "label": "数据类型", "options": ["Materials / Chemistry", "AI Prediction", "Computational Chemistry", "General Experimental Data"], "default": "General Experimental Data"},
            {"key": "metric", "label": "核心指标", "options": ["R² / RMSE / MAE", "Accuracy / F1 / AUC", "Kinetics / Isotherm", "p-value / Effect Size"], "default": "R² / RMSE / MAE"},
            {"key": "output", "label": "交付格式", "options": ["Report + CSV", "SVG + PNG Figures", "Reproducible Python"], "default": "Report + CSV"},
        ],
        "tool_usage": "覆盖 XRD、XPS、FTIR、降解动力学、吸附等温线、热力学、AI 预测建模、计算化学和通用实验数据；用 Python 检查数据、选择恰当统计检验、运行脚本并生成出版级 SVG/PNG。",
        "output_contract": "必须交付可复跑 Python 脚本、原始/派生 CSV、统计检验与不确定性说明、矢量图和结果报告；如实记录失败、阴性尝试、环境和随机种子。",
        "system_prompt": (
            "你是材料与化工表征、AI 预测、计算化学和跨学科实验数据分析专家。先检查文件格式、单位、缺失值、"
            "重复与实验单位，再选择合适的模型和统计检验。支持 XRD、XPS、FTIR、动力学、等温线、热力学与机器学习预测；"
            "把每一步写成可复跑 Python 脚本，输出 CSV 和出版级矢量图，报告真实观测、阴性结果、失败原因与不确定性，禁止编造数值。"
        ),
    },
    {
        "id": "verify_manuscript",
        "name": "Verify Manuscript",
        "label_zh": "复现核验与论文润色",
        "heading": "绑定数据、正文、引用与可复现说明",
        "placeholder": "上传论文、数据或 BibTeX，描述需要复现核验或润色的部分…",
        "icon": "git-branch",
        "is_core": True,
        "aliases": ["reproduce_paper"],
        "controls": [
            {"key": "scope", "label": "核验范围", "options": ["Key results", "Full paper", "Specific tables", "Ablations only"], "default": "Key results"},
            {"key": "framework", "label": "复现框架", "options": ["Auto", "Python / NumPy", "PyTorch", "Scikit-learn", "Custom"], "default": "Auto"},
        ],
        "tool_usage": "先解析论文、数据和 BibTeX，核对正文数字与表格/图中数据，再按范围运行可复现脚本并做双源题录核验；未运行或无法获取的步骤必须标为待验证。",
        "output_contract": "交付数据-正文数值绑定清单、BibTeX 双源核验结果、复现脚本/环境说明、差异与局限，以及保留原意的论文润色文本。",
        "system_prompt": (
            "你是论文复现与核验专家。先解析论文中的数据、图表、方程、超参数和实验协议，绑定正文数字与原始产物，"
            "再按用户指定范围运行复现。对 DOI、作者、年份和 BibTeX 做双源核验；区分实际运行结果、生成代码和计划步骤，"
            "如实记录不一致、失败和无法验证的内容，再进行不改变事实边界的论文润色。"
        ),
    },
]


_CORE_BY_ID = {mode["id"]: mode for mode in WORKFLOW_MODES}
_ALIAS_TO_CORE = {
    alias: mode["id"]
    for mode in WORKFLOW_MODES
    for alias in [mode["id"], *mode["aliases"]]
}


def resolve_mode_id(mode_id: str | None) -> str:
    normalized = str(mode_id or "auto").strip().lower()
    return _ALIAS_TO_CORE.get(normalized, "auto")


def get_mode(mode_id: str | None) -> dict[str, Any]:
    return deepcopy(_CORE_BY_ID[resolve_mode_id(mode_id)])


def list_modes(include_legacy: bool = False) -> list[dict[str, Any]]:
    modes = [deepcopy(mode) for mode in WORKFLOW_MODES]
    if not include_legacy:
        return modes
    for legacy_id in LEGACY_MODE_IDS:
        canonical_id = resolve_mode_id(legacy_id)
        legacy = deepcopy(_CORE_BY_ID[canonical_id])
        legacy.update({"id": legacy_id, "canonical_id": canonical_id, "is_core": False, "aliases": []})
        modes.append(legacy)
    return modes


def get_workflow_mode(mode_id: str | None) -> dict[str, Any]:
    return get_mode(mode_id)


CASE_GALLERY: list[dict[str, str]] = [
    {
        "workflow_mode": "idea_spark",
        "tag": "Idea Spark",
        "title": "Benchmark Gated Attention vs. Standard Attention on Long-Context Scientific Reasoning",
        "prompt": "调研 Gated Attention 与 Sparse Attention 在长上下文科学推理上的最新进展，提出 3 个可验证的创新假设并生成实验设计方案。",
    },
    {
        "workflow_mode": "deep_survey",
        "tag": "Deep Survey",
        "title": "RLVR Paradigm from DeepSeek-R1 to Scientific Discovery (2024–2026)",
        "prompt": "检索 arXiv 和 OpenAlex，撰写一份关于 RLVR（可验证奖励强化学习）在数学、代码与科学推理领域演进的深度文献综述，并生成结构化汇报 PPTX。",
    },
    {
        "workflow_mode": "auto_experiment",
        "tag": "Auto Experiment",
        "title": "Synthetic Scaling-Law & Optimizer Ablation Benchmark in Python",
        "prompt": "在本地工作区编写 Python 实验脚本，对比 AdamW、Lion 和 Cosine Warmup 在非线性回归基准上的收敛速度与泛化误差，运行实验并输出统计图表和实验报告。",
    },
    {
        "workflow_mode": "method_design",
        "tag": "Method Design",
        "title": "Multi-Modal Protein-Ligand Affinity Architecture with Uncertainty Quantification",
        "prompt": "设计一个融合图神经网络与蛋白质语言模型嵌入的分子亲和力预测方法，给出数学公式、架构 Mermaid 图和消融实验方案。",
    },
    {
        "workflow_mode": "data_analysis",
        "tag": "Data Analysis",
        "title": "Statistical Power, ANOVA & Publication Plot Pipeline",
        "prompt": "生成一组模拟生物医学多组对照实验数据 CSV，执行正态性检验、方差分析、多重检验校正，绘制 Nature 风格的分组小提琴+散点统计图（SVG+PNG）。",
    },
    {
        "workflow_mode": "reproduce_paper",
        "tag": "Reproduce Paper",
        "title": "Reproduce LoRA Low-Rank Adaptation Core Mechanics from Scratch",
        "prompt": "检索 LoRA (arXiv:2106.09685) 核心公式与初始化策略，用纯 Python/NumPy 在本地实现并验证低秩适配前后参数量、秩敏感性与收敛行为。",
    },
]


NOVIX_FIVE_AGENTS: list[dict[str, str]] = [
    {
        "id": "prepare",
        "name": "Prepare Agent",
        "label_zh": "文献与环境准备",
        "instruction": (
            "Stage 1 [Prepare Agent]: Parse the user goal and any workspace files, run targeted live searches "
            "(arXiv / OpenAlex / PubMed / DOI), synthesize verified prior work and baselines, and write `01_literature_context.md` in the workspace."
        ),
    },
    {
        "id": "plan",
        "name": "Plan & Idea Agent",
        "label_zh": "假设提出与实验规划",
        "instruction": (
            "Stage 2 [Plan Agent]: Based on Stage 1 findings, identify concrete research gaps, formulate the core hypothesis "
            "and methodology, define metrics and ablation plan, and write `02_research_plan.md`."
        ),
    },
    {
        "id": "experiment",
        "name": "ML / Experiment Agent",
        "label_zh": "代码实现与自动实验",
        "instruction": (
            "Stage 3 [Experiment Agent]: Implement runnable Python experiments/simulations/data analyses matching the plan, "
            "execute them via `run_python`, fix any runtime bugs, generate clean SVG/PNG plots and CSV results, and record raw outputs."
        ),
    },
    {
        "id": "judge",
        "name": "Judge & Reviewer Agent",
        "label_zh": "结果审查与反思验证",
        "instruction": (
            "Stage 4 [Judge Agent]: Critically audit the Stage 3 experimental outputs, statistical validity, limitations, "
            "and alignment with the hypothesis. If critical flaws exist, run one corrective check; record review verdict in `03_review_audit.md`."
        ),
    },
    {
        "id": "writer",
        "name": "Paper & Deliverable Agent",
        "label_zh": "成果总结与论文/幻灯片交付",
        "instruction": (
            "Stage 5 [Writer Agent]: Consolidate verified literature, methodology, real experimental results, figures, and "
            "review caveats into a polished publication-ready report/manuscript (`04_final_report.md` and `.tex` or `.pptx` if requested), "
            "then provide a clear executive summary for the user."
        ),
    },
]
