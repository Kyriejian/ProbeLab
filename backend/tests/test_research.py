import asyncio
import json
import time
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app import config, storage
from app.agents import runtime, table_analysis
from app.agents.context import history_messages
from app.agents.llm_client import LLMResponse, ToolCallItem
from app.agents.tools import ToolExecutor
from app.main import app
from app.sse.bus import event_bus


@pytest.fixture
def client():
    with TestClient(app) as http:
        yield http


def start(client, **kwargs):
    result = client.post("/api/conversations", json=kwargs).json()["conversation"]
    return "/api/conversations/" + result["id"], Path(result["cwd"])


def wait(client, route, status=None):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        data = client.get(route).json()
        msg = data["messages"][-1]
        if status is None and not data["conversation"]["running"]:
            assert msg["metadata"].get("status") != "running"
            return msg
        for part in msg["parts"]:
            if part.get("status") == status and status:
                return part
        time.sleep(.025)
    pytest.fail(f"Did not reach {status!r}: {msg}")


def enable_mock(monkeypatch, fake):
    cfg = config.load_config()
    cfg.chat.api_key = "test-only"
    cfg.chat.base_url = "http://127.0.0.1:1"
    config.save_config(cfg)
    monkeypatch.setattr(runtime, "complete_chat", fake)


def test_no_key_and_compact(client):
    route, _ = start(client)
    client.post(route + "/messages", json={"text": "保留我的研究问题"})
    assert wait(client, route)["metadata"]["status"] == "needs_api_key"
    resp = client.post(route + "/messages", json={"text": "/compact"}).json()
    assert resp["user_message"]["content"] == "/compact"
    assert resp["run_id"] is None
    history = client.get(route).json()["messages"]
    assert len(history) == 4
    recent = history_messages(history, 128000, 500)
    assert len(recent) == 1 and "保留我的研究问题" in recent[0]["content"]


def test_literature_aggregation(client, monkeypatch):
    async def openalex(self, args):
        return json.dumps({"papers": [
            {"title": "A & B", "doi": "https://doi.org/10.1234/UP", "year": 2025},
            {"title": "Another", "year": 2008},
        ]})

    async def pubmed(self, args):
        return json.dumps({"papers": [{"title": "A and B", "doi": "10.1234/up", "pubdate": "2025 Jul"}]})

    async def arxiv(self, args):
        raise asyncio.TimeoutError()

    for name, fn in [("arxiv", arxiv), ("pubmed", pubmed), ("openalex", openalex)]:
        monkeypatch.setattr(ToolExecutor, "_tool_search_" + name, fn)
    route, root = start(client)
    client.post(route + "/messages", json={"text": "/search sample",
        "mode_params": {"years": "10 years", "sources": ["OpenAlex", "PubMed", "arXiv"]}})
    msg = wait(client, route)
    result = next(p["result"] for p in msg["parts"] if p["type"] == "sources")
    assert result["errors"] == {"arXiv": "请求超时"}
    assert len(result["papers"]) == 1
    assert result["papers"][0]["sources"] == ["OpenAlex", "PubMed"]
    files = root / result["folder"]
    assert len(list(files.iterdir())) == 3
    assert r"A \& B" in (files / "references.bib").read_text(encoding="utf8")
    assert "10.1234/up" in (files / "survey.md").read_text(encoding="utf8")
    assert msg["metadata"]["status"] == "completed"


def test_empty_sources_do_not_claim_success(monkeypatch, tmp_path):
    async def fail(*_):
        raise TimeoutError()
    monkeypatch.setattr(ToolExecutor, "_tool_search_arxiv", fail)
    with pytest.raises(ValueError, match="所有文献来源"):
        asyncio.run(ToolExecutor(tmp_path).find_papers({"query": "test", "sources": ["arXiv"]}))


def test_tables_no_key_no_overwrite(client):
    route, root = start(client)
    for filename in ["test.csv", "test-2.csv"]:
        r = client.post(route + "/files/upload", files={"file": ("test.csv", "x,y,label\n1,2,a\n3,NA,b\n")})
        assert r.json()["path"] == filename
    client.post(route + "/messages", json={"text": "/analyze", "attachments": ["test.csv"]})
    msg = wait(client, route)
    assert msg["metadata"]["status"] == "completed"
    paths = {p["name"]: root / p["path"] for p in msg["metadata"]["artifacts"]}
    assert "2 列为数值列" in msg["content"]
    assert "1.41421" in paths["statistics.csv"].read_text(encoding="utf8")
    assert "50.0%" in paths["missing.svg"].read_text(encoding="utf8")
    client.post(route + "/messages", json={"text": "/analyze ../../escape.csv"})
    assert wait(client, route)["metadata"]["status"] == "error"


def test_irregular_columns(tmp_path):
    f = tmp_path / "report.tsv"
    f.write_text("a\tb\n2\n", encoding="utf8")
    with pytest.raises(ValueError, match="不一致"):
        table_analysis.analyze(f)


@pytest.mark.parametrize("allow", [False, True])
def test_decision_and_model(client, monkeypatch, allow):
    calls = []

    async def model(**kwargs):
        calls.append(kwargs["cfg"].model)
        if len(calls) == 1:
            return LLMResponse(tool_calls=[ToolCallItem("id", "run_python", {"code": "print(6 * 7)"})])
        return LLMResponse(text="ok")

    enable_mock(monkeypatch, model)
    route, _ = start(client, model="chosen")
    client.post(route + "/messages", json={"text": "check"})
    pending = wait(client, route, "pending")
    assert pending["preview"] == "print(6 * 7)" and calls == ["chosen"]
    body = {"part_id": pending["id"], "allow": allow}
    assert client.post(route + "/decision", json=body).is_success
    msg = wait(client, route)
    assert calls == ["chosen"] * 2
    part = next(p for p in msg["parts"] if p["type"] == "tool")
    assert part["error"] is not allow
    assert ("42" in part["output"]) is allow
    assert client.post(route + "/decision", json=body).status_code == 409


def test_abort_inflight(client, monkeypatch):
    async def slow(**kwargs):
        await asyncio.sleep(60)
    enable_mock(monkeypatch, slow)
    route, _ = start(client)
    client.post(route + "/messages", json={"text": "wait"})
    assert client.post(route + "/messages", json={"text": "duplicate"}).status_code == 400
    assert client.post(route + "/stop").json()["stopped"]
    assert wait(client, route)["metadata"]["status"] == "stopped"
    assert not event_bus.get_run(route.split("/")[-1])


def test_five_stages(client, monkeypatch):
    prompts = []

    async def model(**kwargs):
        prompts.append(kwargs["messages"])
        return LLMResponse(text=f"evidence-{len(prompts)}")
    enable_mock(monkeypatch, model)
    route, _ = start(client, workspace_mode="auto_discovery")
    client.post(route + "/messages", json={"text": "study"})
    msg = wait(client, route)
    assert msg["content"] == "**复核未给出有效判定或证据**\n\nevidence-5"
    assert msg["metadata"]["status"] == "partial"
    assert "evidence-1" in prompts[-1][-2]["content"]
    assert len([p for p in msg["parts"] if p["type"] == "agent_stage" and p["status"] == "done"]) == 5


def test_recover_snapshot():
    cid = storage.create_conversation()["id"]
    storage.update_conversation(cid, status="running")
    storage.add_message(cid, "assistant", "", parts=[{"id": "1", "status": "pending"}], metadata={"status": "running"})
    storage.init_db()
    msg = storage.list_messages(cid)[0]
    assert msg["metadata"]["status"] == msg["parts"][0]["status"] == "interrupted"


