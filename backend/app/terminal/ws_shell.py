"""Interactive workspace-scoped WebSocket terminal supporting real-time streaming and Ctrl+C."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from ..config import IS_FROZEN


def _build_env(workspace_root: Path) -> dict[str, str]:
    env = dict(os.environ)
    if not IS_FROZEN:
        venv_bin = Path(sys.executable).parent
        env["PATH"] = str(venv_bin) + os.pathsep + env.get("PATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["TERM"] = "xterm-256color"
    env["PROBELAB_WORKSPACE"] = str(workspace_root)
    env["DEEPLAB_WORKSPACE"] = str(workspace_root)
    return env


def _safe_cd(root: Path, current: Path, target_str: str) -> Path:
    raw = target_str.strip().strip('"').strip("'")
    if not raw or raw == "~":
        return root
    cand = Path(raw)
    resolved = cand.resolve(strict=False) if cand.is_absolute() else (current / raw).resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("终端目录切换限制在当前任务工作区内。") from exc
    if not resolved.is_dir():
        raise ValueError(f"目录不存在：{raw}")
    return resolved


async def handle_terminal_ws(websocket: WebSocket, workspace_root: Path) -> None:
    await websocket.accept()
    root = workspace_root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    current_dir = root
    env = _build_env(root)
    active_proc: asyncio.subprocess.Process | None = None
    active_task: asyncio.Task[Any] | None = None

    async def send(kind: str, **payload: Any) -> None:
        try:
            await websocket.send_text(json.dumps({"type": kind, **payload}, ensure_ascii=False))
        except Exception:
            pass

    def rel_prompt() -> str:
        rel = current_dir.relative_to(root).as_posix()
        return "workspace" if rel == "." else f"workspace/{rel}"

    env_badge = (
        "便携模式 · 依赖本机已安装命令行工具"
        if IS_FROZEN
        else f"Python {sys.version.split()[0]} · .venv active"
    )
    await send(
        "output",
        data=(
            f"\x1b[1;36mProbeLab Scientific Terminal\x1b[0m  "
            f"\x1b[90m({env_badge})\x1b[0m\r\n"
            f"\x1b[90mWorkspace: {root}\x1b[0m\r\n"
            f"\x1b[90mType any PowerShell command. Ctrl+C stops running commands.\x1b[0m\r\n"
        ),
    )
    await send("prompt", cwd=rel_prompt())

    async def run_command(cmd_line: str) -> None:
        nonlocal current_dir, active_proc
        stripped = cmd_line.strip()
        if not stripped:
            await send("prompt", cwd=rel_prompt())
            return

        # Built-in cd / cls / clear handling
        low = stripped.lower()
        if low in {"clear", "cls"}:
            await send("clear")
            await send("prompt", cwd=rel_prompt())
            return
        if low == "pwd":
            await send("output", data=f"{current_dir}\r\n")
            await send("prompt", cwd=rel_prompt())
            return
        if low == "cd" or low.startswith("cd "):
            arg = stripped[2:].strip()
            try:
                current_dir = _safe_cd(root, current_dir, arg)
                await send("output", data=f"\x1b[90m{current_dir}\x1b[0m\r\n")
            except ValueError as exc:
                await send("output", data=f"\x1b[31m{exc}\x1b[0m\r\n")
            await send("prompt", cwd=rel_prompt())
            return

        try:
            if os.name == "nt":
                wrapped = (
                    "$OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
                    "[Console]::OutputEncoding = $OutputEncoding; "
                    + stripped
                )
                args = ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", wrapped]
            else:
                args = ["/bin/bash", "-lc", stripped]

            proc = await asyncio.create_subprocess_exec(
                *args,
                cwd=str(current_dir),
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=0x08000000 if os.name == "nt" else 0,  # CREATE_NO_WINDOW
            )
            active_proc = proc

            async def pump(stream: asyncio.StreamReader | None, is_err: bool = False) -> None:
                if stream is None:
                    return
                while True:
                    chunk = await stream.read(2048)
                    if not chunk:
                        break
                    text = chunk.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\n", "\r\n")
                    if is_err:
                        await send("output", data=f"\x1b[31m{text}\x1b[0m")
                    else:
                        await send("output", data=text)

            await asyncio.gather(pump(proc.stdout, False), pump(proc.stderr, True))
            rc = await proc.wait()
            if rc != 0:
                await send("output", data=f"\x1b[33m[exit {rc}]\x1b[0m\r\n")
            await send("done", exit_code=rc, cwd=rel_prompt())
        except asyncio.CancelledError:
            await send("output", data="\x1b[33m^C\x1b[0m\r\n")
            await send("done", exit_code=130, cwd=rel_prompt())
        except Exception as exc:
            await send("output", data=f"\x1b[31mTerminal error: {exc}\x1b[0m\r\n")
            await send("done", exit_code=1, cwd=rel_prompt())
        finally:
            active_proc = None

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            mtype = msg.get("type")
            if mtype == "exec":
                if active_task and not active_task.done():
                    await send("output", data="\x1b[33m[command already running; press Ctrl+C to interrupt]\x1b[0m\r\n")
                else:
                    active_task = asyncio.create_task(run_command(str(msg.get("command") or "")))
            elif mtype == "interrupt":
                if active_proc is not None:
                    try:
                        active_proc.terminate()
                    except Exception:
                        pass
                if active_task and not active_task.done():
                    active_task.cancel()
                else:
                    await send("output", data="^C\r\n")
                    await send("prompt", cwd=rel_prompt())
    except WebSocketDisconnect:
        if active_proc is not None:
            try:
                active_proc.terminate()
            except Exception:
                pass
        if active_task and not active_task.done():
            active_task.cancel()
