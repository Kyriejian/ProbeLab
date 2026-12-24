# DeepLab 1.5.0 · 全文阅读、指标复现与两轮复核

[打开工作台](http://127.0.0.1:8767/) · [启动脚本](../DeepLab-Research.bat) · [实测报告](../runtime/live-tests/6662d180a6/workspaces/default/task_1d8724ac/runs/a622f428fc12/report.md) · [任务记录](../runtime/live-tests/6662d180a6/workspaces/default/task_1d8724ac/runs/a622f428fc12/research-log.md) · [证据清单](../runtime/live-tests/6662d180a6/workspaces/default/task_1d8724ac/runs/a622f428fc12/manifest.json) · [复算图](../runtime/live-tests/6662d180a6/workspaces/default/task_1d8724ac/replications/71fda22de402/comparison.svg)

## 使用方法

1. 在 Auto-Discovery 或 Focused Research 的输入区打开「全文与实验复现」。选择「真实案例」即可下载已固定版本的期刊 PDF 和作者表格，直接在 CPU 上复算。勾选「制定计划后暂停」可先核对证据再继续。
2. 自选论文可上传文本 PDF，或者在「仅检索文献」结果点「读取全文或复现实验」。选择带公开标识的探索候选也会带入相应标识。支持现代 arXiv 编号、R Journal 文章和能在 Europe PMC 查到带 PDF 的开放 DOI。其他来源请自行提供有权使用的 PDF。下载失败会明确报错。
3. 「全文阅读」按文件物理页码索引，短语与页码均可选。最多展示六个候选片段，完整结果见任务目录的 `pages.json` 和 `fulltext.md`。部分词命中只作为候选。模型选页须在目标短语所在页及显示片段中再次匹配。图像页会标明，当前无 OCR。单个 PDF 上限 32 MiB、250 页、提取后 250 万字符。
4. 「相关分析」选择两列数值，可加一列分组。「主成分分析」选择至少三列数值，目标为前两项的累计解释百分比。表格使用 UTF-8 CSV 或 TSV，最多 16 MiB、256 列、100 万单元格。填写 PDF 页码、数值附近的定位词和保留原精度的数值。程序检查同页且与数值相距不超过 250 个字符的短语。这个检查不能证明选对了指标或人群，仍需核对表头与方法。
5. 在已选的 Auto-Discovery 候选下，可以勾选关联。完成后按实际差异生成一个待确认的后续问题。原有定时探索仍可按计划筛选文献和核验题录。不会自动为任意文献下载数据、执行论文代码或连续消耗云端额度。

## 第六轮公开论文实测

本轮选用 Horst 等发表于 [The R Journal 的论文](https://journal.r-project.org/articles/RJ-2022-020/) 和[作者仓库固定版本的 CSV](https://github.com/allisonhorst/palmerpenguins/blob/8957207b78d6ccd1b4654a9dd9c9041b657478ab/inst/extdata/penguins.csv)。两个文件都经 SHA-256 核对。PDF 共 11 页，提取 30,241 个字符。第 3 页给出缺失值统计，第 5 页描述 PCA 和分组前后的相关方向。原文及原始数据保存在隔离测试项目，未写入日常会话。

| 检查 | 实测结果 |
| --- | --- |
| 样本 | 344 行、2,752 个单元格、19 个缺失。四项测量完整的记录为 342 行 |
| 标准化后 PCA | PC1 为 68.843878%，PC2 为 19.312919%。SVD 和相关矩阵特征值法得出的累计值均为 88.15679694% |
| 显示精度 | 总和直接保留两位得到 88.16%。分项分别舍入再相加得到原文的 88.15%。未确认作者采用的舍入次序 |
| 缺失值对照 | 删除所有存在任意缺失值的记录后剩余 333 行，累计值 88.08682242%，较主实验低约 0.06997 个百分点 |
| 喙长与喙深 | Pearson r 合并为 −0.23505。Adelie 为 +0.39149，Chinstrap 为 +0.65354，Gentoo 为 +0.64338。复核了相关方向，不推断因果 |

[本机验证](../runtime/live-tests/499cf23135/verification.json) 的任务用时 8.5 秒。[本机与云端联合验证](../runtime/live-tests/6662d180a6/verification.json) 用时约 17 秒。本机 Qwen2.5-0.5B 与全文索引均定位到第 5 页。联合验证实际使用现有配置中的 `workbuddy-ai/hy4flash-free`，调用本机与云端各一次。早期试跑有一次云端回复不完整，另一次本机选页不准确。已增加回复完整性和逐短语原文检查。此处统计的是各次最终任务，耗时不代表固定性能。

## Loop 与复跑

- 第一轮中，A 主实验和 B 独立计算同时调度，C 等二者完成后比对。两条路径共享输入和解析代码，采用不同的数值算法。证据 E1、E2、E3 分别对应 PDF、输入表格和原始结果。
- 本例第一轮因直接舍入不符得到 REVISE。第二轮 D 使用十进制核对两条路径的显示值，E 在启用缺失值对照且存在缺失时重读原表筛选完整样本，F 汇总两者后生成 E4。第二轮保留首轮目标、原始结果和差值。两轮均记录依赖、起止和输出。本机完成判定，云端意见只作参考。
- 只有此固定案例预先允许分项舍入解释差异，还需通过分组方向、样本和缺失统计核对。自定义实验若与目标不符，第二轮诊断即使能解释差异，仍保留未通过状态。证据缺失、输入在暂停后变动均阻止通过。报告只覆盖所选指标。
- 在[本次复现目录](../runtime/live-tests/6662d180a6/workspaces/default/task_1d8724ac/replications/71fda22de402/experiment.json)下使用 Python 与 NumPy 运行下面两条命令。联测从仓库运行了与导出脚本内容一致的实现，两份 JSON 已分别比对一致。脚本以 1 退出表示数值验收未通过，原文匹配另见工作台证据。TSV 导出的原始副本也使用 `data.csv` 文件名，分隔符记录在实验配置中。

```text
python reproduce.py experiment.json data.csv
python reproduce.py experiment.json data.csv --diagnose
```

[导出脚本](../runtime/live-tests/6662d180a6/workspaces/default/task_1d8724ac/replications/71fda22de402/reproduce.py) · [首轮结果](../runtime/live-tests/6662d180a6/workspaces/default/task_1d8724ac/replications/71fda22de402/results.json) · [第二轮诊断](../runtime/live-tests/6662d180a6/workspaces/default/task_1d8724ac/replications/71fda22de402/diagnostics.json) · [原文索引](../runtime/live-tests/6662d180a6/workspaces/default/task_1d8724ac/replications/71fda22de402/pages.json) · [联测代码](../backend/tests/live_replication.py)

## 本地与云端调度

云端复核默认关闭。开启后，只向所选接口发送样本量、指标汇总值、方法名与一致性标记，不发送 PDF、原始行、文件名或列名。复现任务至多申请一次云端审阅。若接口正在冷却、预算不足或未成功返回，保留本机结论。收到 429 后本次不追加重试。相同服务类型、地址和模型的冷却时间写入当前工作区的 SQLite，进程重建后继续生效。用模拟 429 验证第二个任务跳过请求、新事件循环仍可读取冷却时间。最终真实任务未出现 429，不能据此推断上游配额已改变。默认项目未启用后台计划，未修改密钥。

## REA 逐项对照

使用 REA 的浏览器场景证据复查 [Novix 公开复现页](https://novix.science/reproduce)，并结合本机原版 DeepLab 所附 ExternalAPI 脚本的静态索引。没有登录 Novix、提交远端任务或改动已安装的原版。仅据可观察界面和本机代码对照，未验证两者的私有调度逻辑或所有实际运行结果。

| 观察位置 | 本轮落地 | 剩余差距 |
| --- | --- | --- |
| [Novix 复现入口](../runtime/rea-round6-novix.json) 的 URL/DOI、上传、实验要求和计算选项 | 增加检索直达、候选带入、全文检索、上传表格和本机实验 | 自动获取仅限支持的公开来源，计算路径限 CPU |
| [范围菜单](../runtime/rea-round6-scope.json) 与 [框架菜单](../runtime/rea-round6-fw.json) | Reproduce Paper 规划可选 Full paper、Key results、Specific tables、Ablations only 和 Auto、PyTorch、TensorFlow、JAX 等框架偏好 | 规划选项用于组织实验要求。通用训练、GPU 复现和任意消融任务未自动执行 |
| [DeepLab 本地脚本索引](../runtime/round6-desktop-index.json) 中 local_tasks.py 的 227–298、321–382、404–422 行 | 对照任务级模型选择、恢复、消息事件、文件产物。新增断点核对、依赖图、逐轮交付和来源记录 | 未验证原版云端内部工具链与调度策略 |
| [第五轮调度对照](REA-round5.md) 及本地 api_transport.py 的 306–325 行 | 复现任务与常规研究共享限流冷却，加入本机降级和跨重启记录 | 原版此处可见的是模型目录请求处理，不能推断其推理限额 |

初次联合菜单操作未完整结束，范围与框架已改为单独采集。上表采用各自完整的 REA 场景。首轮本地浏览器验收暴露了跨关键词误认页码，已修复并加入独立回归用例。

## 验收记录

后端 106 项测试通过。TypeScript 检查及 Vite 生产构建通过，仍有 Starlette 测试客户端弃用提示和部分前端资源超过 500 kB 的提示。8767 端口已确认版本 1.5.0、研究实例、资源加载和模型配置状态。

- [REA 复现界面验收](../runtime/rea-round6-final.json) 完成打开、计划暂停、继续、两轮复核和查看结果。最终快照有 4 条证据、第二轮诊断和舍入提示。
- [REA 检索到全文验收](../runtime/rea-round6-search.json) 完成公开 DOI 检索、选择 Crossref 条目、自动带入 DOI、输入短语和原文定位，最终显示第 5 页。
- 两次 UI 验收使用临时浏览器和隔离工作区，未配置云端密钥。真实云端联合验证另由 FastAPI 测试客户端发起。上述浏览器场景与模型联测均可在 [tests](../backend/tests/) 中查阅。