def test_paper_materials(client):
    venue = client.get("/api/paper/venues").json()["venues"][0]["id"]
    route, root = start(client, title="我的论文", workspace_mode="paper")
    doc = Document()
    doc.add_paragraph("Draft material")
    doc.save(root / "draft.docx")
    assert "Draft material" in ToolExecutor(root)._tool_read_file({"path": "draft.docx"})
    client.post(route + "/messages", json={"text": "Study A & B", "mode_params": {"venue_id": venue},
                                            "attachments": ["draft.docx"]})
    assert wait(client, route)["metadata"]["status"] == "needs_api_key"
    assert r"A \& B" in (root / "paper/main.tex").read_text(encoding="utf8")
    assert client.get(route).json()["conversation"]["title"] == "我的论文"


def test_block_untrusted_origin(client):
    assert client.get("/api/config", headers={"Origin": "https://other.example"}).status_code == 403
    assert client.get("/api/config", headers={"Origin": "http://127.0.0.1:5173"}).status_code == 200


def test_revision_is_bounded_and_paper_has_no_commands(client, monkeypatch):
    calls = []

    async def model(**kwargs):
        calls.append(kwargs)
        for tool in kwargs["tools"]:
            assert tool["function"]["name"] not in {"run_python", "run_shell"}
        return LLMResponse(text="VERDICT: REVISE" if len(calls) in (4, 6) else "reviewed")

    enable_mock(monkeypatch, model)
    route, root = start(client, workspace_mode="paper", metadata={"paper_action": "adapt"})
    client.post(route + "/messages", json={"text": "检查修改范围"})
    msg = wait(client, route)
    assert len(calls) == 7
    assert msg["metadata"]["status"] == "completed"
    log = next(root.glob("runs/*/research-log.md")).read_text(encoding="utf8")
    assert "复审" in log and "改排原稿" in log


def test_master_worker_cleanup(client, monkeypatch):
    started = []

    async def model(**kwargs):
        if not kwargs["tools"]:
            return LLMResponse(text=json.dumps({"workers": [{"scope": "one"}, {"scope": "two"}]}))
        if "one" in kwargs["messages"][-1]["content"]:
            await asyncio.sleep(.1)
            raise RuntimeError("Worker failed")
        try:
            started.append(True)
            await asyncio.sleep(30)
        finally:
            started.append(False)

    enable_mock(monkeypatch, model)
    route, _ = start(client, topology="master_worker")
    client.post(route + "/messages", json={"text": "scope"})
    msg = wait(client, route)
    assert msg["metadata"]["status"] == "error"
    assert started == [True, False]
    assert not any(p.get("status") == "running" for p in msg["parts"])


def test_failed_script_is_error(tmp_path):
    output, failed, _ = asyncio.run(ToolExecutor(tmp_path).execute("run_python", {"code": "raise SystemExit(3)"}))
    assert failed and output.startswith("Exit code: 3")


def progress(msg):
    return next(p for p in msg["parts"] if p["type"] == "research_progress")


def scripted(monkeypatch, *answers):
    calls = []
    async def respond(**kwargs):
        item = answers[len(calls)]
        calls.append({**kwargs, "messages": list(kwargs["messages"])})
        if isinstance(item, Exception):
            raise item
        if isinstance(item, ToolCallItem):
            return LLMResponse(tool_calls=[item])
        return LLMResponse(text=item)
    enable_mock(monkeypatch, respond)
    return calls


def test_research_revision_with_real_table(client, monkeypatch):
    calls = scripted(monkeypatch, "准备材料", "比较两个结果",
        ToolCallItem("1", "read_file", {"path": "metrics.csv"}), "发现缺项",
        "需要汇总缺失比例 [E1]\nVERDICT: REVISE",
        ToolCallItem("2", "profile_table", {"path": "metrics.csv"}), "已完成缺失率核算",
        "数值已核对 [E2]\nVERDICT: PASS", "修订后报告")
    route, root = start(client, workspace_mode="auto_discovery")
    (root / "metrics.csv").write_text("a,b\n1,2\n3,NA\n", encoding="utf8")
    client.post(route + "/messages", json={"text": "统计", "mode_params": {"criteria": "说明缺失比例"}})
    msg = wait(client, route)
    p = progress(msg)
    assert p["status"] == msg["metadata"]["status"] == "completed"
    assert p["calls"] == len(calls) == 9 and p["outcome"] == "passed"
    assert [r["verdict"] for r in p["reviews"]] == ["REVISE", "PASS"]
    assert "需要汇总缺失比例" in calls[5]["messages"][-2]["content"]
    assert "说明缺失比例" in calls[7]["messages"][-1]["content"]
    assert "E2" in calls[7]["messages"][-2]["content"]
    folder = root / p["folder"]
    data = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
    assert [e["id"] for e in data["evidence"]] == ["E1", "E2"]
    assert any(f["path"].endswith("statistics.csv") and f["bytes"] for f in data["files"])
    assert "修订后报告" in (folder / "report.md").read_text(encoding="utf8")
    assert "第 2 轮" in (folder / "research-log.md").read_text(encoding="utf8")


@pytest.mark.parametrize("verdict,outcome", [
    ("VERDICT: BLOCKED", "blocked"), ("VERDICT: REVISE", "round_limit"),
    ("VERDICT: PASS\n[E404]", "unverified"), ("VERDICT: PASS", "unverified"),
    ("VERDICT: PASS\nVERDICT: BLOCKED", "unverified")])
def test_partial_loop(client, monkeypatch, verdict, outcome):
    calls = scripted(monkeypatch, "plan", "run", verdict, "report")
    route, _ = start(client, execution_style="loop")
    client.post(route + "/messages", json={"text": "study", "mode_params": {"max_rounds": 1}})
    msg = wait(client, route)
    assert msg["metadata"]["status"] == "partial"
    assert progress(msg)["outcome"] == outcome
    assert len(calls) == 4


def test_loop_resume(client, monkeypatch):
    calls = scripted(monkeypatch, "方案", "执行", "VERDICT: BLOCKED", "缺少数据")
    route, _ = start(client, execution_style="loop")
    client.post(route + "/messages", json={"text": "study", "mode_params": {"pause_after_plan": True}})
    first = wait(client, route)
    p = progress(first)
    assert p["status"] == first["metadata"]["status"] == "paused" and p["phase"] == "work"
    storage.init_db()
    endpoint = route + "/research/resume"
    assert client.post(endpoint, json={"run_id": "stale"}).status_code == 409
    body = {"run_id": p["run_id"], "note": "请保留原始值"}
    assert client.post(endpoint, json=body).is_success
    last = wait(client, route)
    assert progress(last)["calls"] == len(calls) == 4
    assert last["id"] == first["id"] and len(client.get(route).json()["messages"]) == 2
    assert "请保留原始值" in calls[1]["messages"][-1]["content"]
    assert client.post(endpoint, json=body).status_code == 409


def test_loop_mid_stage_pause(client, monkeypatch):
    import threading
    release = threading.Event()
    async def slow(**kwargs):
        while not release.is_set():
            await asyncio.sleep(.01)
        return LLMResponse(text="done")
    enable_mock(monkeypatch, slow)
    route, _ = start(client, execution_style="loop")
    response = client.post(route + "/messages", json={"text": "test"}).json()
    wait(client, route, "running")
    body = {"run_id": response["run_id"]}
    try:
        for action in ("pause", "continue", "pause"):
            assert client.post(route + "/research/" + action, json=body).is_success
    finally:
        release.set()
    assert progress(wait(client, route))["status"] == "paused"


