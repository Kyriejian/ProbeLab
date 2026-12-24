"""Offline regression suite for the isolated laboratory."""
import asyncio
import hashlib
import json
import numpy as np
import pytest
from app.agents import (doi_review,fulltext,lab_workers,protocol,replicate_stats as stats,
                        replication,scan_layout,scan_export,watch_audit)
from test_lab7 import make
from test_research import client, progress, wait, WATCH


@pytest.mark.parametrize("name,expected",[
    ("accuracy",.75),("accuracy_pct",75),("macro_f1",11/15),("macro_f1_pct",1100/15),
    ("mse",.25),("rmse",.5),("mae",.25),("r2",0)])
def test_heldout(name,expected):
    a=np.array([[0,0],[0,0],[1,1],[1,0]],float)
    for check in [False,True]:
        assert stats.calculate(a,name,check)["value"]==pytest.approx(expected)


@pytest.mark.parametrize("text,method",[
    ("Accuracy = 75.0%","accuracy_pct"),("Macro-F1: 0.73333","macro_f1"),
    ("R² = 0.00","r2"),("MAE was 0.25","mae"),("均方根误差为 0.50","rmse")])
def test_auto_metrics(client,monkeypatch,text,method):
    text="Data and methods. Results on held-out predictions. "+text+" across the complete test dataset."
    monkeypatch.setattr(doi_review,"available",lambda:False)
    monkeypatch.setattr(fulltext,"extract",lambda *args:[dict(page=1,text=text,chars=len(text))])
    route,cwd,res=make(client,dict(method="auto",paper="paper.pdf",data="table.csv"),b"y_true,y_pred\n0,0\n0,0\n1,1\n1,0\n")
    res.raise_for_status()
    p=progress(wait(client,route))
    assert p["replication"]["method"]==method
    assert p["status"]=="completed" and p["comparison"]["accepted"]
    assert json.loads((cwd/p["document"]["folder"]/"experiment.json").read_bytes())["method"]==method


def test_ambiguous():
    r=replication.Request(method="auto",data="x.csv")
    raw=b"actual,predicted\n1,2\n2,3\n3,4"
    for page in [dict(page=1,text="RMSE=1.0 MAE=1.0"),dict(page=1,text="MAE=1.0",source="ocr")]:
        report=protocol.inspect([page])
        assert protocol.resolve(r,report,raw).method=="read"
    assert not list(protocol.prediction_claims(dict(page=1,text="accuracy=87.3 MAE=-3.2 R2=2")))
    with pytest.raises(ValueError):
        replication.validate(dict(method="rmse"),[])


def test_invalid_metrics():
    with pytest.raises(ValueError):
        stats.calculate(np.ones((4,2)),"r2",False)
    with pytest.raises(ValueError):
        stats.calculate(np.array([[0,.5],[1,.95],[0,.8]]),"accuracy",True)


def test_layout_keeps_empty_cells():
    words=[dict(raw=str(i+j),box=[j*50,i*25,j*50+12,i*25+10],score=.85)
           for i in range(5) for j in range(3) if not (i==2 and j==1)]
    cells=scan_layout.matrix(words)
    assert cells[2][1] is None and cells[2][2]["value"]=="4"
    assert scan_layout.matrix(words[:4]) is None
    pages=[{"page":3,"ocr":{"layout":{"tables":[dict(cells=cells)],"formulas":[]}}}]
    files={}
    raw=b"c,d,e\n0,1,2\n1,2,3\n2,3,4\n3,4,5\n4,5,6"
    assert "1 个空位" in scan_export.export(pages,raw,"in.csv",files.__setitem__)
    assert b"2,,4" in files["table-p3-1.csv"]
    assert scan_export.preview(pages)["tables"][0]["cells"][2][1]==""
    assert json.loads(files["layout.json"])[0]["tables"][0]["comparison"][1]["candidates"][0]["mismatches"]==[3]


def test_math_limit(monkeypatch):
    monkeypatch.setattr(lab_workers,"installed",lambda k:True)
    async def math(*args):return [{"latex":"y = 1"}]*12
    monkeypatch.setattr(lab_workers,"execute",math)
    fs=[dict(text="y=1",png="image") for _ in range(14)]
    asyncio.run(scan_export.recognize([dict(page=1,layout=dict(formulas=fs))]))
    assert fs[0]["status"]=="same" and fs[-1]["status"]=="limit"
    assert not any("png" in f for f in fs)


@pytest.mark.parametrize("extra",[dict(depth=6),dict(batch_size=7),dict(architecture="external"),
    dict(region=[0,1,5,7]),dict(page=1,region=[50,40,30,89]),dict(page=1,region=[0,0,110,99])])
def test_limits(extra):
    with pytest.raises(ValueError):
        replication.validate(dict(method="auto",paper="x.pdf",**extra),["x.pdf"])


def test_resampling(client):
    raw=("a,b\n"+"".join(f"{i},{i*i}\n" for i in range(25))).encode()
    plan=dict(method="pearson",columns=["a","b"],delimiter=",",data_sha256=hashlib.sha256(raw).hexdigest())
    a=watch_audit.resample(raw,plan)
    assert a["valid"]==200 and a["low"]<a["median"]<a["high"] and a==watch_audit.resample(raw,plan)
    with pytest.raises(ValueError):
        watch_audit.resample(raw+b"\n",plan)
    assert not client.post(WATCH,json=dict(enabled=True,audit_next=True)).is_success
