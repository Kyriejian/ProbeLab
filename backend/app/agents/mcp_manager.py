"""Round 5D: Standard MCP Server Manager (stdio + HTTP/SSE JSON-RPC 2.0) with Research Privacy Shield Gate.

Capabilities:
1. Manage persistent MCP servers (stdio subprocess or HTTP/SSE endpoint) with write-only Secret expansion.
2. Enforce Research Privacy Shield BEFORE any remote HTTP/SSE MCP connection (`local_only` blocks non-local URLs).
3. Perform real MCP JSON-RPC 2.0 `initialize` + `tools/list` discovery and `tools/call` execution.
4. Expose discovered MCP tools cleanly as OpenAI function schemas (`mcp__<server_slug>__<tool_name>`)
   for seamless injection into ProbeLab's native research agent!
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Any

import httpx

from .. import storage
from ..config import load_config
from . import infra, privacy

MCP_PRESETS: list[dict[str, Any]] = [
    {
        "id": "python_local_mcp",
        "name": "本地 Python MCP 脚本",
        "description": "运行本机自定义 Python MCP 工具服务（stdio，零数据外发）",
        "transport": "stdio",
        "command": "python",
        "args": ["-u", "path/to/my_lab_mcp.py"],
        "url": "",
    },
    {
        "id": "filesystem_mcp",
        "name": "Filesystem MCP (npx)",
        "description": "标准开源文件系统 MCP 服务，安全读写指定科研目录",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "."],
        "url": "",
    },
    {
        "id": "local_http_mcp",
        "name": "本地 HTTP/SSE MCP 服务",
        "description": "连接本机或局域网运行的 Streamable HTTP / SSE MCP 科研服务",
        "transport": "http",
        "command": "",
        "args": [],
        "url": "http://127.0.0.1:8080/mcp",
    },
]


def _safe_slug(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", (name or "srv").strip()).strip("_").lower()
    return (slug or "srv")[:28]


def _check_mcp_privacy(server: dict[str, Any]) -> None:
    if server.get("transport") in {"http", "sse"} and server.get("url"):
        cfg = load_config()
        privacy.check_endpoint_allowed(server["url"], cfg.privacy, f"mcp:{server['name']}")


async def _stdio_rpc_session(
    server: dict[str, Any],
    calls: list[tuple[str, dict[str, Any]]],
    timeout_sec: float = 15.0,
) -> list[dict[str, Any]]:
    """Spawn a standard MCP stdio server, run JSON-RPC handshake + requested calls, and cleanly close."""
    cmd = (server.get("command") or "").strip()
    if not cmd:
        raise ValueError("stdio MCP 服务必须填写启动命令（command）。")
    raw_args = [infra.expand_secret_refs(str(a), scope="mcp") for a in (server.get("args") or [])]
    env = os.environ.copy()
    env.update(infra.get_decrypted_secrets(scope="mcp"))
    for k, v in (server.get("env") or {}).items():
        env[str(k)] = infra.expand_secret_refs(str(v), scope="mcp")

    proc = await asyncio.create_subprocess_exec(
        cmd,
        *raw_args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    assert proc.stdin is not None and proc.stdout is not None

    async def _send(msg: dict[str, Any]) -> None:
        line = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        proc.stdin.write(line)
        await proc.stdin.drain()

    async def _read_response(expected_id: int) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            remain = max(0.2, deadline - time.monotonic())
            raw_line = await asyncio.wait_for(proc.stdout.readline(), timeout=remain)
            if not raw_line:
                err_txt = ""
                if proc.stderr:
                    try:
                        err_txt = (await asyncio.wait_for(proc.stderr.read(1200), timeout=0.5)).decode("utf-8", errors="replace")
                    except Exception:
                        pass
                raise ValueError(f"MCP 进程已提前退出：{infra.redact_vault_secrets(err_txt)[:300] or 'EOF'}")
            line_str = raw_line.decode("utf-8", errors="replace").strip()
            if not line_str or not line_str.startswith("{"):
                continue
            try:
                obj = json.loads(line_str)
            except Exception:
                continue
            if obj.get("id") == expected_id:
                if "error" in obj and obj["error"]:
                    raise ValueError(f"MCP RPC 错误：{obj['error']}")
                return obj.get("result") or {}
        raise TimeoutError(f"MCP stdio 响应超时（>{timeout_sec}s）。")

    results: list[dict[str, Any]] = []
    try:
        # 1. MCP Handshake
        await _send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "ProbeLab", "version": "2.1.0-rc.1"},
                },
            }
        )
        await _read_response(1)
        await _send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

        # 2. Execute requested RPC methods
        req_id = 2
        for method, params in calls:
            await _send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
            results.append(await _read_response(req_id))
            req_id += 1
        return results
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


async def _http_rpc_session(
    server: dict[str, Any],
    calls: list[tuple[str, dict[str, Any]]],
    timeout_sec: float = 20.0,
) -> list[dict[str, Any]]:
    """Connect to a standard Streamable HTTP / SSE MCP server (governed by Privacy Shield)."""
    _check_mcp_privacy(server)
    url = (server.get("url") or "").strip()
    if not url:
        raise ValueError("HTTP/SSE MCP 服务必须填写服务 URL。")
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    cfg = load_config()
    headers.update(privacy.extra_privacy_headers(cfg.privacy))
    for k, v in (server.get("headers") or {}).items():
        headers[str(k)] = infra.expand_secret_refs(str(v), scope="mcp")

    def _parse_rpc_body(resp: httpx.Response) -> dict[str, Any]:
        ctype = (resp.headers.get("content-type") or "").lower()
        if "text/event-stream" in ctype:
            for ln in resp.text.splitlines():
                if ln.startswith("data:"):
                    body = ln[5:].strip()
                    if body.startswith("{"):
                        obj = json.loads(body)
                        if "error" in obj and obj["error"]:
                            raise ValueError(f"MCP RPC 错误：{obj['error']}")
                        return obj.get("result") or {}
            raise ValueError("MCP SSE 响应中未找到有效 JSON-RPC 数据帧。")
        obj = resp.json()
        if "error" in obj and obj["error"]:
            raise ValueError(f"MCP RPC 错误：{obj['error']}")
        return obj.get("result") or {}

    results: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=True) as client:
        init_resp = await client.post(
            url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "ProbeLab", "version": "2.1.0-rc.1"},
                },
            },
        )
        if init_resp.status_code >= 400:
            raise ValueError(f"MCP HTTP 握手失败 (HTTP {init_resp.status_code}): {init_resp.text[:260]}")
        sess_id = init_resp.headers.get("mcp-session-id")
        if sess_id:
            headers["mcp-session-id"] = sess_id
        _parse_rpc_body(init_resp)

        req_id = 2
        for method, params in calls:
            r = await client.post(
                url,
                headers=headers,
                json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
            )
            if r.status_code >= 400:
                raise ValueError(f"MCP {method} 失败 (HTTP {r.status_code}): {r.text[:260]}")
            results.append(_parse_rpc_body(r))
            req_id += 1
    return results


async def probe_and_discover_tools(server_id: str) -> dict[str, Any]:
    """Connect to an MCP server, discover its tools via `tools/list`, and persist status & schemas."""
    server = storage.get_mcp_server(server_id)
    if not server:
        raise LookupError("找不到该 MCP 服务配置。")
    try:
        if server["transport"] == "stdio":
            res_list = await _stdio_rpc_session(server, [("tools/list", {})])
        else:
            res_list = await _http_rpc_session(server, [("tools/list", {})])
        raw_tools = (res_list[0].get("tools") if res_list else []) or []
        tools = [
            {
                "name": str(t.get("name") or ""),
                "description": str(t.get("description") or "")[:400],
                "inputSchema": t.get("inputSchema") or {"type": "object", "properties": {}},
            }
            for t in raw_tools
            if t.get("name")
        ]
        updated = storage.update_mcp_server(
            server_id,
            status="connected",
            tools=tools,
            last_error="",
            last_connected_at=time.time(),
        )
        return {"ok": True, "server": updated, "tool_count": len(tools)}
    except privacy.PrivacyBlockedError:
        storage.update_mcp_server(server_id, status="blocked", last_error="已被纯本地隐私模式拦截")
        raise
    except Exception as exc:
        err = infra.redact_vault_secrets(str(exc))[:500]
        updated = storage.update_mcp_server(server_id, status="error", last_error=err)
        return {"ok": False, "server": updated, "error": err, "tool_count": 0}


def build_agent_mcp_tools() -> tuple[list[dict[str, Any]], dict[str, tuple[str, str]]]:
    """Return (openai_tool_defs, route_map[fn_name -> (server_id, raw_tool_name)]) for all enabled MCP servers."""
    defs: list[dict[str, Any]] = []
    routes: dict[str, tuple[str, str]] = {}
    for srv in storage.list_mcp_servers():
        if not srv.get("enabled") or not srv.get("tools"):
            continue
        srv_slug = _safe_slug(srv["name"])
        for t in srv["tools"]:
            raw_name = str(t.get("name") or "").strip()
            if not raw_name:
                continue
            fn_name = f"mcp__{srv_slug}__{_safe_slug(raw_name)}"
            if fn_name in routes:
                fn_name = f"{fn_name}_{srv['id'][-4:]}"
            schema = t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {"type": "object", "properties": {}}
            defs.append(
                {
                    "type": "function",
                    "function": {
                        "name": fn_name,
                        "description": f"[MCP · {srv['name']}] {t.get('description') or raw_name}",
                        "parameters": schema,
                    },
                }
            )
            routes[fn_name] = (srv["id"], raw_name)
    return defs, routes


async def call_mcp_tool(server_id: str, tool_name: str, arguments: dict[str, Any]) -> str:
    """Invoke a discovered MCP tool and return privacy/secret-redacted text output."""
    server = storage.get_mcp_server(server_id)
    if not server:
        raise LookupError("找不到该 MCP 服务。")
    if not server.get("enabled"):
        raise ValueError(f"MCP 服务「{server['name']}」当前处于停用状态。")

    if server["transport"] == "stdio":
        res_list = await _stdio_rpc_session(server, [("tools/call", {"name": tool_name, "arguments": arguments or {}})], timeout_sec=30.0)
    else:
        res_list = await _http_rpc_session(server, [("tools/call", {"name": tool_name, "arguments": arguments or {}})], timeout_sec=30.0)

    payload = res_list[0] if res_list else {}
    content_items = payload.get("content")
    if isinstance(content_items, list):
        chunks: list[str] = []
        for item in content_items:
            if isinstance(item, dict):
                if item.get("type") == "text":
                    chunks.append(str(item.get("text") or ""))
                else:
                    chunks.append(json.dumps(item, ensure_ascii=False))
            else:
                chunks.append(str(item))
        out = "\n".join(chunks)
    else:
        out = json.dumps(payload, ensure_ascii=False)
    return infra.redact_vault_secrets(out)