def test_review_tool_policy_and_stale_evidence(client, monkeypatch):
    calls = scripted(monkeypatch, "plan", ToolCallItem("1", "read_file", {"path":"a.txt"}), "done",
        ToolCallItem("2", "write_file", {"path":"should_not_exist.txt","content":"invalid"}),
        "VERDICT: REVISE", "revision", "[E1]\nVERDICT: PASS", "report")
    route, root = start(client, execution_style="loop")
    (root / "a.txt").write_text("evidence", encoding="utf8")
    client.post(route + "/messages", json={"text":"test"})
    msg = wait(client, route)
    assert progress(msg)["outcome"] == "unverified"
    assert not (root / "should_not_exist.txt").exists()
    assert "当前阶段不允许" in calls[4]["messages"][-1]["content"]
    assert {t["function"]["name"] for t in calls[3]["tools"]} <= {"read_file","grep_files","list_files"}


def test_retries_count_towards_total(client, monkeypatch):
    calls = scripted(monkeypatch, runtime.ProviderBusy("429"), "plan")
    route, root = start(client, execution_style="loop")
    for key, val in (("max_rounds", 7), ("max_calls", 0), ("max_calls", True), ("criteria", "x" * 1501)):
        assert client.post(route + "/messages", json={"text":"invalid", "mode_params":{key:val}}).status_code == 400
    assert not client.get(route).json()["messages"]
    client.post(route + "/messages", json={"text": "study", "mode_params": {"max_calls":2}})
    msg = wait(client, route)
    p = progress(msg)
    assert p["outcome"] == "call_limit" and p["calls"] == len(calls) == 2
    assert (root / p["folder"] / "report.md").is_file()


@pytest.mark.parametrize("empty", [False, True])
def test_file_evidence_invalidated(client, monkeypatch, empty):
    route, root = start(client, execution_style="loop")
    target = root / "data.txt"
    target.write_text("" if empty else "x=12", encoding="utf8")
    step = 0
    async def model(**kwargs):
        nonlocal step
        step += 1
        if step == 2:
            return LLMResponse(tool_calls=[ToolCallItem("r", "read_file", {"path":"data.txt"})])
        if step == 3:
            assert ("[E1]" in kwargs["messages"][-1]["content"]) is not empty
        if step == 4:
            return LLMResponse(text="[E1]\nVERDICT: PASS")
        if step == 5:
            target.write_text("replacement", encoding="utf8")
        return LLMResponse(text="result")
    enable_mock(monkeypatch, model)
    client.post(route + "/messages", json={"text":"inspect"})
    msg = wait(client, route)
    assert msg["metadata"]["status"] == "partial"
    assert progress(msg)["outcome"] == ("unverified" if empty else "changed")


def test_loop_provider_error_then_recover_after_restart(client, monkeypatch):
    calls = scripted(monkeypatch, "方案", ValueError("provider error"), "work", "VERDICT: BLOCKED", "report")
    route, _ = start(client, execution_style="loop")
    client.post(route + "/messages", json={"text":"review"})
    first = wait(client, route)
    p = progress(first)
    assert p["status"] == "error" and p["phase"] == "work"
    cid = route.split("/")[-1]
    p["status"] = "running"
    storage.update_message(first["id"], parts=first["parts"], metadata={"status":"running"})
    storage.update_conversation(cid, status="running")
    storage.init_db()
    assert progress(wait(client, route))["status"] == "interrupted"
    assert client.post(route + "/research/resume", json={"run_id":p["run_id"]}).is_success
    msg = wait(client, route)
    assert progress(msg)["calls"] == len(calls) == 5
    assert not any(part.get("error") for part in msg["parts"])
    assert sum(p.get("agent") == "Planner" for p in msg["parts"]) == 1


def test_discovery_respects_sources(client, monkeypatch):
    sources = []
    async def search(self, args):
        sources.append(args["sources"])
        result = {"papers":[{"title":"found"}]}
        self.searches.append(result)
        return result
    monkeypatch.setattr(ToolExecutor, "find_papers", search)
    calls = scripted(monkeypatch,
        ToolCallItem("s", "search_literature", {"query":"study","sources":["OpenAlex"]}),
        "prepare", "plan", "done", "comparison [E1]\nVERDICT: PASS", "report")
    route, _ = start(client, workspace_mode="auto_discovery")
    client.post(route + "/messages", json={"text":"research", "mode_params":{"sources":["arXiv"]}})
    assert progress(wait(client, route))["outcome"] == "passed"
    assert sources == [["arXiv"]]
    assert not {"run_python","write_file","search_openalex","resolve_doi"}.intersection(
        t["function"]["name"] for t in calls[0]["tools"])


def test_streaming_loop_two_models(client, monkeypatch):
    """Exercise our production LLM client against split OpenAI-compatible SSE frames."""
    import httpx
    from types import SimpleNamespace
    from app.agents import llm_client
    requests = []
    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        step = len(requests)
        if step == 2:
            deltas = [
                {"tool_calls":[{"index":0, "id":"read", "function":{"name":"read_file","arguments":'{"path":'}}]},
                {"tool_calls":[{"index":0, "function":{"arguments":'"results.csv"}'}}]},
            ]
        else:
            deltas = [{"content":t} for t in {1:["plan"], 3:["done"], 4:["[E1]\nVER","DICT: PASS"],
                                             5:["final"," answer"]}[step]]
        chunks = [json.dumps({"choices":[{"delta":d}]}) for d in deltas]
        chunks.append(json.dumps({"choices":[{"delta":{}, "finish_reason":"tool_calls" if step == 2 else "stop"}]}))
        return httpx.Response(200, headers={"content-type":"text/event-stream"},
                              content="".join("data: " + c + "\n\n" for c in [*chunks, "[DONE]"]))
    cfg = config.load_config()
    cfg.chat.api_key = "test-only"
    cfg.chat.base_url = "http://127.0.0.1:1"
    config.save_config(cfg)
    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(llm_client, "httpx", SimpleNamespace(
        Timeout=httpx.Timeout, AsyncClient=lambda **kw: httpx.AsyncClient(transport=transport, **kw)))
    route, root = start(client, execution_style="loop", model="investigator")
    (root / "results.csv").write_text("x,y\n1,3\n", encoding="utf8")
    client.post(route + "/messages", json={"text":"validate", "mode_params":{"review_model":"reviewer"}})
    msg = wait(client, route)
    assert [r["model"] for r in requests] == ["investigator"] * 3 + ["reviewer", "investigator"]
    assert all(r["stream"] for r in requests)
    assert requests[2]["messages"][-1]["content"].startswith("[E1]")
    assert msg["content"] == "final answer" and progress(msg)["outcome"] == "passed"
    manifest = json.loads((root / progress(msg)["folder"] / "manifest.json").read_text(encoding="utf8"))
    assert manifest["stages"][2]["model"] == "reviewer"


TREE = "/api/projects/default/exploration"


