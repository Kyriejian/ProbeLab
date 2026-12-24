"""Offline end-to-end checks for evidence, resume, CPU replication, and provider cooldown."""
import asyncio
import io
import json
import time
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app import config
from app.agents import doi_review, fulltext, pacing, replication, replicate_stats as stats
from app.agents.llm_client import ProviderBusy
from app.agents.tools import ToolExecutor
from test_research import client, start, wait, progress


def paper():
    pdf=PdfWriter()
    font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),
                           NameObject("/BaseFont"):NameObject("/Helvetica")})
    for n in range(1,32):
        page=pdf.add_blank_page(width=612,height=792)
        if n==3:
            continue
        text="Association Pearson r = -1.00" if n==31 else "Unrelated excerpt. Data only."
        page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):font})})
        stream=DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 12 700 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")]=pdf._add_object(stream)
    buffer=io.BytesIO()
    pdf.write(buffer)
    return buffer.getvalue()


def submit(client,monkeypatch,pause=False,values=b"x,y\n1,3\n2,2\n3,1\n",**changes):
    monkeypatch.setattr(doi_review,"available",lambda:False)
    route,cwd=start(client)
    (cwd/"paper.pdf").write_bytes(paper())
    (cwd/"observations.csv").write_bytes(values)
    req=dict(method="pearson",paper="paper.pdf",data="observations.csv",columns=["x","y"],
             query="Association",target="-1.00",page=31)
    if changes.get("method")=="read":
        req=dict(paper="paper.pdf")
    req.update(changes,ocr="off")
    body=dict(text="核验论文中的指标",attachments=["paper.pdf","observations.csv"],
              mode_params={"replication":req,"pause_after_plan":pause})
    response=client.post(route+"/messages",json=body)
    assert response.is_success,response.text[:350]
    return route,cwd,wait(client,route)


def test_paged_tool_and_limits(tmp_path):
    data=paper()
    (tmp_path/"paper.pdf").write_bytes(data)
    read=ToolExecutor(tmp_path)._tool_read_file
    assert "start_page=31" in read({"path":"paper.pdf"})
    assert "Association" in read({"path":"paper.pdf","start_page":31})
    with pytest.raises(ValueError):
        read({"path":"paper.pdf","end_page":31})
    with pytest.raises(ValueError):
        fulltext.locate(fulltext.extract(data),"Association",32)
    with pytest.raises(ValueError):
        fulltext.extract(b"not a pdf")
    with pytest.raises(ValueError):
        asyncio.run(fulltext.remote_url("http://127.0.0.1/private"))
    assert asyncio.run(fulltext.remote_url(replication.CASE))==fulltext.PAPER
    assert asyncio.run(fulltext.remote_url("arXiv:1706.03762v2"))=="https://arxiv.org/pdf/1706.03762v2"


@pytest.mark.parametrize("query,status",[("Association","completed"),("Association placebo","partial")])
def test_read_only_match(client,monkeypatch,query,status):
    _,cwd,msg=submit(client,monkeypatch,method="read",query=query)
    p=progress(msg)
    assert p["calls"]==0 and p["status"]==status
    doc=p["document"]
    assert doc["empty"]==[3] and doc["pages"]==31 and doc["windows"][0]["page"]==31
    assert len(json.loads((cwd/doc["index"]).read_bytes()))==31
    assert "comparison" not in p


def test_pearson_export(client,monkeypatch):
    _,cwd,msg=submit(client,monkeypatch)
    p=progress(msg)
    assert p["status"]=="completed" and p["comparison"]["methods_agree"]
    assert p["comparison"]["observed"]==pytest.approx(-1)
    trial=cwd/p["document"]["folder"]
    assert (trial/"data.csv").read_bytes()==(cwd/"observations.csv").read_bytes()
    assert (trial/"reproduce.py").exists() and (trial/"comparison.svg").exists()
    assert len(json.loads((cwd/p["folder"]/"manifest.json").read_bytes())["evidence"])==3


@pytest.mark.parametrize("changes",[{"target":"1.00"},{"page":1},{"query":"Absent phrase"}])
def test_no_false_pass(client,monkeypatch,changes):
    _,_,msg=submit(client,monkeypatch,**changes)
    p=progress(msg)
    assert p["outcome"]=="blocked" and not p["document"]["anchored"]
    assert p["status"]=="partial"


