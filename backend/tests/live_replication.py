"""An opt-in full-text replication. Does not modify the user's project or model configuration."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"backend"))


def exercise(client,root,cloud):
    tree="/api/projects/default/exploration"
    response=client.post(tree,json={"action":"grow","revision":0,"profile":{
        "topics":["企鹅结构指标主成分分析与分组相关"],"notes":"用作者数据核对 R Journal 2022-020 的主成分累计解释率及分组相关。"}})
    response.raise_for_status()
    candidate=response.json()
    create=client.post("/api/conversations",json={"workspace_mode":"auto_discovery","execution_style":"loop",
        "workflow_mode":"reproduce_paper","title":"第六轮 · 论文复现验证"})
    create.raise_for_status()
    conv=create.json()["conversation"]
    route="/api/conversations/"+conv["id"]
    params={"replication":{"method":"example","cloud":cloud},"pause_after_plan":True,
            "candidate_approved":True,"candidate_id":candidate["nodes"][0]["id"],"candidate_revision":candidate["revision"]}
    client.post(route+"/messages",json={"text":"复算论文 RJ-2022-020 的主成分与相关分析。","mode_params":params}).raise_for_status()
    stamp=None
    resumed=False
    start=time.monotonic()
    while time.monotonic()-start<240:
        data=client.get(route).json()
        msg=data["messages"][-1]
        p=next((x for x in msg["parts"] if x["type"]=="research_progress"),{})
        now=(p.get("phase"),p.get("activity"),p.get("calls"),p.get("status"))
        if now!=stamp:
            print(round(time.monotonic()-start,1),*now,flush=True)
            stamp=now
        if not data["conversation"]["running"]:
            if p.get("status")=="paused" and not resumed:
                client.post(route+"/research/resume",json={"run_id":p["run_id"]}).raise_for_status()
                resumed=True
                continue
            break
        time.sleep(.3)
    else:
        client.post(route+"/stop")
        raise TimeoutError("replication")
    if p.get("status")!="completed":
        raise RuntimeError((msg["metadata"].get("error") or "replication did not pass")[:160])
    cwd=Path(conv["cwd"])
    assert cwd.resolve().is_relative_to(root.resolve())
    output=cwd/p["folder"]
    m=json.loads((output/"manifest.json").read_bytes())
    trial=cwd/m["document"]["folder"]
    # Execute only the trusted repository implementation, never downloaded code.
    script=ROOT/"backend"/"app"/"agents"/"replicate_stats.py"
    assert (trial/"reproduce.py").read_text(encoding="utf8")==script.read_text(encoding="utf8")
    rerun=subprocess.run([sys.executable,"-X","utf8",str(script),"experiment.json","data.csv"],cwd=trial,
                         capture_output=True,check=True,timeout=45)
    assert json.loads(rerun.stdout)==json.loads((trial/"results.json").read_bytes())
    rerun=subprocess.run([sys.executable,"-X","utf8",str(script),"experiment.json","data.csv","--diagnose"],cwd=trial,
                         capture_output=True,check=True,timeout=45)
    assert json.loads(rerun.stdout)==json.loads((trial/"diagnostics.json").read_bytes())==m["diagnostics"]
    a,b,c,d,e,f=m["tasks"]
    assert all(t["status"]=="done" for t in m["tasks"])
    assert c["depends_on"]==["A","B"] and c["started"]+.006>=max(t["started"]+t["seconds"] for t in (a,b))
    assert f["depends_on"]==["D","E"] and f["started"]+.006>=max(t["started"]+t["seconds"] for t in (d,e))
    assert m["round"]==2 and [r["verdict"] for r in m["reviews"]]==["REVISE","PASS"]
    assert m["document"]["exact_pages"]==[5] and m["document"].get("confirmed_page") in (None,5)
    assert m["comparison"]["sign_reversal"] and m["primary"]["used"]==342 and m["primary"]["sensitivity"]["n"]==333
    assert m["document"]["pages"]==11 and m["document"]["anchors"]=={"variance":5,"groups":5,"missing":3}
    assert resumed and any(n.get("from_run")==p["run_id"] for n in client.get(tree).json()["nodes"])
    result={"status":p["status"],"report":str(output.relative_to(root)),"artifacts":str(trial.relative_to(root)),
            "elapsed":p["elapsed"],"routes":p["routes"],"calls":p["calls"],"evidence":len(m["evidence"]),
            "comparison":m["comparison"],"diagnostics":m["diagnostics"],"rerun":True,"followup":True,"resumed":resumed}
    (root/"verification.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    print(result,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--cloud",action="store_true",help="Send one numerical summary to the configured chat model.")
    args=parser.parse_args()
    out=ROOT/"runtime"/"live-tests"/uuid.uuid4().hex[:10]
    print(out,flush=True)
    out.mkdir(parents=True)
    os.environ["DEEPLAB_DATA_DIR"]=str(out)
    from app import config
    chat=config.ChatModelConfig()
    if args.cloud:
        path=ROOT/"runtime"/"research"/"runtime"/"config.json"
        chat=config.ChatModelConfig.model_validate(json.loads(path.read_bytes())["chat"])
    cfg=config.AppConfig(chat=chat,default_workspace=str(out/"workspaces"/"default"))
    config.load_config=lambda:cfg.model_copy(deep=True)
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        exercise(client,out,args.cloud)