def test_tree_approval_lifecycle(client, monkeypatch):
    from app.agents import exploration

    async def fake_model_nodes(cfg, messages, **opts):
        return LLMResponse(text=json.dumps([
            {"title": f"branch {i}", "task": f"evaluate scores {i}", "criteria": f"check {i}"}
            for i in range(5)
        ]))

    enable_mock(monkeypatch, fake_model_nodes)
    monkeypatch.setattr(exploration, "complete_chat", fake_model_nodes)

    assert client.get(TREE).json()["revision"] == 0
    # Legacy action="grow" must honestly refuse fake template generation
    grow_resp = client.post(TREE, json={"action": "grow", "revision": 0, "profile": {"topics": ["graph", "graph"], "notes": "evaluate scores"}}).json()
    assert grow_resp["requires_model"] is True and grow_resp["nodes"] == []

    request = {"action": "model", "revision": 0, "profile": {"topics": ["graph", "graph"], "notes": "evaluate scores"}}
    tree = client.post(TREE, json=request).json()
    assert len(tree["nodes"]) == 5 and tree["profile"]["topics"] == ["graph"]
    assert client.post(TREE, json=request).status_code == 409
    node = tree["nodes"][0]
    nid = node["id"]
    route, _ = start(client, workspace_mode="auto_discovery")
    calls = scripted(monkeypatch, "prep", "plan", "work", "VERDICT: BLOCKED", "summary")
    task = {"text": node["task"], "mode_params": {"candidate_id": nid, "candidate_revision": 1}}
    assert client.post(route + "/messages", json=task).status_code == 400
    task["mode_params"]["candidate_approved"] = True
    assert client.post(route + "/messages", json=task).is_success
    assert progress(wait(client, route))["candidate_id"] == nid and len(calls) == 5
    assert client.post(route + "/messages", json=task).status_code == 400
    tree = client.get(TREE).json()
    assert tree["nodes"][0]["run"]["status"] == "partial"
    assert tree["nodes"][0]["run"]["cid"] == route.split("/")[-1]
    assert tree["nodes"][-1]["origin"] == "review" and tree["nodes"][-1]["parent"] == nid
    assert tree["nodes"][-1]["from_run"] and "run" not in tree["nodes"][-1]
    tree = client.post(TREE, json={"action": "model", "revision": 2, "node_id": nid}).json()
    assert len(tree["nodes"]) == 11 and tree["nodes"][-1]["parent"] == nid
    assert client.post(TREE, json={"action": "dismiss", "revision": 3, "node_id": nid}).status_code == 400
    nid = tree["nodes"][-1]["id"]
    for action, rev in (("dismiss", 3), ("restore", 4)):
        tree = client.post(TREE, json={"action": action, "revision": rev, "node_id": nid}).json()
        assert tree["nodes"][-1]["dismissed"] is (action == "dismiss")
    storage.init_db()
    assert client.get(TREE).json()["revision"] == 5
    other = storage.create_project("other")["id"]
    assert client.get("/api/projects/" + other + "/exploration").json()["nodes"] == []


def test_tree_model_suggestions(client, monkeypatch):
    from app.agents import exploration
    seen = []
    async def fixture(cfg, messages, **opts):
        seen.append(json.loads(messages[-1]["content"]))
        return LLMResponse(text=json.dumps([{"title":"metrics","task":"inspect file","criteria":"compare"}]))
    enable_mock(monkeypatch, fixture)
    monkeypatch.setattr(exploration,"complete_chat",fixture)
    route, root = start(client, workspace_mode="auto_discovery")
    (root / "sample.txt").write_text("measurement",encoding="utf8")
    req = {"action":"model","revision":0,"profile":{"topics":["time series"]},
           "cid":route.split("/")[-1],"files":["sample.txt"]}
    other = storage.create_project("other")["id"]
    assert client.post("/api/projects/"+other+"/exploration",json=req).status_code == 400
    assert client.post(TREE,json={**req,"files":["../outside.txt"]}).status_code == 400
    assert not seen
    tree = client.post(TREE,json=req).json()
    assert "measurement" in seen[0]["files"][0]["excerpt"]
    assert len(tree["nodes"]) == 1 and tree["nodes"][0]["origin"] == "model"
    assert not client.get(route).json()["messages"]


@pytest.mark.parametrize("reply,expected", [
    ("CHECK 1: PASS [E1]\nCHECK 2: PASS [E1]\nVERDICT: PASS","passed"),
    ("CHECK 1: PASS [E1]\nVERDICT: PASS","unverified"),
    ("CHECK 1: PASS [E1]\nCHECK 2: PASS\nVERDICT: PASS","unverified"),
    ("CHECK 1: PASS [E1]\nCHECK 2: BLOCKED\nVERDICT: PASS","unverified"),
])
def test_loop_checklist(client,monkeypatch,reply,expected):
    calls = scripted(monkeypatch, "plan", ToolCallItem("f","read_file",{"path":"data.txt"}), "done", reply,"report")
    route,root = start(client, execution_style="loop")
    (root / "data.txt").write_text("a=2",encoding="utf8")
    task = {"text":"review", "mode_params":{"checklist":["核对变量","核对数值"]}}
    assert client.post(route+"/messages",json=task).status_code == 400
    assert not calls
    task["mode_params"]["checklist_confirmed"] = True
    assert client.post(route+"/messages",json=task).is_success
    p = progress(wait(client,route))
    assert p["outcome"] == expected
    assert len(p["reviews"][0]["checks"])==2
    assert "核对数值" in calls[3]["messages"][-1]["content"]


@pytest.mark.parametrize("enabled", [True,False])
def test_next_branch_opt_out_and_duplicate_delivery(client, monkeypatch, enabled):
    from app.agents import exploration

    async def fake_nodes(cfg, messages, **opts):
        return LLMResponse(text=json.dumps([
            {"title": f"weather {i}", "task": f"study weather {i}", "criteria": f"verify {i}"}
            for i in range(5)
        ]))

    enable_mock(monkeypatch, fake_nodes)
    monkeypatch.setattr(exploration, "complete_chat", fake_nodes)
    tree = client.post(TREE, json={"action":"model","revision":0,
        "profile":{"topics":["weather"],"auto_followup":enabled}}).json()
    p = {"run_id":"one", "candidate_id":tree["nodes"][0]["id"], "reviews":[{"note":"NEXT: try another sample"}],
         "activity":"复核通过", "status":"completed"}
    for _ in range(2):
        exploration.propose_followup("default", p)
    new = client.get(TREE).json()
    assert len(new["nodes"]) == (6 if enabled else 5)
    if enabled:
        assert "try another sample" in new["nodes"][-1]["task"]
        assert new["nodes"][-1]["parent"] == p["candidate_id"]
        assert not new["nodes"][-1].get("run")


WATCH = "/api/projects/default/watch"
GRAPH = [
    {"id":"A","name":"first","scope":"check inputs"},
    {"id":"B","name":"second","scope":"independent check"},
    {"id":"C","name":"third","scope":"cross-check","depends_on":["A","B"]},
]


@pytest.mark.parametrize("graph",[
    [{"id":"A","scope":"x","depends_on":["A"]}],
    [{"id":"A","scope":"x","depends_on":["B"]},{"id":"B","scope":"y","depends_on":["A"]}],
    [{"id":"A","scope":"x","depends_on":["missing"]}],
    [{"id":"A","scope":"x"},{"id":"a","scope":"y"}],
    [{"id":"../bad","scope":"x"}],
])
def test_validate_graph(client,graph):
    route,_=start(client,topology="master_worker")
    assert client.post(route+"/messages",json={"text":"task","mode_params":{"task_graph":graph}}).status_code==400
    assert not client.get(route).json()["messages"]


