"""Round 9 offline boundaries, no GPU, network or credentials needed."""
import asyncio
import io
import zipfile
import json

import pytest

import soak_day
from app.agents import background, protocol, replication, scan_export, train_media
from test_research import client, WATCH


def test_daily_summary(tmp_path):
    from app.agents.soak_status import latest
    folder=tmp_path/"r9-day-12345678"
    folder.mkdir()
    a=dict(accelerated=False,status="running",seconds=32,utc="2026-01-01T00:00:00+00:00",
        earliest_end="2026-01-02T00:00:00+00:00",max_gap=30,cycles=[dict(source="online",private="not exported")])
    f=folder/"verification.json"
    f.write_text(json.dumps(a))
    assert latest(tmp_path,1767225605)["status"]=="running"
    assert latest(tmp_path,1767225800)["status"]=="stale"
    f.write_text(json.dumps(dict(a,status="passed")))
    result=latest(tmp_path)
    assert result["status"]=="failed" and "private" not in str(result)
    stopped=dict(a,status="failed",reason="stop_requested",disabled=True)
    f.write_text(json.dumps(stopped))
    assert latest(tmp_path)["status"]=="stopped"
    for change in (dict(disabled=False),dict(cycles=[dict(error="network")])):
        f.write_text(json.dumps(dict(stopped,status="stopped",**change)))
        assert latest(tmp_path)["status"]=="failed"
    f.write_text("invalid")
    assert latest(tmp_path) is None


def test_watch_clock_separates_sleep_from_delay():
    from app.agents.watch_clock import WatchClock
    clock=WatchClock()
    assert not clock.observe(100,100,100)
    assert clock.observe(791.734,123.734,792)
    assert clock.event==dict(kind="sleep",utc=792,interval=691.734,suspended=668,checked=False)
    assert not clock.observe(796.734,128.734,797)
    assert clock.observe(976.734,308.734,977)
    assert clock.event["kind"]=="delay" and clock.event["suspended"]==0
    assert clock.observe(1156.734,None,1157)
    assert clock.event["kind"]=="delay"


def test_overdue_refresh_once_respects_limit_and_deduplicates(client,monkeypatch):
    import time
    from app import storage
    searches=[]
    async def search(*args):
        searches.append(1)
        return {"counts":{"Crossref":1},"papers":[{"title":"Test","doi":"10.1234/example"}]}
    monkeypatch.setattr(background.literature,"search",search)
    def overdue():
        with storage.get_conn() as db:
            db.execute("UPDATE exploration_schedules SET next_at=? WHERE project_id='default'",
                       (time.time()-4*3600,))
    background.configure("default",background.Schedule(enabled=True,mode="literature",
                         sources=["Crossref"],query="test",minutes=15,daily=2))
    try:
        overdue()
        client.portal.call(background.tick)
        client.portal.call(background.tick)
        first=background.read("default")
        assert len(first["history"])==1 and first["history"][0]["added"]==1
        overdue()
        client.portal.call(background.tick)
        overdue()
        client.portal.call(background.tick)
        state=background.read("default")
        assert len(searches)==state["runs"]==len(state["history"])==2
        assert state["history"][0]["added"]==0
    finally:
        background.configure("default",background.Schedule())


def test_day_boundaries():
    cycles=[dict(added=1,research=dict(agreed=True,followup=True,review=["REVISE","PASS"],tasks=list("ABCDEF")))]
    cycles.extend(dict(added=0,interval=3604) for _ in range(24))
    cycles[1]["audit"]=dict(valid=200)
    state=dict(cycles=cycles,seconds=86500,max_gap=31,disabled=True)
    assert soak_day.passed(state)
    assert not soak_day.passed(dict(state,awake_seconds=86000))
    assert soak_day.awake_clock()()>0
    for k,bad in [("max_gap",4000),("seconds",86399),("disabled",False),("cycles",cycles[:24])]:
        assert not soak_day.passed(dict(state,**{k:bad}))
    cycles[8]["added"]=1
    assert not soak_day.passed(state)


