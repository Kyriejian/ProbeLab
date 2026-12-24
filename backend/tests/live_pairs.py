"""Local integration check. Place the public PDF and CSV per docs/REA-round7.md."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import live_lab7 as lab

if __name__=="__main__":
    root=lab.ROOT
    out=root/"runtime"/"live-tests"/("r9-pairs-"+uuid.uuid4().hex[:8])
    print(out,flush=True)
    out.mkdir(parents=True)
    lab.out=out
    os.environ.update(DEEPLAB_DATA_DIR=str(out),TMP=str(out),TEMP=str(out))
    from app import config
    if config.DATA_ROOT!=out or not config.CONFIG_PATH.resolve().is_relative_to(out) or config.CONFIG_PATH.exists():
        raise RuntimeError("Test must use a new, empty, isolated project")
    if not Path(config.AppConfig().default_workspace).resolve().is_relative_to(out):
        raise RuntimeError("Invalid workspace")
    from app.main import app
    from fastapi.testclient import TestClient
    raw={name:(root/"runtime"/"round7-public"/name).read_bytes() for name in ["study.pdf","table.csv"]}
    assert [hashlib.sha256(x).hexdigest() for x in raw.values()]==[
        "0af2fd05d3e47e513c01278b738fcb5eeda528c9ad7f53a663dc70e395a26025",
        "02a87e7348a05d2fc235e79e6bd89a9e279110d9398e98e32975d82323eb535c"]
    with TestClient(app) as client:
        entry,p,cwd=lab.launch(client,dict(method="auto",paper="study.pdf",data="table.csv"),True,raw)
        folder=cwd/p["document"]["folder"]
        plan=p["equation_plan"]
        assert plan["claim"]["page"]==4 and plan["claim"]["ocr"] and p["document"]["exact_pages"]==[4]
        assert p["document"]["ocr_pages"]==[2,3,4,5,6] and entry["resumed"]
        assert entry["tasks"]==list("ABCDEF") and entry["review"]==["REVISE","PASS"]
        assert entry["evidence"]==4
        layout=json.loads((folder/"layout.json").read_bytes())
        page=next(row for row in layout if row["page"]==4)
        tab=next(t for t in page["tables"] if len(t["cells"])==11 and len(t["cells"][0])==6)
        assert len(tab["comparison"])==6
        errors=sum(len(c["candidates"][0]["mismatches"]) for c in tab["comparison"])
        assert errors<=4 and all(f.get("latex") for f in page["formulas"]) and page["formulas"]
        entry.update(table_matches=66-errors,formula_status=[f["status"] for f in page["formulas"]])
        formulas=[f for row in layout for f in row["formulas"]]
        entry.update(formulas=len(formulas),two_views=sum(len(f.get("readings",[]))==2 for f in formulas),
                     consistent=sum(f.get("consistent_views",False) for f in formulas),
                     rescued=sum(bool(c and c.get("votes")) for row in tab["cells"] for c in row))
        assert entry["two_views"] and any(f["structure"] and f["balanced"] for f in formulas)
        script=root/"backend"/"app"/"agents"/"pair_regression.py"
        assert (folder/"regression.py").read_bytes()==script.read_bytes()
        trial=subprocess.run([sys.executable,"-I","-B",str(script),"experiment.json","data.csv"],
                             cwd=folder,check=True,capture_output=True,timeout=20)
        results=json.loads(trial.stdout)
        assert results==[json.loads((folder/name).read_bytes()) for name in ["fit.json","deletion.json"]]
        assert results[0]["matches"]==[True]*4 and all(r["n"]==11 for r in results[0]["primary"])
        assert results[1]["primary"][3]["singular"]==[8]
        entry.update(pairs=plan["pairs"],reproduced=results[0]["primary"],leave_one_out=results[1]["primary"],
                     replayed=True,ocr_pages=p["document"]["ocr_pages"],equation_page=plan["claim"]["page"])
        lab.save(out/"verification.json",entry)
        print(entry["report"],entry["artifacts"],entry["review"],entry["leave_one_out"][-1],flush=True)