def test_parallel_dag(client,monkeypatch):
    running=peak=0
    finished=[]
    async def model(**kw):
        nonlocal running,peak
        msg=kw["messages"][-1]["content"]
        if kw["messages"][-1]["role"]=="tool":
            return LLMResponse(text="crosschecked [E1]")
        if "仅执行此子任务" in msg:
            if "你是 third" in msg:
                assert len(finished)==2 and "response-first" in msg and "response-second" in msg
                return LLMResponse(tool_calls=[ToolCallItem("r","read_file",{"path":"data.txt"})])
            role="first" if "你是 first" in msg else "second"
            running+=1
            peak=max(peak,running)
            await asyncio.sleep(.15)
            running-=1
            finished.append(role)
            return LLMResponse(text="response-"+role)
        if "VERDICT:" in msg:
            return LLMResponse(text="[E1]\nVERDICT: PASS")
        return LLMResponse(text="report")
    enable_mock(monkeypatch,model)
    route,root=start(client,topology="master_worker")
    (root/"data.txt").write_text("x=42")
    client.post(route+"/messages",json={"text":"check","mode_params":{"task_graph":GRAPH,"parallelism":2}})
    msg=wait(client,route)
    assert peak==2 and progress(msg)["outcome"]=="passed"
    tasks=[p for p in msg["parts"] if p["type"]=="parallel_task"]
    assert all(t["status"]=="done" for t in tasks) and len(tasks)==3
    assert tasks[2]["started"]>=tasks[0]["started"]+.1
    assert len(json.loads((root/progress(msg)["folder"]/"manifest.json").read_bytes())["tasks"])==3


def test_dag_skip_and_isolate(client,monkeypatch):
    async def model(**kw):
        last=kw["messages"][-1]
        if last["role"]=="tool":
            return LLMResponse(text="created")
        if "你是 first" in last["content"]:
            raise RuntimeError("missing evidence")
        if "你是 second" in last["content"]:
            return LLMResponse(tool_calls=[ToolCallItem("w","write_file",{"path":"out.txt","content":"ok"})])
        return LLMResponse(text="VERDICT: PASS" if "VERDICT:" in last["content"] else "report")
    enable_mock(monkeypatch,model)
    route,root=start(client,topology="master_worker")
    client.post(route+"/messages",json={"text":"test","mode_params":{"task_graph":GRAPH,"fail_fast":False}})
    msg=wait(client,route)
    tasks=[p for p in msg["parts"] if p["type"]=="parallel_task"]
    assert [t["status"] for t in tasks]==["failed","done","skipped"]
    assert progress(msg)["outcome"]=="dependencies"
    assert (root/tasks[1]["folder"]/"out.txt").read_text()=="ok" and not (root/"out.txt").exists()


def test_watch_quota_persistence_and_dedupe(client, monkeypatch):
    from app.agents import exploration

    async def fake_watch_model(cfg, messages, **opts):
        return LLMResponse(text=json.dumps([
            {"title": f"rain study {i}", "task": f"check rain {i}", "criteria": "cite data"}
            for i in range(5)
        ]))

    enable_mock(monkeypatch, fake_watch_model)
    monkeypatch.setattr(exploration, "complete_chat", fake_watch_model)
    client.post(TREE, json={"revision": 0, "action": "save", "profile": {"topics": ["rainfall"]}})
    # Offline local mode must add 0 fake template suggestions
    assert client.post(WATCH, json={"enabled": True, "daily": 4, "minutes": 15, "mode": "local"}).is_success
    assert client.post(WATCH + "/refresh").json()["history"][0]["added"] == 0
    # Model mode respects daily quota, persistence, and dedupe
    cfg = {"enabled": True, "daily": 3, "minutes": 15, "mode": "model"}
    assert client.post(WATCH, json=cfg).is_success
    assert client.post(WATCH + "/refresh").json()["history"][0]["added"] == 3
    storage.init_db()
    assert client.post(WATCH + "/refresh").json()["history"][0]["added"] == 2
    assert client.post(WATCH + "/refresh").status_code == 409
    assert len(client.get(TREE).json()["nodes"]) == 5
    assert client.post(WATCH, json={"enabled": False}).json()["next_at"] == 0
    assert client.post(WATCH + "/refresh").status_code == 409


def test_watch_due_tick_and_overlap(client, monkeypatch):
    from app.agents import background, exploration

    async def fake_watch_model(cfg, messages, **opts):
        return LLMResponse(text=json.dumps([
            {"title": f"water study {i}", "task": f"check water {i}", "criteria": "cite data"}
            for i in range(3)
        ]))

    enable_mock(monkeypatch, fake_watch_model)
    monkeypatch.setattr(exploration, "complete_chat", fake_watch_model)
    client.post(TREE, json={"revision": 0, "action": "save", "profile": {"topics": ["water"]}})
    client.post(WATCH, json={"enabled": True, "mode": "model"})
    with storage.get_conn() as db:
        db.execute("UPDATE exploration_schedules SET next_at=1")
    asyncio.run(background.tick())
    assert len(client.get(TREE).json()["nodes"]) == 3
    _, lease = background.claim("default", True, time.time())
    assert lease and client.post(WATCH + "/refresh").status_code == 409
    client.post(WATCH, json={"enabled": False})
    assert not background.append("default", lease, background.Schedule(), [{"title": "late"}], 2)[0]


def test_watch_source_and_autostart(client,monkeypatch):
    from app.agents import background
    seen=[]
    async def search(executor,params):
        seen.append(params)
        return {"counts":{"OpenAlex":1},"papers":[{"title":"Synthetic results","doi":"10.0000/test"}]}
    monkeypatch.setattr(background.literature,"search",search)
    calls=scripted(monkeypatch,"prep","plan","work","VERDICT: BLOCKED","report")
    cfg={"enabled":True,"mode":"literature","sources":["OpenAlex"],"query":"test words","autostart":True}
    assert client.post(WATCH,json=cfg).is_success
    entry=client.post(WATCH+"/refresh").json()["history"][0]
    assert entry["added"]==1 and entry["cid"]
    msg=wait(client,"/api/conversations/"+entry["cid"])
    assert progress(msg)["unattended"] and len(calls)==5
    for call in calls:
        assert {t["function"]["name"] for t in call["tools"]} <= {"search_openalex","search_literature"}
    assert client.post(WATCH+"/refresh").json()["history"][0]["added"]==0
    assert seen[0]["sources"]==["OpenAlex"] and seen[0]["query"]=="test words"


def test_watch_circuit_breaker(client,monkeypatch):
    from app.agents import background
    async def broken(*_):
        raise RuntimeError("do not log sensitive upstream response")
    monkeypatch.setattr(background,"suggest",broken)
    client.post(WATCH,json={"enabled":True,"mode":"literature","query":"metrics"})
    for _ in range(3):
        data=client.post(WATCH+"/refresh").json()
    assert not data["config"]["enabled"] and data["failures"]==3
    assert "sensitive" not in str(data)


def test_missing_rate_denominators(tmp_path):
    p=tmp_path/"test.csv"
    p.write_text("sample,signal\ns1,2\ns2,4\ns3,NA\ns4,6\ns5,8\n",encoding="utf-8")
    text,files=table_analysis.analyze(p)
    assert "10.0%" in text and "1/5（20.00%）" in text and "均值 5" in text
    assert "20.00%" in files["statistics.csv"] and "列缺失率" in files["profile.md"]


def test_bad_plan_repaired_once(client,monkeypatch):
    calls=scripted(monkeypatch,'{"workers":[{"id":"A","scope":"X","depends_on":["A"]}]}',
        '{"workers":[{"id":"A","scope":"inspect"}]}',"done","VERDICT: BLOCKED","report")
    route,_=start(client,topology="master_worker")
    client.post(route+"/messages",json={"text":"plan"})
    msg=wait(client,route)
    p=progress(msg)
    assert p["calls"]==len(calls)==5 and "环路" in p["plan_error"]
    assert "未通过校验" in calls[1]["messages"][-2]["content"]
    assert [x["task_id"] for x in msg["parts"] if x["type"]=="parallel_task"]==["A"]


