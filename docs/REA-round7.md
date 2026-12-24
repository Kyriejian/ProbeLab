# DeepLab 1.6.1 · 第七轮验证与操作指南

[打开本机工作台](http://127.0.0.1:8767/) · [Windows 启动入口](../DeepLab-Research.bat) · [上一轮实验记录](REA-round6.md)

## 根据目标选择入口

| 目标 | 在「全文与实验复现」中的操作 | 结果与限制 |
| --- | --- | --- |
| 读一篇论文 | 选择「全文阅读」，上传 PDF 或输入受支持的公开标识。可选关键词、物理页码和 OCR 方式 | 输出逐页文本、片段、识别框与分值。仅有部分词命中时不确认为完整引文 |
| 自己的论文与数据 | 「自动复现」中加入论文和 UTF-8 CSV 或 TSV | 先根据原文确定方法和候选数值，再对表头。生成 protocol.json，无法判定时提示缺口 |
| 验证回归方程 | 提供含明确线性方程的论文。表头可用 x、y 或 x1、y1 等配对命名，也可按自变量、因变量的顺序填多组列名 | 支持至多 16 组一元回归。输出双路复算、逐行删点、交叉核对、图和标准库脚本 |
| 指定报告值 | 「相关分析」或「主成分分析」中照录原文数字与小数位、邻近短语和页码 | Pearson 与标准化 PCA 的原有流程保留。多个歧义声明或扫描数字不自动判为复现通过 |
| 本机训练 | 「监督训练」中选择分类或回归、CPU 或 GPU，输入特征列、目标列和 1 至 100 轮。没有数据时可选「训练示例」 | 线性和单隐层网络分别运行两个预登记种子。保存测试划分、损失、权重和标准化参数 |
| 后台跟踪 | Auto-Discovery → 后台持续探索 → 监测文献 → 每次分析一篇新全文，再授权自动执行 | 按周期和日额度处理首个新候选。研究探索空间中的「任务记录」可筛选状态、定位节点和查看证据数 |

### 输入范围

文本 PDF 最多 32 MiB、250 页和 250 万字符。自动 OCR 对文字少于 60 个字符的页尝试识别。图像与文字混排或已有错误文字层时，可改为强制识别。一次最多识别 80 页。中文和混合页使用 RapidOCR，英文页面还会比较 Tesseract 的输出。识别分值只供排查，不能代替对照原图。跨栏、表格、上下标、负号、小数点和手写材料仍可能出错。原始文字层保留在 pages.json。OCR 语言组件只在本机运行。

支持现代 arXiv 编号、R Journal 及可以在 Europe PMC 取得公开 PDF 的 DOI。其他来源可以直接上传 PDF。扫描件可能有较长处理时间。数据表上限 16 MiB、256 列、100 万单元格。训练任务另限 5 万行、32 个数值特征，分类限 2 至 32 类，每类至少 5 条有效记录。模型不代替研究人员判断标签泄漏、重复主体、时间序列切分或因果解释。

## 实测一 · 非内置的扫描论文

用 [F. J. Anscombe 的论文 Graphs in Statistical Analysis](https://www.sjsu.edu/faculty/gerstman/StatPrimer/anscombe1973.pdf) 和 [R 数据集的公开 CSV](https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/master/csv/datasets/anscombe.csv) 验证。四组数据的对应关系见 [R 官方说明](https://stat.ethz.ch/R-manual/R-devel/library/datasets/html/anscombe.html)。本地输入为 [论文](../runtime/round7-public/study.pdf) 与 [表格](../runtime/round7-public/table.csv)。应用只接收上传的两份文件，不预置该论文的 DOI、数值或列对。自动验收脚本另外固定输入哈希和预期结果。

6 页 PDF 中第 2 至 6 页没有原生文字。OCR 在第 4 页找到线性方程。自动匹配 4 组 x 和 y，每组 11 个样本。按原方程显示的精度，所有回归斜率均为 0.5，截距均为 3。数值计算可重复，OCR 识别出的方程在应用中仍保留人工核对标记。

| 列对 | 斜率 | 截距 | 相关系数 | 逐行删除后可估的斜率范围 |
| --- | ---: | ---: | ---: | ---: |
| x1 / y1 | 0.500091 | 3.00009 | 0.816421 | 0.43947 至 0.59158 |
| x2 / y2 | 0.500000 | 3.00091 | 0.816237 | 0.37327 至 0.62673 |
| x3 / y3 | 0.499727 | 3.00245 | 0.816287 | 0.34539 至 0.57697 |
| x4 / y4 | 0.499909 | 3.00173 | 0.816521 | 0.48222 至 0.51848 |

第 4 组删去第 8 条记录后，自变量不再变化，斜率无法估计。表中范围只计可估情况。图中橙点表示删除后斜率变化最大或导致斜率不可估的观测。计算是描述性诊断，不是异常点删除建议。

[完整研究报告](../runtime/live-tests/r7-pairs-11afa7f2/workspaces/default/task_d87c875b/runs/539acdd188ec/report.md) · [四组回归图](../runtime/live-tests/r7-pairs-11afa7f2/workspaces/default/task_d87c875b/replications/1a9df0de5aea/regression.svg) · [验证记录](../runtime/live-tests/r7-pairs-11afa7f2/verification.json) · [测试脚本](../backend/tests/live_pairs.py)

该任务经历暂停、恢复、两轮复核、6 项调度与 4 条工具证据，耗时约 148 秒。A 和 B 分别用中心化公式与 Python 标准库回归，C 汇总比较。第二轮 D 和 E 分别用删点后的中心化统计量与杠杆值公式复算，F 汇总。两份结果 JSON 与独立运行的脚本输出相同。在复现目录运行 `python regression.py experiment.json data.csv` 可复跑。

另用纯图像中英文测试页和真实期刊页做过 [双语 OCR 验收](../runtime/live-tests/r7-ocr-e8f808b5/verification.json)。第一版漏掉一行英文，加入第二套识别引擎后，原期刊第 5 页的 88.15% 在重排后的测试 PDF 第 2 页被定位。

## 实测二 · RTX 3060 与 CPU 基线

选用 [The R Journal 论文](https://journal.r-project.org/articles/RJ-2022-020/) 和[固定版本作者表格](https://github.com/allisonhorst/palmerpenguins/blob/8957207b78d6ccd1b4654a9dd9c9041b657478ab/inst/extdata/penguins.csv)。以下是本轮新增的独立扩展实验。原论文的 PCA 和相关方向复算见 [后台复算报告](../runtime/live-tests/r7-watch-1b02ee89/workspaces/default/task_2ed30b52/runs/37aba16f110f/report.md)。

| 目标与种子 | 训练 / 留出 | 线性模型 | 单隐层网络 |
| --- | --- | --- | --- |
| GPU 物种分类 17 | 275 / 67 | 95.52%，Macro F1 0.94065 | 98.51%，Macro F1 0.98120 |
| GPU 物种分类 73 | 275 / 67 | 95.52%，Macro F1 0.94065 | 97.01%，Macro F1 0.96325 |
| CPU 体重回归 17 | 274 / 68 | RMSE 383.60 g，MAE 314.87 g | RMSE 280.83 g，MAE 217.03 g |
| CPU 体重回归 73 | 274 / 68 | RMSE 364.12 g，MAE 282.46 g | RMSE 305.19 g，MAE 236.50 g |

分类使用 4 个测量值，回归排除体重本身后使用其余 3 个测量值。按所选字段移除缺失，342 条有效记录。分类分层切分，每轮重新拟合训练集标准化参数。网络隐藏层为 32 个 ReLU 单元，Adam 学习率 0.03，默认训练 40 轮。两个随机划分不是外部验证集。分类实测使用 CUDA 设备 0、6 GiB 的 RTX 3060 Laptop GPU 和 PyTorch 2.10.0+cu130，CPU 回归实测未分配 CUDA 张量。独立重训和读取 JSON 权重的 CPU 推理都通过主指标对比。指定 CUDA 不可用时任务明确失败。

[GPU 报告](../runtime/live-tests/r7-cuda-69dc6119/workspaces/default/task_505d2156/runs/b759e8d7c5a6/report.md) · [模型文件](../runtime/live-tests/r7-cuda-69dc6119/workspaces/default/task_505d2156/replications/95377a9fe072/models-17.json) · [GPU 验证](../runtime/live-tests/r7-cuda-69dc6119/verification.json) · [CPU 回归报告](../runtime/live-tests/r7-regression-c22035f6/workspaces/default/task_b53f8f0f/runs/1fd74f51b59b/report.md) · [CPU 验证](../runtime/live-tests/r7-regression-c22035f6/verification.json)

在训练产物目录下，第一条命令需要匹配的 PyTorch 环境。第二条用纯 Python 做单条预测，特征顺序以模型文件中的 columns 为准。

```text
python train.py experiment.json data.csv
python train.py --predict models-17.json mlp 39.1 18.7 181 3750
```


## 实测三 · 持续探索与复核

1. 进入 Auto-Discovery → 后台持续探索，选择「监测文献」，填好主题，勾选「每次分析一篇新全文」及自动执行选项。设定间隔和每日上限后启用。允许间隔 15 分钟至 7 天，每个 UTC 日 1 至 24 次。
2. 保持本机研究服务运行。计划由后端调度，浏览器可以关闭。候选去重后，每次最多选一篇新文献。匹配已支持案例时可以关联作者表格。其余论文会尝试获取公开 PDF、提取实验方案并记录待补材料。不会运行论文中的代码或自动安装作者仓库依赖。
3. 在「研究探索空间 → 任务记录」按状态筛选，可打开报告或定位分支。来源和工具证据分别统计。面板打开时每 12 秒刷新记录。关闭面板不停止已启用的后端计划。

在独立测试项目里，用 Crossref 查询 DOI 10.32614/RJ-2022-020。将两个 15 分钟周期的到期时间提前，实际经过两次调度，依次新增 1 篇和 0 篇。首篇触发了 A 至 F 六项任务，首轮要求修订，第二轮复核通过，随后生成一个待审批分支。REA 在本机任务记录页读到 3 个节点、2 条连接、1 个文献来源、4 条工具证据和第 2 轮交付。

这项验证覆盖了后台触发、去重、依赖调度、执行、复核和后续分支。它没有测试跨天运行或重启后的长时间稳定性。本轮上述复算和训练使用本地计算及规则复核，未调用云端模型。日常工作区的后台计划仍关闭，未变更模型密钥。

[调度验收](../runtime/live-tests/r7-watch-1b02ee89/verification.json) · [研究报告](../runtime/live-tests/r7-watch-1b02ee89/workspaces/default/task_2ed30b52/runs/37aba16f110f/report.md) · [任务记录页 REA 验证](../runtime/rea-round7-records.json)

## 第七轮 REA 对照

只读分析已安装的 DeepLab，并在 [Novix](https://novix.science/chat) 的公开页面和用户已登录页面核对可见行为。未发起付费任务、改动账户设置或修改原版程序。页面可见的按钮、权限提示与说明不能证明内部实现。

| 参照 | 可验证行为 | 本机对应能力和差距 |
| --- | --- | --- |
| DeepLab 桌面任务 | 附件、分阶段进度、限流与重试、完成或部分完成、失败与取消、继续任务 | 保留既有任务状态和依赖调度。新加入逐页识别、受限训练子进程、暂停恢复后的复核与交付。未验证原版远端服务内部调度 |
| Novix Auto Experiment | 可选数据、指标、CPU 和 GPU。指标菜单包含 Accuracy、F1、RMSE、MAE、Custom。GPU 入口显示套餐限制 | 本机可用 CUDA 和 CPU。分类报告准确率与宏平均 F1，回归报告 RMSE 与 MAE。暂不接受任意自编指标，不推断远端 GPU 的性能 |
| Novix Loop | 登录后可在执行前检查自定义清单 | 本机按依赖执行、二次计算、复核后交付或记录缺口。受支持的数值实验采用固定验证规则，尚未实现任意清单自动转换为可执行实验 |
| Novix Auto-Discovery | 已登录页可见文件空间、研究探索空间、节点、连接、来源与已完成任务。持续自动刷新入口显示升级提示 | 本机支持按项目监测、自动分析新全文、分支与任务记录。后续分支待审批。没有尝试操作升级后的云端服务 |

[桌面端 REA 记录](../runtime/rea-round7-desktop.json) 分析了 local_tasks_ui.js、lab_skill_patch.js、local_orchestrator.js，共 18,072 个语法树节点，无解析失败。阶段、重试与状态处理见 local_orchestrator.js 第 715 至 845 行。补充的 [只读源码索引](../runtime/round7-desktop-index.json) 标出 local_tasks.py 第 227 至 337 行的会话处理。Novix 的 [实验入口](../runtime/rea-round7-autox.json)、[指标菜单](../runtime/rea-round7-metric.json) 和 [模式菜单](../runtime/rea-round7-mode.json) 来自公开界面。[GPU 对话框](../runtime/rea-round7-novix.json) 中后续操作被套餐提示挡住，该记录只用于确认入口和提示。已登录页面只作现场核对。另见 [本机 GPU 交付页检查](../runtime/rea-round7-delivery.json)。

## 在本机重跑

当前工作区已经装好可选组件。以下路径从项目根目录开始。测试在 runtime/live-tests 下创建独立目录。watch 会查询公开文献服务。扫描论文测试要求 runtime/round7-public 下的 study.pdf 和 table.csv 与上面引用的文件版本一致。

```powershell
backend\.venv\Scripts\python.exe backend\tests\live_pairs.py
backend\.venv\Scripts\python.exe backend\tests\live_lab7.py ocr
backend\.venv\Scripts\python.exe backend\tests\live_lab7.py cuda
backend\.venv\Scripts\python.exe backend\tests\live_lab7.py regression
backend\.venv\Scripts\python.exe backend\tests\live_lab7.py watch
```

在新机器上先准备后端环境和 uv，再按需运行 `backend\.venv\Scripts\python.exe backend\setup_lab.py all`，也可将 all 换成 ocr 或 cuda。安装目标位于项目下的 runtime/ocr-py、runtime/tess-py 和 runtime/cuda-py。英文语言文件校验 SHA-256。CUDA 需兼容的 NVIDIA 驱动与 [PyTorch 二进制包](https://pytorch.org/get-started/previous-versions/)，请预留数 GB 空间。若没有可用 GPU，请选择 CPU。

本轮后端 126 项测试通过，前端生产构建通过。测试仍有 Starlette 客户端兼容性警告，构建仍提示部分打包文件大于 500 kB。文中实测报告、验证记录及本机 REA 文件均在当前工作区的 runtime 下，单独复制源码不会带上这些文件。
