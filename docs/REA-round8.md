# DeepLab 1.7.0 · 第八轮验证与操作指南

[本机工作台](http://127.0.0.1:8767/) · [研究版启动入口](../DeepLab-Research.bat) · [第七轮基线](REA-round7.md)

## 从自己的论文开始

1. 进入「全文与实验复现 → 自动复现」，上传论文 PDF，或使用可取得全文的 arXiv、R Journal 或 Europe PMC 标识。需要原始数据时一起上传 UTF-8 CSV 或 TSV。
2. 如果一页有多个结论，填写 PDF 物理页码和邻近原文短语。勾选「制定计划后暂停」可先核对实验范围。分析产物中的 `protocol.json` 会列出方法、参数、代码线索及缺失输入。
3. 预测指标核对支持准确率、宏平均 F1、R²、MSE、RMSE 和 MAE。用 `y_true,y_pred`、`actual,predicted` 或 `真实值,预测值` 作表头，也可以按真实值在前的顺序指定两列。分类使用数值型整数标签，支持 2 至 128 类，宏 F1 取真实和预测标签并集。百分号按论文原文保留。表格每行是一对观测，至少三对有效数据。程序对照 NumPy 和标准库独立复算结果。
4. Pearson、标准化 PCA 和一元线性方程仍可使用。缺少数据或声明无法消歧时保留方案，扫描数字需要核实。用户提供的论文、链接与代码均作为研究材料，不运行任意第三方代码。论文中出现网络名称也不会自动触发训练。

## 扫描版公式和表格

在「全文阅读」或「自动复现」启用 OCR，程序尝试从扫描页定位带等式的候选行和多行对齐数值表。已有不正确文本层时，可用强制 OCR。通过「公式与表格」可手动填写物理页码和左、上、右、下坐标，单位是相对于整页宽高的百分比，左上角为原点。复杂分式等没有等号的公式可以指定区域。区域尽量只含一条公式，或者一整张数值表。

[Anscombe 原文](https://www.sjsu.edu/faculty/gerstman/StatPrimer/anscombe1973.pdf) 中，第 4 页回归方程的普通文字结果与独立公式模型一致，均得到 `y = 3 + 0.5 x`。同页另一处候选读数不一致，标记待核。第 3 页也提取到了含下标与帽符号的候选。自动识别的 11 行 × 6 列表格与 [R 数据集说明](https://stat.ethz.ch/R-manual/R-devel/library/datasets/html/anscombe.html) 对应的 [本地表格](../runtime/round7-public/table.csv) 按行比对，65 个位置相符，第 4 行第 4 列留空。原表的前三组共享一列自变量。该结果仅对应本次单表，不能外推为通用识别准确率。回归方程复算用的是公开数据文件，未从不完整的扫描表训练模型。

[扫描实验报告](../runtime/live-tests/r8-pairs-32ce803d/workspaces/default/task_08e54051/runs/c3b7a487d5ab/report.md) · [数值表 CSV](../runtime/live-tests/r8-pairs-32ce803d/workspaces/default/task_08e54051/replications/739e17532270/table-p4-1.csv) · [公式、坐标和差异 JSON](../runtime/live-tests/r8-pairs-32ce803d/workspaces/default/task_08e54051/replications/739e17532270/layout.json) · [复跑验证](../runtime/live-tests/r8-pairs-32ce803d/verification.json)

工作台的「扫描识别」可展开查阅候选，复制 LaTeX，查看表格空位。每次最多对 12 个公式区域调用本地 [RapidLaTeXOCR](https://pypi.org/project/rapid-latex-ocr/)，每页自动选取至多 3 个。数值表要求至少 3 行、2 个稳定列，最多 200 行、24 列和 1,500 格。工作台只预览前 3 张表各 15 行、12 列，完整内容见 CSV 和 layout.json。合并单元格、跨页表、文数字混排、密集公式和多栏图注可能被遗漏。始终检查原图，不将缺失位置自动补成参考值。

## 两种深层网络的真实 GPU 训练

「训练示例」可直接选择设备 GPU · CUDA。「监督训练」可选择自己的数值特征和目标列。表格 Transformer 按特征构造词元，使用 4 头自注意力和汇总词元。表格残差网络使用 32 维投影、层归一化和 GELU。两者均可选 2 至 4 个残差块，批大小为 32、64、128 或 256。单个种子的样本数乘轮数最多 100 万。每个种子的线性对照与深层模型使用相同的训练和留出样本，标准化仅拟合训练集。

实测基于 [The R Journal 论文](https://journal.r-project.org/articles/RJ-2022-020/) 及 [作者表格](https://github.com/allisonhorst/palmerpenguins/blob/8957207b78d6ccd1b4654a9dd9c9041b657478ab/inst/extdata/penguins.csv) 的独立扩展实验。设备为 RTX 3060 Laptop GPU，PyTorch 2.10.0+cu130。使用两个块、每批 128、40 轮和 Adam。两次划分的种子为 17、73。

| 实验 | 训练 / 测试 | 线性基线 | 深层模型 | 第二指标 |
| --- | --- | --- | --- | --- |
| 物种分类 17 | 275 / 67 | 97.01% | Transformer 100.00% | 宏 F1 1.0000 |
| 物种分类 73 | 275 / 67 | 98.51% | Transformer 98.51% | 宏 F1 0.9820 |
| 体重回归 17 | 274 / 68 | RMSE 380.33 g | 残差网络 277.83 g | MAE 217.94 g |
| 体重回归 73 | 274 / 68 | RMSE 363.12 g | 残差网络 294.87 g | MAE 220.42 g |

深层模型均通过重新训练和 CPU 复载核验。单个分类测试集只有 67 个样本，两个划分可能重叠，不能当作独立外部验证。权重为 JSON，CPU 恢复深层模型需 PyTorch。训练目录内可运行 `python train.py experiment.json data.csv`，或按模型文件的 columns 顺序运行 `python train.py --predict models-73.json transformer 39.1 18.7 181 3750`。

[Transformer 报告](../runtime/live-tests/r8-transformer-e4fad015/workspaces/default/task_09c87cc8/runs/bc759da3f114/report.md) · [分类复跑](../runtime/live-tests/r8-transformer-e4fad015/verification.json) · [残差回归报告](../runtime/live-tests/r8-resnet-458ac62f/workspaces/default/task_a1a5f381/runs/15b1d2326236/report.md) · [回归复跑](../runtime/live-tests/r8-resnet-458ac62f/verification.json)

另把种子 73 的实际留出样本交给新的预测核对流程。在 CPU 上从权重重建逐样本结果，输入包含原训练指标的内部 PDF 测试件和预测 CSV，无手填指标、列名或目标数值。两种算法得到 98.5074626866%，按显示精度均为 98.50746%。[验证记录](../runtime/live-tests/r8-metrics-2d317072/verification.json) 与 [核对报告](../runtime/live-tests/r8-metrics-2d317072/workspaces/default/task_59ce820c/runs/75918b02b76c/report.md) 验证的是程序内数据衔接。该 PDF 是测试件，不是外部发表的论文。

## 持续探索与跨周期复核

在「Auto-Discovery → 后台持续探索 → 监测文献」填写公开检索词，启用「每次分析一篇新全文」，按需选择「下次刷新复核上轮结果」并授权自动执行。固定案例可配对已校验的作者数据，其他公开 PDF 按可取得的材料生成方案或标注缺口。关闭浏览器后服务仍可工作，需要本机保持唤醒且后端运行。若没有独立样本假设，勿将按行重采样解释为统计推断。

| 实测 | 结果 | 证据与范围 |
| --- | --- | --- |
| 不改时钟和调度时间的连续运行 | 共 1,806.73 秒，启动时手动刷新一次，定时器分别在间隔 901.080 和 903.778 秒后再次刷新，三次分别新增 1、0、0 条，无错误 | [验证汇总](../runtime/live-tests/r8-watch-36611394/verification.json) · [逐次心跳](../runtime/live-tests/r8-watch-36611394/events.jsonl) |
| 真实文献任务 | Crossref 题录 → 全文和作者数据 → 本地 Qwen 证据定位 → 双路计算 → 修订后复核 → 生成待审批分支。6 个依赖任务、4 条工具证据，保留原值与舍入差异 | [任务报告](../runtime/live-tests/r8-watch-36611394/workspaces/default/task_cf0f4733/runs/13b4f13266c8/report.md) |
| 新增跨周期复核，单独加速验证 | 两次到期时间提前。第一次复核通过，第二次核对上一轮的消息、结果和输入指纹，在 342 行数据上完成 200 次 PCA 重采样。累计解释率的中间 95% 范围为 86.33% 至 89.96%，中位数 88.20% | [重采样记录](../runtime/live-tests/r8-audit-7e293d32/verification.json) |

长测使用独立项目及应用的实际调度器，覆盖两个完整定时间隔。测试结束时已关闭测试计划。新增跨周期功能在长测启动后接入，使用另一批数据目录加速测试。尚未验证连续多日运行、系统休眠或断电恢复。用户日常计划未开启。没有使用云端模型。多智能体环节由任务调度器、计算程序、证据选择模型和独立的规则复核协作，未对多个云端模型进行长时压测。不会自动批准后续研究分支。

## REA 对照与边界

| 原版观察 | 本机对应能力 | 仍有差距 |
| --- | --- | --- |
| [原版 DeepLab 静态分析](../runtime/rea-round8-desktop.json) 中 context_ui.js 第 35、71 行说明上下文预算，conversation_models.js 第 11 至 28 行区分会话与草稿模型，service_recovery_main.js 第 102 至 116 行包含服务就绪检查和恢复分支 | 实验记录设备、架构、权重、输入和预算，独立项目调度并保留任务状态 | 未验证原版的真实故障恢复。未实现相同的会话预算菜单和系统级守护服务 |
| [Novix Auto Experiment 公开界面](../runtime/rea-round8-data.json) 展示自动找数据或粘贴数据集地址，案例入口包括两层 Transformer | 本机支持用户表格、固定作者数据和数值特征 Transformer、残差网络 | 没有通用数据集链接解析，文本与图片等任务未由本轮表格模型覆盖。案例入口不足以证明平台实际执行效果 |
| [上轮登录后的 Novix 对照](REA-round7.md) 涵盖 Loop 清单、探索空间与持续刷新 | 本轮新增预测复算、跨周期稳定性复核和心跳记录。对照基于可见行为 | 本轮未操作付费 GPU 或云端持续刷新，不能判断其后端实现 |
| [本机 REA 操作记录](../runtime/rea-round8-gpu-ui.json) 完成 GPU 与 Transformer 选择并开始训练 | 最后一次界面采集时首轮已交付、第二轮正在运行，之后同一任务写出了[两轮完整报告](../runtime/live-tests/r8-ui-171e17bd/workspaces/default/task_e528afb5/runs/02f9ee2d3e06/report.md) | 最终两轮数值来自保存的报告 |

静态采集仅覆盖列出的 3 个原版脚本。外层进程最初超时，原分析随后完成并留下可解析的完整证据。证据编号如下，按上表的桌面、Novix 和本机采集顺序排列。

- `ev_7842406df1f467b144fc4f989f236f6434d5b47e0f3b69134168b74ea2862806`
- `ev_059024ddb7184fdbd84cf75d17d569bfb0d7e243149603ec623825a1922d2d01`
- `ev_7f5bbbe8f67862536b396952b9d9a6352d1aca64ac9200fd3dad910b52033646`

## 复跑与安装

本机组件已安装。以下脚本从项目根目录启动，写入独立的 runtime/live-tests 子目录。先运行 transformer 再运行 live_metrics。长测需能访问公开文献服务，默认两次自然刷新。可以把 periods 设为 1 至 23，分别对应约 15 分钟至 5 小时 45 分钟。

```powershell
backend\.venv\Scripts\python.exe backend\tests\live_lab7.py transformer
backend\.venv\Scripts\python.exe backend\tests\live_lab7.py resnet
backend\.venv\Scripts\python.exe backend\tests\live_metrics.py
backend\.venv\Scripts\python.exe backend\tests\live_pairs.py
backend\.venv\Scripts\python.exe backend\tests\live_lab7.py audit
backend\.venv\Scripts\python.exe backend\tests\soak_watch.py --periods 2
```

迁移到其他环境时先按[第七轮指南](REA-round7.md)准备基础 OCR、CUDA 和扫描论文样本。公式识别另需 Python 3.12，使用 uv 的默认 Windows 安装路径，或让 python3.12 在 PATH 上可用。运行 `backend\.venv\Scripts\python.exe backend\setup_lab.py math` 即可单独安装。安装脚本固定 tokenizers 0.21.4 并校验三个 ONNX 文件和词表哈希。识别阶段只用本机模型。实验测试产物和 REA 采集文件位于当前项目的 runtime 目录，未随代码打包。

后端 150 项自动测试通过。前端生产构建通过，仍有较大资源包提示。Starlette 测试客户端有依赖弃用警告。回归测试曾发现上标 R² 与 R2 定位不一致，现已统一两边的文本规范化。