def test_parallel_resume_skips_completed(client,monkeypatch):
    attempts=[]
    async def model(**kw):
        s=kw["messages"][-1]["content"]
        if "你是 first" in s:
            attempts.append("first")
            return LLMResponse(text="A complete")
        if "你是 second" in s:
            attempts.append("second")
            if attempts.count("second")==1:
                raise RuntimeError("test retry later")
            return LLMResponse(text="B complete")
        if "你是 third" in s:
            attempts.append("third")
            assert "A complete" in s and "B complete" in s
        return LLMResponse(text="VERDICT: BLOCKED" if "VERDICT:" in s else "OK")
    enable_mock(monkeypatch,model)
    route,_=start(client,topology="master_worker")
    client.post(route+"/messages",json={"text":"plan","mode_params":{"task_graph":GRAPH,"parallelism":1}})
    msg=wait(client,route)
    assert progress(msg)["status"]=="error" and attempts==["first","second"]
    assert client.post(route+"/research/resume",json={"run_id":progress(msg)["run_id"]}).is_success
    msg=wait(client,route)
    assert progress(msg)["status"]=="partial" and attempts==["first","second","second","third"]


def test_watch_stop_does_not_cancel_followup(client,monkeypatch):
    from app.agents import background
    async def suggest(project_id,cfg):
        return [{"title":"title","task":"work","criteria":"test"}],0
    monkeypatch.setattr(background,"suggest",suggest)
    scripted(monkeypatch,"prepare","plan","work","VERDICT: BLOCKED","done")
    cfg={"enabled":True,"mode":"literature","query":"public","autostart":True}
    client.post(WATCH,json=cfg).raise_for_status()
    cid=client.post(WATCH+"/refresh").json()["history"][0]["cid"]
    route="/api/conversations/"+cid
    wait(client,route)
    assert client.get(WATCH).json()["history"][0]["status"]=="partial"
    async def slow(**kwargs):
        await asyncio.sleep(30)
    enable_mock(monkeypatch,slow)
    client.post(route+"/messages",json={"text":"next question"}).raise_for_status()
    wait(client,route,"running")
    client.post(WATCH,json={"enabled":False}).raise_for_status()
    assert client.get(route).json()["conversation"]["running"]
    client.post(route+"/stop")
    assert wait(client,route)["metadata"]["status"]=="stopped"


def test_watch_disable_cancels_inflight_refresh(client,monkeypatch):
    from app.agents import background
    async def slow(project_id,cfg):
        await asyncio.sleep(20)
    monkeypatch.setattr(background,"suggest",slow)
    cfg=background.Schedule(enabled=True, mode="literature",query="sample")
    background.configure("default",cfg)
    async def scenario():
        task=asyncio.create_task(background.refresh("default",manual=True))
        await asyncio.sleep(.02)
        assert background.read("default")["busy"]
        background.configure("default",background.Schedule())
        stopped=await asyncio.wait_for(task,1)
        assert not stopped["busy"] and not stopped["config"]["enabled"]
        assert not background._pending
    asyncio.run(scenario())


def test_stopping_background_research(client,monkeypatch):
    from app.agents import background
    async def suggest(project_id,cfg):
        return [{"title":"title","task":"work","criteria":"test"}],0
    monkeypatch.setattr(background,"suggest",suggest)
    async def slow(**kwargs):
        await asyncio.sleep(40)
    enable_mock(monkeypatch,slow)
    client.post(WATCH,json={"enabled":True,"mode":"literature","query":"topic","autostart":True})
    cid=client.post(WATCH+"/refresh").json()["active_cid"]
    route="/api/conversations/"+cid
    wait(client,route,"running")
    client.post(WATCH,json={"enabled":False}).raise_for_status()
    assert wait(client,route)["metadata"]["status"]=="stopped"
    assert client.get(WATCH).json()["history"][0]["status"]=="stopped"


def test_model_http_error_redaction():
    from app.agents.llm_client import _check_status, ProviderBusy
    with pytest.raises(ProviderBusy) as error:
        _check_status(429,"too many requests for synthetic-example","synthetic-example")
    assert "synthetic-example" not in str(error.value)
    assert "429" in str(error.value)


def test_crossref_fields_and_long_evidence():
    from app.agents import discovery,literature
    from app.sse.bus import ActiveRunState
    fields=literature.crossref_fields({"volume":"8","issue":"7","page":"2-8","type":"journal-article",
                                        "abstract":"<jats:p>example</jats:p>"})
    assert fields["abstract_available"] and fields["abstract"]=="example"
    papers=[literature.normalize({"title":f"Record {n}", "doi":f"10.1000/{n}",
               "is_referenced_by_count":2,**fields},"Crossref") for n in range(1,7)]
    for i,paper in enumerate(papers,1):
        paper["number"]=i
    result={"papers":papers,"query":"example","retrieved":"now"}
    state=ActiveRunState(run_id="test",conversation_id="test",assistant_message_id="m")
    state.progress={"phase":"review","round":1,"criteria":"verify"}
    from types import SimpleNamespace
    executor=SimpleNamespace(searches=[result],created_artifacts=[])
    observed=discovery.evidence(state,"search_literature",json.dumps(result),False,executor,{})
    state.parts=[dict(observed,status="done",type="tool",name="search_literature",output=json.dumps(result))]
    context,_=discovery.stage_input(state,executor,[])
    assert "序号6 | Record 6" in context and "卷8 期7 页2-8" in context
    assert "被引2" in context and "序号仅指检索位置" in context


def test_model_sees_separate_rank(monkeypatch,tmp_path):
    async def fake(self,args):
        return {"papers":[{"number":1,"issue":"9","title":"example"}]}
    monkeypatch.setattr(ToolExecutor,"find_papers",fake)
    output,failed,_=asyncio.run(ToolExecutor(tmp_path).execute("search_literature",{"query":"example"}))
    assert not failed
    item=json.loads(output)["papers"][0]
    assert "number" not in item and item["search_rank"]==1 and item["issue"]=="9"


def test_empty_model_frame_retries_without_replaying_tool(client,monkeypatch):
    calls=scripted(monkeypatch,"plan",ToolCallItem("file","read_file",{"path":"data.txt"}),
                   "", "done", "已验证 [E1]\nVERDICT: PASS", "report")
    route,root=start(client,execution_style="loop")
    (root/"data.txt").write_text("count=4",encoding="utf-8")
    client.post(route+"/messages",json={"text":"test"})
    msg=wait(client,route)
    p=progress(msg)
    assert p["outcome"]=="passed" and p["calls"]==len(calls)==6
    assert len([t for t in msg["parts"] if t.get("evidence_id")])==1
    assert "[E1]" in calls[3]["messages"][-2]["content"]


def test_repeated_empty_model_response_is_bounded(client,monkeypatch):
    calls=scripted(monkeypatch,"","")
    route,_=start(client,execution_style="loop")
    client.post(route+"/messages",json={"text":"test"})
    msg=wait(client,route)
    assert msg["metadata"]["status"]=="error" and len(calls)==2


@pytest.mark.parametrize("stream", [True, False])
def test_provider_error_in_success_response(monkeypatch, stream):
    import httpx
    from app.agents import llm_client
    original = httpx.AsyncClient
    cfg = config.ChatModelConfig(api_key="secret-test-value", base_url="http://test.local")
    def respond(request):
        data = {"error": {"code": 429, "message": cfg.api_key}}
        if stream:
            return httpx.Response(200, headers={"content-type":"text/event-stream"},
                                  content="data: " + json.dumps(data) + "\n\ndata: [DONE]\n\n")
        return httpx.Response(200, json=data)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    with pytest.raises(llm_client.ProviderBusy) as error:
        asyncio.run(llm_client.complete_chat(cfg, []))
    assert cfg.api_key not in str(error.value)


