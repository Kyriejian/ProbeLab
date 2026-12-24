"""Bounded whole-day integration test using the real application scheduler and data services."""
import json
import os
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

import live_lab7 as lab
from app.agents.soak_status import clean_stop
from app.agents.watch_clock import awake_clock


def passed(a):
    rows=a["cycles"]
    good=[r for r in rows if not r.get("error")]
    first=good[0].get("research",{}) if good else {}
    return (86400<=a["seconds"]<=88200 and a.get("awake_seconds",a["seconds"])>=86400
            and a["max_gap"]<=150 and len(rows)==25 and len(good)==25
            and [r["added"] for r in rows]==[1]+[0]*24
            and all(3600<=r["interval"]<3690 for r in rows[1:])
            and first.get("agreed") and first.get("followup") and first.get("review")==["REVISE","PASS"]
            and len(first["tasks"])>=6 and rows[1].get("audit",{}).get("valid")==200
            and sum("research" in r for r in rows)==1 and a.get("disabled") is True)


def run(path):
    path=path.resolve()
    if path.parent!=(lab.ROOT/"runtime/live-tests").resolve() or not path.name.startswith("r9-day-"):
        raise RuntimeError("Isolated test path required")
    path.mkdir(parents=True,exist_ok=False)
    lab.out=path
    os.environ.update(DEEPLAB_DATA_DIR=str(path),TEMP=str(path),TMP=str(path))
    from app import config
    if (config.DATA_ROOT!=path or not config.CONFIG_PATH.resolve().is_relative_to(path) or config.CONFIG_PATH.exists()
            or not Path(config.AppConfig().default_workspace).resolve().is_relative_to(path)):
        raise RuntimeError("Test requires isolated data")
    from app.main import app
    from fastapi.testclient import TestClient
    url="/api/projects/default/watch"
    now=datetime.now(timezone.utc)
    start=last=time.monotonic()
    clock=awake_clock()
    awake_start=last_awake=clock()
    cycles=[]
    info=dict(status="running",pid=os.getpid(),version=app.version,started=now.isoformat(),
              earliest_end=(now+timedelta(hours=24)).isoformat(),accelerated=False,cycles=cycles,max_gap=0,heartbeats=0)
    def record(event):
        nonlocal last,last_awake
        stamp=time.monotonic()
        awake=clock()
        gap=round(stamp-last,3)
        live_gap=round(awake-last_awake,3)
        last_awake=awake
        info.update(awake_seconds=round(awake-awake_start,3),max_awake_gap=max(info.get("max_awake_gap",0),live_gap))
        if gap>150:
            info.setdefault("gaps",[]).append(dict(at=stamp-start,gap=gap,awake_gap=live_gap))
        info.update(seconds=round(stamp-start,3),max_gap=max(info["max_gap"],gap),
                    utc=datetime.now(timezone.utc).isoformat(),heartbeats=info["heartbeats"]+1)
        last=stamp
        with (path/"events.jsonl").open("a",encoding="utf8") as f:
            f.write(json.dumps(dict(event=event,utc=info["utc"],seconds=info["seconds"],gap=gap,awake_gap=live_gap,cycles=len(cycles)))+"\n")
        tmp=path/"verification.tmp"
        lab.save(tmp,info)
        tmp.replace(path/"verification.json")
    record("start")
    try:
        with TestClient(app) as client:
            client.post(url,json=dict(enabled=True,mode="literature",query="10.32614/RJ-2022-020",
                sources=["Crossref"],auto_fulltext=True,autostart=True,audit_next=True,minutes=60,daily=24)).raise_for_status()
            try:
                client.post(url+"/refresh").raise_for_status()
                previous=0
                while len(cycles)<25:
                    if (path/"STOP").exists() or time.monotonic()-start>88100:
                        info["reason"]="stop_requested" if (path/"STOP").exists() else "timeout"
                        break
                    state=client.get(url).raise_for_status().json()
                    if not state["config"]["enabled"]:
                        info["reason"]="scheduler_disabled"
                        break
                    if state["history"] and not state["busy"] and state["last_at"]>previous:
                        item=state["history"][0]
                        delta=state["last_at"]-previous if previous else 0
                        previous=state["last_at"]
                        row=dict(added=item["added"],error=item["error"],interval=round(delta,4),at=previous,
                                 source=item.get("source_mode","unavailable"))
                        cycles.append(row)
                        if item.get("audit"):
                            row["audit"]=item["audit"]
                        record("manual" if len(cycles)==1 else "timer")
                        if item["cid"]:
                            result,p,_=lab.finish(client,"/api/conversations/"+item["cid"])
                            result["agreed"]=p["comparison"]["methods_agree"]
                            result["followup"]=any(n.get("from_run")==p["run_id"] for n in
                                client.get("/api/projects/default/exploration").json()["nodes"])
                            row["research"]=result
                            record("report")
                    if len(cycles)<25:
                        record("heartbeat")
                        time.sleep(30)
            finally:
                info["disabled"]=not client.post(url,json={"enabled":False}).raise_for_status().json()["config"]["enabled"]
    except Exception as exc:
        info["reason"]=type(exc).__name__
        raise
    finally:
        record("closing")
        info["status"]="passed" if not info.get("reason") and passed(info) else "failed"
        if clean_stop(info):
            info["status"]="stopped"
        record("stop")
        rows=["# 24 小时后台验证",f"结论 {info['status']} · 实际经过 {info['seconds']} 秒 · 最大心跳间隔 {info['max_gap']} 秒",
              f"系统工作时间 {info['awake_seconds']} 秒 · 最长工作状态心跳间隔 {info['max_awake_gap']} 秒。"
              f"计划已关闭 {info.get('disabled',False)} · 共 {len(cycles)} 次刷新",
              "| 序号 | 间隔（秒） | 新增 | 重采样 | 来源 | 异常 |","|---|---:|---:|---:|---|---|"]
        for i,r in enumerate(cycles,1):
            rows.append(f"| {i} | {r['interval']} | {r['added']} | {r.get('audit',{}).get('valid',0)} | {r['source']} | {r['error']} |")
        rows.append("详细结果见 verification.json 与 events.jsonl。")
        (path/"report.md").write_text("\n\n".join(rows[:3])+"\n\n"+"\n".join(rows[3:]),encoding="utf8")


if __name__=="__main__":
    import sys
    run(Path(sys.argv[1]) if len(sys.argv)>1 else lab.ROOT/"runtime/live-tests"/("r9-day-"+uuid.uuid4().hex[:8]))
