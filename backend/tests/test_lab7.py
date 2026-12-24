"""Round seven. No model keys or remote services are used here."""
import asyncio
import json
import pytest
from test_research import client,start,wait,progress,WATCH
from test_replication import paper
from app.agents import background,doi_review,fulltext,lab_workers,protocol,train_table


@pytest.fixture
def plain(monkeypatch):
    text="Methods and results. Pearson correlation r = -1.00 on the training data. Independent observations."
    monkeypatch.setattr(doi_review,"available",lambda:False)
    monkeypatch.setattr(fulltext,"extract",lambda raw,*a:[dict(page=1,text=text,chars=len(text))])
    return text


def make(client,req,table=b"x,y\n1,4\n2,3\n3,2\n4,1\n"):
    route,cwd=start(client)
    (cwd/"paper.pdf").write_bytes(paper())
    (cwd/"table.csv").write_bytes(table)
    body=dict(text="执行实验核查",attachments=["paper.pdf","table.csv"],mode_params={"replication":req})
    return route,cwd,client.post(route+"/messages",json=body)


def test_auto_match(client,plain):
    route,cwd,res=make(client,dict(method="auto",paper="paper.pdf",data="table.csv"))
    assert res.is_success
    msg=wait(client,route)
    p=progress(msg)
    assert p["replication"]["method"]=="pearson"
    assert p["status"]=="completed" and p["comparison"]["matches_printed"]
    assert json.loads((cwd/p["protocol_path"]).read_bytes())["claims"][0]["page"]==1


def test_auto_plan_has_no_false_pass(client,plain):
    route,cwd,res=make(client,dict(method="auto",paper="paper.pdf"))
    assert res.is_success
    p=progress(wait(client,route))
    assert p["auto_plan"] and p["status"]=="partial" and (cwd/p["protocol_path"]).exists()
    assert "comparison" not in p and p["calls"]==0


def test_proposal_ambiguity_and_ocr():
    from app.agents.replication import Request
    req=Request(method="auto",paper="original.pdf",data="table.csv")
    line="The first two principal components explain 87.14% of variance."
    for pages in [[dict(page=1,text=line,source="ocr")],[dict(page=i,text=line) for i in [1,2]]]:
        report=protocol.inspect(pages)
        assert len(report["claims"])==len(pages)
        assert protocol.resolve(req,report,b"a,b,c\n1,3,4").method=="read"
    report=protocol.inspect([dict(page=1,text=line)])
    assert protocol.resolve(req,report,b"a,b,c\n1,3,4").method=="pca"


def test_mixed_scan(monkeypatch):
    monkeypatch.setattr(lab_workers,"installed",lambda _:True)
    calls=[]
    async def ocr(kind,todo,*args):
        calls.append(todo)
        return [dict(page=i,blocks=[dict(score=.95,text="Results and discussion",box=[])]) for i in todo]
    monkeypatch.setattr(lab_workers,"execute",ocr)
    monkeypatch.setattr(fulltext,"extract",lambda *a:[dict(page=1,text="x"*70,chars=70),dict(page=2,text="",chars=0)])
    result=asyncio.run(fulltext.read_pages(b""))
    assert calls==[[2]] and result[0]["text"]=="x"*70 and result[1]["source"]=="ocr"
    assert asyncio.run(fulltext.read_pages(b"","off"))[1]["chars"]==0


@pytest.mark.parametrize("extra",[dict(device="remote"),dict(epochs=101),dict(columns=["y"]),dict(cloud=True),
                                  dict(script="unknown"),dict(task="untrusted"),dict(data="secret.csv")])
def test_training_rejects_invalid_inputs(client,extra):
    req=dict(method="train",paper="paper.pdf",data="table.csv",columns=["x"],label="y")
    _,_,res=make(client,{**req,**extra})
    assert res.status_code in (400,422)


def test_bad_table():
    plan=dict(task="classification",columns=["x"],label="y",delimiter=",")
    for raw in (b"x,y\n1,A\n2,B\n",b"x,y\nnan,A\ninvalid,B\n",b"x,y\n1,A\n"*25):
        with pytest.raises(ValueError):
            train_table.parse(raw,{**plan,"data_sha256":fulltext.checksum(raw)})


def test_two_training_rounds(client,plain,monkeypatch):
    seeds=[]
    async def worker(kind,plan,raw,timeout,on_event):
        seeds.append(plan["seeds"][0])
        info=train_table.parse(raw,plan)[2]
        scores=[dict(model=k,value=95.) for k in ("linear","mlp")]
        trial=dict(seed=seeds[-1],n_train=16,n_test=4,test_indices=list(range(4)),scores=scores,split_hash=str(seeds[-1]))
        return [dict(profile=info,device="cpu",metric="accuracy_pct",trials=[trial],bundles=[{"seed":seeds[-1]}],gpu="",torch="test")]
    monkeypatch.setattr(lab_workers,"execute",worker)
    raw=("x,y\n"+"".join(f"{i},{i%2}\n" for i in range(20))).encode()
    route,cwd,res=make(client,dict(method="train",paper="paper.pdf",data="table.csv",columns=["x"],label="y"),raw)
    assert res.is_success
    msg=wait(client,route)
    p=progress(msg)
    assert p["status"]=="completed" and seeds==[17,73] and p["round"]==2
    report=(cwd/p["folder"]/"report.md").read_text(encoding="utf8")
    assert "[E4]" in report and "扩展基线" in report


def test_fulltext_watch(client,plain,monkeypatch):
    async def index(*a):
        return dict(papers=[dict(title=f"Example {i}",url=f"https://arxiv.org/abs/2401.0000{i}") for i in [1,2]],counts={"arXiv":2})
    async def fetch(url):
        return paper()
    monkeypatch.setattr(background.literature,"search",index)
    monkeypatch.setattr(fulltext,"download",fetch)
    payload=dict(enabled=True,mode="literature",auto_fulltext=True,sources=["arXiv"],daily=3,query="testing")
    assert not client.post(WATCH,json=payload).is_success
    assert client.post(WATCH,json={**payload,"autostart":True}).is_success
    cids=set()
    for _ in range(2):
        item=client.post(WATCH+"/refresh").json()["history"][0]
        assert item["added"]==1 and item["cid"] and item["cid"] not in cids
        cids.add(item["cid"])
        msg=wait(client,"/api/conversations/"+item["cid"])
        assert progress(msg)["auto_plan"] and progress(msg)["calls"]==0
    assert client.post(WATCH+"/refresh").json()["history"][0]["added"]==0
    assert not client.post(WATCH+"/refresh").is_success
