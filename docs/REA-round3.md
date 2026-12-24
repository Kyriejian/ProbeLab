# DeepLab 1.2 自主科研闭环 · 第三轮对照记录

## 本地试用

双击 [DeepLab-Research.bat](../DeepLab-Research.bat) 或打开运行中的 [8767 工作台](http://127.0.0.1:8767/)。本轮使用独立数据目录 `runtime/research`，没有改动原版安装、桌面快捷方式、旧会话和原站账号。模型接口需要在该工作区配置，原站登录不会给本地服务提供密钥。

1. 进入 Auto-Discovery，打开「研究探索空间」，填写主题后点击「本地生成候选」。可在 Roam 中选择分支，在 Pilot 里采用并编辑。也可以跳过候选直接编写任务。上传一份不含敏感信息的 CSV。可试用研究目标「检查每列缺失率，比较删除缺失行前后的均值，并列出不能由当前数据推出的结论」。
2. 填写验收标准「给出样本数、统计表、核算步骤和局限，标明证据编号」。勾选「计划完成后暂停」，检查方案后在进度卡里补充意见并继续。只有当前会话最后一条未结束的研究回复能恢复。发送新问题前请先处理暂停中的任务。
3. 已有明确方案时，在 Focused Research 的执行策略中选 Loop，发送时逐行核对自定义清单，确认后开始。可以指定同一模型接口下的另一个复核模型。默认每个角色使用当前模型，按阶段顺序执行。上下文包含用户任务、前序阶段摘要和工具记录。
4. 点击消息中的文件卡片。每次完成或部分交付都会在会话的 `runs/<独立目录>/` 下保存报告、阶段记录和证据清单。未配置模型时可直接运行 `/analyze` 和 `/search`，这两条指令不启动科研闭环。

## 采集依据

| 证据 | 实际观测 | 边界 |
| --- | --- | --- |
| [原版 DeepLab 静态语义分析](../runtime/rea-round3.json) · `ev_1d5b6f879647804efda5c72dc7626cef7b05ce62fd851a78321f3d2c26e44221` | REA 从 ExternalAPI 清单选取 local_runner.mjs、local_orchestrator.js、conversation_models.js。语法树访问 17719 个节点，三个文件均解析成功 | 其余 61 个文件未纳入本次语义分析。静态证据不能证明后台实际执行策略或服务质量 |
| [Novix 聊天页](https://novix.science/chat) 与 [上轮 REA 操作链](../runtime/rea-auto.json) · `ev_672abcaaa7d6e512a78d1cff3b5fd403921679bf2ca357ab1beec14e5ac9a87a` | 未登录时 Loop 禁用，探索需要登录。本轮稍后通过浏览器已有登录会话核对引导、上下文设置和 Loop 菜单，见下表 | 没有保存原站账户页面快照、导入个人资料、提交研究、启动建模或购买服务。任务选择恢复为原来的 Auto。以下角色数、轮次和判定规则为本地工程设计 |
| [探索树闭环验收](../runtime/rea-round3-followup.json) · `ev_c8ee72b0e9550a1ff252dbc80a996f9be3a0fd5119051b980a1511085bc1dad8` | REA 采集 17 个步骤全部完成。生成五项候选，查看树、审批、暂停、恢复、修订、交付，重新打开看到第六个分支为待审批的复现建议 | 临时实例 18767，固定模型响应。对应[执行脚本](../backend/tests/browser/round3-followup.json) |
| [Loop 清单验收](../runtime/rea-round3-check.json) · `ev_39846d564006f23b656f9af72d336507a0a28004a8a412d639defd0a0754a6af` | 18768 临时实例，8 个步骤完成。输入两项清单、确认执行，首轮修订、次轮通过 | 使用脚本化模型回复和真实文件统计。逐项证据拦截另有后端测试 |
| [第三轮界面验收](../runtime/rea-round3-ui.json) · `ev_3f4f9941a1669001abe3053a1f90996b257cee876a2658c875e66d292e812342` | REA 在 8767 核对了填写验收标准、勾选暂停、切换到 Focused Research 和选择 Loop，8 个步骤完成 | 无模型任务提交 |
| [浏览器闭环验收](../runtime/rea-round3-flow.json) · `ev_a40e4f549eafcf63aa51c60c45a27e883fa54b3609481c6e98385448663b359f` | 18767 临时实例，10 个步骤完成。计划后暂停、继续、第一次修订、第二次通过，界面可见 10 次模型调用、2 条证据与三份交付文件 | 使用合成 CSV 和脚本化模型响应。真实工作台执行读写、统计、数据库存储和界面更新。测试服务已自行退出 |

以上原始证据文件位于本机忽略提交的 runtime 目录。初始快捷方式、各工作区和各检索源的证据见[第二轮记录](REA-handoff.md)。

## Novix 登录后可见功能对照

本轮只对照可见界面。登录态下采取手工记录控件名称的方式，未把账户资料写入测试脚本。实现见[探索树服务](../backend/app/agents/exploration.py)与[探索空间组件](../frontend/src/components/Exploration.tsx)。

| 实际看到的入口 | 独立版对应实现 | 验证边界 |
| --- | --- | --- |
| Auto-Discovery 展示研究探索空间、节点与连接数、引用数、任务记录。预览提供 Pilot、Roam、待审批候选及上一项和下一项 | 项目级 SQLite 探索树，Pilot 浏览、搁置、恢复、采用并编辑，Roam 查看分支、关联研究记录、从父节点扩展 | 原站观察来自初次引导和示例树。没有假定真实运行时固定生成五个任务。独立版显示资料链接数，不能当成已核实文献数 |
| 研究背景设置显示最多 30 个主题、文件投放区、5 个资料链接入口和最多 4000 字的自由输入 | 自定义主题、公开链接、附件与想法。公开链接仅作为背景文本，不自动抓取。生成模型候选时单独调用一次，发送背景、父任务及最多 6 个文件的文本摘录，每个最多 1800 字符 | 原站显示单文件 100 MB。独立版候选分析限定每个文件 16 MiB，不连接外部账户。附件归属原会话，换会话后需检查材料 |
| 页面说明可依据初始背景生成探索建议，持续刷新有升级提示 | 点击生成后本地模板或配置的模型给出候选。已采用的分支在完整或部分交付后默认产生一条复核建议，可关闭。建议等待人工审批 | 未实现后台定时刷新、自动读取其他产品历史或云端个性化建模。模型生成候选的调用独立于后续研究预算 |
| 登录后的 Task mode 将 Loop 描述为执行前检查自定义清单，选中后输入框保留 | Focused Research 选择 Loop 并发送任务，会先打开清单编辑框。确认后将 1 至 12 项清单带入计划、执行与复核，每项通过都要标注 E 编号 | 原站没有提交任务，不能验证其执行后的清单表单、内部分工或具体判断语法。本地弹窗、字段和判定方式为独立实现 |

## 原版 DeepLab 逐项核对

行号来自本机安装版本的 `ExternalAPI/local_orchestrator.js`。对应实现集中在 [调度器](../backend/app/agents/discovery.py)、[运行时](../backend/app/agents/runtime.py)、[消息总线](../backend/app/sse/bus.py) 和 [进度卡](../frontend/src/components/ResearchLoop.tsx)。

| 原版可见行为 | 本轮本地实现 | 尚有差距 |
| --- | --- | --- |
| 715–736、883–925 按计划或轮次编号续接、停止 | 每次研究绑定运行编号和助手消息，重启后标记中断，用户确认后从未完成阶段继续，已完成阶段跳过 | 未恢复模型服务端内部计算。出错阶段可能再次写文件，命令要重新批准 |
| 744–789 显示阶段及子任务的开始、重试、成功、失败和跳过 | 角色阶段、工具、暂停、失败及交付可见。研究模式对建连错误和特定临时 HTTP 状态最多尝试 3 次，收到输出后不自动重试 | 没有完整复制原版主从任务依赖图、跳过传播和并行执行。现有 Master-Worker 仍为独立模式 |
| 778–786 独立复核、返修和复验 | Auto-Discovery 多一个证据准备阶段，Loop 从计划开始。复核、方案、交付只开放读取工具。复核可指定不同模型，同一轮整改只接受一次明确判定 | 角色按顺序调度，模型间可能有共同偏差。未验证其与原版使用相同角色或模型 |
| 789–805 展示请求状态、工具与时间 | 记录总耗时、阶段用时、模型请求次数、工具输出和当前操作。暂停时长不计入运行时间 | 尚无每个并行请求独立的等待时间面板 |
| 736、756、823 的游标与去重，829–845 的最终状态和部分交付 | 消息部件按 ID 合并，重连和恢复发送快照，SQLite 保存检查点。已有输出但复核未通过时标为部分交付 | 本地 SSE 快照无法重放每个中间事件，原版游标接口没有复用 |
| 919–1005 的会话、附件、技能和事件归属 | 复用本地的会话选模、附件与技能，保留已记录的工作区文件。对可引用的本地数据文件复查大小与修改时间 | 只检查工作区内记录到的文件。元数据比较不能证明文件内容相同，无法核实外部网页此后是否变化 |

## 复核规则和限制

- 默认最多 3 轮，用户可选 1 至 6 轮。总调用数受单次研究上限及全局上限约束，重试也占用一次。一次调用并不等于一个计费单位。
- 只有唯一的 PASS 判定、引用的 E 编号均存在且至少一条来自当前轮，复核才可通过。空文件、失败调用、空检索结果和单纯写文件不作为证据。REVISE 会启动下一轮，BLOCKED、无有效判定、额度耗尽和到达轮次上限会保留部分成果。
- `report.md` 记录交付结果，`research-log.md` 记录阶段文本与用时，`manifest.json` 列出模型、复核意见、工具参数与输出摘录、已核对文件及大小。证据清单可能含本地材料，分享前请检查。界面和清单的单条工具输出最多保存 4000 字符。
- 以上校验能检查证据是否存在，结论能否从证据推出仍需科研人员核实。模型调用会把必要上下文发送到用户配置的接口。文献源开关约束专用检索工具，通用网页读取和用户批准的命令仍可能联网。

## 复验

在工程根目录执行。后端测试使用临时数据库和工作区。浏览器脚本使用本机 Chrome 安装路径。运行闭环脚本前先在另一终端启动测试服务，服务自带退出计时。

```powershell
rtk proxy npm.cmd --prefix frontend run build
rtk proxy backend\.venv\Scripts\python.exe -m pytest -q backend/tests -o pythonpath=backend
rtk proxy rea.cmd capture-browser-scenario backend/tests/browser/round3-ui.json --detail complete --json > runtime/recheck-ui.json
rtk proxy backend\.venv\Scripts\python.exe backend/tests/browser/fixture_server.py
# 在另一终端执行
rtk proxy rea.cmd capture-browser-scenario backend/tests/browser/round3-followup.json --detail complete --json > runtime/recheck-followup.json
# 单独启动 Loop 测试服务，再在另一终端执行下方采集
rtk proxy backend\.venv\Scripts\python.exe backend/tests/browser/fixture_server.py --loop
rtk proxy rea.cmd capture-browser-scenario backend/tests/browser/round3-check.json --detail complete --json > runtime/recheck-checklist.json
```

前端生产构建成功，部分可选模块仍有体积提示。后端 45 项测试通过，测试客户端有一条依赖弃用警告。包含模拟 OpenAI 兼容流式响应的工具参数分片和双模型切换测试。尚未接入真实付费模型验证研究质量，也没有提交 Novix 任务。
