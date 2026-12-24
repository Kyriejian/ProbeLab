# DeepLab 1.4.0 · 第五轮验证记录

## 使用方法

打开 [工作台](http://127.0.0.1:8767/) 或双击 [DeepLab-Research.bat](../DeepLab-Research.bat)。在 Auto-Discovery → 后台持续探索 → 设置与历史中添加计划。服务关闭时不执行定时任务，恢复服务后处理到期计划。日常工作区本次未启用计划。

| 需求 | 设置和结果 |
| --- | --- |
| 无云端调用的题录核验 | 选择「监测文献」，填公开 DOI 或关键词，勾选 Crossref、OpenAlex 和「本机 Qwen 核验 DOI 题录」，再勾选授权。开启后可点「立即刷新」。模型选择匹配记录，程序复核和交付。 |
| 云端自主研究 | 保留所选 API 模型，按需启用首个新候选自动执行。频繁限流时可从请求间隔 65 秒起试。串行任务支持单独勾选冷却后自动恢复一次。 |
| 只看推荐 | 不授权自动执行。使用本地模板无需模型，公开检索需要联网，模型生成选题每次刷新调用一次全局模型。 |
| 查看结果 | 从「设置与历史」打开关联任务。在会话工作区的 `literature/` 下查原始题录、BibTeX 和检索记录，在 `runs/` 下查报告、过程记录和证据清单。 |

本机模式只核查带 DOI 的首个新候选，无 DOI 时留下候选并提示。它向选定的文献库发送查询。题录匹配、逐字段比较与报告生成在本机完成。文献标题、作者或卷期一致无法证明研究结论可靠。已有计划保留原选项，不静默切换模型。

## 本次验证

88 项后端测试通过，存在一条 Starlette 测试客户端弃用提示。TypeScript 检查和前端生产构建通过，部分前端资源分块超过 500 kB。服务已通过本机健康检查。

两次完成的实验均使用独立工作区、实际 HTTP 检索和已校验的本机 Qwen 权重。测试将首次及第二次刷新时间提前到已到期，由 FastAPI 服务的实际调度器轮询。没有等待两个完整的 15 分钟生产间隔，也未测试关机期间执行。两次实验的首次刷新均自动派发 1 个新候选，第二次均新增 0 个。每个实验只调用 1 次本机模型，生成 1 个待审批的后续选题。没有给测试进程配置云端密钥。

| 公开文献 | 交付和判定 |
| --- | --- |
| [Random Forests](https://doi.org/10.1023/A:1010933404324) | [报告](../runtime/live-tests/5caedd5bb4/workspaces/default/task_8473e785/runs/6efab1e2f1c7/report.md) · [证据](../runtime/live-tests/5caedd5bb4/workspaces/default/task_8473e785/runs/6efab1e2f1c7/manifest.json) · [调度记录](../runtime/live-tests/5caedd5bb4/watch.json)。主任务 11.5 秒，3 条证据，Crossref 与 OpenAlex 的 8 项字段相符。 |
| [Why Most Published Research Findings Are False](https://journals.plos.org/plosmedicine/article?id=10.1371/journal.pmed.0020124) | [报告](../runtime/live-tests/55a96c8f1a/workspaces/default/task_0d5eeeb6/runs/01345d366685/report.md) · [证据](../runtime/live-tests/55a96c8f1a/workspaces/default/task_0d5eeeb6/runs/01345d366685/manifest.json) · [调度记录](../runtime/live-tests/55a96c8f1a/watch.json)。主任务 12.4 秒，4 条证据，8 项字段相符。原文与[更正通知](https://doi.org/10.1371/journal.pmed.1004085)双向关联已确认。更正对原文结论的影响待人工核查。 |

[本机核验实现](../backend/app/agents/doi_review.py) 将 Crossref 的 DOI 解析和书目信息检索分开。模型只按题名、作者、年份和期刊等信息匹配，允许选 0 表示没有匹配。程序用未传入模型的 DOI 复核，并比对题名、作者、年份、刊名、卷、期、页码。前五项必需，卷期页码缺失会标明，明确冲突拒绝通过。额外索引与主记录分开比对，缺失时不声称跨库确认。最多追查 3 条更新通知，检查目标 DOI 的反向记录。出现撤稿、撤回、关注声明或未确认的更新会阻止自动通过。没有查到标记不能排除其他更正。作者列表截断、拼写差异与不同索引覆盖范围仍可能导致需要人工判断。

## 云端限流

已配置的 `auto/deepseek-v4.1-flash-free` 在[隔离测试](../runtime/live-tests/5271490826/cooldown.json)中累计 5 次返回 429。最后两次均给出 60 秒的等待提示，未能确定配额重置周期或代理上游的具体限制。最初 3 次后停止，冷却后恢复时旧断点没有新版标记，多发了 1 次请求。已停止该实验、保留断点并修正兼容性。未修改密钥或切换到其他云端账户。云端多阶段任务仍未完成。

- [请求节流](../backend/app/agents/pacing.py) 在同一服务事件循环内，按服务类型、接口地址和模型共享请求时间。多个项目和并行分支等待时会再次核对时间，等待不扣调用预算。进程重启不会保留内存中的共享队列，研究断点会保留该任务的重试时间。
- [接口处理](../backend/app/agents/llm_client.py) 区分 HTTP 限流、成功响应内嵌错误、明确的每日额度和其他暂时故障。云端后台请求优先采用非流式，空响应仅尝试一次切换，所有尝试计入预算。429 依次采用 60、120、240 秒冷却，并尊重更长的服务商等待提示。每日限额和账户余额不足不自动重试。
- [调度器](../backend/app/agents/background.py) 只自动恢复已明确授权、仍为最近一条消息、未切换模型、预算足够的串行限流任务。最多一次，沿用原运行编号和证据，再收到 429 就停止。重新保存或关闭计划会取消待恢复项。旧断点缺少恢复标记时会检查限流记录。数据库限流单独报告。
- 以上措施控制调用节奏，无法提高上游配额。本机模式专用于公开题录核验，不承担云端通用研究推理。当前没有启用长期后台调用。

## REA 对照

| 范围 | 观察与本地对应 | 仍未知 |
| --- | --- | --- |
| [DeepLab 静态证据](../runtime/rea-round5.json) · `ev_c46afba70f5cf70470a95e9bca84ca67e7bb4266baca51c11fdcd4e18fd7d07d` | 在 64 个相关文件中选取 local_orchestrator、service_recovery_main、conversation_models 和 model_catalog_ui 四个脚本，21,027 个 AST 节点，33 个分析发现，0 个解析错误。local_orchestrator.js 第 759、788–811、931 行显示可重试状态、请求传输方式、重试次数和资料源限流等界面行为。本地增加了对应状态、倒计时及退避记录。 | 其余 60 个文件未做本轮语义分析。客户端静态信息不能证明云端具体退避算法。 |
| [Novix 公开页证据](../runtime/rea-round5-novix.json) · `ev_d0dee7b39157c2cb545dbaefa257d807dccb2b7e25e3ce02d109c62e31744594` | [公开聊天页](https://novix.science/chat)中可见三类工作区，点击 Auto-Discovery 弹出登录窗口。结合[上一轮登录界面对照](REA-round4.md)，本地保留候选审批、探索树、项目计划和后续选题。 | 本轮未进入付费后台。未验证原站如何挑选候选、分配模型或限制费用。 |
| [本地浏览器证据](../runtime/rea-round5-ui.json) · `ev_29cf11b10038561747feca380dd7603d8125c15d779533c50c033cc81faf4546` | [测试场景](../backend/tests/browser/round5-doi.json)含 15 个动作和初始页面共 16 个采集步骤。无云端密钥的界面完成启用、手动刷新、实际本地核验、关闭计划、打开已通过的报告。 | 只覆盖本机 Windows 浏览器此次流程。 |

## 运行组件与复验

本机使用 [Qwen2.5-0.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) 和 [llama.cpp b13544 Windows CPU](https://github.com/ggml-org/llama.cpp/releases/tag/b13544)。权重、压缩包和运行文件仅保存在工程的 `runtime/optional-model`，不安装系统服务。可选[安装脚本](../backend/install_doi_cpu.py)固定版本并校验 SHA-256，运行前还会校验权重和可执行文件。本机已安装，新机器需 Windows x64 和项目 Python 环境。以下后两项复验会访问公开文献库。

```powershell
rtk proxy backend\.venv\Scripts\python.exe backend\install_doi_cpu.py
rtk proxy backend\.venv\Scripts\python.exe -m pytest -q backend/tests -o pythonpath=backend
rtk proxy npm.cmd --prefix frontend run build
rtk proxy backend\.venv\Scripts\python.exe backend\tests\live_research.py --run watch --compact-doi --crosscheck --interval 0
rtk proxy backend\.venv\Scripts\python.exe backend\tests\live_research.py --run watch --compact-doi --crosscheck --interval 0 --correction
```

`runtime` 下的验证记录和模型不纳入源码管理。不要对外共享日常配置、测试数据库或未检查的运行记录。
