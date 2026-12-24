"""Opt-in checks against the packaged lab. Explicit temporary storage outside user sessions."""
import argparse
import io
import json
import os
from pathlib import Path
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"backend"))


def save(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf8")


def finish(client,route,allow_resume=False):
    t=time.monotonic()
    seen=None
    resumed=False
    while time.monotonic()-t<480:
        detail=client.get(route).json()
        msg=detail["messages"][-1]
        p=next((item for item in msg["parts"] if item["type"]=="research_progress"),{})
        mark=(p.get("phase"),p.get("round"),p.get("activity"))
        if mark!=seen:
            print(round(time.monotonic()-t,2),mark,flush=True)
            seen=mark
        if not detail["conversation"]["running"]:
            if allow_resume and not resumed and p.get("status")=="paused":
                client.post(route+"/research/resume",json={"run_id":p["run_id"]}).raise_for_status()
                resumed=True
                continue
            break
        time.sleep(.35)
    else:
        client.post(route+"/stop")
        raise TimeoutError()
    if p.get("status")!="completed":
        raise RuntimeError((msg["metadata"].get("error") or str(p.get("activity")))[:250])
    cwd=Path(detail["conversation"]["cwd"])
    assert cwd.is_relative_to(out)
    manifest=json.loads((cwd/p["folder"]/"manifest.json").read_bytes())
    entry=dict(report=str((cwd/p["folder"]/"report.md").relative_to(out)),artifacts=str((cwd/p["document"]["folder"]).relative_to(out)),
               elapsed=p["elapsed"],calls=p["calls"],resumed=resumed,review=[r["verdict"] for r in p["reviews"]],
               tasks=[r["task_id"] for r in manifest["tasks"]],evidence=len(manifest["evidence"]))
    return entry,p,cwd


def launch(client,req,pause=False,uploads=None):
    conv=client.post("/api/conversations",json={"workspace_mode":"auto_discovery","execution_style":"loop"}).json()["conversation"]
    route="/api/conversations/"+conv["id"]
    for name,raw in (uploads or {}).items():
        (Path(conv["cwd"])/name).write_bytes(raw)
    client.post(route+"/messages",json={"text":"验证本机实验", "attachments":list(uploads or {}),
        "mode_params":{"replication":req,"pause_after_plan":pause}}).raise_for_status()
    return finish(client,route,pause)


def check_ocr(client):
    sys.path.append(str(ROOT/"runtime"/"ocr-py"))
    import pypdfium2
    from PIL import Image,ImageDraw,ImageFont
    from pypdf import PdfReader
    doc=pypdfium2.PdfDocument(str(ROOT/"runtime"/"round6-source"/"paper.pdf"))
    raster=doc[4].render(scale=2.4).to_pil().convert("RGB")
    first=Image.new("RGB",(1450,820),"white")
    draw=ImageDraw.Draw(first)
    for i,line in enumerate(["科研实验样本分析","主成分与相关系数","Study of penguin measurements","Training sample size 342"]):
        draw.text((110,90+145*i),line,font=ImageFont.truetype("C:/Windows/Fonts/msyh.ttc",55),fill="black")
    buf=io.BytesIO()
    first.save(buf,"PDF",resolution=165,save_all=True,append_images=[raster])
    assert all(not page.extract_text().strip() for page in PdfReader(buf).pages)
    entry,p,cwd=launch(client,dict(method="read",paper="scan.pdf",query="88.15%"),uploads={"scan.pdf":buf.getvalue()})
    rows=json.loads((cwd/p["document"]["index"]).read_bytes())
    assert "科研实验" in rows[0]["text"] and "penguin" in rows[0]["text"] and "88.15%" in rows[1]["text"]
    assert p["document"]["ocr_pages"]==[1,2] and p["document"]["exact_pages"]==[2]
    entry.update(pages=[dict(page=r["page"],chars=r["chars"],blocks=len(r["ocr"]["blocks"])) for r in rows],
                 bilingual=True,metric_page=2,source_page=5)
    return entry


def check_watch(client,audit=False):
    from app import storage
    url="/api/projects/default/watch"
    cfg=dict(enabled=True,mode="literature",query="10.32614/RJ-2022-020",sources=["Crossref"],
             auto_fulltext=True,autostart=True,minutes=15,daily=2,audit_next=audit)
    client.post(url,json=cfg).raise_for_status()
    for n in range(2):
        with storage.get_conn() as db:
            db.execute("UPDATE exploration_schedules SET next_at=? WHERE project_id='default'",(time.time()-1,))
        for _ in range(90):
            data=client.get(url).json()
            if len(data["history"])>n and not data["busy"]:
                break
            time.sleep(1)
        assert len(data["history"])>n
        item=data["history"][0]
        assert not item["error"],item["error"]
        if n==0:
            assert item["added"]==1 and item["cid"]
            entry,p,cwd=finish(client,"/api/conversations/"+item["cid"])
            assert p["comparison"]["methods_agree"] and p["matched_recipe"]=="10.32614/RJ-2022-020"
            assert any(x.get("from_run")==p["run_id"] for x in client.get("/api/projects/default/exploration").json()["nodes"])
        else:
            assert not item["cid"] and not item["added"]
            if audit:
                assert item["audit"]["valid"]>=180 and item["audit"]["source_run"]==p["run_id"]
                entry["audit"]=item["audit"]
    entry.update(refreshes=2,added=[1,0],followup=True,accelerated=True)
    client.post(url,json={"enabled":False}).raise_for_status()
    return entry


def check_train(client,device,regression=False,architecture="mlp"):
    from app.agents import lab_workers,train_table
    import asyncio
    if regression:
        uploads={"paper.pdf":(ROOT/"runtime/round6-source/paper.pdf").read_bytes(),
                 "penguins.csv":(ROOT/"runtime/round6-source/penguins.csv").read_bytes()}
        spec=dict(method="train",task="regression",paper="paper.pdf",data="penguins.csv",
                  columns=["bill_length_mm","bill_depth_mm","flipper_length_mm"],label="body_mass_g",device=device,architecture=architecture)
        entry,p,cwd=launch(client,spec,True,uploads)
    else:
        entry,p,cwd=launch(client,dict(method="demo",device=device,epochs=40,architecture=architecture),True)
    assert entry["resumed"] and entry["review"]==["REVISE","PASS"] and entry["evidence"]==4
    folder=cwd/p["document"]["folder"]
    assert (folder/"train.py").read_text(encoding="utf8")==(ROOT/"backend"/"app"/"agents"/"train_table.py").read_text(encoding="utf8")
    result=asyncio.run(lab_workers.execute("training",json.loads((folder/"experiment.json").read_bytes()),(folder/"data.csv").read_bytes(),300))[0]
    assert result["device"].startswith(device)
    entry.update(device=result["device"],gpu=result["gpu"],torch=result["torch"],peak_bytes=result["peak_bytes"],profile=result["profile"],scores=[])
    x,y,_,classes=train_table.parse((folder/"data.csv").read_bytes(),p["experiment"],with_labels=True)
    for i,t in enumerate(result["trials"],1):
        weights=json.loads((folder/f"models-{t['seed']}.json").read_bytes())
        prev=json.loads((folder/f"trial-{t['seed']}.json").read_bytes())["trials"][0]
        assert prev["split_hash"]==t["split_hash"]
        for a,b in zip(prev["scores"],t["scores"]):
            assert abs(a["value"]-b["value"])<1e-4
            holdout=t["test_indices"]
            if regression:
                mse=sum((train_table.predict(weights,a["model"],x[j])-y[j])**2 for j in holdout)/len(holdout)
                assert abs(mse**.5-a["value"])<1e-3
            else:
                hits=sum(train_table.predict(weights,a["model"],x[j])==classes[y[j]] for j in holdout)
                assert abs(100*hits/len(holdout)-a["value"])<1e-6
            entry["scores"].append(dict(seed=t["seed"],n_train=t["n_train"],n_test=t["n_test"],model=a["model"],**{result["metric"]:a["value"]}))
    entry.update(replayed=True,weights_checked=True)
    return entry


if __name__=="__main__":
    arg=argparse.ArgumentParser()
    arg.add_argument("mode",choices=["ocr","watch","cpu","cuda","regression","resnet","transformer","audit"])
    mode=arg.parse_args().mode
    deep=mode in ("resnet","transformer")
    out=ROOT/"runtime"/"live-tests"/(("r8-" if deep or mode=="audit" else "r7-")+mode+"-"+uuid.uuid4().hex[:8])
    out.mkdir(parents=True)
    print(out,flush=True)
    os.environ.update(DEEPLAB_DATA_DIR=str(out),TEMP=str(out),TMP=str(out))
    if deep:
        sys.path.insert(0,str(ROOT/"runtime"/"cuda-py"))
        import torch
        torch.set_num_threads(2)
    from app import config
    if config.DATA_ROOT!=out or not config.CONFIG_PATH.resolve().is_relative_to(out) or config.CONFIG_PATH.exists():
        raise RuntimeError("Test must use a new, empty, isolated project")
    if not Path(config.AppConfig().default_workspace).resolve().is_relative_to(out):
        raise RuntimeError("Invalid workspace")
    from app.main import app
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        if deep:
            data=check_train(client,"cuda",mode=="resnet",mode)
        elif mode=="ocr":
            data=check_ocr(client)
        elif mode in {"watch","audit"}:
            data=check_watch(client,mode=="audit")
        elif mode=="regression":
            data=check_train(client,"cpu",True)
        else:
            data=check_train(client,mode)
        save(out/"verification.json",data)
        print(data)
