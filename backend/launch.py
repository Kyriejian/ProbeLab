"""Run ProbeLab on IPv4 loopback and open the local browser only after the server is ready."""
from __future__ import annotations

import argparse
import http.client
import json
import multiprocessing
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

import uvicorn

APP_VERSION = "2.1.0-rc.3"


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def open_workspace(url: str, desktop: bool) -> None:
    if desktop:
        for root in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            if not os.getenv(root):
                continue
            for rel in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                binary = Path(os.environ[root]) / rel
                if binary.is_file():
                    subprocess.Popen([str(binary), "--app=" + url, "--window-size=1440,920"])
                    return
    webbrowser.open(url)


def probe_existing_server(port: int, timeout: float = 3.0) -> dict[str, Any] | None:
    """Query http://127.0.0.1:<port>/api/health without modifying any remote process."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", "/api/health")
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        raw = resp.read(16384)
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, http.client.HTTPException, ValueError, UnicodeDecodeError):
        return None
    finally:
        conn.close()


def classify_port_conflict(
    info: dict[str, Any] | None,
    expected_fingerprint: str,
    expected_instance: str,
    is_frozen: bool,
) -> str:
    """Return 'same_instance', 'other_probelab', or 'other_service'."""
    if not info or not info.get("ok"):
        return "other_service"
    version_ok = str(info.get("version", "")).startswith(("1.8", "2."))
    is_probelab = info.get("app") == "probelab" or (
        version_ok and "research_loop" in info and "replication" in info
    )
    if not (version_ok and is_probelab):
        return "other_service"
    remote_fp = info.get("data_root_fingerprint")
    if isinstance(remote_fp, str) and remote_fp:
        return "same_instance" if remote_fp == expected_fingerprint else "other_probelab"
    # Backward compatibility with older source builds without data_root_fingerprint
    if not is_frozen and info.get("instance") == expected_instance:
        return "same_instance"
    return "other_probelab"


def _bind_loopback(port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", port))
        return listener
    except OSError:
        listener.close()
        raise


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    _configure_stdio()

    parser = argparse.ArgumentParser(
        prog="ProbeLab",
        description="ProbeLab 本机科研工作台启动器（仅监听 127.0.0.1 回环地址）",
    )
    parser.add_argument("--port", type=int, default=8765, help="监听端口，默认 8765")
    parser.add_argument("--data-dir", default="", help="显式指定数据目录（等同设置 PROBELAB_DATA_DIR）")
    parser.add_argument("--desktop", action="store_true", help="优先使用 Edge/Chrome 应用窗口打开")
    parser.add_argument("--no-open", action="store_true", help="启动就绪后不自动打开浏览器（用于脚本与测试）")
    parser.add_argument("--version", action="store_true", help="显示版本并退出")
    options = parser.parse_args(argv)

    if options.version:
        mode = "portable-frozen" if _is_frozen() else "source"
        print(f"ProbeLab {APP_VERSION} ({mode})")
        return 0

    if not (1 <= options.port <= 65535):
        print(f"端口无效：{options.port}，请指定 1-65535 之间的端口。", file=sys.stderr)
        return 2

    if options.data_dir:
        os.environ["PROBELAB_DATA_DIR"] = str(Path(options.data_dir).expanduser().resolve())

    if not _is_frozen():
        backend_dir = str(Path(__file__).resolve().parent)
        if backend_dir not in sys.path:
            sys.path.insert(0, backend_dir)

    try:
        from app import config as app_config
    except Exception as exc:
        print(f"加载配置模块失败：{exc}", file=sys.stderr)
        return 1

    url = f"http://127.0.0.1:{options.port}"
    expected_fp = app_config.DATA_ROOT_FINGERPRINT
    expected_inst = (
        app_config.DATA_ROOT.name
        if app_config.DATA_ROOT in (app_config.APP_ROOT / "runtime" / "preview", app_config.APP_ROOT / "runtime" / "research")
        else "main"
    )

    # Reserve IPv4 loopback port BEFORE initializing DB or persistent state.
    try:
        listener = _bind_loopback(options.port)
    except OSError as exc:
        info = probe_existing_server(options.port)
        kind = classify_port_conflict(info, expected_fp, expected_inst, app_config.IS_FROZEN)
        if kind == "same_instance":
            print(f"检测到同一数据目录的 ProbeLab 已在 {url} 运行。", flush=True)
            if not options.no_open:
                open_workspace(url, options.desktop)
            return 0
        if kind == "other_probelab":
            print(
                f"端口 {options.port} 已被使用另一数据目录的 ProbeLab 实例占用（不会自动切换或关闭它）。"
                f"请改用其他端口，例如：--port {options.port + 1 if options.port < 65535 else 8766}",
                file=sys.stderr,
            )
            return 1
        print(
            f"无法在 {url} 启动：该端口已被其他程序占用（已停止，不会打开陌生服务，也不会强行结束其他进程）。"
            f"请使用 --port 指定空闲端口。详情：{exc}",
            file=sys.stderr,
        )
        return 1

    try:
        app_config.ensure_directories()
        from app.main import app as fastapi_app
    except Exception as exc:
        listener.close()
        print(f"ProbeLab 启动初始化失败（数据目录：{app_config.DATA_ROOT}）：{exc}", file=sys.stderr)
        return 1

    server = uvicorn.Server(
        uvicorn.Config(
            fastapi_app,
            host="127.0.0.1",
            port=options.port,
            log_level="warning",
            access_log=False,
        )
    )

    def _request_exit(_signum: int, _frame: Any) -> None:
        server.should_exit = True

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _request_exit)
            except (ValueError, OSError):
                pass

    def _on_ready() -> None:
        while not server.started:
            if server.should_exit:
                return
            time.sleep(0.08)
        print(f"ProbeLab 已就绪：{url}", flush=True)
        print(f"数据目录：{app_config.DATA_ROOT}", flush=True)
        if app_config.IS_FROZEN:
            print(
                "便携模式提示：离线文献复算与核查包导出开箱可用；自定义 Python 脚本、CUDA 训练、外部 CLI 与在线模型需本机另行准备对应环境或密钥。",
                flush=True,
            )
        print("退出方式：在此窗口按 Ctrl+C 或直接关闭窗口即可安全停止服务。", flush=True)
        if not options.no_open:
            open_workspace(url, options.desktop)

    threading.Thread(target=_on_ready, daemon=True).start()
    try:
        server.run(sockets=[listener])
    except KeyboardInterrupt:
        server.should_exit = True
    except Exception as exc:
        print(f"ProbeLab 运行异常退出：{exc}", file=sys.stderr)
        return 1
    finally:
        try:
            listener.close()
        except OSError:
            pass

    if not server.started:
        print(f"ProbeLab 未能正常启动于 {url}，请检查数据目录权限或端口状态。", file=sys.stderr)
        return 1
    print("ProbeLab 已安全退出。", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
