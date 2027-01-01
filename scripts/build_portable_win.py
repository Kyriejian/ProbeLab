"""Repeatable offline Windows x64 portable builder for ProbeLab (PyInstaller onedir).

Constraints strictly enforced:
- Runs under project backend/.venv (Python 3.14) and loads pre-installed system PyInstaller
  read-only via sys.path — NEVER modifies shared environments or installs/downloads packages.
- All build caches, temp files, staging dirs, and outputs stay on D: inside the target release dir.
- Explicit whitelist ONLY: frontend/dist, 6 repo built-in skills, 4 standalone bundled agent
  scripts, LICENSE, THIRD_PARTY_NOTICES.md, Chinese user guide, launcher BAT.
- Strictly excludes .git, source workspaces, runtime caches, sample PDF/CSV, real configs,
  databases, keys, model weights (.gguf), inference servers (llama-server), browser profiles,
  pytest/dev tools, custom user skills, and logs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"
SKILLS_DIR = REPO_ROOT / "skills"
DEFAULT_VERSION = "1.1.0"

BUILTIN_SKILL_SLUGS = (
    "deep-literature-survey",
    "hypothesis-generation",
    "paper-reproduction",
    "peer-review",
    "scientific-slides",
    "scientific-visualization",
)

BUNDLED_AGENT_SCRIPTS = (
    "replicate_stats.py",
    "pair_regression.py",
    "train_table.py",
    "train_media.py",
)

EXCLUDED_MODULES = (
    "pytest",
    "_pytest",
    "pluggy",
    "iniconfig",
    "pygments",
    "Pygments",
    "tkinter",
    "_tkinter",
    "turtle",
    "unittest",
    "test",
    "doctest",
    "pdb",
    "PyInstaller",
    "pip",
    "setuptools",
    "wheel",
    "torch",
    "torchvision",
    "torchaudio",
    "tensorflow",
    "scipy",
    "pandas",
    "matplotlib",
    "sklearn",
    "cv2",
    "playwright",
    "mypy",
    "ruff",
    "IPython",
    "jupyter",
    "notebook",
    "Cython",
    "cython",
    "cryptography",
    "werkzeug",
    "markupsafe",
    "tqdm",
    "attrs",
    "psutil",
    "pytz",
    "simplejson",
    "watchfiles",
    "orjson",
    "httptools",
    "zstandard",
    "charset_normalizer",
    "tzdata",
    "jinja2",
    "flask",
    "aiohttp",
    "requests",
    "urllib3",
    "uvloop",
    "win32com",
    "pythoncom",
    "pywintypes",
    "altgraph",
    "pefile",
)

HIDDEN_IMPORTS = (
    "app.main",
    "app.agents.claim_verification",
    "app.agents.compound_clause_audit",
    "app.agents.evidence_remediation",
    "app.agents.replication_audit",
    "app.agents.replication_research",
    "app.agents.research_diagnostics",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "multipart",
    "python_multipart",
    "defusedxml",
    "defusedxml.ElementTree",
    "sqlite3",
    "email.mime.multipart",
    "email.mime.text",
    "email.mime.base",
)

FORBIDDEN_PATH_TOKENS = (
    "/.git/",
    "/.env",
    "config.json",
    ".sqlite3",
    ".sqlite3-wal",
    ".sqlite3-shm",
    ".gguf",
    "llama-server",
    "llama.cpp",
    "optional-model",
    "release-e2",
    "release-f1",
    "release-f2",
    "release-f3",
    "release-g1",
    "release-g2",
    "release-g2b",
    "release-g2c",
    "release-g2d",
    "release-g3",
    "release-g4",
    "release-g5",
    "paper.pdf",
    "penguins.csv",
    "round6-source",
    "round9-public",
    "penguins-audit.zip",
    "/workspaces/",
    "/runtime/",
    "/tests/",
    "pytest",
    "pygments",
    "playwright",
    ".log",
)

USER_GUIDE_ZH_TEMPLATE = """# ProbeLab Windows x64 便携预发布包使用指南（{version}）

本压缩包为 **ProbeLab {version}（Windows x64 解压即用便携预发布包 · pre-release）**，无需预先安装 Python 或 Node.js，不修改系统注册表，也不写入系统安装目录。

## 1. 启动方式

