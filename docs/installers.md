# ProbeLab 跨平台原生安装器构建与验证指南（Windows / macOS / Linux）

本文档面向维护者，说明如何通过 GitHub Actions 工作流 [`.github/workflows/installers.yml`](../.github/workflows/installers.yml) 或本地脚本在 **Windows x64**、**macOS（Apple Silicon / Intel）** 与 **Linux x86_64** 上构建、校验和冒烟测试 ProbeLab 原生安装包。

---

## 1. 目标产物与适用平台

默认版本对齐为 **`1.0.0`**（从工作流固定的源提交 `da3132a380e1af44846fb3593ee76a2203b80f99` 检出，在临时构建副本中将 UI、`/api/health`、启动器与安装包版本统一对齐为输入版本号，不修改主工作区既有业务代码与历史归档；说明 `v1.0.0` 与 `v2.1.0-rc.3` 应用源相同，版本号由发布标签决定）。

| 平台与架构 | CI Runner | 安装包文件名 | Actions Artifact 名称 | 安装形态 |
| --- | --- | --- | --- | --- |
| Windows x64 | `windows-2022` | `ProbeLab-1.0.0-Windows-x64-Setup.exe` | `installers-windows-x64` | NSIS per-user 安装向导（开始菜单 + 桌面快捷方式 + 卸载程序） |
| macOS Apple Silicon (`arm64`) | `macos-15` | `ProbeLab-1.0.0-macOS-arm64.dmg` | `installers-macos-arm64` | 标准拖拽 DMG（`ProbeLab.app` + `Applications` 符号链接） |
| macOS Intel (`x64`) | `macos-15-intel` | `ProbeLab-1.0.0-macOS-x64.dmg` | `installers-macos-x64` | 标准拖拽 DMG（`ProbeLab.app` + `Applications` 符号链接） |
| Linux x86_64 (Debian/Ubuntu) | `ubuntu-22.04` | `ProbeLab-1.0.0-Linux-amd64.deb` | `installers-linux-x64` | 原生 `.deb`（`/opt/probelab`、`/usr/bin/probelab`、`.desktop`、图标） |
| Linux x86_64 (Fedora/RHEL/openSUSE) | `ubuntu-22.04` | `ProbeLab-1.0.0-Linux-x86_64.rpm` | `installers-linux-x64` | 原生 `.rpm`（禁用 strip 与自动依赖剥离，保留完整 PyInstaller 载荷） |

> 每个 Actions Artifact 内均**扁平**仅放置对应安装包、`.sha256` 校验文件与简洁的 `smoke-<platform>.json` 冒烟结果，不包含源码树、构建缓存、用户配置、凭据或公开样例文件。

---

## 2. 安装目录、用户数据路径与卸载行为

所有平台的安装版均仅监听本机回环地址 **`http://127.0.0.1:<端口>`** 并使用系统浏览器打开工作台；程序目录按只读处理，**绝不向程序安装目录写入用户数据**。卸载程序仅移除 ProbeLab 安装文件与菜单入口，**默认完整保留用户研究数据**。

| 平台 | 默认程序安装位置 | 默认用户数据目录（可通过 `PROBELAB_DATA_DIR` 或 `--data-dir` 覆盖） | 卸载方式与数据保留说明 |
| --- | --- | --- | --- |
| **Windows x64** | `%LOCALAPPDATA%\Programs\ProbeLab`（用户级，无需管理员权限） | `%LOCALAPPDATA%\ProbeLab\data` | 通过「应用和功能」或开始菜单 `Uninstall ProbeLab` 卸载；基于精确文件清单逐项删除（**不使用递归 `RMDir /r`**，不误删同目录无关文件），保留用户数据目录 |
| **macOS (`arm64` / `x64`)** | `/Applications/ProbeLab.app`（由 DMG 拖入） | `~/Library/Application Support/ProbeLab`（若已存在历史 `~/.local/share/probelab` 则自动沿用） | 将 `/Applications/ProbeLab.app` 移至废纸篓即可卸载，保留用户数据目录 |
| **Linux x86_64** | `/opt/probelab`（命令入口 `/usr/bin/probelab`） | `$XDG_DATA_HOME/probelab`（默认 `~/.local/share/probelab`） | `sudo dpkg -r probelab` / `sudo apt remove probelab` 或 `sudo dnf remove probelab` / `sudo rpm -e probelab`，保留用户数据目录 |

> 目标机器无需预装 Python 或 Node.js；离线文献复算与核查包开箱可用，大模型推理服务（本机 `llama.cpp`/Ollama 或云端 API）仍为可选配置。

---

## 3. 签名与安全边界（如实声明）

