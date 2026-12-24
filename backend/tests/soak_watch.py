"""Wall-clock, opt-in integration test. Only reads public metadata, never real user sessions."""
import argparse
import json
import os
import time
import uuid
from datetime import datetime, timezone

import live_lab7 as lab


def main(periods):
    directory = lab.ROOT / "runtime" / "live-tests" / ("r8-watch-" + uuid.uuid4().hex[:8])
    directory.mkdir(parents=True)
    lab.out = directory
    print(directory, flush=True)
    os.environ.update(DEEPLAB_DATA_DIR=str(directory), TEMP=str(directory), TMP=str(directory))
    from app import config
    if (config.DATA_ROOT != directory or not config.CONFIG_PATH.resolve().is_relative_to(directory)
            or config.CONFIG_PATH.exists() or not lab.Path(config.AppConfig().default_workspace).resolve().is_relative_to(directory)):
        raise RuntimeError("Requires empty isolated storage")
    from app.main import app
    from fastapi.testclient import TestClient
    url = "/api/projects/default/watch"
    cfg = dict(enabled=True, mode="literature", query="10.32614/RJ-2022-020", sources=["Crossref"],
               auto_fulltext=True, autostart=True, minutes=15, daily=periods + 1)
    start = time.monotonic()
    runs = []
    audit = dict(accelerated=False, periods=periods, runs=runs, status="running")
    def record(event):
        audit.update(elapsed=round(time.monotonic()-start, 2), utc=datetime.now(timezone.utc).isoformat())
        with (directory / "events.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(dict(event=event, elapsed=audit["elapsed"], utc=audit["utc"]))+"\n")
        lab.save(directory / "verification.tmp", audit)
        (directory / "verification.tmp").replace(directory / "verification.json")
    with TestClient(app) as client:
        client.post(url, json=cfg).raise_for_status()
        try:
            record("start")
            client.post(url+"/refresh").raise_for_status()
            previous = 0
            while len(runs) <= periods:
                if time.monotonic()-start > 960*periods + 330:
                    raise TimeoutError("Deadline for natural ticks exceeded")
                state = client.get(url).raise_for_status().json()
                if state["history"] and not state["busy"] and state["last_at"] > previous:
                    item = state["history"][0]
                    delta = state["last_at"]-previous if previous else 0
                    previous = state["last_at"]
                    runs.append(dict(added=item["added"], interval=round(delta,3), error=item["error"]))
                    record("manual" if len(runs)==1 else "timer")
                    if item["cid"]:
                        result,p,_ = lab.finish(client,"/api/conversations/"+item["cid"])
                        result["followup"] = any(n.get("from_run")==p["run_id"] for n in
                            client.get("/api/projects/default/exploration").json()["nodes"])
                        result["agreed"] = p["comparison"]["methods_agree"]
                        runs[-1]["result"] = result
                        record("report")
                    if len(runs)>periods:
                        break
                if not state["config"]["enabled"]:
                    raise RuntimeError("Scheduler stopped after consecutive failures")
                record("heartbeat")
                time.sleep(10)
            audit["status"] = "passed" if (
                [r["added"] for r in runs]==[1]+[0]*periods and not any(r["error"] for r in runs)
                and all(900 <= r["interval"] < 960 for r in runs[1:])
                and all(runs[0].get("result",{}).get(k) for k in ("followup","agreed"))
                and runs[0]["result"]["review"][-1]=="PASS" and len(runs[0]["result"]["tasks"])>=6
                and not any("result" in r for r in runs[1:])) else "failed"
        finally:
            if audit["status"]=="running":
                audit["status"]="interrupted"
            audit["disabled"] = not client.post(url,json={"enabled":False}).raise_for_status().json()["config"]["enabled"]
            record("stop")
    print(audit,flush=True)
    if audit["status"]!="passed" or not audit["disabled"]:
        raise RuntimeError("See verification.json")


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--periods", type=int, choices=range(1,24), default=2)
    main(parser.parse_args().periods)
