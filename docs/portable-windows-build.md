# ProbeLab Windows x64 便携预发布包构建与维护指南

本文档面向维护者，说明如何使用仓库内已有环境离线构建 **Windows x64 解压即用便携预发布包（PyInstaller onedir）**，以及路径分离、第三方许可证采集、安全边界与验收步骤。

## 1. 打包架构与路径分离

- **PyInstaller onedir + 本机浏览器（保留 `desktop/` 开发入口）**：
  - 以项目虚拟环境 `backend/.venv/Scripts/python.exe` 运行构建脚本，在进程内存 `PYTHONPATH` 中将项目 `backend/.venv/Lib/site-packages` 置于**最高优先级**，仅在末尾只读挂载本机预装的 `PyInstaller` 路径，**不修改共享环境、不联网安装依赖，也避免宿主全局包覆盖 `.venv` 版本或混入无关包**。
- **内置只读资源与用户持久数据分离**：
  - 冻结模式下（`sys.frozen == True`）：
    - `APP_ROOT` 指向解包后的只读内置资源目录 `_internal/`（含 `frontend/dist`、6 个内置 `skills/`、`bundled_scripts/`）。
    - `DATA_ROOT` 优先读取显式环境变量 `PROBELAB_DATA_DIR`（或启动参数 `--data-dir`）；未设置时默认写入 `%LOCALAPPDATA%\ProbeLab\data`，与程序解压目录完全解耦。

## 2. 显式白名单、第三方许可采集与排除规则

构建脚本 [scripts/build_portable_win.py](../scripts/build_portable_win.py) 采用严格白名单，并在打包 ZIP 前执行自动审计：

- **纳入**：`backend/launch.py`、`backend/app/` 运行期模块、`frontend/dist/`（排除 `.map`）、6 个仓库内置技能（`skills/<slug>/SKILL.md`）、4 个独立复算脚本源码（`bundled_scripts/*.py`）、`LICENSE`、`THIRD_PARTY_NOTICES.md`、`THIRD_PARTY_LICENSES/`、`使用指南.md`、`启动 ProbeLab.bat`。
- **可复现第三方许可证采集**：构建时自动调用 [scripts/collect_third_party_licenses.py](../scripts/collect_third_party_licenses.py)，从本机已安装的 CPython 运行时、PyInstaller 引导层、`backend/.venv` 运行期发行包与 `frontend/package-lock.json` 非开发依赖中直接采集上游许可原文与版权文件至 `THIRD_PARTY_LICENSES/`（附索引 `INDEX.md` 与 `license_inventory.json`），零编造文本、零本机绝对路径泄露。
- **强制排除**：`.git`、源码工作区、`runtime/`、`workspaces/`、示例 PDF/CSV（`paper.pdf` / `penguins.csv`）、真实配置（`config.json`）、数据库（`*.sqlite3`）、密钥（`.env`）、本机模型权重（`*.gguf`）与推理程序（`llama-server` / `llama.cpp` / `optional-model`）、历史发布与验收目录（`release-e2` / `release-f*` / `release-g*`）、`pytest` / `Pygments` / `tkinter` / `torch` / `playwright` / 宿主无关可选包（`Cython` / `cryptography` / `werkzeug` / `tqdm` / `watchfiles` 等）、用户自定义技能、浏览器资料与日志。

## 3. 离线构建命令

1. 先构建前端生产资源：
   ```powershell
   npm --prefix frontend run build
   ```
2. 执行便携预发布包构建（默认版本 `2.1.0-rc.3`，输出至 `runtime/release-g5/candidate-v2.1.0-rc.3/ProbeLab-2.1.0-rc.3-Windows-x64.zip`，不覆盖历史归档）：
   ```powershell
   backend\.venv\Scripts\python.exe scripts\build_portable_win.py --version 2.1.0-rc.3 --out-dir runtime\release-g5\candidate-v2.1.0-rc.3
   ```
   临时工作目录 `_build_work` 位于目标输出目录同级，构建完成后自动清理。

## 4. 启动器与冻结模式安全边界

- 仅监听 IPv4 回环地址 `127.0.0.1`（默认端口 `8765`，支持 `--port`、`--data-dir`、`--desktop`、`--no-open`、`--version`）。
- 端口被同数据目录的 ProbeLab 实例占用时提示并复用现有地址；若被其他程序或使用不同数据目录的 ProbeLab 占用，则**明确报错并退出（返回码 1）**。
- 冻结后禁止将宿主 `ProbeLab.exe` 当作 `python` 递归启动；未检测到外部 Python / CUDA / OCR / CLI / 模型密钥时返回明确限制提示。
- 本预发布包**未做 Windows 代码签名**，对外提供 `.zip.sha256` 供用户解压前校验完整性。

## 5. 离线验收命令

- 隔离后端全量单元测试（全新检出无 `runtime/` 时自动使用合成几何夹具）：
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m pytest -q tests
  ```
- 便携版本一致性与冻结边界单测：
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m pytest -q tests/test_portable_e2.py tests/test_portable_f3.py
  ```
- 离线前端界面交互验收（桌面 1366×900 与 390×844 窄屏）：
  ```powershell
  python backend/tests/browser/smoke_release_g4_ui.py
  ```
- 解压式便携预发布包验收（中文与空格路径、净化 PATH、独立数据目录、第三方许可随包核验、零外网与临时回环模拟）：
  ```powershell
  python backend/tests/browser/smoke_release_g5_portable.py
  ```
