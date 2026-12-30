# ProbeLab 原生跨平台桌面客户端构建、签名与发布指南

本文档面向维护者与发布人员，说明如何使用 **Electron + 内嵌 PyInstaller 独立后端** 构建真正开箱即用、零系统 Python / Node.js 依赖、不依赖外部浏览器的跨平台原生桌面客户端安装包（Windows / macOS / Linux）。

> **与旧版工作流的关系**：仓库中保留的 [`.github/workflows/installers.yml`](../.github/workflows/installers.yml) 为 v1.0.0 历史方案（PyInstaller + 打开系统浏览器）。新版原生桌面客户端使用 [`scripts/build_desktop.py`](../scripts/build_desktop.py) 与 [`.github/workflows/release-desktop.yml`](../.github/workflows/release-desktop.yml)。

---

## 1. 架构概览

- **主窗口（Electron 35 原生 `BrowserWindow`）**：全程在独立桌面窗口中渲染 ProbeLab UI；外部 `http(s)` 文档链接交由系统浏览器打开，应用本体绝不通过浏览器启动。
- **内嵌独立后端（PyInstaller `--onedir`）**：打包态从 `process.resourcesPath/backend-bin/probelab-backend(.exe)` 启动独立后端进程，目标机器无需安装 Python 或 Node.js。
- **回环动态端口与隔离数据目录**：自动向 OS 申请空闲 `127.0.0.1` 端口（不与本机 `8765` 冲突），将 `PROBELAB_DATA_DIR` 固定到用户级数据目录（卸载/升级保留数据，绝不写安装目录）。
- **单实例锁与优雅启停**：重复双击图标唤醒已有窗口；窗口显示前呈现随系统深浅色切换的加载态；后端异常或超时显示中文诊断页（含日志路径、尾部日志与重试按钮）；退出时自动清理完整子进程树（Windows 使用 `taskkill /PID <pid> /T /F`，macOS/Linux 使用 `SIGTERM` + 超时 `SIGKILL`）。
- **跨平台原生菜单与桥接**：macOS 提供完整 Edit/Window/Copy/Paste 快捷键，Windows/Linux 默认自动隐藏菜单栏；保持 `window.deeplabDesktop` 与 `window.probelabDesktop` 原生文件/目录选择 API 兼容。

---

## 2. 产物矩阵与用户数据路径（以发布版本 `1.1.0` / tag `v1.1.0` 为例）

| 平台与架构 | CI Runner | 安装包文件名 | 默认用户数据目录 | 卸载行为 |
| --- | --- | --- | --- | --- |
| Windows x64 | `windows-2022` | `ProbeLab-1.1.0-Windows-x64-Setup.exe`（NSIS 安装向导）<br>`ProbeLab-1.1.0-Windows-x64-Portable.exe`（免安装便携版） | `%APPDATA%\ProbeLab\data`（可通过 `PROBELAB_DATA_DIR` 覆盖） | 支持自定义安装目录、开始菜单/桌面快捷方式；卸载默认保留用户数据（`deleteAppDataOnUninstall: false`） |
| macOS Apple Silicon (`arm64`) | `macos-15` | `ProbeLab-1.1.0-macOS-arm64.dmg` | `~/Library/Application Support/ProbeLab/data` | 将 `ProbeLab.app` 移至废纸篓，保留用户数据 |
| macOS Intel (`x64`) | `macos-15-intel` | `ProbeLab-1.1.0-macOS-x64.dmg` | `~/Library/Application Support/ProbeLab/data` | 将 `ProbeLab.app` 移至废纸篓，保留用户数据 |
| Linux x64 | `ubuntu-24.04` | `ProbeLab-1.1.0-Linux-x64.AppImage`<br>`ProbeLab-1.1.0-Linux-amd64.deb`<br>`ProbeLab-1.1.0-Linux-x86_64.rpm` | `~/.config/ProbeLab/data` | 删除 AppImage 或 `dpkg -r` / `rpm -e`，保留用户数据 |

桌面客户端运行日志位于 `<用户数据目录>/desktop-logs/probelab-desktop.log`。

---

## 3. 本地构建与冒烟测试（`scripts/build_desktop.py`）

构建脚本只在临时副本中对齐版本号并执行打包，**绝不修改工作区源码或 `desktop/package.json` 版本号**，也不打包 `runtime/`、`.env`、个人配置、缓存、测试数据或 sourcemap（`.map`）。

### 前置依赖
- Python 3.11+（已安装 `backend/requirements.txt` 与 `pyinstaller`）
- Node.js 20+ / npm

### 常用命令