def test_watch_offline(client,monkeypatch):
    async def fail(*args):
        return {"errors":{"Crossref":"HTTP 429"},"counts":{}}
    monkeypatch.setattr(background.literature,"search",fail)
    monkeypatch.setattr(replication,"cached_case",lambda:(b"pdf",b"csv"))
    cfg=background.Schedule(query=replication.CASE,mode="literature",sources=["Crossref"],auto_fulltext=True,autostart=True)
    items,_=asyncio.run(background.suggest("default",cfg))
    assert len(items)==1 and items[0]["cached_source"]
    for field in [dict(query="10.1234/unrelated"),dict(auto_fulltext=False)]:
        with pytest.raises(background.SourceThrottle):
            asyncio.run(background.suggest("default",cfg.model_copy(update=field)))
    monkeypatch.setattr(replication,"cached_case",lambda:None)
    with pytest.raises(background.SourceThrottle):
        asyncio.run(background.suggest("default",cfg))


@pytest.mark.parametrize("name,text,expected",[
    ("d.zip","Residual learning for image recognition","imagecnn"),
    ("d.csv","Convolutional neural networks for sentence classification","textcnn"),
    ("d.csv","CNN for sentence classification. Prior work in computer vision.","textcnn"),
    ("d.csv","CNN for sentence classification. Abstract Prior image classification work.","textcnn"),
    ("d.zip","CNN for sentence classification. Abstract Prior image classification work.",""),
    ("d.csv","No matching model",""),
    ("d.csv","CNN for image recognition",""),
    ("d.zip","Results. References CNN image recognition",""),
    ("d.zip","CNN for text classification and image recognition",""),
])
def test_auto_media(name,text,expected):
    r=replication.validate(dict(method="auto",media_probe=True,paper="a.pdf",data=name,epochs=8),["a.pdf",name])
    pages=[dict(page=1,text=text)]
    raw=b"text,label\nxyz,1"
    answer=protocol.media_plan(r,pages,raw,{})
    if expected:
        assert answer.method=="train" and answer.architecture==expected
    else:
        assert answer.method=="read"
    pages[0]["source"]="ocr"
    assert protocol.media_plan(r,pages,raw,{}).method=="read"


def test_invalid():
    for kwargs in [dict(architecture="imagecnn",task="regression",epochs=10),dict(architecture="textcnn",epochs=31),
                   dict(architecture="bad")]:
        with pytest.raises(ValueError):
            replication.validate(dict(method="demo",**kwargs),[])


def test_image_zip_boundary():
    for key in ["../photo.png","d/../../file.png","root.png","/a.jpg","label/data.py","label/data.svg"]:
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr(key,b"x")
        raw=buf.getvalue()
        with pytest.raises(ValueError):
            train_media.samples(raw,dict(input="zip",data_sha256=train_media.digest(raw)))


def test_text_dedup():
    base="text,label\n"+"".join(f"Movie {n},{n%2}\n" for n in range(26))
    def parse(s):
        raw=s.encode()
        return train_media.samples(raw,dict(input="sentences",delimiter=",",columns=["text"],label="label",
                                           data_sha256=train_media.digest(raw)))
    rows,result=parse(base+"MOVIE 0,0\n")
    assert result["n"]==26 and result["dropped"]==1
    a,b=train_media.split(rows,17)
    assert not set(a)&set(b) and sorted(a+b)==list(range(26))
    with pytest.raises(ValueError):
        parse(base+"Movie 0,1\n")


def test_math_and_table():
    assert scan_export.balanced(r"\frac{1}{\sqrt{x}}")
    assert not scan_export.balanced(r"x_{i")
    assert not scan_export.balanced(r"}{")
    files={}
    cells=[[dict(value="=9+9"),dict(value="-1")],[dict(value="@cmd"),None]]
    scan_export.export([dict(page=2,ocr=dict(layout=dict(tables=[dict(kind="ruled",cells=cells,spans=[])])))],
                       None,"",files.__setitem__)
    assert b"'=9+9,-1" in files["table-p2-1.csv"] and b"'@cmd" in files["table-p2-1.csv"]