def test_connection_requires_real_reply(monkeypatch):
    import httpx
    from app.agents import llm_client
    original = httpx.AsyncClient
    cfg = config.ChatModelConfig(api_key="test-only", base_url="http://test.local")
    frames = iter([{"choices":[]}, {"choices":[{"message":{"content":"ready"}}]}])
    def respond(request):
        return httpx.Response(200, headers={"content-type":"text/event-stream"},
                              content="data: " + json.dumps(next(frames)) + "\n\ndata: [DONE]\n\n")
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    with pytest.raises(ValueError, match="未返回有效文本"):
        asyncio.run(llm_client.test_connection(cfg))
    assert asyncio.run(llm_client.test_connection(cfg))["reply"] == "ready"


def test_watch_reuses_evidence_after_interrupted_prepare(client, monkeypatch):
    async def execute(self, name, args):
        data = {"papers":[{"title":"test title", "doi":"10.0000/test"}]}
        if name == "search_literature":
            self.searches.append(data)
        return json.dumps(data), False, []
    monkeypatch.setattr(ToolExecutor, "execute", execute)
    calls = scripted(monkeypatch, ToolCallItem("d","resolve_doi",{"doi":"10.0000/test"}),
                     ToolCallItem("s","search_literature",{"query":"test title"}), ValueError("interrupted"),
                     "prepared", "plan", "work", "[E1] [E2]\nVERDICT: PASS", "done")
    route, _ = start(client, workspace_mode="auto_discovery")
    client.post(route+"/messages", json={"text":"audit","mode_params":{"unattended":True,"sources":["Crossref"]}})
    p = progress(wait(client,route))
    assert p["status"] == "error" and p["phase"] == "prepare"
    client.post(route+"/research/resume", json={"run_id":p["run_id"]}).raise_for_status()
    msg = wait(client,route)
    assert progress(msg)["outcome"] == "passed"
    assert not calls[2]["tools"] and not calls[3]["tools"] and calls[5]["tools"]
    assert all(ref in str(calls[3]["messages"]) for ref in ("[E1]", "[E2]"))
    cwd = client.get(route).json()["conversation"]["cwd"]
    assert all(cwd not in call["messages"][0]["content"] for call in calls)
    assert len([t for t in msg["parts"] if t.get("evidence_id")]) == 2


def test_retry_after_header_and_event(monkeypatch):
    from app.agents.llm_client import ProviderBusy, _check_status, _openai_choice
    from email.utils import formatdate
    with pytest.raises(ProviderBusy) as err:
        _check_status(429, "", retry_after="12.7")
    assert err.value.retry_after == 13
    with pytest.raises(ProviderBusy) as err:
        _openai_choice({"error":{"code":"rate_limit_exceeded", "retry_after":30}})
    assert err.value.retry_after == 30
    assert ProviderBusy("busy", "unknown").retry_after == 0
    monkeypatch.setattr(time, "time", lambda: 10000)
    assert ProviderBusy("busy", formatdate(10035, usegmt=True)).retry_after == 35


def test_long_cooldown_does_not_burn_budget(client, monkeypatch):
    calls = scripted(monkeypatch, runtime.ProviderBusy("busy", "3600"))
    route,_ = start(client,execution_style="loop")
    client.post(route+"/messages",json={"text":"study"})
    msg = wait(client,route)
    assert progress(msg)["status"] == "error" and len(calls) == 1
    assert "已保留进度" in msg["content"]


def test_watch_reserves_review_and_delivery(client, monkeypatch):
    calls = scripted(monkeypatch, "prepare", "plan", "missing", "VERDICT: BLOCKED", "report")
    route,_ = start(client,workspace_mode="auto_discovery")
    client.post(route+"/messages", json={"text":"audit", "mode_params":{"unattended":True, "max_calls":5}})
    msg = wait(client,route)
    assert progress(msg)["outcome"] == "blocked" and len(calls) == 5
    assert not calls[2]["tools"] and "为复核" in calls[2]["messages"][-1]["content"]


def test_watch_restart_revision_delivery_and_dedup(client, monkeypatch):
    """Recover a scheduled task after a provider outage, then recheck on fresh evidence."""
    from app.agents import background
    paper = {"title":"Synthetic record", "doi":"10.0000/fixture", "issue":"2", "volume":"9"}
    async def index(executor, params):
        assert params["sources"] == ["Crossref"]
        return {"counts":{"Crossref":1}, "papers":[paper]}
    monkeypatch.setattr(background.literature,"search",index)
    original = ToolExecutor.execute
    async def execute(self, name, args):
        if name == "resolve_doi":
            assert args["doi"] == paper["doi"]
            return json.dumps(paper), False, []
        return await original(self, name, args)
    monkeypatch.setattr(ToolExecutor, "execute", execute)
    calls = scripted(monkeypatch, ToolCallItem("one", "resolve_doi", {"doi":paper["doi"]}),
                     "已有题录 [E1]", runtime.ProviderBusy("busy", "300",code="429"),
                     "核对卷期", "题录 [E1]", "补核期数\nVERDICT: REVISE",
                     ToolCallItem("two", "resolve_doi", {"doi":paper["doi"]}),
                     "核对第 9 卷第 2 期 [E2]", "同源复查 [E2]\nVERDICT: PASS", "第 9 卷第 2 期 [E2]")
    cfg = {"enabled":True,"mode":"literature","query":paper["doi"],"sources":["Crossref"],
           "autostart":True,"calls":14,"daily":2,"recover":True}
    client.post(WATCH,json=cfg).raise_for_status()
    entry = client.post(WATCH+"/refresh").json()["history"][0]
    route = "/api/conversations/" + entry["cid"]
    interrupted = progress(wait(client,route))
    assert interrupted["phase"] == "plan" and interrupted["status"] == "error"
    assert client.get(WATCH).json()["history"][0]["status"] == "error"
    storage.init_db()
    deadline = client.get(WATCH).json()["resume_at"]
    assert deadline>time.time()+230 and client.post(WATCH+"/refresh").status_code==409
    from types import SimpleNamespace
    from app.agents import pacing
    monkeypatch.setattr(pacing,"time",SimpleNamespace(time=lambda: deadline+301))
    client.portal.call(background.resume_if_due,"default",deadline-1)
    assert len(calls)==3
    client.portal.call(background.resume_if_due,"default",deadline+1)
    client.portal.call(background.resume_if_due,"default",deadline+2)
    msg = wait(client,route)
    p = progress(msg)
    assert p["status"] == "completed" and p["calls"] == len(calls) == 10
    assert [review["verdict"] for review in p["reviews"]] == ["REVISE", "PASS"]
    assert [t["evidence_id"] for t in msg["parts"] if t.get("evidence_id")] == ["E1","E2"]
    root = Path(client.get(route).json()["conversation"]["cwd"]) / p["folder"]
    assert all((root / name).stat().st_size > 0 for name in ("manifest.json","report.md","research-log.md"))
    history = client.post(WATCH+"/refresh").json()["history"]
    assert history[1]["status"] == "completed" and history[0]["added"] == 0 and not history[0]["cid"]
    assert history[1]["resumed_at"] == deadline+1
    assert not client.post(WATCH,json={"enabled":False}).json()["config"]["enabled"]


