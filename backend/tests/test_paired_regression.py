import json
import pytest

from app.agents import fulltext,protocol,regression,replication,doi_review,train_table,pair_regression
from test_research import client, progress, wait
from test_lab7 import make


def test_column_mapping_and_evidence():
    pages=[dict(page=2,text="Regression equation: y = 1.2 - 0.55 x.",source="ocr")]
    report=protocol.inspect(pages)
    report["equations"]=regression.claims(pages)
    req=replication.Request(method="auto",paper="paper.pdf",data="observations.csv")
    plan=regression.bind(req,report,b"y2,x1,y1,x2\n")
    assert plan["pairs"]==[["x1","y1"],["x2","y2"]]
    assert plan["claim"]["ocr"] and plan["claim"]["slope"]=="-0.55"
    assert not regression.bind(req,report,b"x1,y1,x2\n")
    assert not regression.bind(req,{**report,"equations":report["equations"]*2},b"x,y\n")
    assert not regression.claims([dict(page=1,text="Linear fit y = 3 + 4 x + 2 z")])
    assert not regression.bind(req.model_copy(update={"page":4}),report,b"x,y\n")


@pytest.mark.parametrize("target,status",[("2.0","completed"),("3.0","partial")])
def test_pair_lifecycle(client,monkeypatch,target,status):
    text=f"Methods and results. Linear fit y = 1.0 + {target} x."
    monkeypatch.setattr(fulltext,"extract",lambda *a:[dict(page=1,text=text,chars=len(text))])
    monkeypatch.setattr(doi_review,"available",lambda:False)
    raw=b"x1,x2,y1,y2\n1,1,3,3\n2,1,5,3\n3,1,7,3\n4,4,9,9\n"
    route,cwd,response=make(client,dict(method="auto",paper="paper.pdf",data="table.csv",ocr="off"),raw)
    assert response.is_success
    p=progress(wait(client,route))
    assert p["status"]==status and p["round"]==2
    folder=cwd/p["document"]["folder"]
    assert json.loads((folder/"deletion.json").read_bytes())["primary"][1]["singular"]==[4]
    assert (folder/"regression.svg").is_file()
    assert p["regression_runs"]["fit"]["agree"]


def test_singular_and_bad_fingerprint():
    with pytest.raises(ValueError):
        pair_regression.fit([(i,2.,float(i)) for i in range(8)])
    with pytest.raises(ValueError):
        pair_regression.samples(b"changed",{"data_sha256":"different"})


def test_metric_extras():
    assert train_table.extra_metric([0,1,1,0],[0,1,0,0],2)["macro_f1"]==pytest.approx((.8+2/3)/2)
    assert train_table.extra_metric([1,2,5],[1,2,2],0)=={"mae":1.0}


def test_cache_is_pinned(monkeypatch,tmp_path):
    monkeypatch.setattr(replication,"APP_ROOT",tmp_path)
    base=tmp_path/"runtime"/"round6-source"
    base.mkdir(parents=True)
    (base/"paper.pdf").write_bytes(b"pdf")
    (base/"penguins.csv").write_bytes(b"csv")
    assert replication.cached_case() is None
    monkeypatch.setattr(fulltext,"PDF_HASH",fulltext.checksum(b"pdf"))
    monkeypatch.setattr(fulltext,"CSV_HASH",fulltext.checksum(b"csv"))
    assert replication.cached_case()==(b"pdf",b"csv")
