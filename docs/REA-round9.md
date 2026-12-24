# DeepLab 1.8.0 · 第九轮科研工作台

[打开工作台](http://127.0.0.1:8767/) · [本机启动器](../DeepLab-Research.bat) · [上一轮操作指南](REA-round8.md) · [24 小时测试状态](http://127.0.0.1:8767/api/lab/day-test)

## 选哪个入口

| 目标 | 操作 | 支持范围 |
|---|---|---|
| 让程序从论文判断训练任务 | 全文与实验复现 → 自动复现，上传 PDF 和数据，勾选「根据论文与数据自动选择图像或文本分类实验」并选设备 | 使用可定位的文字证据决定是否启动图像残差 CNN 或 TextCNN。每个模型 10 轮，两个种子。勾选「制定计划后暂停」可在训练前检查证据 |
| 验证论文报告值 | 自动复现，不勾选迁移实验 | 延续第八轮的相关、PCA、线性方程及逐样本指标核验 |
| 训练自己的分类器 | 监督训练 → 图像分类或文本分类 → 选择论文、数据和设备 | 1 至 30 轮，样本数乘轮数不超过 30 万。保存权重、每轮损失、划分、分类混淆矩阵和逐样本预测 |
| 试用 GPU | 训练示例 → 图像分类或文本分类 → GPU · CUDA | 示例数据在当前项目，选择 CUDA 时设备不可用会明确失败 |
| 看扫描件 | 全文阅读 → 公式与表格 | 支持自动找候选，以及给定物理页码和左、上、右、下百分比坐标。带框表格请选择「数值表」并框住含边框的完整表格 |

图像包每个类别一个顶层文件夹，如 `cat/001.png` 和 `dog/002.jpg`。只接受 PNG 和 JPEG 单帧图像。ZIP 上限 16 MiB，展开总量上限 80 MiB，每张不超过 4 MiB、400 万像素。最多 5,500 个目录和文件条目。不向文件系统解压。图像等比填充至 32×32，按转换像素去重。文本用 UTF-8 CSV 或 TSV，建议使用 `text,label` 两列。中文按单字、英文按词切分，最长 80 词元，按截断后的内容去重。每次训练只用训练集建立至多 2,048 个词的词表。相同输入对应不同标签会停止。要求 2 至 32 类、每类至少 5 个样本、至少 20 个有效样本。

自动选模仅在用户勾选后运行。正文同时讨论两种任务时优先使用摘要前明确的卷积任务题名。缺少数据、仅有扫描文字、无法明确任务，或题名和数据类型矛盾时，保留原文方案或提示补充输入。实验不会自动下载并执行论文提供的脚本。不能以迁移实验的准确率代替论文原始指标。

## 训练与复核

| 公开样本实验 | 划分和轮数 | 线性基线准确率 | 深层模型准确率 | 宏平均 F1 |
|---|---|---|---|---|
| 手写数字，种子 17 | 3,823 / 1,797，10 轮 | 93.54% | 97.94% | 0.97944 |
| 手写数字，种子 73 | 3,823 / 1,797，10 轮 | 93.60% | 98.89% | 0.98891 |
| 评论分类，种子 17 | 2,384 / 595，12 轮 | 83.19% | 75.46% | 0.75450 |
| 评论分类，种子 73 | 2,384 / 595，12 轮 | 81.85% | 75.46% | 0.75447 |

- 图像使用 [UCI Optical Recognition of Handwritten Digits](https://archive.ics.uci.edu/dataset/80/optical+recognition+of+handwritten+digits)。该数据原始表示为 8×8 灰度矩阵。两次保留同一作者划分，变化的是训练随机种子。模型为两个残差块的 22,234 参数 CNN。[图像报告](../runtime/live-tests/r9-imagecnn-ddd82c93/workspaces/default/task_1bba4d71/runs/5efb0b88855e/report.md) · [图像验收](../runtime/live-tests/r9-imagecnn-ddd82c93/verification.json)
- 文本使用 [UCI Sentiment Labelled Sentences](https://archive.ics.uci.edu/dataset/331/sentiment+labelled+sentences)。原始 3,000 条，去重后 2,979 条。模型为 16 维词嵌入和 2、3、4 三种卷积窗口的 TextCNN。两轮都弱于词袋线性对照。当前结果支持保留线性模型作为更强基线，未用测试集反复挑选超参数。[文本报告](../runtime/live-tests/r9-textcnn-83a87e82/workspaces/default/task_888ff70f/runs/e6954b65a037/report.md) · [文本验收](../runtime/live-tests/r9-textcnn-83a87e82/verification.json)
- 设备为 RTX 3060 Laptop GPU。首次图像训练的 CPU 复载校验未通过。关闭 TF32 后沿用原误差标准，最终图像网络两轮留出集最大输出差不超过 0.00000477，文本网络不超过 0.00000096，类别一致。独立读取导出的预测表，按 NumPy 与标准库两条路径重新计算准确率和宏 F1。
- 任务通过暂停与恢复、两个种子、6 个有依赖的任务和 4 条证据。验证通过只表示流程和数值一致，未规定深层网络必须超过线性模型。

### 不传架构名的端到端测试

用 [He 等人的方法论文](https://openaccess.thecvf.com/content_cvpr_2016/html/He_Deep_Residual_Learning_CVPR_2016_paper.html) 和 UCI 训练集前 500 张图转换的分类 ZIP，系统从第一页识别视觉任务和残差方法。两个留出集均为 96 条，准确率 68.75% 和 65.63%，低于线性对照的 91.67% 和 95.83%。该实验的样本量、像素变换与划分均不同于上面的完整数字集实验。[自动图像实验](../runtime/live-tests/r9-auto-imagecnn-b2f52eea/verification.json)

用 [Kim 的句子分类论文](https://aclanthology.org/D14-1181/) 和 UCI 句子表，系统从题名识别文本分类，跳过了正文讨论图像分类的引用。自动实验统一训练 10 轮，准确率 74.45% 和 75.13%，低于两轮词袋对照。[自动文本实验](../runtime/live-tests/r9-auto-textcnn-264d88a2/verification.json) · [自动文本报告](../runtime/live-tests/r9-auto-textcnn-264d88a2/workspaces/default/task_14294bd3/runs/b3f22525de21/report.md)

这些是从方法论文提取线索后运行的固定架构迁移验证。没有复现原论文的完整 ImageNet 设置、预训练词向量或全部超参数。

## 扫描件结果

[Anscombe 扫描论文](https://www.sjsu.edu/faculty/gerstman/StatPrimer/anscombe1973.pdf) 第 4 页有 11 行 × 6 个数据列。程序先独立读取扫描件，对格式异常的局部数字做原图和多个阈值版本投票，至少 3 票且过半才保留新候选，记录原读数与各次置信分。上轮第 4 行第 4 列为空，本次读出 7.11。与[公开数据](../runtime/round7-public/table.csv)比对后 66 个位置都对应。结果仅限这张表。回归复算仍用原始公开数据，表格重识别不靠参考表补值。

公式由原图、去边增强图分别生成 LaTeX 候选，保存结构标记和括号配对检查。真实论文 6 个区域均有两次输出，出现了帽符号、上下标和希腊字母。第 4 页第一条线性方程两路一致。另一处图注候选与文字读数不符，保留待核状态。相同模型的两次输出一致不能证明数学表达正确。

[识别细节](../runtime/live-tests/r9-pairs-121cb5a6/workspaces/default/task_48c70c40/replications/cb4c88c6c77f/layout.json) · [表格 CSV](../runtime/live-tests/r9-pairs-121cb5a6/workspaces/default/task_48c70c40/replications/cb4c88c6c77f/table-p4-1.csv) · [统计报告](../runtime/live-tests/r9-pairs-121cb5a6/workspaces/default/task_48c70c40/runs/f554bb143257/report.md)

带框表格按横竖边界缺口推断跨行或跨列区域。当前适用于 2 至 20 列、2 至 80 行、最多 180 个位置的清晰直线网格。[人工测试卡](../runtime/live-tests/r9-table-4568b5d1/test-card.png) 正确识别一处跨两列表头及 14 个非空值，[验证记录](../runtime/live-tests/r9-table-4568b5d1/verification.json)保留了原读数。这项测试不覆盖真实跨页表格、严重倾斜、手写或复杂中文混排。

## 24 小时后台运行

[本机进度](http://127.0.0.1:8767/api/lab/day-test) · [复测记录](../runtime/live-tests/r9-day-95a0ce77/verification.json) · [复测心跳](../runtime/live-tests/r9-day-95a0ce77/events.jsonl) · [复测首轮任务报告](../runtime/live-tests/r9-day-95a0ce77/workspaces/default/task_2d95a7fb/runs/7e24b5e1f9ea/report.md)

工作台中进入 Auto-Discovery → 后台持续探索，查看顶部「24 小时独立测试」。下方开关只控制日常项目。长测为独立进程，不用模型密钥，不修改日常计划。测试会每 30 秒刷新心跳。超过 150 秒没有新心跳时面板会提示中断。请让电脑保持唤醒并保持登录，关闭浏览器不影响运行。系统睡眠、重启、退出测试进程或磁盘耗尽均可能导致本次测试不通过。未改动系统电源策略。

[第一次试跑](../runtime/live-tests/r9-day-9c4d2f18/verification.json)因公开文献源不可用，65.7 秒后停止。修复后从零开始，第一次完整长测从北京时间 2026 年 12 月 23 日 08 时 52 分 18 秒开始。运行 24 小时 2 分 37 秒，按期完成 25 次刷新，在线 23 次，本地恢复 2 次。因系统睡眠出现 691.734 秒心跳空档，连续性验收未通过。详见[第一次完整长测](../runtime/live-tests/r9-day-9bf3a7c2/report.md)和[Windows 电源日志核对](../runtime/live-tests/r9-day-9bf3a7c2/sleep-audit.md)。

复测于北京时间 12 月 24 日 08 时 57 分 50 秒启动。原心跳间隔上限保留，增加只读 [Windows 工作状态时间](https://learn.microsoft.com/en-us/windows/win32/api/realtimeapiset/nf-realtimeapiset-queryunbiasedinterrupttime) 核对，要求系统工作状态计时也满 86,400 秒。复测不阻止用户休眠。

1. 首轮手动触发 Crossref 检索，随后让应用调度器每小时自然触发，服务器的到期时间不加速。只查询 10.32614/RJ-2022-020。联网题录与本机缓存分别计数。公开源失败时仅该指定样本可复用已经逐份核验 SHA-256 的期刊 PDF 和作者 CSV。新题录不假定已被下载。
2. 首轮本机 Qwen 定位证据、双路 PCA 与相关分析、修订和复核、报告与待审批分支。下一次刷新复核首轮输入与结果，按行重采样 200 次。其余轮次验证命中同一论文时不会重复派发。没有启动无限制的模型自主循环，也没有连续 24 小时占用 GPU。
3. [测试程序](../backend/tests/soak_day.py)要求连续计时至少 86,400 秒，25 次刷新、间隔和最大心跳间隔达标、首次任务通过两轮复核、200 次重采样有效、没有重复任务或调度错误，最后关闭测试计划。本地缓存恢复会单独记录，不能视为公开库全程在线。测试退出时会在实时记录同目录写入 report.md。需要提前停止时，可以在测试目录新建名为 STOP 的空文件，程序将把结果标为未通过。
4. 长测在本轮开发早期单独启动，覆盖的是调度、题录、复算、去重和跨周期复核。视觉与文本的 GPU 实验、扫描识别另行验收，不会因工作台重启动而被计入长测时长。

## REA 功能对照

| 观察证据 | 本轮对应工作 | 暂未验证 |
|---|---|---|
| [原版 DeepLab 静态采集](../runtime/rea-round9-desktop.json) 分析 image_ui.js 的图像菜单及请求入口、model_catalog_ui.js 的模型清单刷新与切换 | 将图像分类、文本分类和表格任务分开，训练报告记录架构、设备与预测 | 这些脚本不足以证明原版采用何种训练后端。外层命令曾超时，随后原进程完成并保存了可解析的证据 |
| [Novix Reproduce Paper 公开页面](../runtime/rea-round9-reproduce.json) 可见论文 URL 或 DOI、复现范围、框架、上传入口、CPU 或 GPU 与任务模式 | 新增直接从论文和上传数据选训练路径的明确授权选项，可在计划后暂停，也能手动指定训练入口 | 本机使用 PyTorch，未提供任意框架转换。未进入需登录或付费的远端执行环境 |
| [本机 REA 界面回放](../runtime/rea-round9-ui.json) 在隔离浏览器逐次选择图像、文本和自动复现，自动选择框成功选中 | 实测 UI 参数入口，另通过本地 API 做真实训练验证 | 此界面回放不替代 GPU 指标验收 |

REA 记录对应编号如下。

- 桌面端 `ev_08afe4c6c642d4addf9df67294b3fa39160ffe55f9038ccf023871de217ae242`
- Novix `ev_98cf5f809bf91d28288e3841cf8b6e6ddb5d3203fd821dbcc809946288b4ebc9`
- 本机页面 `ev_40f3e53cf7980932b991a2aaff4a40dfca37b39862c1d1fb3e798782481aa722`

## 复跑

在项目根目录按需执行以下命令。当前工作区已经装好 GPU、OCR 和公式环境，其他机器需先按[上一轮指南](REA-round8.md)准备环境。setup_media 只会补充缺失的公开示例文件，检查固定哈希后保存。训练导出的 train.py 需要 PyTorch 和 Pillow。每个实验目录的模型权重是 JSON，预测 CSV 按类别序号显示，映射见相应权重的 classes。

```powershell
backend\.venv\Scripts\python.exe backend\setup_media.py
backend\.venv\Scripts\python.exe backend\tests\live_media.py imagecnn
backend\.venv\Scripts\python.exe backend\tests\live_media.py textcnn
backend\.venv\Scripts\python.exe backend\tests\live_media.py imagecnn --auto
backend\.venv\Scripts\python.exe backend\tests\live_media.py textcnn --auto
backend\.venv\Scripts\python.exe backend\tests\live_pairs.py
backend\.venv\Scripts\python.exe backend\tests\live_grid.py
```

后端 166 项测试通过，生产前端构建通过。仍有 Starlette 测试客户端弃用提示和部分前端资源包偏大提示。以上报告和数据为当前工作区的本地文件，单独复制源码不含 runtime 中的证据。