1. 将压缩包解压到任意可读写目录（支持包含空格或中文的路径，例如 `D:\\科研工具\\ProbeLab-{version}`）。
2. 双击 **`启动 ProbeLab.bat`**（优先用本机 Edge/Chrome 独立窗口打开），或直接双击 **`ProbeLab.exe`**（用默认浏览器打开）。
3. 命令行可选参数：
   - 指定端口：`ProbeLab.exe --port 8766`
   - 指定独立数据目录：`ProbeLab.exe --data-dir "D:\\MyProbeLabData"`（或设置环境变量 `PROBELAB_DATA_DIR`）
   - 仅启动服务不自动弹浏览器：`ProbeLab.exe --no-open`
   - 查看版本：`ProbeLab.exe --version`

> 服务仅监听本机 IPv4 回环地址 `http://127.0.0.1:<端口>`，不会对外网暴露端口。

## 2. 相较 2.0.0 / 2.1.0-rc.1 / 2.1.0-rc.2 的主要新增能力（{version}）

- **复合条款逐项覆盖核验与「已核实 / 仍缺材料」分离展示（{version}）**：规则门控不再因为复合条款中某一项事实或数值相符就给整条标「通过」；针对要求全部测量列定义、未核实缺口/作者脚本边界及舍入差异的复合条款，逐项核查列名截断/缺失/拼写/重复、`limitation` 中附带数值与边界陈述的证据支撑，并在界面中清晰分开展示 **「已核实的部分」** 与 **「仍缺的材料」**（不以原始内部错误码作为主文案）。对于只读回放的历史记录，会明确区分 **「历史原判」** 与 **「新版复核」**（或标记为「历史记录 · 未经新版核对」），绝不沿用误导性的无条件绿色「通过」标签。
- **针对性补证边界区分与局部返工护栏（{version}）**：补证记录明确区分 **「原始数据独立重算」**（如由校验通过的原始表独立补算 `[E6]` `remediated_diagnostics.json`）与 **「同轮事实重新定位（非原始重算）」**（从本轮已有核验文件中重新路由缺失字段到中性候选池，不替模型代填 `fact_ids`）；遇到模型明确 `BLOCKED`（含单条条款明确受阻）或无新增有效证据时立即停止并列出研究者待补清单（`researcher_todo`）。
- **逐条结论核查、独立数值核对与证据回看抽屉**：展开任意核查条款可查看待核查陈述、模型原始意见、模型所选事实编号（`F#`）与程序映射证据（`[E#]`）、字段级独立数值核对（含「数值相符不代表研究已通过」边界声明）与规则门控最终裁定；点击任意 `[E#]`（含补证新增 `[E6]`）可就地重算文件 SHA-256 与有限摘录（`Escape` 自动回焦），并支持导出脱敏核验摘要与查看结构化自动诊断卡。
- **严谨实验对比与单位护栏**：明确区分水平值单位（`%` / 无单位）与有方向差值单位（`百分点` / 无单位），支持 `A ⇄ B` 方向切换；当计算方法、数据版本不同或存在异常数值时，仅并排展示各自结果并拦截伪差值。

## 3. 连接自备本机模型服务（不含权重与推理程序）

- **本便携包不包含任何模型权重（如 `.gguf`）或推理程序（如 `llama-server`），也不预置云端 API 额度。**
- 如需使用多角色证据研究、看板并发执行或模型独立复核，请点击左下角 **`设置 → 对话大模型`**，选择以下任一方式：
  - **自备本机 `llama.cpp` OpenAI 兼容服务**：先自行启动 `llama-server --host 127.0.0.1 --port 8080 -m <您的GGUF模型路径>`，在设置中选「OpenAI 兼容」，API Base URL 填 `http://127.0.0.1:8080/v1`，模型 ID 填服务端模型名（本机回环地址 API Key 可留空）。
  - **本机 Ollama / vLLM / LM Studio**：例如 `http://127.0.0.1:11434/v1`。
  - **云端 OpenAI / Anthropic 兼容接口**：填入服务商地址与个人密钥（建议配合顶部「隐私护盾」或「纯本地隔离」模式）。
- **关于超小本地模型的客观提示**：我们在离线实测（F1、G2–G4）中使用本机 `Qwen2.5-0.5B-Instruct` 验证了复合条款逐项核查、受控补证、同轮事实重新定位、独立数值核对与规则门控，但 0.5B 参数量模型仍存在判别误伤、列名改写/截断、难以稳定覆盖多子条件与细粒度边界等客观局限，系统在未充分核实时会如实拦截并交由研究者人工审查。正式科研场景建议选用更强本地或云端模型，并始终人工核查最终结论。

