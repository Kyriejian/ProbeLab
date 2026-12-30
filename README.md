# ProbeLab

Local-first desktop research workbench for numerical paper replication, multi-model collaboration, project tracking, and manuscript drafting. All state, transcripts, and workspace files stay on your machine.

[Releases (v1.1.0)](https://github.com/Kyriejian/ProbeLab/releases/tag/v1.1.0) · [使用指南](docs/researcher-multiagent-guide.md) · [安装与构建](docs/installers.md) · [License (Apache-2.0)](LICENSE)

![ProbeLab 浅色主题：双路数值复算对话流、折叠工具步骤与对比表格](docs/images/probelab-workbench-light.png)

![ProbeLab 暗色主题：科研看板、就绪任务与盲审隔离卡片](docs/images/probelab-workbench-dark.png)

*以上截图均在隔离临时数据目录与合成示例下截取，不含个人路径、真实密钥或私人会话。*

---

## 安装

### 桌面安装包（v1.1.0）

**原生 Electron 桌面客户端 + 内嵌独立后端**，在独立原生窗口中运行，不依赖系统浏览器启动，也无需预装 Python 或 Node.js。

| 平台 | 文件 | 说明 |
| --- | --- | --- |
| Windows 10/11 x64（安装向导） | [ProbeLab-1.1.0-Windows-x64-Setup.exe](https://github.com/Kyriejian/ProbeLab/releases/download/v1.1.0/ProbeLab-1.1.0-Windows-x64-Setup.exe) | NSIS 用户级安装向导，免管理员权限 |
| Windows 10/11 x64（便携版） | [ProbeLab-1.1.0-Windows-x64-Portable.exe](https://github.com/Kyriejian/ProbeLab/releases/download/v1.1.0/ProbeLab-1.1.0-Windows-x64-Portable.exe) | 免安装单文件便携版 |
| macOS Apple Silicon (arm64) | [ProbeLab-1.1.0-macOS-arm64.dmg](https://github.com/Kyriejian/ProbeLab/releases/download/v1.1.0/ProbeLab-1.1.0-macOS-arm64.dmg) | 拖入 Applications |
| macOS Intel (x64) | [ProbeLab-1.1.0-macOS-x64.dmg](https://github.com/Kyriejian/ProbeLab/releases/download/v1.1.0/ProbeLab-1.1.0-macOS-x64.dmg) | 拖入 Applications |
| Linux x86_64 (AppImage) | [ProbeLab-1.1.0-Linux-x64.AppImage](https://github.com/Kyriejian/ProbeLab/releases/download/v1.1.0/ProbeLab-1.1.0-Linux-x64.AppImage) | `chmod +x` 后直接运行 |
| Linux x86_64 (Debian/Ubuntu) | [ProbeLab-1.1.0-Linux-amd64.deb](https://github.com/Kyriejian/ProbeLab/releases/download/v1.1.0/ProbeLab-1.1.0-Linux-amd64.deb) | `sudo apt install ./ProbeLab-1.1.0-Linux-amd64.deb` |
| Linux x86_64 (Fedora/RHEL) | [ProbeLab-1.1.0-Linux-x86_64.rpm](https://github.com/Kyriejian/ProbeLab/releases/download/v1.1.0/ProbeLab-1.1.0-Linux-x86_64.rpm) | `sudo dnf install ./ProbeLab-1.1.0-Linux-x86_64.rpm` |

校验与清单：[SHA256SUMS.txt](https://github.com/Kyriejian/ProbeLab/releases/download/v1.1.0/SHA256SUMS.txt) · [signing-manifest.json](https://github.com/Kyriejian/ProbeLab/releases/download/v1.1.0/signing-manifest.json) · 路径与卸载：[docs/installers.md](docs/installers.md)

校验与签名现状（如实说明）：
- 全平台安装包均附带 GitHub Actions 官方 Sigstore 构建来源证明（`actions/attest-build-provenance@v2`），可用以下命令配合 `SHA256SUMS.txt` 校验：

  ```bash
  gh attestation verify <安装包文件> --repo Kyriejian/ProbeLab
  ```

- CI 已预留 Windows Authenticode、macOS Developer ID / 公证与 GPG 校验和签名 Secrets Hook。未配置商用证书时，产物如实标注为 Windows / Linux `unsigned`（首次运行可能出现 SmartScreen 提示，属预期）、macOS `adhoc_macos`（仅本地 ad-hoc 签名，未公证）。
- 升级或卸载默认保留用户数据目录：`%APPDATA%\ProbeLab\data`（Windows）、`~/Library/Application Support/ProbeLab/data`（macOS）、`~/.config/ProbeLab/data`（Linux），建议升级前仍先做好备份。

### 从源码运行

环境要求：Python 3.11+（打包脚本使用 3.14）、Node.js 20+ 与 npm。

**Windows (PowerShell)：**

```powershell
git clone https://github.com/Kyriejian/ProbeLab.git
Set-Location ProbeLab

python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm --prefix frontend ci

# 1) 前后端开发模式（后端 :8765 热重载 + Vite :5173）
.\start.ps1 -Dev

# 2) 生产构建并在桌面模式启动（也可直接双击 ProbeLab-Desktop.bat）
npm --prefix frontend run build
.\start.ps1 -Desktop

# 3) 可选：Electron 原生桌面壳（desktop/）
npm --prefix desktop install
npm --prefix desktop start
```

**macOS / Linux (bash)：**

```bash
git clone https://github.com/Kyriejian/ProbeLab.git
cd ProbeLab

python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
npm --prefix frontend ci

# 开发模式（两个终端分别启动）
cd backend && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8765 --reload
npm --prefix frontend run dev

# 生产构建后由后端托管前端
npm --prefix frontend run build
PROBELAB_FRONTEND_DIST="$(pwd)/frontend/dist" \
  backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8765
```

---

## 架构与模块

```text
+--------------------+     HTTP / SSE      +---------------------------+
| desktop/           |  ---------------->  | backend/ (FastAPI)        |
| Electron 桌面壳     |                     |  - app/main.py            |
+--------------------+                     |  - app/agents/ (编排/复算) |
                                           |  - app/storage.py (SQLite)|
+--------------------+     127.0.0.1       |  - app/files, terminal,   |
| frontend/          |  <--------------->  |    sse, skills, media     |
| React 19 + TS +    |                     +-------------+-------------+
| Vite + Tailwind v4 |                                   |
+--------------------+                     +-------------v-------------+
                                           | 本地数据目录 / workspaces/ |
                                           | skills/ 内置科研技能       |
                                           +---------------------------+
```

| 模块 | 职责 |
| --- | --- |
| `desktop/` | Electron 桌面外壳（`main.cjs`、`preload.cjs`、`electron-builder` 配置） |
| `frontend/` | React 19 / TypeScript / Vite 工作台界面、Markdown/KaTeX/Mermaid 渲染、终端与 3D 预览 |
| `backend/` | FastAPI 服务端、本地确定性复算引擎、多角色编排、证据核验与 SQLite 存储 |
| `skills/` | 内置科研技能（文献调研、假说生成、论文复现、审稿、幻灯片、科研绘图） |
| `scripts/` | Windows 便携包与三平台安装器构建、第三方许可证采集 |

### 工作区与离线边界

- **研究对话**：多模型/本机 CLI 切换、推理强度分段控制、工具调用折叠与实时流式输出。
- **项目总控**：6 阶段流程管道、待审/已确认知识与证据复核、项目设定与跨会话注入开关。
- **文献复算**：读取本地论文与 CSV/TSV，执行主算与独立核对双路计算并导出离线核查包（`.zip`）。
- **科研工坊**：论文工坊（立项、图件、LaTeX/BibTeX、审稿校验）、方案编排、科研看板、科研冲刺、头脑风暴、科研绘图、技能中心、自主探索、定时任务。

离线边界：
- 文献复算与核查包导出**无需模型密钥，默认不联网**。
- 对话模型、云端 API、外部 CLI 与 MCP 工具均需用户**显式配置**。安装包不包含模型权重、推理程序、API 额度或论文样本。
- 实测范围：当前确定性离线复算支持 **PCA 前两主成分累计解释率** 与 **Pearson 相关系数**（例如公开企鹅样例 342 行四列完整样本 vs 333 行全列完整样本的差异核对）。

### 逐条证据核验示例

新版规则对历史记录执行只读复核，保留原判并拆分「已核实的部分」与「仍缺的材料」：

![历史记录逐条复核，右侧展开已核实的部分与仍缺的材料](docs/images/g4-clause-review-replay.png)

---

## 开发、测试与打包

### 后端测试（离线，临时数据目录）

```powershell
$env:PROBELAB_DATA_DIR = Join-Path $env:TEMP ("probelab-test-" + [guid]::NewGuid())
Push-Location backend
try {
    .\.venv\Scripts\python.exe -m pytest -q tests
} finally {
    Pop-Location
}
```

### 前端构建

```bash
npm --prefix frontend run build
```

### 离线浏览器 UI 验收

需要本机已安装 Playwright 与 Chromium/Edge：

```bash
python backend/tests/browser/smoke_ui_polish.py --strict --report --frontend-dist frontend/dist
```

### 打包

```powershell
# 主打包入口：原生 Electron 桌面客户端 + 内嵌后端 + 自动冒烟
python scripts/build_desktop.py --version 1.1.0 --platform windows --arch x64 --smoke

# Electron Windows NSIS / Portable
npm --prefix desktop run dist:win

# 历史 Windows 独立便携包（需先构建 frontend/dist 并在 venv 安装 PyInstaller）
.\backend\.venv\Scripts\python.exe scripts\build_portable_win.py --version 1.1.0
```

跨平台原生桌面发布 CI 工作流为 `Release Native Desktop Client`（`.github/workflows/release-desktop.yml`）；安装器与历史便携包说明分别见 [docs/installers.md](docs/installers.md) 和 [docs/portable-windows-build.md](docs/portable-windows-build.md)。

---

## 目录结构

```text
.
├── backend/
│   ├── app/
│   │   ├── agents/        # 多角色编排、复算、证据核验与补证
│   │   ├── files/         # 文件读写与工作区工具
│   │   ├── media/         # 图像与导出辅助
│   │   ├── presentation/  # 幻灯片与文档生成
│   │   ├── skills/        # 技能加载与管理
│   │   ├── sse/           # 流式事件推送
│   │   ├── terminal/      # 内置终端会话
│   │   ├── config.py
│   │   ├── main.py
│   │   └── storage.py
│   └── tests/             # pytest 单元测试与 browser/ 验收脚本
├── desktop/               # Electron 桌面外壳
├── frontend/src/          # React 页面、组件与设计令牌
├── skills/                # 内置科研技能定义
├── scripts/               # 打包与许可证采集脚本
├── docs/                  # 使用指南、离线核查与构建文档
├── LICENSE
└── THIRD_PARTY_NOTICES.md
```

---

## 隐私与安全说明

- 服务默认仅绑定回环地址 `127.0.0.1`，不向外部遥测上报数据。
- 开发模式本地数据写入 `runtime/`、`workspaces/` 等目录，已加入 `.gitignore`。
- 模型密钥与运行数据由用户自行管理；若需阻止数据离开本机，请仅连接本机推理服务（如 Ollama / llama.cpp）并启用「纯本地隔离」。
- 使用外部 API、CLI Agent 或 MCP 前，请自行确认对方服务的数据处理政策与本地目录访问范围。
- 模型输出仍可能出现列名改写、引用偏差或误判，关键结论应通过证据编号与原始脚本人工复核。

## 相关文档

- [研究者多智能体与离线工作台指南](docs/researcher-multiagent-guide.md)
- [离线复算与核查包说明](docs/replication-offline-verification.md)
- [三平台安装器构建与卸载](docs/installers.md)
- [Windows 便携包构建与维护](docs/portable-windows-build.md)
- [UI/UX 优化与设计规范](docs/ui-ux-optimization-plan.md)

## 已知验证边界

- `v1.1.0` 原生 Electron 桌面端已完成 Windows x64 本地真实安装、运行、卸载并保留用户数据的闭环验证；macOS 与 Linux 安装包由 GitHub Actions 对应原生 Runner 构建并自动运行独立冒烟测试。
- 一次受控小模型（本地 Qwen2.5-0.5B）缺证测试共执行 10 次调用，完成了 333 行补算与局部返工，但仍会出现列名改写和不相关引用，最终按规则受阻停止、未写入已确认知识。

## License

[Apache-2.0](LICENSE) · 第三方组件许可声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
