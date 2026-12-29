# ProbeLab 文献复算与离线核查包使用说明

本说明介绍如何在离线环境下核对 ProbeLab 导出的**文献复算离线核查包（`probelab-audit-pack-<run_id>.zip`）**，以及如何通过同项目复算记录比对论文宣称值、主算与独立复算结果。

## 1. 适用范围与声明

- 当前版本支持：
  1. 已校验固定公开样例：Horst et al. (2022, *The R Journal*, `10.32614/RJ-2022-020`) 与 `palmerpenguins` 固定版本数据（离线校验 `paper.pdf` 与 `penguins.csv` 的 SHA-256，缓存缺失或损坏时明确停止，不自动联网或使用预制输出）。
  2. 用户自有数值表（CSV / TSV）与对应 PDF 的明确指标复算：**PCA 前两主成分累计解释率** 与 **Pearson 相关系数**（含可选分组相关与全列完整敏感性检验）。
- **不宣称任意论文皆可自动复现**；系统不运行论文附带外部代码，也不在无模型时伪造模型参与（离线模式下使用确定性纯文本定位）。
- **无缓存时的离线本地导入**：首次在全新独立数据目录中运行时（默认不联网），可在首页「导入公开样例」或「文献复算」页面手动选取您本地已下载的 [Horst 等论文 PDF](https://journal.r-project.org/articles/RJ-2022-020/) 与 [palmerpenguins 数据 CSV](https://allisonhorst.github.io/palmerpenguins/)。服务端仅在两项固定 SHA-256 指纹全部校验通过后才存入独立数据目录（`PROBELAB_DATA_DIR/runtime/verified-samples/horst-2022/`），不写入安装目录、不覆盖已有有效缓存、不接受任意路径写入。若无该公开样例，也可直接选择个人 PDF 与 CSV 进行 PCA / Pearson 复算。
- 若直接舍入值与论文印刷值存在差异（例如 Horst 2022 案例中未舍入 `88.156797%` 直接舍入为 `88.16%`，而分项舍入相加为 `88.15%`），界面与报告均以**琥珀色“存在舍入差异”**明确披露差异与剩余缺口，不以绿色“成功”掩盖。

## 2. 离线核查包内文件清单（服务端严格允许清单）

出于版权、隐私与项目隔离边界，导出的 ZIP 核查包**严禁包含**原始 PDF、原始 CSV、全文转储、完整对话消息、API 密钥或宿主机绝对路径；仅包含经导出前 SHA-256 逐项复验的以下文件：

| 文件 | 用途 |
|---|---|
| `manifest.json` | 核查包元数据、输入 PDF/CSV 预期 SHA-256、安全排除声明与文件清单 |
| `audit_record.json` | 机器可读的完整追溯记录（严格区分论文目标、主算、独立核对与额外分析） |
| `audit_report.md` | 面向研究者的可读核查报告（含页码锚点、有限原文片段、差异说明与剩余缺口） |
| `OFFLINE_VERIFY.md` | 离线复核步骤简明清单 |
| `experiment.json` | 复算口径、列名、缺失值策略与预期数据 SHA-256 |
| `results.json` / `diagnostics.json` | 两路独立计算原始数值及十进制舍入/全列样本复查结果 |
| `results_summary.csv` | 平铺汇总指标表（便于表格软件打开核对） |
| `comparison.svg` | 复算对比可视化图 |
| `reproduce.py` | 仅依赖 Python 标准库与 NumPy 的独立复跑脚本 |
| `checksums.json` / `checksums.sha256` | 包内全部文件的 SHA-256 校验清单 |

> 若导出前检测到工作区内任何允许清单文件缺失或被修改，服务端将返回 HTTP `409` 并拒绝导出，防止产出“假成功”核查包。

## 3. 离线独立复验步骤

1. **校验核查包完整性**：
   - Linux / macOS：`sha256sum -c checksums.sha256`
   - Windows PowerShell：对包内文件执行 `Get-FileHash <文件名> -Algorithm SHA256` 并与 `checksums.sha256` 比对。
2. **校验自有数据文件版本**：
   - 检查您本地合法获取的数据文件（例如固定版本 `penguins.csv`）的 SHA-256 是否等于 `manifest.json` 中的 `data_sha256`。
3. **离线独立重跑复算脚本**：
   ```bash
   python reproduce.py experiment.json /path/to/your_verified_data.csv
   python reproduce.py experiment.json /path/to/your_verified_data.csv --diagnose
   ```
   将输出 JSON 中的 `primary`、`check`、`comparison` 与包内 `results.json`、`diagnostics.json` 和 `audit_report.md` 逐项核对即可。

## 4. 同项目运行对照规则

在「文献复算 → 同项目对比」中，仅当两次运行属于同一项目且满足**相同计算方法、相同指标定义、相同数据 SHA-256、相同分析列与缺失策略**时，才计算数值差并判定是否完全一致；任一条件不同则明确列出不可直接比较的原因，不给出误导性差值。