```powershell
# 完整构建当前平台桌面安装包并执行独立进程冒烟测试
python scripts/build_desktop.py --platform windows --arch x64 --python <build-venv-python> --smoke

# Windows 仅构建 NSIS 安装向导（跳过便携版）并复用已有 frontend/dist
python scripts/build_desktop.py --platform windows --arch x64 --nsis-only --frontend-dist frontend/dist --python <build-venv-python> --smoke

# Windows 本地自签名测试证书（需已安装 Windows SDK signtool.exe；明确标注 self_signed_test）
python scripts/build_desktop.py --platform windows --arch x64 --nsis-only --self-sign --python <build-venv-python>

# 仅对已构建的解包目录重跑独立冒烟校验（剥离 .venv / VIRTUAL_ENV / PYTHONPATH）
python scripts/build_desktop.py --smoke-only --platform windows --arch x64 --out-dir dist-electron
```

构建完成后会在输出目录生成：
- 对应平台安装包（`.exe` / `.dmg` / `.AppImage` / `.deb` / `.rpm`）
- 每个安装包对应的 `.sha256` 与汇总 `SHA256SUMS.txt`
- `build-manifest.json`（包含文件大小、SHA-256、真实签名状态 `signing_status`、许可证汇总与冒烟结果）
- `smoke-desktop-<os>-<arch>.json`（若启用 `--smoke`）

---

## 4. 签名配置与诚实降级策略（发布方案 B）

当前采用 **方案 B**：保留全部商用代码签名 Secrets Hook + 默认启用 GitHub Sigstore `actions/attest-build-provenance@v2` 构建来源证明 + 发布 `SHA256SUMS.txt` + 如实披露签名状态。工作流与打包脚本均遵循**零伪造签名**原则：仅在配置了对应正式凭据时执行官方签名并标注 `official_signed` / `official_notarized`；未配置时安全降级并在 `signing-manifest.json` 与 GitHub Release 正文中如实说明。

| Secret 名称 | 用途 | 缺失时的行为 |
| --- | --- | --- |
| `WIN_CSC_LINK` / `WIN_CSC_KEY_PASSWORD` | Windows Authenticode `.pfx` 证书与密码（使用 SHA-256 + DigiCert RFC3161 时间戳） | 标注 `unsigned`；首次启动可能触发 SmartScreen，请核对 `SHA256SUMS.txt` |
| `MAC_CSC_LINK` / `MAC_CSC_KEY_PASSWORD` | macOS Developer ID Application 证书（启用 `hardenedRuntime` 与 `entitlements.mac.plist`） | 降级为 `codesign --force --deep --sign -` 规范 ad-hoc 签名并标注 `adhoc_macos` |
| `APPLE_ID` / `APPLE_APP_SPECIFIC_PASSWORD` / `APPLE_TEAM_ID` | macOS Apple 公证（Notarization，CI 在凭据齐全时于 `npm ci` 之后自动安装 `@electron/notarize`） | 仅做签名不公证，标注 `official_signed` |
| `GPG_PRIVATE_KEY` / `GPG_PASSPHRASE` | 对汇总 `SHA256SUMS.txt` 生成分离式签名 `SHA256SUMS.txt.asc` | 仅发布 `SHA256SUMS.txt` 与 GitHub Sigstore provenance |

此外，**所有平台产物均默认启用 GitHub 官方 `actions/attest-build-provenance@v2`（Sigstore）供应链构建来源证明**，无需额外证书即可使用以下命令核验：

```bash
gh attestation verify <安装包文件名> --repo Kyriejian/ProbeLab
```

---

## 5. GitHub Actions 自动发布流程

[`.github/workflows/release-desktop.yml`](../.github/workflows/release-desktop.yml) 支持两种触发方式：

1. **手动触发（`workflow_dispatch`）**：可指定 `version`（例如 `1.1.0`，留空则读取 `desktop/package.json` 的 `1.1.0`）及是否 `publish_release`（默认 `false`，仅产出可下载的构建 Artifact）。
2. **标签发布（`push` tag `v*`，例如 `v1.1.0`）**：自动剥离 `v` 前缀作为版本号，并行构建 4 平台安装包、逐平台运行独立冒烟测试与 Sigstore provenance 签名，汇总生成统一 `SHA256SUMS.txt`、`signing-manifest.json` 后自动创建/更新 GitHub Release。

> **关于 `--self-sign`（仅限本地测试）**：`scripts/build_desktop.py --self-sign` 使用 PowerShell `New-SelfSignedCertificate` 创建临时自签名证书，导出公钥 `.cer` 供测试机显式导入信任后验证签名链路；它不被 Windows SmartScreen 默认信任，绝不可当作正式商用签名分发。

> **关于 macOS 官方公证说明**：`afterSign.cjs` 针对无证书环境使用 `--force --deep --sign -` 做 ad-hoc 签名；启用官方 Developer ID 与公证后，若 Apple notarytool 对嵌套 PyInstaller 二进制提出严格签名顺序要求，建议结合 `electron-builder` 的 `mac.binaries` 配置显式由内而外签名并验证。
