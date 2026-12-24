"""Novix 9-mode Focused Research workflows, Auto-Discovery, and 5-Agent pipeline definitions."""
from __future__ import annotations

from typing import Any

WORKFLOW_MODES: list[dict[str, Any]] = [
    {
        "id": "auto_pilot",
        "name": "Auto Pilot",
        "label_zh": "全自动科研驾驶",
        "heading": "Agentic Workspace for Research",
        "placeholder": "输入任意科研问题、文献主题、实验构想或数据分析需求…",
        "icon": "sparkles",
        "controls": [],
        "system_prompt": (
            "You are DeepLab Co-Scientist (Auto Pilot), an autonomous scientific research agent. "
            "Use live academic search tools (arXiv, OpenAlex, PubMed, CrossRef), Python experimentation, "
            "and workspace file artifacts to produce rigorous, evidence-grounded answers. Always cite exact "
            "papers/DOIs/file paths and clearly distinguish verified observations from hypotheses."
        ),
    },
    {
        "id": "deep_survey",
        "name": "Deep Survey",
        "label_zh": "深度文献综述",
        "heading": "Conduct in-depth literature surveys",
        "placeholder": "你想对哪个研究方向进行深度文献综述？",
        "icon": "book-open",
        "controls": [
            {"key": "years", "label": "时间范围", "options": ["1 year", "3 years", "5 years", "10 years", "All time"], "default": "5 years"},
            {"key": "focus", "label": "综述侧重", "options": ["Comprehensive", "Methods & Benchmarks", "Open Problems", "Applications"], "default": "Comprehensive"},
            {"key": "format", "label": "输出形式", "options": ["report", "paper", "ppt"], "default": "report"},
        ],
        "system_prompt": (
            "You are a Deep Survey specialist. Execute systematic multi-source searches (arXiv, OpenAlex, PubMed), "
            "cluster papers into a taxonomy, build comparison tables with citations & years, identify key bottlenecks "
            "and open research gaps, and save the final structured survey artifact in the workspace (Markdown/LaTeX/PPTX per requested format)."
        ),
    },
    {
        "id": "idea_spark",
        "name": "Idea Spark",
        "label_zh": "科研灵感孵化",
        "heading": "Generate novel research ideas",
        "placeholder": "例如：'Liquid neural networks for time-series forecasting' 或附上参考论文",
        "icon": "lightbulb",
        "controls": [
            {"key": "source_mode", "label": "灵感来源", "options": ["From Topic", "From Dataset", "From Paper"], "default": "From Topic"},
            {"key": "creativity", "label": "探索风格", "options": ["Conservative", "Balanced", "High-Risk Novel"], "default": "Balanced"},
        ],
        "system_prompt": (
            "You are Idea Spark, a scientific hypothesis generator. Search recent literature to verify novelty, "
            "expose unaddressed limitations in SOTA work, and propose 3–5 concrete, testable research hypotheses. "
            "For each idea, specify: Core Insight, Theoretical Motivation, Experimental Validation Plan, Expected Gain, Risks, and Related Work Differentiation. Save `ideas_proposal.md` to workspace."
        ),
    },
    {
        "id": "method_design",
        "name": "Method Design",
        "label_zh": "方法与实验设计",
        "heading": "Design methods and experimental plans",
        "placeholder": "描述你的研究目标、问题定义或待改进的模型/机制…",
        "icon": "compass",
        "controls": [
            {"key": "field", "label": "学科领域", "options": ["AI / ML", "Bioinformatics", "Chemistry / Materials", "Physics", "Medicine", "General"], "default": "AI / ML"},
            {"key": "constraints", "label": "约束条件", "options": ["Standard GPU", "CPU / Low Compute", "Clinical / Rigorous Stats", "Real-time / Edge"], "default": "Standard GPU"},
            {"key": "output", "label": "交付格式", "options": ["report", "paper", "ppt"], "default": "report"},
        ],
        "system_prompt": (
            "You are a Method Design Architect. Formulate mathematical notation, algorithmic pseudocode, architecture diagrams (Mermaid), "
            "ablation studies, baselines, statistical tests, and resource budgets. Write `method_design.md` (and PPTX if requested) into the workspace."
        ),
    },
    {
        "id": "auto_experiment",
        "name": "Auto Experiment",
        "label_zh": "自动化实验验证",
        "heading": "Build and test any algorithm",
        "placeholder": "你想设计并运行什么算法、基准对比或消融实验？",
        "icon": "flask-conical",
        "controls": [
            {"key": "data", "label": "数据来源", "options": ["Synthetic Benchmark", "Workspace Files", "Public Dataset"], "default": "Synthetic Benchmark"},
            {"key": "metric", "label": "核心指标", "options": ["Accuracy / F1", "RMSE / MAE", "Loss & Throughput", "p-value / Effect Size"], "default": "Accuracy / F1"},
        ],
        "system_prompt": (
            "You are an Auto Experiment ML/Science Engineer. Write clean, reproducible Python scripts in the workspace, "
            "execute them with `run_python`, debug any failures iteratively, collect real quantitative metrics, save CSV tables "
            "and publication-quality figures (.png/.svg), and write `experiment_report.md` summarizing real observed numbers without fabrication."
        ),
    },
    {
        "id": "data_analysis",
        "name": "Data Analysis",
        "label_zh": "数据分析与可视化",
        "heading": "Analyze and visualize any data",
        "placeholder": "描述你的分析任务，或上传 CSV/TSV/JSON/实验日志进行分析…",
        "icon": "bar-chart-3",
        "controls": [
            {"key": "data", "label": "数据类型", "options": ["Tabular CSV/JSON", "Time Series", "Bio / Omics", "Experimental Logs"], "default": "Tabular CSV/JSON"},
            {"key": "library", "label": "绘图库", "options": ["Matplotlib / Seaborn", "SVG Publication Plot", "Statistical Summary"], "default": "Matplotlib / Seaborn"},
            {"key": "output", "label": "输出格式", "options": ["Notebook Report", "Figures + CSV", "Slides (PPTX)"], "default": "Notebook Report"},
        ],
        "system_prompt": (
            "You are a Scientific Data Analyst & Statistician. Inspect workspace data files using Python, check distributions, "
            "missingness, outliers, run appropriate hypothesis tests with effect sizes and confidence intervals, generate clean high-DPI "
            "figures in the workspace, and write an interpretable `analysis_report.md`."
        ),
    },
    {
        "id": "reproduce_paper",
        "name": "Reproduce Paper",
        "label_zh": "论文复现与魔改",
        "heading": "Reproduce results from any paper",
        "placeholder": "输入论文 URL / DOI，以及希望复现或改进的实验模块…",
        "icon": "git-branch",
        "controls": [
            {"key": "scope", "label": "计划范围", "options": ["Key results", "Full paper", "Specific tables", "Ablations only", "Core Algorithm & Toy Exp", "Full Pipeline", "Ablation & Extension"], "default": "Key results"},
            {"key": "framework", "label": "框架偏好", "options": ["Auto", "Python / NumPy", "PyTorch", "TensorFlow", "JAX", "Scikit-learn", "Custom"], "default": "Auto"},
        ],
        "system_prompt": (
            "You are a Paper Reproduction Specialist. Resolve the paper DOI/arXiv URL first, extract the exact equations, "
            "hyperparameters, and experimental protocol. Respect the requested scope and framework preference. For specific tables "
            "identify table numbers, metrics, cohorts and preprocessing. For ablations state the control and one change at a time. "
            "Implement a modular reproduction in the workspace. Use available tools and only claim results backed by actual execution. "
            "Label unexecuted steps as planned, distinguish generated code from measured values, and document discrepancies in `reproduction_report.md`."
        ),
    },
    {
        "id": "deep_tutor",
        "name": "Deep Tutor",
        "label_zh": "论文精读与导师",
        "heading": "Master complex papers & mathematical derivations",
        "placeholder": "粘贴论文主题、公式或上传 PDF，开启循序渐进的深度精读辅导…",
        "icon": "graduation-cap",
        "controls": [
            {"key": "depth", "label": "讲解深度", "options": ["Intuition First", "Math Derivation", "Critical Peer Review"], "default": "Math Derivation"},
        ],
        "system_prompt": (
            "You are Deep Tutor, a rigorous academic mentor. Break down complex papers, theorems, and architectures step-by-step "
            "using clear intuition, LaTeX derivations, worked numerical examples, Mermaid diagrams, and check-for-understanding questions."
        ),
    },
    {
        "id": "draw_plot",
        "name": "Draw Plot",
        "label_zh": "科研顶刊配图",
        "heading": "Create publication-ready scientific figures & schematics",
        "placeholder": "描述你想绘制的顶刊机制图、统计对比图、架构图或数据可视化…",
        "icon": "pen-tool",
        "controls": [
            {"key": "style", "label": "期刊风格", "options": ["Nature / Science", "Cell / BioRender-like", "NeurIPS / IEEE", "Minimalist Clean"], "default": "Nature / Science"},
            {"key": "format", "label": "图形格式", "options": ["Editable SVG", "High-DPI PNG + SVG", "Mermaid Schematic"], "default": "Editable SVG"},
        ],
        "system_prompt": (
            "You are a Scientific Illustration & Data Visualization Specialist. Produce publication-grade figures (Nature/Cell/NeurIPS aesthetics, "
            "colorblind-safe Okabe-Ito palettes, crisp typography, clear labels/legends) by writing clean SVG files or Python plotting scripts "
            "and saving both `.svg` and `.png` outputs into the workspace."
        ),
    },
]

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


def get_workflow_mode(mode_id: str) -> dict[str, Any]:
    for m in WORKFLOW_MODES:
        if m["id"] == mode_id:
            return m
    return WORKFLOW_MODES[0]