本批构建脚本与工作流**不包含任何商用代码签名证书或 Apple 公证凭据**，亦**不关闭或绕过操作系统安全机制**：

- **Windows x64**：`ProbeLab-1.0.0-Windows-x64-Setup.exe` **未做 Authenticode 代码签名**。首次运行可能触发 Windows SmartScreen 提示，用户应先核对发布页提供的 `.sha256` 校验和后再确认运行。
- **macOS (`arm64` / `x64`)**：`ProbeLab.app` 仅执行 **`codesign --force --deep --sign -` 本地 ad-hoc 签名**（满足 Apple Silicon 原生执行要求），**未经过 Apple Developer ID 签名与 Apple 公证（Notarization）**。首次打开可能触发 Gatekeeper 提示，需用户按 macOS 标准系统设置放行。
- **Linux (`.deb` / `.rpm`)**：安装包**未做 GPG 仓库签名**，安装前请先校验 `.sha256`。

---

## 4. 构建脚本与目录结构

- [`scripts/installers/make_icons.py`](../scripts/installers/make_icons.py)：离线基于 Pillow 生成 `probelab-256.png`、`probelab-512.png`、`probelab.ico` 与 `probelab.icns`。
- [`scripts/installers/collect_licenses.py`](../scripts/installers/collect_licenses.py)：跨平台从当前构建环境采集 CPython、PyInstaller、后端 Python 与前端非开发期依赖的真实上游许可证原文至 `THIRD_PARTY_LICENSES/`（不编造正文，不泄露宿主机路径）。
- [`scripts/installers/build_app.py`](../scripts/installers/build_app.py)：复制干净源码副本、在副本内对齐发布版本号及最小跨平台兼容项、执行 `npm ci && npm run build` 与 PyInstaller 冻结、写入 `LICENSE` / `THIRD_PARTY_NOTICES.md` / `THIRD_PARTY_LICENSES/` 并做白名单审计。
- [`scripts/installers/windows_installer.nsi`](../scripts/installers/windows_installer.nsi) & [`scripts/installers/package_windows.py`](../scripts/installers/package_windows.py)：生成精确卸载清单并调用 `makensis` 产出 Windows NSIS 安装向导。
- [`scripts/installers/package_macos.py`](../scripts/installers/package_macos.py)：校验 Mach-O 架构（`lipo -archs`）、执行 ad-hoc 签名及校验、通过 `hdiutil` 生成标准拖拽 DMG。
- [`scripts/installers/package_linux.py`](../scripts/installers/package_linux.py)：生成 `.desktop`、图标与 `/usr/bin/probelab`，分别通过 `dpkg-deb` 与 `rpmbuild`（关闭 strip 与 `AutoReqProv`）产出 `.deb` 和 `.rpm`。
- [`scripts/installers/smoke_installed.py`](../scripts/installers/smoke_installed.py)：跨平台安装后离线冒烟脚本（独立临时 `PROBELAB_DATA_DIR`、随机 `127.0.0.1` 端口、不启用模型，校验 `--version`、`/api/health`、首页 HTML 与静态资源及干净退出，失败时输出完整日志）。

---

## 5. GitHub Actions 运行与验证步骤

1. 在 GitHub 仓库 **Actions → Build Cross-Platform Installers** 手动触发 `workflow_dispatch`（工作流固定 `RELEASE_VERSION=1.0.0`，`APP_COMMIT=da3132a380e1af44846fb3593ee76a2203b80f99`）。
2. 工作流权限限定为 `contents: read`，`actions/checkout` 设置 `persist-credentials: false`，不访问任何 Secrets，也不会自动创建或修改 Release。
3. 4 个平台 Job 相互独立运行（单 Job 超时 `35` 分钟），任一失败可单独重跑：
   - **Windows**：静默安装到含空格临时路径 → 验证开始菜单/桌面快捷方式与 `smoke_installed.py` → 静默卸载并验证用户数据与同目录无关文件均被保留。
   - **macOS (`arm64` & `x64`)**：只读挂载 DMG → 验证 `Applications` 链接并复制 `.app` → 校验 `Info.plist`、`lipo -archs`、`codesign --verify --deep --strict` 与 `smoke_installed.py` → 卸载卷并清理。
   - **Linux**：`dpkg -i` 安装 `.deb` → `desktop-file-validate` 与 `smoke_installed.py` → `dpkg -r` 验证数据保留；`rpm -qpi/-qpl` 核验 `.rpm` 后用 `rpm2cpio | cpio` 解包并运行解包后的 `/opt/probelab/ProbeLab` 执行 `smoke_installed.py`。
4. 全部通过后，由维护者下载 4 个 `installers-*` Artifact，复核 `.sha256` 与 `smoke-*.json` 后再手工上传至对应 GitHub Release。