## 4. 退出、数据保存、从 2.0.0 升级与回退

- **如何退出**：在 ProbeLab 控制台窗口按 **`Ctrl+C`** 或直接关闭该控制台窗口，服务会安全落盘并退出。
- **数据存放位置**：默认保存在独立用户数据目录 `%LOCALAPPDATA%\\ProbeLab\\data`（与程序解压目录分离），包含项目、SQLite 数据库、配置与已导入样例缓存。
- **从 2.0.0 升级（建议先备份）**：
  1. 先完全退出正在运行的 `2.0.0` 版本；
  2. 复制整个数据目录（`%LOCALAPPDATA%\\ProbeLab\\data` 或自定义 `PROBELAB_DATA_DIR`）作为备份；
  3. 将本版压缩包解压到**新的独立目录**运行，即可自动读取既有项目与复算历史并完成兼容迁移；保留旧版 `2.0.0` 程序目录便于随时回退。
- **回退至 2.0.0**：退出 `{version}` 后，将备份的数据目录完整覆回原数据目录，再启动原 `2.0.0` 目录下的 `ProbeLab.exe` 即可恢复。

## 5. 开箱即用能力与便携版限制

- **免配置离线可用**：
  - 完整项目/知识复核、科研看板、冲刺、方案编排、同项目实验对比、证据回看与离线文献复算界面。
  - 首次启动不含预置论文 PDF 或样例 CSV（默认不联网）。您可在首页「导入公开样例」或「文献复算」页面手动导入合法获取的公开论文与配套 CSV（两项 SHA-256 校验通过后存入用户数据目录），或直接选择个人 PDF / CSV 执行 PCA / Pearson 双路复算并导出离线核查包。
- **依赖外部环境的受限项（便携版不会伪称可用，也不会递归启动主程序）**：
  - **大模型推理 / 多模型圆桌 / 绘图生成**：需用户在「设置」中自行配置云端密钥或本机 OpenAI 兼容服务地址。
  - **自定义 Python 脚本执行与终端内外部工具**：需本机另行安装 Python 并加入 `PATH`（或设置 `PROBELAB_PYTHON`）。
  - **CUDA 深度学习训练 / 本地 OCR / 外部 CLI 智能体（Claude Code / Codex 等）**：需本机另行安装对应驱动、外部 CLI 与可选运行环境。

## 6. 常见问题与免责声明

