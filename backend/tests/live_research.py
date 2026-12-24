"""Opt-in integration exercise against a configured provider. Never run during pytest."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"backend"))
SAMPLE = "sample,signal\ns1,2\ns2,4\ns3,NA\ns4,6\ns5,8\n"
GOAL = ("分析合成样本 sample.csv。只报告数据行数、signal 非缺失数、缺失率、非缺失均值，"
        "不要外推。用 read_file 读原始值，用 profile_table 独立核对统计，明确列出数字及证据编号。"
        "计划、每个角色和最终报告各限 200 中文字以内。没有必要重复读文件，禁止联网和命令。")
CRITERIA = "按 signal 列而非全表计算缺失率，均值排除 NA，结果须与原始值及工具统计一致。"


def watch(client, out, interval=65, compact=False, crosscheck=False, correction=False):
    from app import storage
    route = "/api/projects/default/watch"
    cfg = {"enabled": True, "daily": 2, "minutes": 15, "query": "10.1023/A:1010933404324",
           "mode": "literature", "sources": ["Crossref"], "autostart": True, "calls": 12,
           "min_interval":interval, "compact_doi":compact}
    if crosscheck:
        cfg["sources"].append("OpenAlex")
    if correction:
        cfg["query"]="10.1371/journal.pmed.0020124"
    client.post(route, json=cfg).raise_for_status()
    try:
        # Make just the first activation due. The lifespan scheduler performs the actual poll and launch.
        with storage.get_conn() as db:
            db.execute("UPDATE exploration_schedules SET next_at=? WHERE project_id='default'",(time.time()-1,))
        start = time.monotonic()
        prior = None
        while time.monotonic()-start < 1300:
            watch_state = client.get(route).json()
            if not watch_state["history"]:
                time.sleep(1)
                continue
            entry=watch_state["history"][0]
            if not entry["cid"]:
                raise RuntimeError(entry["error"] or "No results returned")
            data=client.get("/api/conversations/"+entry["cid"]).json()
            msg=data["messages"][-1]
            prog=next((p for p in msg["parts"] if p["type"]=="research_progress"),{})
            events = prog.get("backoffs") or []
            stamp = (prog.get("phase"),prog.get("calls"),prog.get("status"),prog.get("transport"),
                     events[-1]["code"] if events else "-", int(prog.get("wait_until",0)))
            if stamp!=prior:
                print(round(time.monotonic()-start),*stamp,flush=True)
                prior=stamp
            if not data["conversation"]["running"]:
                break
            time.sleep(1)
        else:
            raise TimeoutError("watch")
        if compact:
            with storage.get_conn() as db:
                db.execute("UPDATE exploration_schedules SET next_at=? WHERE project_id='default'",(time.time()-1,))
            for _ in range(55):
                again=client.get(route).json()
                if len(again["history"])==2:
                    break
                time.sleep(1)
            else:
                raise TimeoutError("second automatic watch tick")
        else:
            again=client.post(route+"/refresh").json()
        tree=client.get("/api/projects/default/exploration").json()
        followup=any(n.get("from_run")==prog.get("run_id") for n in tree["nodes"])
        verification={"first_added":entry["added"],"second_added":again["history"][0]["added"],
                      "second_error":again["history"][0]["error"], "autostart":True,
                      "status":prog["status"],"model":prog["model"],"calls":prog["calls"],
                      "elapsed":prog.get("elapsed"),"outcome":prog.get("outcome"),"followup":followup,
                      "backoffs":prog.get("backoffs",[]),"min_interval":prog.get("min_interval"),
                      "compact_doi":compact,"both_ticks_scheduled":compact,
                      "extra_index":prog.get("index_check",{}).get("sources",[]),
                      "notices":prog.get("notices",[]),
                      "picked":prog.get("picked"),"matched":sum(item["status"]=="一致" for item in prog.get("field_checks",[])),
                      "evidence":[p["name"] for p in msg["parts"] if p.get("evidence_id")],
                      "result":str(Path(data["conversation"]["cwd"]).relative_to(out)/prog.get("folder",""))}
        print(verification,flush=True)
        (out/"watch.json").write_text(json.dumps(verification,ensure_ascii=False,indent=2),encoding="utf8")
        assert not verification["second_error"] and verification["second_added"]==0
        return verification
    finally:
        client.post(route,json={"enabled":False}).raise_for_status()


def resume_watch(client,out):
    previous=json.loads((out/"watch.json").read_bytes())
    if previous["status"]!="error":
        raise RuntimeError("Only an interrupted test may be resumed.")
    route="/api/conversations/"+client.get("/api/projects/default/watch").json()["history"][-1]["cid"]
    data=client.get(route).json()
    assert Path(data["conversation"]["cwd"]).resolve().is_relative_to(out.resolve())
    msg=data["messages"][-1]
    p=next(t for t in msg["parts"] if t.get("type")=="research_progress")
    assert p["unattended"] and p["status"]=="error"
    client.post(route+"/research/resume",json={"run_id":p["run_id"],
        "note":"请沿用已有题录证据，核对指定 DOI 的基本元数据和局限。每阶段简明说明，不重复扩展检索。"}).raise_for_status()
    last=None
    start=time.monotonic()
    while True:
        data=client.get(route).json()
        msg=data["messages"][-1]
        p=next(t for t in msg["parts"] if t.get("type")=="research_progress")
        current=p["phase"],p["calls"],p["status"]
        if current!=last:
            print(round(time.monotonic()-start),*current,flush=True)
            last=current
        if not data["conversation"]["running"]:
            break
        if time.monotonic()-start>1300:
            client.post(route+"/stop")
            raise TimeoutError()
        time.sleep(1)
    tree=client.get("/api/projects/default/exploration").json()
    stats={**previous,"status":p["status"],"calls":p["calls"],"outcome":p["outcome"],
           "backoffs":p.get("backoffs",[]),"elapsed":p.get("elapsed"),
           "followup":any(n.get("from_run")==p.get("run_id") for n in tree["nodes"]),
           "resumed":True,"result":str(Path(previous["result"])/p.get("folder","")),
           "evidence":[t["name"] for t in msg["parts"] if t.get("evidence_id")]}
    print(stats,flush=True)
    (out/"resumed.json").write_text(json.dumps(stats,indent=2,ensure_ascii=False),encoding="utf8")
    return stats


def run(client, kind, out):
    auto = kind == "discovery"
    params = dict(table_only=True, sources=[], max_rounds=2, max_calls=18,
                  criteria=CRITERIA, parallel=auto, parallelism=2, pause_after_plan=auto)
    prompt = GOAL
    if auto:
        prompt += (" 规划两个没有依赖的任务 A 读取原始数据并核算，B 用 profile_table 核对统计，"
                   "以及依赖 A、B 的 C 合并核对。C 不必额外调用工具。")
        gen = client.post("/api/projects/default/exploration",json={"action":"grow","revision":0,
            "profile":{"topics":["合成数据缺失率审计"],"notes":GOAL}})
        gen.raise_for_status()
        tree = gen.json()
        params.update(candidate_id=tree["nodes"][0]["id"],candidate_approved=True,candidate_revision=tree["revision"])
    else:
        params.update(checklist=["确认样本总行数、signal 列有效数和列缺失率","确认 signal 的非缺失均值和计算依据"],
                      checklist_confirmed=True)
    target = out/kind
    response = client.post("/api/conversations",json={"title":"真实模型验证 · "+kind, "cwd":str(target),
        "workspace_mode":"auto_discovery" if auto else "focused","execution_style":"loop"})
    response.raise_for_status()
    route = "/api/conversations/"+response.json()["conversation"]["id"]
    (target/"sample.csv").write_text(SAMPLE,encoding="utf-8")
    response = client.post(route+"/messages",json={"text":prompt,"attachments":["sample.csv"],"mode_params":params})
    response.raise_for_status()
    start = time.monotonic()
    stamp = None
    resumed = False
    while True:
        data = client.get(route).json()
        msg = data["messages"][-1]
        p = next((t for t in msg["parts"] if t.get("type")=="research_progress"),{})
        st = msg["metadata"].get("status")
        current = (kind,st,p.get("phase"),p.get("round"),p.get("calls"),p.get("outcome"))
        if current!=stamp:
            print(int(time.monotonic()-start),*current,flush=True)
            stamp=current
        if not data["conversation"]["running"]:
            if st=="paused" and not resumed:
                client.post(route+"/research/resume",json={"run_id":p["run_id"],"note":"继续，注意列缺失率的分母。"}).raise_for_status()
                resumed=True
                continue
            break
        if time.monotonic()-start>700:
            client.post(route+"/stop")
            raise TimeoutError(kind)
        time.sleep(.75)
    tasks = [t for t in msg["parts"] if t.get("type")=="parallel_task"]
    stats = {"status":st,"model":p.get("model"),"calls":p.get("calls"),"seconds":p.get("elapsed"),
             "outcome":p.get("outcome"),"resumed":resumed,"folder":p.get("folder"),
             "verdicts":[x["verdict"] for x in p.get("reviews",[])],
             "evidence":[[t["evidence_id"],t["name"]] for t in msg["parts"] if "evidence_id" in t],
             "tasks":[[t["task_id"],t["status"],t["depends_on"]] for t in tasks],
             "overlap":any(a["started"] < b["started"] < a["started"]+a["seconds"] for a in tasks for b in tasks
                           if a.get("seconds") and b.get("started"))}
    if auto:
        tree = client.get("/api/projects/default/exploration").json()
        stats["followup"] = any(n.get("from_run")==p.get("run_id") for n in tree["nodes"])
    print(json.dumps(stats,ensure_ascii=False),flush=True)
    (target/"verification.json").write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding="utf8")
    return stats


def verify_result(out, kind, result):
    """Validate persisted artifacts, not just completion of the HTTP request."""
    if result["status"] != "completed":
        raise ValueError(f"{kind} finished with {result['status']}")
    if kind == "watch":
        if not result["first_added"] or result["second_added"] or result["second_error"]:
            raise ValueError("Watch did not create and deduplicate candidates")
        folder = out / result["result"]
        if result.get("compact_doi") and not (result["followup"] and result["picked"]
                and result["matched"]>=5 and result["calls"]==1):
            raise ValueError("Missing local match or follow-up candidate")
    else:
        folder = out / kind / result["folder"]
    if not folder.resolve().is_relative_to(out.resolve()):
        raise ValueError("Unexpected output path")
    for name in ("manifest.json", "report.md", "research-log.md"):
        if not (folder / name).stat().st_size:
            raise ValueError(f"Empty artifact {name}")
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if (manifest["outcome"] != "passed" or not manifest["evidence"] or
            manifest["calls"] != result["calls"] or manifest["calls"] > manifest["max_calls"] or
            manifest["reviews"][-1]["verdict"] != "PASS"):
        raise ValueError(f"{kind} lacks a verified delivery within budget")
    if kind == "discovery":
        if not (result["resumed"] and result["followup"] and result["overlap"]):
            raise ValueError("Missing plan pause, parallel dispatch or follow-up")
        tasks = {t["task_id"]:t for t in manifest["tasks"] if t["round"] == 1}
        a, b, c = (tasks[k] for k in "ABC")
        if (set(c["depends_on"]) != {"A", "B"} or any(t["status"] != "done" for t in (a,b,c))
                or max(t["started"] for t in (a,b)) >= min(t["started"] + t["seconds"] for t in (a,b))
                or any(c["started"] + .005 < t["started"] + t["seconds"] for t in (a,b))):
            raise ValueError("The first two workers must overlap and finish before C")
    elif kind == "loop":
        checks = manifest["reviews"][-1]["checks"]
        if len(checks)!=2 or any(c["verdict"] != "PASS" or not c["evidence"] for c in checks):
            raise ValueError("Missing checklist evidence")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--run",required=True,choices=["loop","discovery","both","watch"])
    parser.add_argument("--resume-watch")
    parser.add_argument("--interval",type=int,default=65,choices=range(301),metavar="0-300")
    parser.add_argument("--compact-doi",action="store_true")
    parser.add_argument("--crosscheck",action="store_true")
    parser.add_argument("--correction",action="store_true")
    args=parser.parse_args()
    if (args.compact_doi and args.run!="watch") or ((args.crosscheck or args.correction) and not args.compact_doi):
        parser.error("Use --run watch --compact-doi for local matching and --crosscheck.")
    if args.resume_watch and (args.run!="watch" or len(args.resume_watch)!=10 or any(x not in "0123456789abcdef" for x in args.resume_watch)):
        parser.error("Pass a watch test ID")
    out = ROOT/"runtime"/"live-tests"/(args.resume_watch or uuid.uuid4().hex[:10])
    out.mkdir(parents=True,exist_ok=bool(args.resume_watch))
    os.environ["DEEPLAB_DATA_DIR"]=str(out)
    from app import config
    from fastapi.testclient import TestClient
    path=ROOT/"runtime"/"research"/"runtime"/"config.json"
    if not args.compact_doi and not path.is_file():
        raise SystemExit("Configure the research workbench first.")
    # Borrow the configured provider in memory. Do not copy secrets to the isolated test root.
    chat = config.ChatModelConfig() if args.compact_doi else config.ChatModelConfig.model_validate(json.loads(path.read_bytes())["chat"])
    cfg=config.AppConfig(chat=chat,
                         default_workspace=str(out/"workspaces"/"default"))
    config.load_config=lambda:cfg.model_copy(deep=True)
    from app.main import app
    if not args.compact_doi and not config.load_config().chat.api_key.strip():
        raise SystemExit("No configured model.")
    print(out,flush=True)
    with TestClient(app) as client:
        if args.resume_watch:
            verify_result(out, "watch", resume_watch(client,out))
            sys.exit(0)
        failures = []
        for kind in (["discovery","loop"] if args.run=="both" else [args.run]):
            result = watch(client,out,args.interval,args.compact_doi,args.crosscheck,args.correction) if kind=="watch" else run(client,kind,out)
            try:
                verify_result(out, kind, result)
                if args.correction and not any(n["confirmed"] and n["doi"]=="10.1371/journal.pmed.1004085"
                                               for n in result["notices"]):
                    raise ValueError("Publisher correction was not verified")
            except ValueError as exc:
                failures.append(str(exc))
        if failures:
            raise SystemExit("\n".join(failures))
