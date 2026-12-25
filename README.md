# ProbeLab · 科研智能工作台 (Scientific Co-Scientist OS)

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=111)
![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white)
![Tests](https://img.shields.io/badge/Pytest-179%20Passed-16a34a)
![Privacy](https://img.shields.io/badge/Privacy-Local--First%20%26%20Shield-059669)

**ProbeLab** 是一款面向科研工作者的**本地优先（Local-First）全生命周期科研智能工作台 & 多智能体 Harness**。它将科研全流程打通为一个可追溯、可复现、可防数据泄露的闭环系统：**Alma 风格多智能体科研 Harness（统帅 Lead 编排 + `--isolated` 独立盲审隔离 + 科研看板 Research Board + 跨智能体 Handoff + `@` 科研对象引用图 + 实时纠偏 Steer/Queue + 旁白研究 Side Chat + 调度监控台）**、**项目级 6 阶段管道总控 + 持续知识代谢**、**多模型 / 本机 CLI 智能体混合圆桌**、**科研头脑风暴孵化器**、**自主探索与实验复现**、**发表级论文工坊 2.0（科研图件管理 + 视觉读图 + 图文联合 LaTeX 起草 + 数值/BibTeX 独立审稿核验）**，以及**内置 Mol\* 3D 分子、医学体数据 MPR、3D 网格、变更 Diff 与 `xterm.js` 终端的科学分屏工作台**。

---

## 整体架构与科研闭环

```mermaid
flowchart LR
  P["项目总控 · 6 阶段管道\n(Scientify × Novix)"]
  BS["01 选题头脑风暴\n假说发散 · 对抗审稿 · Elo 演化"]
  LIT["02 文献综述\nOpenAlex · arXiv · PubMed · CrossRef"]
  EXP["03 计算 / 实验验证\nProbeLab Agent · CLI Agents · 5-Agent"]
  FIG["04 数据图资产\nFig 1..N · CSV 真相 · 视觉 FDV"]
  PAP["05 论文定稿\n图文联合 LaTeX · 独立审稿 · BibTeX 校验"]
  SUB["06 投稿清单\n8 项自动/人工核验 · ZIP 导出"]
  KM[("持续知识代谢库\n已验证结论 · 文献证据 · 避坑约束 · 方法共识\nknowledge_metabolism.md")]
  SHIELD{"科研隐私护盾\n纯本地隔离 / 脱敏代理 / 标准直连"}

  P --> BS --> LIT --> EXP --> FIG --> PAP --> SUB
  BS -. 零点击自动代谢 .-> KM
  LIT -. 零点击自动代谢 .-> KM
  EXP -. 失败报错/定量输出 .-> KM
  FIG -. 图件/CSV 真相 .-> KM
  PAP -. 审稿问题/校验引文 .-> KM
  KM -. 自动注入上下文 .-> BS
  KM -. 自动注入上下文 .-> EXP
  KM -. 自动注入与数值真相池 .-> PAP
  SHIELD -. 全链路保护 .-> BS
  SHIELD -. 全链路保护 .-> EXP
  SHIELD -. 全链路保护 .-> PAP
```

---

## 核心功能模块

### 1. 项目总控与持续知识代谢（`项目总控` · Scientify × Novix 风格）
- **6 阶段项目全流程看板**：实时聚合项目下真实的头脑风暴、文献证据、对话/实验、数据图件、LaTeX 手稿与投稿合规状态，支持人工覆写阶段状态（`自动推断 / 进行中 / 已完成 / 受阻`）、记录里程碑备注，以及**点击具体产物深链直达**对应会话、手稿或图件。
- **8 项交互式投稿合规清单**：自动联动论文审稿报告、图件引用完整性、原始 CSV 数值核验、BibTeX 双源校验、复现归档与 `main.pdf` 编译结果；支持单条精准覆写与一键「恢复自动」，互不冻结。
- **跨会话持续知识代谢（Continuous Knowledge Metabolism）**：
  - 自动沉淀 4 类带溯源与置信度的知识卡：**已验证结论 (`verified_finding`)**、**文献证据卡 (`literature_evidence`)**、**失败实验教训与负向避坑约束 (`failure_lesson` + `avoid_rule`)**、**方法与方向共识 (`method_decision`)**。
  - **零点击增量触发**：`/search`、`/analyze`、对话工具/CLI 执行结果、多模型圆桌共识、头脑风暴锁定/审稿、论文图件 CSV/视觉读图/独立审稿/BibTeX 校验完成后自动代谢并基于 SHA-256 指纹幂等去重。
  - **跨模块自动注入与透明预览**：支持一键开关跨会话注入，提供「**注入预览**」抽屉实时查看并复制注入给 **对话/CLI**、**头脑风暴** 与 **论文工坊 2.0** 的精确提示词与字符预算，并同步写入 `<项目工作区>/knowledge_metabolism.md` 供本机 CLI 智能体直接读取。
  - **隐私保护 AI 深度提炼**：可在隐私护盾保护下调用大模型综合跨会话洞察并归档冗余卡片（严格保护置顶卡片不被自动替代）。
  - **卡片内联编辑与证据溯源**：支持内联编辑并自动重提定量 `metrics`、折叠展开原始 `evidence` 溯源、按类型/置顶/关键词筛选，以及一键送入头脑风暴或论文工坊。

### 2. 统一模型池、本机 CLI 智能体与混合圆桌（Traycer × ORCA 风格）
- **自适应悬浮模型与引擎选择器**：自动检测视口上下空间切换弹出方向，左侧官方 SVG 图标栏一键切换：
  - **ProbeLab 原生科研智能体（Claude Code 级能力）**：内置 `update_plan`、`inspect_environment`、`glob_files`、`grep_files`、`edit_file`、`run_python`、`run_shell` 等工具与 3 级权限护栏（`逐次审批` / `工作区自主` / `完全权限`），支持实时命令输出流与精确 Diff 展示。
  - **本机 CLI 智能体统一接入**：自动探测并调用本机已安装的 **Claude Code**、**Codex CLI**、**OpenCode**、**Pi**、**Gemini CLI**、**AGY** 及自定义 CLI，支持自定义密钥/路径、磁吸式思考强度滑块（`Low / Med / High / Max`）、可选 Git Worktree 隔离，以及自动注入 **ProbeLab Bridge** 规范将 CLI 产出的图表、3D 结构与数据表回流至分屏工作台。
  - **多模型池与双场景多 Agent 圆桌**：支持同时配置 DeepSeek、OpenAI、Anthropic、Gemini、本地 Ollama/vLLM 等多套模型配置；可在**普通对话**与**头脑风暴**中发起「多模型 + 多本机 CLI」混合圆桌，执行独立阐述 → 交叉质询 → 综合裁决。

### 3. 发表级论文工坊 2.0（`论文工坊` · 对标 Scientify）
- **科研数据图资产库（Figure Manager）**：支持批量上传实验数据图（`PNG / JPG / SVG / PDF / TIFF`）与原始实验数据表（`CSV / TSV`），管理 `Fig 1..N` 排序、子图标注（`a/b/c`）、单双栏跨栏设置（`figure` / `figure*`）、图注与核心定量结论，重命名标签时自动联动同步正文 `\label` 与 `\ref`。
- **隐私保护视觉读图（Vision FDV）与图文联合起草**：在隐私护盾保护下解析真实图件并提取结构化图表趋势与数值，结合原始 CSV 真相直接起草 `Results & Discussion` 或全篇标准 LaTeX（自动生成 `\begin{figure}`、`\includegraphics`、`\label`、`\ref` 与单双栏版式）。
- **独立审稿核验与 BibTeX 反虚构校验**：
  - 确定性审稿器逐条比对正文数值与原始 CSV（含自动派生差值/倍数）及项目活跃知识卡真相池，拦截无依据数值（`UNGROUNDED_NUMBER`）、统计学越界（`p > 1`、`R² > 1`、百分比 `> 100%`）、悬空 `\ref`/`\cite` 与缺失必备章节。
  - 双源 BibTeX 校验器通过 **CrossRef + OpenAlex** 核实参考文献，精准拦截虚构（`fabricated`）、撤稿（`retracted`）与元数据错配（`mismatch`），提供一键修复替换与在线检索添加 BibTeX。
- **一键编译、投稿 ZIP 与沙盒会话移交**：支持本机 LaTeX 编译预览、导出无残留孤儿文件的完整投稿 ZIP，以及将 `main.tex`、图件和原始 CSV 沙盒移交至对话工作区继续深度修改。

### 4. 科研头脑风暴孵化器（`头脑风暴` · TapNow × Google AI Co-Scientist）
- 支持 5 种创新思维透镜（多维发散、跨学科迁移、第一性原理、反向质疑、瓶颈突破）与公开文献实时查新锚定。
- 交互式方向择优卡片 + 虚拟审稿对抗 Elo 排位 + 多方向交叉演化融合 + 多模型圆桌质询。
- 右侧同步维护结构化 `brainstorm.md` 活文档（支持按章节定向讨论与直接编辑），锁定假说后一键流转至专注科研、自主探索树、论文工坊或科研绘图。

### 5. 科研数据隐私护盾（`Research Privacy Shield`）
- **三种可切换隐私模式**：
  - `纯本地硬隔离 (local_only)`：硬拦截一切发往非本机/非局域网云端接口的请求（返回 `403`），仅允许本机 Ollama / vLLM / LM Studio 或完全离线能力。
  - `隐私护盾脱敏 (shield)`：云端发送前自动脱敏本机路径、密钥、邮箱、手机号、患者/样本 PII、自定义科研敏感词与分子/序列代号，并在流式响应返回时本地自动还原，同时附带防训练/零留存请求头与完整脱敏审计日志。
  - `标准直连 (standard)`：不改写请求内容，保留标准云端直连体验。

### 6. 自主探索、实验复现、科研绘图、技能中心与科学分屏工作台
- **自主探索与全文复现**：5-Agent 闭环、研究方向探索树、定时文献追踪（`BackgroundWatch`），以及 PDF/OCR 提取、PCA/相关系数复算与监督训练复现实验室。
- **科研绘图与离线矢量化**：独立生图模型轨道，支持学术机制图生成与**免密钥本地光栅图转可编辑 SVG 矢量化**。
- **标准技能中心 (`Skills Lab`)**：支持本地 `SKILL.md` 目录挂载、GitHub 拉取预览与 ZIP 导入管理。
- **可拖拽科学分屏工作台**：内置 **Mol\* 3D 分子结构**（`.pdb/.cif/.mmcif/.sdf/.mol2`）、**医学体数据 3 平面 MPR**（DICOM / NIfTI）、**Three.js 3D 网格**（`.stl/.obj/.ply`）、**内置 `xterm.js` WebSocket 终端**，以及 Markdown（KaTeX + Mermaid + `.docx` 导出）、PPTX 矢量预览、SVG 编辑器、表格可视化、FASTA 序列与 PDF 预览。
- **高度可定制极简界面**：内置 6 套配色主题、任意自选强调色与底色、全局字号缩放、自定义品牌与欢迎语、粒子点阵开屏过渡与 `Ctrl+K` 全局命令面板。

### 7. Alma 风格科研智能体 Harness（统帅编排 · 独立盲审 · 科研看板 · 跨智能体交接 · 丝滑设置中心）
- **双模侧边栏（`科研` ↔ `调度` · `Ctrl+Shift+A`）**：一键切换科研目录与多 Agent / CLI 实时调度台（按 `待你审批` → `运行中` → `最近完成` 优先级展示，支持在侧栏直接放行/拒绝命令审批与一键唤起本机 CLI）。
- **统帅编排（`Lead Mode`）与 `--isolated` 独立盲审隔离**：
  - 任意主线程可一键打开右侧「统帅编排」抽屉，并行派发子线程至 ProbeLab 主模型、模型池或任意本机 CLI（内置「红队盲审审稿人」「对照实验执行员」「文献反例检索员」快捷角色）。
  - 启用 `--isolated` 独立盲审隔离时，后端全链路屏蔽项目知识代谢记忆、父线程先验结论与自动记忆回写，确保审稿与红队复核零先验偏见；侧边栏自动以父子缩进树与紫色 `盲审` 徽章展示，并实时生成 `<lead-report>` 汇报一键带回主线程综合。
- **科研看板（`科研看板` · Research Board）**：四列多智能体并发看板（`待办 To do` → `进行中 In progress` → `审阅 Review` → `完成 Done`），每张卡片绑定独立线程与执行引擎；启动即入「进行中」，结束自动捕获摘要转入「审阅」，支持原位打回返工、接受完成与一键「收拢活跃线程 (Gather)」。
- **跨智能体接力交接（`Handoff`）**：一键提炼当前线程上下文与工作区路径，无缝移交至 Claude Code / Codex / OpenCode / Pi / 其他模型继续接力（同样支持 `--isolated` 盲审交接）。
- **科研 `@` 引用图、上下文占用环、实时纠偏与旁白研究**：
  - 输入 `@` 即时检索并引用知识卡、工作区文件、论文、图件、头脑风暴、历史会话、本机 CLI 与技能，发送时自动注入结构化 `<referenced_objects>` 上下文。
  - 任务运行中支持 **实时纠偏 (`Steer`)** 注入下一轮指令、**按会话隔离排队 (`Queue`)**、`Ctrl+S` 暂存草稿、`Ctrl+Alt+S` 旁白研究抽屉（支持切换模型池，不污染主实验流）、上下文占用环与工作区变更 `Changes` Diff 标签。
- **Alma 级丝滑设置中心（`Ctrl+,`）与增强命令面板（`Ctrl+K`）**：宽敞双栏设置中心配备顶部实时关键词搜索、分组导航与平滑过渡动效，新增「快捷键总览」页；`Ctrl+K` 支持方向键导航与主题/调度台/旁白/设置项瞬时直达。
- **科研冲刺中心（`科研冲刺` · Missions 冲刺契约与独立盲审验收）**：
  - 将跨天科研课题拆解为阶段性冲刺（内置「完整实验验证与投稿」「论文复现与消融」「自定义」模板），支持分别指定执行引擎（Generator）与独立盲审引擎（Evaluator）。
  - 每个 Sprint 执行前签署版本化 **验收契约 (`Sprint Contract`)**，执行后交由完全隔离（`--isolated`）的 **独立盲审验收官** 逐条评分（支持隐私护盾保护下的模型盲审、免密钥确定性科学核验与人工裁定），未通过则携反馈自动进入返工，验收通过后**自动沉淀至项目知识代谢**。
- **实验方案行内批注与 DAG 编排（`方案编排` · Plan Weave）**：
  - 支持像代码 PR Review 一样点击实验方案任意行挂载逐行批注（`必须修改` / `建议优化` / `待澄清`），并一键按批注自动修订升级方案版本（`v1 → v2…`）。
  - 所有方案与 DAG 块持久化落盘至 `<项目目录>/.probelab/plans/<plan_id>/`（`plan.json / plan.md / state.json`），支持 `implementation` / `review (--isolated)` 块依赖门控、`maxReviewCycles` 审阅打回返工、一键导出为科研看板，并接入 `@` 科研引用图（`probelab://mission/...`、`probelab://plan/...`）。
- **生产级科研 Harness 基础设施（设置中心 · `Ctrl+,`）**：
  - **MCP Server 管理器（`MCP 工具服务`）**：支持标准 JSON-RPC 2.0 `stdio` 与 `HTTP/SSE` 传输、自动 `initialize → tools/list` 工具发现与 `mcp__<服务>__<工具>` 原生智能体自动注入；所有非本机 HTTP/SSE 地址均受科研隐私护盾强制监管（纯本地模式返回 `403` 硬拦截）。
  - **轻量 Tool Model 成本分流 & 用量仪表盘（`分流与用量`）**：为知识代谢提炼、旁白研究、方案修订等轻任务指定低成本/本机模型，并实时统计全链路原生模型与 CLI 的 Token 消耗、估算费用（本机模型计 `$0`）与隐私护盾脱敏次数。
  - **只写不回显 Secrets 保险箱（`Secrets 保险箱`）**：采用本机独立随机密钥加密落盘，API 永不回显明文；支持 `${SECRET:NAME}` 服务端安全注入 MCP/Hooks/脚本环境，并自动对工具和钩子输出执行密钥回漏打码。
  - **生命周期 Hooks 引擎（`生命周期 Hooks`）**：支持 `pre_turn / post_turn / pre_tool / post_tool / post_sprint_pass` 科研脚本钩子、正则匹配过滤、可选门控拦截（`fail_open=false`）与设置内一键试跑。

---

## 快速开始

### 环境要求
- **Python 3.11+**（推荐 3.12 / 3.14）
- **Node.js 20+** 与 **npm**（仅前端重新构建或开发模式需要）
- 可选：本机安装 **Ollama / vLLM**（纯本地科研推理）、**TeX Live / MiKTeX**（论文 LaTeX 本地编译 PDF）、或 **Claude Code / Codex / OpenCode / Pi / Gemini CLI**（CLI 智能体统一调度）

### 首次安装依赖

```powershell
# 1. 克隆仓库
git clone https://github.com/Kyriejian/ProbeLab.git
cd ProbeLab

# 2. 创建后端虚拟环境并安装 Python 依赖
python -m venv backend\.venv
backend\.venv\Scripts\pip.exe install -r backend\requirements.txt

# 3. 安装前端依赖并构建静态产物
npm --prefix frontend install
npm --prefix frontend run build
```

### 启动方式

```powershell
# 方式一：桌面独立窗口模式（推荐，Windows）
.\ProbeLab-Desktop.bat

# 方式二：普通浏览器模式（默认 http://127.0.0.1:8765）
.\start.bat

# 方式三：开发热重载模式（后端 :8765，前端 :5173）
.\start.ps1 -Dev

# 方式四：手动启动后端（跨平台通用）
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

---

## 免 API Key 离线可用能力

即使暂未配置任何云端大模型 API Key，ProbeLab 仍可开箱即用以下本地与公开科研能力：
- **公开文献检索（`/search`）**：直连 OpenAlex、arXiv、PubMed、CrossRef 并自动沉淀文献证据卡。
- **本地表格统计分析（`/analyze`）**：对 CSV / TSV 执行描述统计与分布画像。
- **项目总控与持续知识代谢**：6 阶段科研管道追踪、投稿清单自检、确定性资产代谢同步与 Markdown 台账导出。
- **论文工坊 2.0 本地工具链**：科研图件库管理、原始 CSV 真相提取、确定性数值/统计审稿校验、CrossRef + OpenAlex 双源 BibTeX 反虚构校验、本机 LaTeX 编译与投稿 ZIP 导出。
- **结构化头脑风暴**：文献缺口锚定、多视角候选方向发散、离线严谨度评估与 `brainstorm.md` 活文档维护。
- **离线光栅图转 SVG 矢量化** & **3D 分子 / 医学影像 / 网格 / 表格 / PPTX / 终端科学分屏工作台**。

---

## 目录结构

```text
ProbeLab/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI 主入口（会话、项目管道、知识代谢、论文工坊、头脑风暴、CLI、文件与终端 WS）
│   │   ├── storage.py               # SQLite 持久化（项目、会话、论文、图件、项目管道与知识卡）
│   │   ├── config.py                # 双轨模型、多模型池、CLI 智能体、外观与隐私护盾配置
│   │   ├── agents/
│   │   │   ├── mcp_manager.py       # Round 5D: 标准 stdio / HTTP·SSE MCP 管理器与原生 Agent 工具注入
│   │   │   ├── infra.py             # Round 5D: 只写不回显 Secrets 保险箱、Token/费用统计与生命周期 Hooks
│   │   │   ├── missions.py          # Round 5C: 科研冲刺 Missions、版本化验收契约与 --isolated 独立盲审评分
│   │   │   ├── plan_weave.py        # Round 5C: 实验方案逐行行内批注、自动修订与文件落盘 DAG 门控
│   │   │   ├── orchestrator.py      # Round 5B: 统帅 Lead 编排、--isolated 盲审隔离、科研看板与跨智能体 Handoff
│   │   │   ├── harness.py           # Round 5A: 统一 @ 引用图、Herdr 调度台、上下文环、Side Chat 与工作区 Changes Diff
│   │   │   ├── project_hub.py       # Round 4/4.5: 6 阶段项目管道与持续知识代谢引擎
│   │   │   ├── paper_studio.py      # Round 3/3.5: 论文工坊 2.0 图件管理、视觉 FDV、图文起草与 ZIP 打包
│   │   │   ├── paper_audit.py       # Round 3/3.5: 独立审稿数值核验、StatCheck 与双源 BibTeX 反虚构校验
│   │   │   ├── brainstorm.py        # 头脑风暴工作台（发散、审稿 Elo、融合演化、圆桌与活文档）
│   │   │   ├── council.py           # 多模型 + 本机 CLI 混合圆桌讨论引擎
│   │   │   ├── cli_agents.py        # Claude Code / Codex / OpenCode / Pi / Gemini / AGY 探测与执行桥接
│   │   │   ├── privacy.py           # 科研数据隐私护盾（纯本地隔离、脱敏与流式还原、审计日志）
│   │   │   ├── runtime.py           # ProbeLab 原生自主智能体、5-Agent 闭环与知识代谢钩子
│   │   │   ├── tools.py             # Claude-Code 级工作区工具（glob/grep/edit/python/shell/plan/env）
│   │   │   └── ...                  # 文献检索、全文复现、研究树、定时监测与技能解析
│   │   └── preview/                 # 医学影像体数据、PPTX、SVG 矢量化与导出引擎
│   ├── tests/                       # 175 项全量自动化测试（覆盖核心、R1–R4.5、复现与定时监测）
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.tsx                  # 主界面、极简侧边栏、浮窗组合输入与分屏布局
│   │   ├── pages/
│   │   │   ├── ProjectHub.tsx       # 项目总控台（6 阶段管道、投稿清单、持续知识代谢库与注入预览）
│   │   │   ├── BrainstormStudio.tsx # 科研头脑风暴工作台
│   │   │   ├── PaperStudio.tsx      # 论文工坊 2.0（图件库、读图、LaTeX 联合起草、审稿与 BibTeX 校验）
│   │   │   ├── ImageStudio.tsx      # 科研绘图与离线 SVG 矢量化
│   │   │   └── SkillsLab.tsx        # 标准 SKILL.md 技能中心
│   │   └── components/              # RuntimeModelPicker、SplitFileWorkbench、Mol*/MPR/Mesh/xterm、SettingsModal 等
│   └── package.json
├── skills/                          # 内置科研技能包目录
├── ProbeLab-Desktop.bat             # Windows 独立桌面应用启动脚本
├── start.bat / start.ps1            # Windows 服务启动与开发热重载脚本
└── LICENSE
```

---

## 测试与构建

```powershell
# 运行后端全量自动化测试（175 passed）
backend\.venv\Scripts\python.exe -m pytest -v backend\tests

# 前端 TypeScript 类型检查与 Vite 生产构建
npm --prefix frontend run build
```

---

## 版本演进里程碑

| 阶段 | 核心交付 |
| --- | --- |
| **Base & Phase 2** | 极简可定制桌面 UI、开屏动画、Mol\* 3D 分子、DICOM/NIfTI MPR、Three.js 3D 网格与 `xterm.js` 内置终端 |
| **Brainstorm Studio** | TapNow × AI Co-Scientist 科研头脑风暴孵化器、虚拟审稿 Elo 与实时 `brainstorm.md` |
| **Round 1 (`cb197f6`)** | 多模型池、双场景多模型圆桌讨论与三档科研数据隐私护盾 |
| **Round 2 / 2.5 (`71a1dcf` → `bbaab78`)** | Traycer 级自适应 CLI/API 模型选择器、官方 SVG 图标、磁吸思考滑块、ProbeLab Bridge 与 Claude-Code 级原生 Agent |
| **Round 3 / 3.5 (`71d6a61` → `de9862c`)** | 论文工坊 2.0：科研图件资产库、隐私保护视觉读图、图文联合 LaTeX 起草、数值/统计独立审稿、双源 BibTeX 反虚构校验与沙盒会话移交 |
| **Round 4 / 4.5 (`58d7c54` → `b16991d`)** | Scientify × Novix 6 阶段项目管道总控、8 项自动联动投稿清单、全模块零点击持续知识代谢、实时上下文注入预览、卡片内联编辑与跨模块深链直达 |
| **Round 5A (Alma Harness Shell)** | 借鉴 Alma 架构落地科研 Harness 交互壳：双态侧边栏（`科研 / 调度`，`Ctrl+Shift+A`）、会话置顶与收藏、统一 `@` 科研对象双链引用（`probelab://kind/id`）、上下文环形用量器、运行中 Steer 实时纠偏与排队、草稿暂存、`Side Chat` 旁白研究抽屉（`Ctrl+Alt+S`）与右侧 `变更 (Changes / Diff)` 标签页 |

---

## 隐私与仓库安全

- 本地 API 密钥、SQLite 会话数据库与项目工作区均存放在 `runtime/` 与 `workspaces/` 目录（已由 `.gitignore` 严格忽略，绝不随代码提交）。
- 建议处理未发表手稿或敏感实验数据时，在顶部状态栏将隐私模式切换为 **`隐私护盾`** 或 **`纯本地隔离`**。