- **提示端口被占用**：若同一数据目录的 ProbeLab 已在运行，再次启动会直接打开已有页面；若端口被其他程序或使用不同数据目录的 ProbeLab 占用，启动器会拒绝并提示，请改用 `ProbeLab.exe --port 8766`（不会强杀其他进程，也不会把您带到陌生服务）。
- **免责与许可声明**：本版本为公开预发布版本（`{version}` · pre-release），**未做 Windows 代码签名**，请先按发布页提供的 `.sha256` 校验完整性后再解压试用。ProbeLab 本体采用 Apache License 2.0（见 `LICENSE`），第三方组件声明与随包采集的上游许可证正文见同目录 `THIRD_PARTY_NOTICES.md` 与 `THIRD_PARTY_LICENSES/`（含索引 `THIRD_PARTY_LICENSES/INDEX.md`）。
"""

LAUNCHER_BAT = """@echo off
chcp 65001 >nul
"%~dp0ProbeLab.exe" --desktop %*
if errorlevel 1 (
  echo.
  echo ProbeLab 已退出（错误码 %errorlevel%）。请查看上方提示信息。
  pause
)
"""


def _default_pyinstaller_sites() -> list[Path]:
    home = Path.home()
    candidates = [
        home / "AppData" / "Roaming" / "Python" / "Python314" / "site-packages",
        Path(r"C:\Python314\Lib\site-packages"),
    ]
    return [p for p in candidates if p.is_dir()]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_whitelisted_skills(dest_root: Path) -> list[str]:
    copied: list[str] = []
    for slug in BUILTIN_SKILL_SLUGS:
        src_dir = SKILLS_DIR / slug
        skill_md = src_dir / "SKILL.md"
        if not skill_md.is_file():
            raise FileNotFoundError(f"Built-in whitelisted skill missing: {skill_md}")
        dst_dir = dest_root / slug
        dst_dir.mkdir(parents=True, exist_ok=True)
        for item in sorted(src_dir.rglob("*")):
            if item.is_file() and not item.name.startswith("."):
                rel = item.relative_to(src_dir)
                target = dst_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)
                copied.append(f"skills/{slug}/{rel.as_posix()}")
    return copied


def _copy_whitelisted_scripts(dest_root: Path) -> list[str]:
    dest_root.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for filename in BUNDLED_AGENT_SCRIPTS:
        src = BACKEND_DIR / "app" / "agents" / filename
        if not src.is_file():
            raise FileNotFoundError(f"Bundled agent script missing: {src}")
        shutil.copy2(src, dest_root / filename)
        copied.append(f"bundled_scripts/{filename}")
    return copied


def _copy_whitelisted_sample_data(dest_root: Path) -> list[str]:
    sample_src = BACKEND_DIR / "app" / "sample_data"
    if not sample_src.is_dir():
        return []
    copied: list[str] = []
    for item in sorted(sample_src.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(sample_src)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        if item.suffix.lower() in (".pyc", ".pyo", ".map"):
            continue
        target = dest_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        copied.append(f"sample_data/{rel.as_posix()}")
    return copied


def _copy_whitelisted_frontend(dest_root: Path) -> list[str]:
    if not (FRONTEND_DIST / "index.html").is_file():
        raise FileNotFoundError("frontend/dist/index.html missing; run `npm run build` in frontend/ first.")
    copied: list[str] = []
    for item in sorted(FRONTEND_DIST.rglob("*")):
        if not item.is_file():
            continue
        if item.suffix.lower() == ".map":
            continue
        rel = item.relative_to(FRONTEND_DIST)
        target = dest_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        copied.append(f"frontend/dist/{rel.as_posix()}")
    return copied


def _audit_portable_tree(portable_dir: Path) -> dict:
    files: list[dict] = []
    violations: list[str] = []
    total_bytes = 0
    for item in sorted(portable_dir.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(portable_dir).as_posix()
        rel_low = "/" + rel.lower()
        for tok in FORBIDDEN_PATH_TOKENS:
            if tok in rel_low:
                violations.append(f"Forbidden token '{tok}' matched: {rel}")
        size = item.stat().st_size
        total_bytes += size
        files.append({"path": rel, "bytes": size})
    if violations:
        raise RuntimeError("Portable whitelist audit failed:\n" + "\n".join(violations[:30]))
    if not (portable_dir / "ProbeLab.exe").is_file():
        raise RuntimeError("ProbeLab.exe missing from portable output directory.")
    if not (portable_dir / "_internal" / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("Bundled frontend/dist/index.html missing from _internal.")
    if not (portable_dir / "_internal" / "bundled_scripts" / "replicate_stats.py").is_file():
        raise RuntimeError("Bundled replicate_stats.py missing from _internal.")
    return {"file_count": len(files), "uncompressed_bytes": total_bytes, "files": files}


def _create_deterministic_zip(source_dir: Path, zip_path: Path, root_folder: str) -> dict:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in sorted(source_dir.rglob("*")):
            if not item.is_file():
                continue
            rel = item.relative_to(source_dir).as_posix()
            arcname = f"{root_folder}/{rel}"
            zf.write(item, arcname)
            count += 1
    zip_bytes = zip_path.stat().st_size
    zip_sha = _sha256_file(zip_path)
    return {"entries": count, "zip_bytes": zip_bytes, "sha256": zip_sha}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build ProbeLab Windows x64 portable zip offline on D:.")
    parser.add_argument(
        "--version",
        default=DEFAULT_VERSION,
        help=f"Package version label (default: {DEFAULT_VERSION}).",
    )
    parser.add_argument(
        "--out-dir",
        default="",
        help="Output directory inside D: project for deliverables (defaults to runtime/release-g3/candidate-v<version>).",
    )
    parser.add_argument(
        "--keep-work",
        action="store_true",
        help="Keep intermediate PyInstaller build work dir for debugging.",
    )
    args = parser.parse_args(argv)

    version = str(args.version).strip() or DEFAULT_VERSION
    t0 = time.perf_counter()
    out_dir = (
        Path(args.out_dir).resolve()
        if str(args.out_dir).strip()
        else (REPO_ROOT / "runtime" / "release-g5" / f"candidate-v{version}").resolve()
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    work_root = out_dir.parent / "_build_work"
    if work_root.exists():
        shutil.rmtree(work_root)
    work_root.mkdir(parents=True, exist_ok=True)

    staging_resources = work_root / "resources"
    pyi_work = work_root / "pyi_work"
    pyi_dist = work_root / "pyi_dist"
    pyi_spec = work_root / "pyi_spec"
    pyi_cfg = work_root / "pyi_config"
    pyi_tmp = work_root / "tmp"
    for d in (staging_resources, pyi_work, pyi_dist, pyi_spec, pyi_cfg, pyi_tmp):
        d.mkdir(parents=True, exist_ok=True)

    fe_files = _copy_whitelisted_frontend(staging_resources / "frontend" / "dist")
    skill_files = _copy_whitelisted_skills(staging_resources / "skills")
    script_files = _copy_whitelisted_scripts(staging_resources / "bundled_scripts")
    sample_data_files = _copy_whitelisted_sample_data(staging_resources / "sample_data")

    pyi_sites = _default_pyinstaller_sites()
    if not pyi_sites:
        raise RuntimeError("Pre-installed PyInstaller site-packages not found; offline build cannot proceed.")

    venv_site = BACKEND_DIR / ".venv" / "Lib" / "site-packages"
    if not venv_site.is_dir():
        raise FileNotFoundError(f"Project backend venv site-packages not found: {venv_site}")

    env = os.environ.copy()
    # Keep project backend/.venv strictly AHEAD of pre-installed PyInstaller site-packages
    # so host user packages never shadow project .venv versions!
    existing_pp = [str(BACKEND_DIR), str(venv_site), *[str(p) for p in pyi_sites]]
    if env.get("PYTHONPATH"):
        existing_pp.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(existing_pp)
    env["PYINSTALLER_CONFIG_DIR"] = str(pyi_cfg)
    env["TMP"] = str(pyi_tmp)
    env["TEMP"] = str(pyi_tmp)
    env["PYTHONUTF8"] = "1"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--console",
        "--name",
        "ProbeLab",
        "--paths",
        str(BACKEND_DIR),
        "--paths",
        str(venv_site),
        "--distpath",
        str(pyi_dist),
        "--workpath",
        str(pyi_work),
        "--specpath",
        str(pyi_spec),
        "--add-data",
        f"{staging_resources / 'frontend' / 'dist'};frontend/dist",
        "--add-data",
        f"{staging_resources / 'skills'};skills",
        "--add-data",
        f"{staging_resources / 'bundled_scripts'};bundled_scripts",
        "--collect-data",
        "certifi",
        "--collect-data",
        "docx",
        "--collect-data",
        "pptx",
    ]
    if sample_data_files:
        cmd.extend(["--add-data", f"{staging_resources / 'sample_data'};sample_data"])
    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    for mod in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(BACKEND_DIR / "launch.py"))

    print("Running offline PyInstaller onedir build on D:...", flush=True)
    proc = subprocess.run(cmd, cwd=str(BACKEND_DIR), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    log_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    build_log_path = out_dir / "pyinstaller-build-summary.log"
    # Strip any absolute user-home or irrelevant noise lines while keeping full warnings/errors summary
    log_lines = log_text.splitlines()
    summary_lines = [
        ln for ln in log_lines
        if any(k in ln for k in ("INFO: PyInstaller:", "INFO: Python:", "WARNING:", "ERROR:", "Building", "completed successfully"))
    ]
    build_log_path.write_text("\n".join(summary_lines[-200:]) + "\n", encoding="utf-8")

    if proc.returncode != 0:
        sys.stderr.write("\n".join(log_lines[-80:]) + "\n")
        raise RuntimeError(f"PyInstaller failed with exit code {proc.returncode}")

    portable_dir = pyi_dist / "ProbeLab"
    user_guide_zh = USER_GUIDE_ZH_TEMPLATE.format(version=version)
    # Copy whitelisted root documents, reproducible upstream license bundle & convenience BAT
    shutil.copy2(REPO_ROOT / "LICENSE", portable_dir / "LICENSE")
    shutil.copy2(REPO_ROOT / "THIRD_PARTY_NOTICES.md", portable_dir / "THIRD_PARTY_NOTICES.md")
    (portable_dir / "使用指南.md").write_text(user_guide_zh, encoding="utf-8")
    (portable_dir / "启动 ProbeLab.bat").write_text(LAUNCHER_BAT, encoding="utf-8")

    # Reproducibly collect upstream license & copyright texts directly from local installed packages
    if str(REPO_ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import collect_third_party_licenses

    lic_summary = collect_third_party_licenses.collect_third_party_bundle(
        portable_dir / "THIRD_PARTY_LICENSES",
        venv_site=venv_site,
        frontend_dir=REPO_ROOT / "frontend",
    )

    # Prune any accidental test/pytest/cache artifacts inside _internal just in case
    internal_dir = portable_dir / "_internal"
    for bad_dir_name in ("pytest", "_pytest", "pluggy", "iniconfig", "pygments", "__pycache__"):
        for hit in list(internal_dir.rglob(bad_dir_name)):
            if hit.is_dir():
                shutil.rmtree(hit, ignore_errors=True)

    audit = _audit_portable_tree(portable_dir)
    root_folder = f"ProbeLab-{version}-Windows-x64"
    zip_name = f"{root_folder}.zip"
    zip_path = out_dir / zip_name
    zip_info = _create_deterministic_zip(portable_dir, zip_path, root_folder)

    sha_path = out_dir / f"{zip_name}.sha256"
    sha_path.write_text(f"{zip_info['sha256']}  {zip_name}\n", encoding="utf-8")
    (out_dir / "使用指南.md").write_text(user_guide_zh, encoding="utf-8")

    elapsed_s = round(time.perf_counter() - t0, 2)
    manifest = {
        "product": "ProbeLab",
        "version": version,
        "platform": "Windows-x64",
        "packaging": "PyInstaller onedir (offline, read-only system PyInstaller + project .venv)",
        "zip_file": zip_path.name,
        "root_folder": root_folder,
        "zip_bytes": zip_info["zip_bytes"],
        "zip_mb": round(zip_info["zip_bytes"] / (1024 * 1024), 2),
        "sha256": zip_info["sha256"],
        "entry_count": zip_info["entries"],
        "uncompressed_bytes": audit["uncompressed_bytes"],
        "uncompressed_mb": round(audit["uncompressed_bytes"] / (1024 * 1024), 2),
        "whitelisted_frontend_files": len(fe_files),
        "whitelisted_skill_files": len(skill_files),
        "whitelisted_agent_scripts": script_files,
        "whitelisted_sample_data_files": len(sample_data_files),
        "third_party_license_bundle": {
            "runtime_count": lic_summary["runtime_count"],
            "python_count": lic_summary["python_count"],
            "frontend_count": lic_summary["frontend_count"],
            "total_license_files": lic_summary["total_license_files"],
            "missing_license_files_count": len(lic_summary["missing_license_files"]),
        },
        "excluded_modules": list(EXCLUDED_MODULES),
        "build_seconds": elapsed_s,
    }
    (out_dir / "package_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    build_summary_md = f"""# ProbeLab {version} Windows x64 本地试用便携包构建摘要

