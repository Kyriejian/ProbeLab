"""Run the workbench on loopback and open the UI only when the server is ready."""
import argparse
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import webbrowser

import uvicorn


def open_workspace(url: str, desktop: bool):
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--desktop", action="store_true")
    parser.add_argument("--no-open", action="store_true")
    options = parser.parse_args()
    url = f"http://127.0.0.1:{options.port}"
    # Reserve the port before application startup can touch persistent state.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(("127.0.0.1", options.port))
        except OSError as exc:
            connection = http.client.HTTPConnection("127.0.0.1", options.port, timeout=5)
            try:
                connection.request("GET", "/api/health")
                info = json.loads(connection.getresponse().read(8192))
                runtime = Path(__file__).resolve().parents[1] / "runtime"
                expected = next((key for key in ("preview", "research")
                                 if (os.getenv("PROBELAB_DATA_DIR") or os.getenv("DEEPLAB_DATA_DIR")) == str(runtime / key)), "main")
                if str(info.get("version", "")).startswith(("1.8", "2.")) and info.get("instance") == expected and info.get("ok"):
                    print(f"Opening existing ProbeLab at {url}")
                    if not options.no_open:
                        open_workspace(url, options.desktop)
                    return 0
            except (OSError, http.client.HTTPException, ValueError, AttributeError):
                pass
            finally:
                connection.close()
            print(f"Cannot start at {url}. Check for an existing server or select a different -Port. {exc}", file=sys.stderr)
            return 1
        server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=options.port))

        def ready():
            while not server.started:
                if server.should_exit:
                    return
                time.sleep(0.1)
            print(f"ProbeLab ready at {url}", flush=True)
            if not options.no_open:
                open_workspace(url, options.desktop)

        threading.Thread(target=ready, daemon=True).start()
        server.run(sockets=[listener])
        return 0 if server.started else 1


if __name__ == "__main__":
    sys.exit(main())