def test_provider_gate_spacing_and_recheck(monkeypatch):
    from app.agents import pacing
    from types import SimpleNamespace
    now = [1000.0]
    gate = pacing.Gate()
    pauses=[]
    async def advance(seconds):
        pauses.append(seconds)
        now[0]+=seconds
        if len(pauses)==1:
            gate.defer(10, limited=True)
    monkeypatch.setattr(pacing,"time",SimpleNamespace(time=lambda: now[0]))
    monkeypatch.setattr(pacing,"asyncio",SimpleNamespace(sleep=advance))
    asyncio.run(gate.wait(spacing=65))
    asyncio.run(gate.wait(spacing=65))
    asyncio.run(gate.wait())
    assert pauses==[65,10,2]


def test_throttle_categories_and_no_retry_for_quota():
    from app.agents.llm_client import _check_status, _openai_choice, ProviderBusy
    with pytest.raises(ProviderBusy) as err:
        _check_status(429,'{"error":{"message":"limit per minute: private-content","retry_after":66}}')
    assert (err.value.category,err.value.retry_after,err.value.code)==("minute",66,"429")
    assert "private-content" not in str(err.value)
    with pytest.raises(ValueError) as err:
        _check_status(429,'{"error":{"type":"insufficient_quota"}}')
    assert not isinstance(err.value,ProviderBusy)
    with pytest.raises(ProviderBusy) as err:
        _openai_choice({"error":{"code":429,"message":"daily limit reached"}})
    assert err.value.category=="daily"


def test_watch_throttled_source_no_model(client,monkeypatch):
    from app.agents import background
    async def throttle(*args):
        return {"counts":{},"errors":{"Crossref":"HTTP 429"}}
    monkeypatch.setattr(background.literature,"search",throttle)
    calls=scripted(monkeypatch)
    cfg={"enabled":True,"mode":"literature","sources":["Crossref"],"query":"test","autostart":True}
    client.post(WATCH,json=cfg).raise_for_status()
    entry=client.post(WATCH+"/refresh").json()["history"][0]
    assert "文献数据库限流" in entry["error"] and not calls


def test_daily_limit_stops_and_does_not_auto_resume(client,monkeypatch):
    calls=scripted(monkeypatch,runtime.ProviderBusy("429",code="429",category="daily"))
    route,_=start(client,execution_style="loop")
    client.post(route+"/messages",json={"text":"study"})
    p=progress(wait(client,route))
    assert p["status"]=="error" and not p["retryable"] and len(calls)==1


def test_resume_of_older_cooldown_only_sends_one_probe(client,monkeypatch):
    from app.agents import pacing
    from types import SimpleNamespace
    calls=scripted(monkeypatch,runtime.ProviderBusy("429","300",code="429"),
                   runtime.ProviderBusy("429","60",code="429"))
    route,_=start(client,execution_style="loop")
    client.post(route+"/messages",json={"text":"study"})
    msg=wait(client,route)
    p=progress(msg)
    p.pop("retryable",None)
    storage.update_message(msg["id"],parts=msg["parts"])
    monkeypatch.setattr(pacing,"time",SimpleNamespace(time=lambda:p["retry_at"]+310))
    client.post(route+"/research/resume",json={"run_id":p["run_id"]}).raise_for_status()
    result=progress(wait(client,route))
    assert result["status"]=="error" and result["calls"]==len(calls)==2
    assert result["backoffs"][-1]["attempt"]==1


def test_model_cannot_see_doi_and_does_not_decide_its_own_verdict():
    from app.agents.doi_review import compare,prompt_for
    a={"doi":"10.0000/same","title":"Sample","authors":["Example"],"year":2024,"venue":"Examples","issue":"3"}
    b={**a,"doi":"10.0000/another"}
    assert "10.0000" not in prompt_for(a,[a,b])
    assert compare(a,a)[0]
    for r in (b,{**a,"authors":[]},{**a,"year":2023},{**a,"issue":"4"}):
        assert not compare(a,r)[0]


def test_bibtex_uses_issue_not_result_number():
    from app.agents import literature
    record=literature.normalize({"title":"Example","venue":"Journal","type":"journal-article",
                   "volume":"10","issue":"4","pages":"9-20"},"Crossref")
    value=literature.bibliography([dict(record,number=3)])
    assert "@article{ref3" in value and "number = {4}" in value and "pages = {9-20}" in value


def test_publisher_updates_and_retractions():
    from app.agents import literature,doi_review
    row=literature.crossref_fields({"updated-by":[{"DOI":"10.0000/Note","type":"Correction"}],
                                    "update-to":[{"DOI":"10.0000/Test","type":"correction"}]})
    assert row["updated_by"]==[{"doi":"10.0000/note","type":"correction"}]
    assert row["update_to"]==[{"doi":"10.0000/test","type":"correction"}]
    for kind in ("retraction","withdrawal","expression_of_concern","partial-retraction"):
        assert doi_review.requires_review({"notices":[{"type":kind,"confirmed":True}]})
    assert doi_review.requires_review({"retracted":True})
    assert doi_review.requires_review({"notices":[{"type":"correction","confirmed":False}]})
    assert not doi_review.requires_review({"notices":[{"type":"correction","confirmed":True}]})
    a=literature.normalize({"doi":"10.0000/test","title":"A"},"Crossref")
    b=literature.normalize({"doi":"10.0000/test","title":"A","retracted":True},"OpenAlex")
    assert literature.merge_papers([a,b])[0]["retracted"]


def test_local_match_rejects_arbitrary_turn(client):
    route,_=start(client,workspace_mode="auto_discovery")
    res=client.post(route+"/messages",json={"text":"audit","mode_params":{
        "audit_doi":"10.0000/fixture","sources":["Crossref"],"unattended":True}})
    assert res.status_code==400


@pytest.mark.parametrize("pick,extra,expected", [(0,False,"blocked"),(1,False,"blocked"),(2,False,"passed"),
                                                (2,True,"blocked")])
def test_local_watch_match_closed_loop_without_cloud_key(client,monkeypatch,pick,extra,expected):
    from app.agents import background,doi_review,literature
    monkeypatch.setattr(doi_review,"available",lambda:True)
    target = literature.normalize({"title":"Example","year":2025,"doi":"10.0000/right","authors":["Example"],"venue":"Test"},"Crossref")
    other={**target,"doi":"10.0000/wrong"}
    async def fetch(executor,params):
        rows=[target] if params["query"]==target["doi"] else [other,target]
        if params["sources"]==["OpenAlex"]:
            rows=[{**target,"sources":["OpenAlex"],"year":2024}]
        return {"query":params["query"],"papers":[dict(row,number=i+1) for i,row in enumerate(rows)],
                "counts":{"Crossref":len(rows)},"errors":{},"retrieved":"now"}
    async def choose(original,candidates):
        assert len(candidates)==2 and original["title"]=="Example"
        return pick
    monkeypatch.setattr(literature,"search",fetch)
    monkeypatch.setattr(doi_review,"choose",choose)
    cfg={"enabled":True,"mode":"literature","sources":["Crossref"],"query":target["doi"],
         "autostart":True,"compact_doi":True}
    if extra:
        cfg["sources"].append("OpenAlex")
    assert client.post(WATCH,json={**cfg,"sources":["OpenAlex"]}).status_code>=400
    client.post(WATCH,json=cfg).raise_for_status()
    entry=client.post(WATCH+"/refresh").json()["history"][0]
    route="/api/conversations/"+entry["cid"]
    p=progress(wait(client,route))
    assert p["outcome"]==expected and p["calls"]==1 and len(p["field_checks"])==8
    assert p["transport"]=="cpu" and p["model"]==doi_review.NAME
    if extra:
        assert p["index_check"]["fields"][3]["status"]=="冲突"
    assert client.post(WATCH+"/refresh").json()["history"][0]["added"]==0