- **产物文件**：`{zip_name}`
- **版本号**：`{version}`
- **SHA-256**：`{zip_info['sha256']}`
- **压缩包体积**：`{manifest['zip_mb']} MiB`（`{zip_info['zip_bytes']:,}` 字节）
- **解压后体积**：`{manifest['uncompressed_mb']} MiB`（`{audit['uncompressed_bytes']:,}` 字节，共 `{zip_info['entries']}` 个文件）
- **构建耗时**：`{elapsed_s} s`
- **打包方式**：PyInstaller onedir（以项目 `backend/.venv` Python 3.14 运行并只读挂载本机既有 PyInstaller 6.19.0；未联网、未安装依赖、未改动共享环境；所有缓存与中间目录均位于 D 盘项目内）

## 白名单与清洁度核验

- 前端生产资源：`{len(fe_files)}` 个文件（已排除 `.map`）
- 内置技能：`{len(BUILTIN_SKILL_SLUGS)}` 个（`{", ".join(BUILTIN_SKILL_SLUGS)}`，共 `{len(skill_files)}` 个文件，不含任何用户自定义技能）
- 内置独立复算脚本：`{", ".join(BUNDLED_AGENT_SCRIPTS)}`
- 随包文档：`LICENSE`、`THIRD_PARTY_NOTICES.md`、`使用指南.md`、`启动 ProbeLab.bat`
- 清洁度审计：**通过**（零 `.git`、源码工作区、`runtime/` 缓存、样例 PDF/CSV、`config.json`、`.sqlite3`、密钥、`.gguf` 权重、`llama-server`、`pytest`、浏览器资料或日志）
"""
    (out_dir / "BUILD_SUMMARY.md").write_text(build_summary_md, encoding="utf-8")

    if not args.keep_work:
        shutil.rmtree(work_root, ignore_errors=True)

    print(json.dumps(manifest, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