@pytest.mark.parametrize("source",["paper.pdf","observations.csv","index"])
def test_changed_after_pause(client,monkeypatch,source):
    route,cwd,msg=submit(client,monkeypatch,pause=True)
    p=progress(msg)
    assert p["status"]=="paused"
    path=cwd/(p["document"]["index"] if source=="index" else source)
    path.write_bytes(path.read_bytes()+b"\n")
    response=client.post(route+"/research/resume",json={"run_id":p["run_id"]})
    assert response.is_success
    end=wait(client,route)
    assert progress(end)["status"]!="completed" and "comparison" not in progress(end)
    assert "已被修改" in str(end)


def test_independent_pca_and_sensitivity():
    raw=b"a\tb\tc\tnote\n1\t0\t3\t\n2\t1\t1\tok\n3\t2\t3\tok\n4\t0\t2\tok\n"
    plan=dict(data_sha256=fulltext.checksum(raw),delimiter="\t",columns=["a","b","c"],
              method="pca",target="0.00",digits=2,sensitivity=True)
    a,b=stats.compute(raw,plan),stats.compute(raw,plan,True)
    assert a["used"]==4 and a["sensitivity"]["n"]==3
    result=stats.assess(plan,a,b)
    assert result["methods_agree"] and not result["accepted"]
    plan["target"]=str(result["rounded"])
    assert stats.assess(plan,a,b)["accepted"]
    with pytest.raises(ValueError,match="版本"):
        stats.compute(raw+b"\n",plan)
    raw=b"a\tb\tc\n0\t1\t1\n0\t2\t3\n0\t2\t0\n"
    with pytest.raises(ValueError,match="常数列"):
        stats.compute(raw,{**plan,"data_sha256":fulltext.checksum(raw)})


@pytest.mark.parametrize("printed,anchored",[("- 1.00.",True),("1.00.",False),("-1.00 %",False),("-1.001",False)])
def test_number_boundaries(client,monkeypatch,printed,anchored):
    monkeypatch.setattr(fulltext,"extract",lambda _:[dict(page=1,text="Association r = "+printed,chars=20)])
    _,_,msg=submit(client,monkeypatch,page=1)
    assert progress(msg)["document"]["anchored"] is anchored


def test_revise_does_not_override_primary(client,monkeypatch):
    _,cwd,msg=submit(client,monkeypatch,values=b"x,y,note\n1,1,\n2,2,ok\n3,3,ok\n4,4,ok\n")
    p=progress(msg)
    assert p["document"]["anchored"] and p["comparison"]["observed"]==pytest.approx(1)
    assert p["round"]==2 and p["outcome"]=="blocked"
    assert [r["verdict"] for r in p["reviews"]]==["REVISE","BLOCKED"]
    assert p["diagnostics"]["rows"]["n"]==3 and p["diagnostics"]["rows"]["consistent"]
    assert (cwd/p["document"]["folder"]/"diagnostics.json").exists()
    assert "[E4]" in (cwd/p["folder"]/"report.md").read_text(encoding="utf8")


def test_reject_other_query_hit(monkeypatch):
    async def wrong_choice(prompt,size):
        assert size==2
        return 2
    monkeypatch.setattr(doi_review,"choose_index",wrong_choice)
    monkeypatch.setattr(doi_review,"available",lambda:True)
    monkeypatch.setattr(replication.discovery,"reserve_call",lambda *a:None)
    monkeypatch.setattr(replication.discovery,"publish",lambda *a,**kw:None)
    doc={"query":"88.15%","exact_pages":[5],"windows":[
        {"page":3,"text":"Missing entries 19","score":1001},
        {"page":5,"text":"PCA 88.15%","score":1001}]}
    state=SimpleNamespace(progress={"document":doc,"calls":0,"max_calls":1,"routes":[]})
    asyncio.run(replication.plan(state,None,replication.Request(method="read")))
    assert doc["model_page"]==3 and doc["confirmed_page"] is None
    assert "未通过" in state.progress["routes"][0]


def test_429_no_retry_or_raw_inputs(client,monkeypatch):
    cfg=config.load_config()
    cfg.chat.api_key="only-for-this-test"
    config.save_config(cfg)
    calls=[]
    async def busy(*args,**kwargs):
        calls.append(kwargs["messages"])
        raise ProviderBusy("rate limit","70",code="429")
    monkeypatch.setattr(replication,"complete_chat",busy)
    for i in range(2):
        _,_,msg=submit(client,monkeypatch,cloud=True)
        p=progress(msg)
        assert p["status"]=="completed" and p["calls"]==1-i
    assert len(calls)==1 and "冷却" in str(p["routes"])
    assert set(json.loads(calls[0][1]["content"]))=={"target","observed","delta","rounded","methods_agree","separate_rounding","method","n"}
    async def fresh_event_loop():
        assert pacing.provider(cfg.chat).until>time.time()+45
    asyncio.run(fresh_event_loop())
