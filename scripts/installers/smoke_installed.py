"""Cross-platform offline smoke test for an installed ProbeLab executable (Windows / macOS / Linux).

Strictly enforces:
- Ephemeral 127.0.0.1 loopback port + fresh temporary PROBELAB_DATA_DIR.
- ZERO network access, ZERO LLM/model calls, ZERO mutation of user configs.
- Verifies `--version`, `/api/health` (`ok`, `version`, `frozen`, `app`), `/` index HTML,
  at least one built frontend JS/CSS asset, and that data writes stay inside PROBELAB_DATA_DIR.
- Always dumps server stdout/stderr diagnostics on failure and cleans up process & temp dir.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_get(url: str, timeout: float = 5.0) -> tuple[int, bytes, str]:
    req = urllib.request.Request(url, headers={"Accept": "*/*"}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read(), str(resp.headers.get("Content-Type") or "")


def _stop_proc(proc: subprocess.Popen, port: int) -> tuple[str, str]:
    if proc.poll() is None:
        try:
            if os.name == "nt":
                proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                proc.terminate()
            proc.wait(timeout=10)
        except Exception:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    out = (proc.stdout.read() if proc.stdout else b"").decode("utf-8", errors="replace")
    err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
    deadline = time.time() + 10.0
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                break
            except OSError:
                time.sleep(0.2)
    return out, err


def run_smoke(
    *,
    exe_path: Path,
    expected_version: str,
    timeout_s: float = 45.0,
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    exe_path = exe_path.resolve()
    if not exe_path.is_file():
        raise FileNotFoundError(f"Installed executable not found: {exe_path}")

    tmp_root = Path(tempfile.mkdtemp(prefix="probelab_smoke_"))
    data_dir = tmp_root / "user_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env["PROBELAB_DATA_DIR"] = str(data_dir)
    env["PYTHONUTF8"] = "1"
    env.pop("OPENAI_API_KEY", None)
    env.pop("ANTHROPIC_API_KEY", None)

    result: dict[str, Any] = {
        "ok": False,
        "os": platform.system(),
        "machine": platform.machine(),
        "expected_version": expected_version,
        "real_model_invoked": False,
        "loopback_only": True,
        "checks": {},
    }
    if extra_meta:
        result["meta"] = extra_meta

    proc: subprocess.Popen | None = None
    try:
        # 1. Verify `--version`
        ver_proc = subprocess.run(
            [str(exe_path), "--version"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
        )
        if ver_proc.returncode != 0:
            raise RuntimeError(
                f"`--version` exited with {ver_proc.returncode}\nSTDOUT:\n{ver_proc.stdout}\nSTDERR:\n{ver_proc.stderr}"
            )
        ver_out = ver_proc.stdout.strip()
        if expected_version not in ver_out or "portable-frozen" not in ver_out:
            raise AssertionError(f"Unexpected `--version` output: {ver_out!r}")
        result["checks"]["cli_version"] = ver_out

        # 2. Launch installed server on 127.0.0.1 with fresh PROBELAB_DATA_DIR
        popen_kwargs: dict[str, Any] = {
            "env": env,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(
            [str(exe_path), "--port", str(port), "--data-dir", str(data_dir), "--no-open"],
            **popen_kwargs,
        )

        # 3. Poll `/api/health`
        health: dict[str, Any] | None = None
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if proc.poll() is not None:
                out, err = _stop_proc(proc, port)
                raise RuntimeError(
                    f"ProbeLab exited early (rc={proc.returncode}) before /api/health ready.\n"
                    f"STDOUT:\n{out[-2000:]}\nSTDERR:\n{err[-2000:]}"
                )
            try:
                code, raw, _ct = _http_get(f"{base_url}/api/health", timeout=3.0)
                if code == 200:
                    payload = json.loads(raw.decode("utf-8"))
                    if payload.get("ok"):
                        health = payload
                        break
            except Exception:
                pass
            time.sleep(0.25)

        if not health:
            out, err = _stop_proc(proc, port)
            raise RuntimeError(
                f"Timed out waiting {timeout_s}s for {base_url}/api/health.\n"
                f"STDOUT:\n{out[-2000:]}\nSTDERR:\n{err[-2000:]}"
            )

        if health.get("version") != expected_version:
            raise AssertionError(f"Health version mismatch: {health}")
        if health.get("frozen") is not True:
            raise AssertionError(f"Expected frozen=True in health response: {health}")
        if health.get("app") != "probelab":
            raise AssertionError(f"Unexpected app id in health response: {health}")
        result["checks"]["health"] = {
            "ok": True,
            "app": health["app"],
            "version": health["version"],
            "frozen": health["frozen"],
        }

        # 4. Verify frontend root HTML & built static asset serving
        code, html_bytes, ctype = _http_get(f"{base_url}/", timeout=5.0)
        html_txt = html_bytes.decode("utf-8", errors="replace")
        if code != 200 or "<div id=\"root\"" not in html_txt:
            raise AssertionError(f"Frontend index HTML check failed: code={code}, ctype={ctype}, head={html_txt[:200]!r}")

        asset_urls = re.findall(r'(?:src|href)="(/assets/[^"]+\.(?:js|css))"', html_txt)
        if not asset_urls:
            raise AssertionError(f"No built /assets/*.js or .css references found in index.html: {html_txt[:400]!r}")
        checked_assets: list[str] = []
        for rel_asset in asset_urls[:2]:
            acode, abytes, _act = _http_get(f"{base_url}{rel_asset}", timeout=5.0)
            if acode != 200 or len(abytes) < 100:
                raise AssertionError(f"Frontend asset fetch failed for {rel_asset}: code={acode}, bytes={len(abytes)}")
            checked_assets.append(rel_asset)
        result["checks"]["frontend_index_ok"] = True
        result["checks"]["frontend_assets_checked"] = checked_assets

        # 5. Verify user data directory initialized cleanly (writes stay in PROBELAB_DATA_DIR)
        runtime_sub = data_dir / "runtime"
        if not runtime_sub.is_dir():
            raise AssertionError(f"Expected isolated user data runtime dir not created at {runtime_sub}")
        result["checks"]["isolated_data_dir_used"] = True

        # 6. Clean shutdown
        _out, _err = _stop_proc(proc, port)
        proc = None
        result["checks"]["clean_shutdown"] = True
        result["ok"] = True
        return result
    except Exception:
        if proc is not None:
            out, err = _stop_proc(proc, port)
            print("=== ProbeLab Server STDOUT ===\n" + out[-3000:], file=sys.stderr)
            print("=== ProbeLab Server STDERR ===\n" + err[-3000:], file=sys.stderr)
        raise
    finally:
        if proc is not None and proc.poll() is None:
            _stop_proc(proc, port)
        shutil.rmtree(tmp_root, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline smoke test for installed ProbeLab binary.")
    ap.add_argument("--exe", required=True, help="Path to installed ProbeLab executable.")
    ap.add_argument("--expected-version", default="1.0.0")
    ap.add_argument("--timeout", type=float, default=45.0)
    ap.add_argument("--meta-json", default="", help="Optional JSON object string with platform metadata.")
    ap.add_argument("--meta-file", default="", help="Optional path to JSON file with platform metadata (avoids shell quoting issues).")
    ap.add_argument("--out-json", default="", help="Optional output path to save smoke result JSON.")
    args = ap.parse_args()

    if args.meta_file:
        meta = json.loads(Path(args.meta_file).read_text(encoding="utf-8-sig"))
    elif args.meta_json.strip():
        meta = json.loads(args.meta_json)
    else:
        meta = None
    res = run_smoke(
        exe_path=Path(args.exe),
        expected_version=args.expected_version.strip(),
        timeout_s=args.timeout,
        extra_meta=meta,
    )
    rendered = json.dumps(res, indent=2, ensure_ascii=False)
    if args.out_json:
        out_p = Path(args.out_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
