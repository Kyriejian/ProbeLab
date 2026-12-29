# ProbeLab · 本地优先科研工作台

[下载 Windows x64 便携包](https://github.com/Kyriejian/ProbeLab/releases/download/v2.1.0-rc.3/ProbeLab-2.1.0-rc.3-Windows-x64.zip) · [SHA-256 校验文件](https://github.com/Kyriejian/ProbeLab/releases/download/v2.1.0-rc.3/ProbeLab-2.1.0-rc.3-Windows-x64.zip.sha256) · [版本说明](https://github.com/Kyriejian/ProbeLab/releases/tag/v2.1.0-rc.3) · [使用指南](docs/researcher-multiagent-guide.md)

**ProbeLab** 把论文、数据表、复算结果和多角色评审放在同一项目里。你可以从论文中的一个数值出发，复算它，检查样本选择和舍入方式，再追溯每条结论引用的原始材料。

> **v2.1.0-rc.3 为未签名的 Windows x64 预发布版。** 离线复算无需模型密钥。多角色研究需要自行配置推理服务。便携包不含模型权重、推理程序、云端额度或论文和数据样本。

## 第一次使用

1. 下载上方的 ZIP 和同名校验文件，在下载目录打开 PowerShell，运行下方命令。结果为 `True` 表示文件与公布的校验值一致。
2. 将 ZIP 完整解压到新目录，双击 **启动 ProbeLab.bat**。也可以直接运行 **ProbeLab.exe**，服务默认监听 `http://127.0.0.1:8765`。用户数据默认保存在 `%LOCALAPPDATA%\ProbeLab\data`。升级前请备份数据目录。
3. 在 **文献复算 → 自定义复算** 导入自己的论文和 CSV 或 TSV 表格，选择 PCA 或 Pearson。也可以按[离线核查说明](docs/replication-offline-verification.md)准备公开样例。

```powershell
$zip = 'ProbeLab-2.1.0-rc.3-Windows-x64.zip'
$expected = ((Get-Content -LiteralPath "$zip.sha256" -Raw).Trim() -split '\s+')[0]
(Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -eq $expected
```

## 从复算到研究结论

| 你想核对什么 | 在哪里看 |
| --- | --- |
| 论文中的数字能否复算 | 在文献复算详情对比主算、独立核对和不同样本策略，查看原文页码、精度与差值。可导出离线核查包，或对比同项目的两次实验。 |
| 哪条证据支持结论 | 在设置中配置主对话模型，从已核验的复算详情点击 **发起多角色证据研究**。展开条款，查看模型原判、数值核对与最终判定。点击证据编号即可检查出处及文件校验结果。 |
| 缺证时系统做了什么 | 查看补证记录，分辨从原始数据重新计算和在现有证据中重新定位。系统只重做受影响的任务。遇到明确否决、预算用尽或没有新证据时停止，列出仍缺的材料。 |
| 如何组织后续研究 | 用项目总控管理研究阶段，在方案编排和科研看板中配置任务依赖、并行执行与返工。在科研冲刺里核对验收条件，并通过论文工坊整理写作和图件。 |

例如，公开样例的四列完整样本有 342 行，按全部列筛选后剩 333 行。两个结果对应不同的样本范围。复算能衡量这种差异，作者究竟采取了哪种处理方式仍需原始脚本等额外证据。

### 逐条核验示例

下图用新版规则只读复核一条历史记录。第 4 条的样本敏感性数值有出处，关于作者如何舍入的解释仍缺证据。界面保留原判，并把已核实部分和待补材料分开显示。

![历史记录逐条复核，右侧展开已核实的部分与仍缺的材料](docs/images/g4-clause-review-replay.png)

## 实测范围

- 当前离线文献复算覆盖经校验的公开样例和自有数值表，支持 PCA 前两主成分累计解释率及 Pearson 相关系数。其他论文、模型训练和 GPU 环境需单独验证。
- 本地 Qwen2.5-0.5B 在一次受控缺证测试中完成 10 次调用，补算了 333 行样本，随后定位已有证据并局部返工。模型仍会改写列名、引用不相关的证据。该次研究最终受阻，未写入已确认知识。请人工复核研究结论。
- 便携包在 Windows 开发机上使用独立数据目录和精简的 PATH 验证了解压、启动、离线复算及导出。多角色交互使用临时本机模拟服务验证。尚未在一台全新、无开发工具的 Windows 机器上验证。
- 如需限制数据外发，请使用本机模型和 **纯本地隔离**。启用外部模型、工具或 MCP 服务前，请确认其数据处理方式和可访问的材料范围。

## 使用与维护

- [研究者多智能体与离线工作台指南](docs/researcher-multiagent-guide.md)
- [离线复算与核查包说明](docs/replication-offline-verification.md)
- [Windows 便携包构建和维护](docs/portable-windows-build.md)
- [Apache-2.0 许可证](LICENSE) · [第三方组件声明](THIRD_PARTY_NOTICES.md)

## 从源码运行

后端需要 Python 3.11 或更高版本，前端需要 Node.js 20+ 和 npm。以下命令适用于 Windows PowerShell。本次打包使用 Python 3.14。

```powershell
git clone https://github.com/Kyriejian/ProbeLab.git
Set-Location ProbeLab
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
.\ProbeLab-Desktop.bat
```

### 运行测试与构建便携包

在仓库根目录打开新的 PowerShell 窗口。后端测试使用临时数据目录，不需要云端密钥。打包前请按[构建指南](docs/portable-windows-build.md)准备 PyInstaller 和前端构建产物。

```powershell
$env:PROBELAB_DATA_DIR = Join-Path $env:TEMP ("probelab-test-" + [guid]::NewGuid())
Push-Location backend
try {
    .\.venv\Scripts\python.exe -m pytest -q tests
} finally {
    Pop-Location
}
.\backend\.venv\Scripts\python.exe scripts\build_portable_win.py --version 2.1.0-rc.3
```

### 项目结构

| 目录 | 内容 |
| --- | --- |
| `backend/app/agents/` | 多角色调度、复算、证据核验、补证和独立复审 |
| `backend/tests/` | 离线测试、浏览器验收和需要显式启动的模型实测 |
| `frontend/src/` | React 工作台、科研看板、复算与证据详情 |
| `skills/` | 内置科研技能 |
| `scripts/` | Windows 打包和第三方许可采集 |
| `docs/` | 操作指南与构建说明 |

开发模式下，本地配置、数据库和工作区存放在 `runtime/` 与 `workspaces/` 等本机目录。这些目录已在 `.gitignore` 中排除。提交改动前请另行检查自定义数据路径和导出文件。
