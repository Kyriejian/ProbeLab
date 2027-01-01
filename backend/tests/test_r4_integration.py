"""Offline Round 4 contracts across the SSE, agent, library and manuscript boundaries."""
import asyncio
import io
import json
import re

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app import storage
from app.agents import harness, runtime
from app.agents.llm_client import LLMResponse, ToolCallItem
from app.agents.tools import ToolExecutor
from app.main import app
from app.sse.bus import EventBus
from test_r4_core_loop import _make_cjk_pdf


@pytest.fixture
def project():
    return storage.create_project("材料表征")


@pytest.fixture
def executor(project):
    return ToolExecutor(project["cwd"], project_id=project["id"])


@pytest.mark.parametrize("kind", ["text", "reasoning"])
def test_deferred_sse_delivery(kind):
    async def replay():
        bus = EventBus()
        state = bus.start_run("c", "run", "message")
        stream = bus.subscribe("c")
        await anext(stream)  # consume only the initial snapshot
        bus.emit_part_delta("c", "part", kind, "A")
        bus.upsert_part("c", {"id": "part", "type": kind, "text": "A"})
        bus.emit_part_delta("c", "part", kind, "B")
        text = ""
        for _ in range(3):
            frame = json.loads((await anext(stream)).removeprefix("data: "))
            text = frame["part"]["text"] if frame["t"] == "part" else text + frame["delta"]
        await stream.aclose()
        assert text == state.parts[0]["text"] == "AB"

    asyncio.run(replay())


def test_long_pages_preserve_metadata_before_truncation(project, executor):
    pid = project["id"]
    paper = storage.upsert_project_paper(pid, {"title": "多页光谱", "year": 2024})
    storage.replace_paper_chunks(pid, paper["id"], [
        {"page_number": i, "chunk_index": i, "text": f"第{i}页" + "光谱" * 460}
        for i in range(1, 16)
    ])
    args = {"paper_id": paper["id"], "pages": "1-15"}
    assert len(executor._tool_get_library_paper_pages(args)) > 20000
    out, failed, _ = asyncio.run(executor.execute("get_library_paper_pages", args))
    assert not failed and "[truncated" in out
    assert [c["page_number"] for c in executor.last_citations] == list(range(1, 16))
    assert executor.last_summary == "读取 15 页原文"
    asyncio.run(executor.execute("unknown_tool", {}))
    assert not executor.last_citations and not executor.last_summary


