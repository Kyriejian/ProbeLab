"""One opt-in stability check on the preceding scheduled result. Never run artifact code."""
import json

import numpy as np

from .. import storage
from . import fulltext, replicate_stats
from .tools import ToolExecutor


def resample(raw,plan):
    if fulltext.checksum(raw)!=plan["data_sha256"] or plan["method"] not in ("pca","pearson"):
        raise ValueError("Unsupported or changed experiment")
    a,_,_,_=replicate_stats.matrix(raw,plan)
    if len(a)>5000 or a.size>32000 or a.shape[1]>16:
        raise ValueError("Outside resampling budget")
    rng=np.random.default_rng(1729)
    results=[]
    for _ in range(200):
        subset=a[rng.integers(0,len(a),size=len(a))]
        try:
            results.append(replicate_stats.calculate(subset,plan["method"],False)["value"])
        except (ValueError,np.linalg.LinAlgError):
            continue
    if len(results)<180:
        raise ValueError("Too few valid resamples")
    low,median,high=np.percentile(results,[2.5,50,97.5]).tolist()
    return dict(method=plan["method"],seed=1729,attempts=200,valid=len(results),n=len(a),
                low=low,median=median,high=high,data_sha256=plan["data_sha256"])


def previous(project_id):
    with storage.get_conn() as db:
        row=db.execute("SELECT history_json FROM exploration_schedules WHERE project_id=?",(project_id,)).fetchone()
    history=json.loads(row[0]) if row else []
    if not history or not history[0].get("audit_requested"):
        return
    prior=history[0]
    conv=storage.get_conversation(prior["cid"])
    if not conv or conv["project_id"]!=project_id or not conv["metadata"].get("background"):
        return
    messages=storage.list_messages(prior["cid"])
    if not messages or messages[-1]["id"]!=prior["message_id"]:
        return
    p=next((v for v in messages[-1]["parts"] if v.get("type")=="research_progress"),{})
    if (p.get("run_id")!=prior["run_id"] or p.get("status")!="completed"
            or not p.get("comparison",{}).get("accepted") or p.get("experiment",{}).get("method") not in ("pca","pearson")):
        return
    executor=ToolExecutor(conv["cwd"])
    doc=p["document"]
    results=fulltext.load_input(executor,doc["folder"]+"/results.json")
    if fulltext.checksum(results)!=p["results_sha256"]:
        raise ValueError("Result changed")
    raw=fulltext.load_input(executor,doc["data"],16*1024*1024)
    return dict(source_cid=prior["cid"],source_run=prior["run_id"],**resample(raw,p["experiment"]))