def test_pdf_search_import_bib_and_docx(project, executor):
    pid = project["id"]
    library = f"/api/projects/{pid}/library"
    pdf = _make_cjk_pdf(["引言：多孔材料的制备与表征方法。", "实验结果：原位拉曼光谱显示活性位点变化。"])
    with TestClient(app) as client:
        upload = client.post(library + "/upload-pdf", files={"file": ("光谱.pdf", pdf, "application/pdf")},
                             data={"metadata": json.dumps({"title": "光谱分析", "authors": ["张"], "year": 2024})})
        assert upload.status_code == 200 and upload.json()["ok"]
        assert client.get(library + "/papers").json()["papers"][0]["fulltext_pages"] == 2
        query = {"query": "原位拉曼"}
        answer = client.post(library + "/query", json={**query, "use_rcs": False}).json()
        assert answer["mode"] == "bm25_only" and not answer["answer"] and not answer["synthesis"]
        out, failed, _ = asyncio.run(executor.execute("search_project_library", query))
        assert not failed
        cite = json.loads(out)["citations"][0]
        assert cite["label"] == answer["citations"][0]["label"] == "[张, 2024, p.2]"
        assert "原位拉曼" in cite["exact_quote"]
        out, failed, _ = asyncio.run(executor.execute("import_papers_to_library", {
            "papers": [{"title": "Raman spectroscopy", "authors": ["Lin"], "year": 2025}]}))
        assert not failed and json.loads(out)["added"] == 1
        paper = client.post("/api/papers", json={"project_id": pid, "title": "材料研究"}).json()["paper"]
        url = "/api/papers/" + paper["id"]
        bib = client.post(url + "/bib/import-library", json={})
        assert bib.status_code == 200 and bib.json()["imported"] == 2
        tex = r"""\documentclass{article}
\begin{document}
\section{表征结果}
\textbf{原位拉曼}光谱显示活性位点变化。\cite{KEYS}
\bibliography{references}
\end{document}""".replace("KEYS", ",".join(bib.json()["bib_keys"]))
        assert client.patch(url, json={"manuscript_tex": tex}).status_code == 200
        export = client.post(url + "/export-docx")
        assert export.status_code == 200 and export.content.startswith(b"PK\x03\x04")
        assert export.headers["content-type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        doc = Document(io.BytesIO(export.content))
        words = "\n".join(p.text for p in doc.paragraphs)
        for part in ("表征结果", "原位拉曼", "References", "光谱分析", "Raman spectroscopy"):
            assert part in words
        assert not re.search(r"[\\${}\ufffd]", words)


def test_empirical_history_roundtrip(project, executor):
    pid = project["id"]
    hyp = storage.create_research_hypothesis(pid, hypothesis_statement="孔径影响吸附量")
    records = []
    with TestClient(app) as client:
        for verdict in ("validated", "falsified", "inconclusive"):
            evidence = {"verdict": verdict, "summary": "三次重复测量", "metrics": {"n": 3, "mean": 2.4}}
            out, failed, _ = asyncio.run(executor.execute("record_hypothesis_evidence", {
                "hypothesis_id": hyp["id"], **evidence}))
            assert not failed
            record = json.loads(out)["recorded_evidence"]
            assert record == {**evidence, "kind": "empirical_evidence", "recorded_at": record["recorded_at"]}
            records.append(record)
            result = client.get(f"/api/projects/{pid}/library/hypotheses", params={"status": verdict})
            saved, = result.json()["hypotheses"]
            assert saved["status"] == saved["falsification_test"]["latest_verdict"] == verdict
            assert saved["review_history"] == saved["falsification_test"]["evidence_records"] == records


def test_bracketed_reference_search_and_resolution(project):
    pid = project["id"]
    storage.upsert_project_paper(pid, {"title": "[Tag] 光谱分析"})
    storage.create_research_hypothesis(pid, title="[Tag] 吸附", hypothesis_statement="孔径影响吸附量")
    storage.create_conversation(title="分组测试", project_id=pid)
    refs = harness.search_references(project_id=pid, limit=2)
    assert {r["kind"] for r in refs} == {"library_paper", "hypothesis"}
    for ref in refs:
        assert ref in harness.search_references(project_id=pid, kind=ref["kind"], query="Tag")
        assert harness.resolve_reference(ref["uri"])["label"] == ref["label"]
        for title in (ref["label"], ref["label"].replace("]", r"\]")):
            rendered = harness.extract_and_render_references(f"@[{title}]({ref['uri']})")
            assert ref["label"] in rendered and "MISSING" not in rendered


def test_runtime_usage_reasoning_and_global_numbering(monkeypatch, project, executor):
    bus = EventBus()
    monkeypatch.setattr(runtime, "event_bus", bus)
    state = bus.start_run("chat", "run", "answer")
    calls = [ToolCallItem(str(n), "import_papers_to_library", {"papers": [
        {"title": title, "authors": ["Lin"], "year": 2024}]})
        for n, title in enumerate(("Surface area", "Pore volume"))]
    model_citations = []

    async def respond(**kwargs):
        assert kwargs["usage_project_id"] == project["id"] and kwargs["usage_conversation_id"] == "chat"
        results = [m for m in kwargs["messages"] if m["role"] == "tool"]
        if not results:
            return LLMResponse(tool_calls=calls)
        for result in results:
            model_citations.extend(json.loads(result["content"])["citations"])
        await kwargs["on_reasoning_delta"]("核对")
        return LLMResponse(text="对照[1][2]", reasoning="核对完成")

    monkeypatch.setattr(runtime, "complete_chat", respond)
    asyncio.run(runtime._run_react_loop(conversation_id="chat", run_state=state, system_prompt="对照",
                                        messages=[], executor=executor, max_turns=2))
    tools = [p for p in state.parts if p["type"] == "tool"]
    assert len(tools) == 2 and all(p["summary"] for p in tools)
    assert [c["index"] for c in model_citations] == [1, 2]
    assert len({c["label"] for c in model_citations}) == 2
    assert model_citations == [p["citations"][0] for p in tools] == state.parts[-1]["citations"]
    reasoning, = [p for p in state.parts if p["type"] == "reasoning"]
    assert reasoning["status"] == "done" and reasoning["text"] == "核对完成"
