"""Round 7 red-team security & rigor hardening regression tests (offline, isolated temp PROBELAB_DATA_DIR).

Covers every P0/P1/P2 backend vulnerability from blind audit #95:
- P0-1: LaTeX audit comment newline/control-char injection & Markdown single-line/pipe sanitization
- P0-2: Blind-review `isolated=True` crystal tool stripping & defensive executor guard
- P0-3A: Research crystal `supersedes_id` lifecycle (candidate must not destroy verified crystal)
- P0-3B: Academic provenance redline (`citation_key` forbidden on non-`literature_quote` crystals)
- P1-1: Cross-project IDOR on crystal supersede / PATCH / DELETE / bridge & project existence check
- P1-3: LaTeX `\\label{tab:matrix_...}` raw underscore preservation
- P1-4: CSV formula injection (CWE-1236) in `matrix_engine` & `stats_booktabs` while preserving numerics
- P1-5 & P2-2: Matrix `BEGIN IMMEDIATE` concurrency safety, `append_papers` merge + `added: 0`, accurate `human_edited`
- P1-6: `pub_figure` / `figures_stats` OverflowError -> 400, bounded cross-size glyph/font caches, label length DoS cap
- P2-1: `harness.compute_context_usage` sets `active_crystals=0` when `auto_inject_knowledge` is disabled
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config as app_config  # noqa: E402
from app import crystals as crystals_mod  # noqa: E402
from app import main as app_main  # noqa: E402
from app import storage  # noqa: E402
from app.agents import (  # noqa: E402
    harness,
    lit_library,
    matrix_engine,
    parallel,
    project_hub,
    pub_figure,
    runtime,
    stats_booktabs,
    tools,
)
from app.agents.llm_client import LLMResponse, ToolCallItem  # noqa: E402
from app.sse.bus import event_bus  # noqa: E402


@pytest.fixture()
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolated temporary PROBELAB_DATA_DIR & SQLite DB per test."""
    data_dir = tmp_path / "probelab_r7_sec"
    ws_dir = data_dir / "workspaces"
    data_dir.mkdir(parents=True, exist_ok=True)
    ws_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PROBELAB_DATA_DIR", str(data_dir))
    monkeypatch.setattr(app_config, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(app_config, "WORKSPACES_DIR", ws_dir)
    monkeypatch.setattr(storage, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(storage, "DB_PATH", data_dir / "deeplab.sqlite3")
    monkeypatch.setattr(storage, "WORKSPACES_DIR", ws_dir)
    storage.init_db()
    client = TestClient(app_main.app)
    return {"client": client, "data_dir": data_dir, "tmp_path": tmp_path}


def _make_project(tmp_path: Path, name: str) -> dict[str, Any]:
    cwd = tmp_path / f"ws_{name.replace(' ', '_').lower()}"
    cwd.mkdir(parents=True, exist_ok=True)
    return storage.create_project(name=name, cwd=str(cwd), description=f"Project {name}")


def _seed_matrix(
    project_id: str,
    paper_id: str,
    *,
    title: str = "Catalyst Study",
    columns: list[str] | None = None,
    cells: dict[str, dict[str, Any]] | None = None,
    paper_title: str = "Paper One",
) -> dict[str, Any]:
    cols = columns or list(lit_library.DEFAULT_MATRIX_COLUMNS)
    row_cells = cells or {
        c: {
            "value": f"val_{idx}",
            "exact_quote": f"quote_{idx}",
            "page_number": idx + 1,
            "quote_verified": True,
            "verified": False,
            "match_score": 0.92,
            "source_scope": "fulltext",
            "flag_note": "",
        }
        for idx, c in enumerate(cols)
    }
    rows = [
        {
            "paper_id": paper_id,
            "title": paper_title,
            "year": 2026,
            "doi": "10.1000/r7.sec.01",
            "fulltext_status": "parsed",
            "cells": row_cells,
        }
    ]
    return storage.save_literature_matrix(
        project_id=project_id,
        title=title,
        columns=cols,
        rows=rows,
        verification_summary={"total": len(cols), "verified": len(cols), "unverified": 0},
        extraction_mode="rcs_verified",
    )


# --------------------------------------------------------------------------- #
# P0-1: LaTeX audit comment newline injection & Markdown single-line cleaning #
# --------------------------------------------------------------------------- #

def test_01_p0_1_latex_audit_comment_newline_injection_blocked(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P01 LaTeX")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "Study A", "year": 2026})
    evil_col = "方法\n\\write18{calc}\r\x00列"
    mat = _seed_matrix(
        pid,
        p1["id"],
        columns=[evil_col],
        cells={
            evil_col: {
                "value": "95% FE",
                "exact_quote": "95% FE",
                "page_number": 2,
                "quote_verified": False,
                "verified": False,
                "match_score": 0.4,
                "source_scope": "unverified",
                "flag_note": "check\n\\input{/etc/passwd}\r\n\\write18{pwn}\x07",
            }
        },
    )

    # 1) Direct DB seeded multiline flag_note & col must NEVER break out of `%` comment in LaTeX export
    tex, _, _ = matrix_engine.export_matrix(pid, mat["id"], fmt="latex")
    audit_lines = [ln for ln in tex.splitlines() if "[Audit Row" in ln]
    assert len(audit_lines) == 1
    assert audit_lines[0].lstrip().startswith("% [Audit Row 1 |")
    for ln in tex.splitlines():
        stripped = ln.lstrip()
        if not stripped.startswith("%"):
            assert r"\write18" not in stripped
            assert r"\input{" not in stripped

    # 2) update_matrix_cells must sanitize control chars/newlines in flag_note/note on write
    upd = matrix_engine.update_matrix_cells(
        pid,
        mat["id"],
        [{"paper_id": p1["id"], "column": evil_col, "note": "line1\n\\write18{x}\r\x00line2"}],
    )
    saved_note = upd["cell"]["flag_note"]
    assert "\n" not in saved_note and "\r" not in saved_note and "\x00" not in saved_note
    assert "line1" in saved_note and "line2" in saved_note


def test_02_p0_1_markdown_export_single_line_and_pipe_sanitization(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P01 MD")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "Study | A\nFakeRow", "year": 2026})
    evil_col = "指标\n| 注入列"
    mat = _seed_matrix(
        pid,
        p1["id"],
        title="矩阵标题\n| 注入标题",
        columns=[evil_col],
        paper_title="Study | A\nFakeRow",
        cells={
            evil_col: {
                "value": "val | 1\nline2",
                "exact_quote": "",
                "page_number": None,
                "quote_verified": False,
                "verified": False,
                "match_score": 0.0,
                "source_scope": "unverified",
                "flag_note": "备注1\n- 注入列表 | 管道",
            }
        },
    )
    md, _, _ = matrix_engine.export_matrix(pid, mat["id"], fmt="markdown")
    lines = md.splitlines()
    # Heading must remain single-line and escape `|`
    assert lines[0].startswith("### ")
    assert r"\|" in lines[0]
    assert "注入标题" in lines[0]
    # Header row + separator + 1 data row => exactly 3 pipe-table rows
    table_rows = [ln for ln in lines if ln.startswith("| ")]
    assert len(table_rows) == 3
    # Audit note must be strictly one bullet line with escaped pipe
    note_lines = [ln for ln in lines if ln.startswith("- ")]
    assert len(note_lines) == 1
    assert r"\|" in note_lines[0]
    assert "注入列表" in note_lines[0]


# --------------------------------------------------------------------------- #
# P0-2: Blind-review `isolated=True` crystal tool bypass completely closed    #
# --------------------------------------------------------------------------- #

def test_03_p0_2_isolated_executor_blocks_crystal_tools(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P02 Iso")
    pid = proj["id"]
    crystals_mod.create_crystal(
        project_id=pid,
        status="verified",
        auto_recall=True,
        title="机密先验结论",
        content="SECRET_PRIOR_999",
    )

    iso_exec = tools.ToolExecutor(proj["cwd"], project_id=pid, isolated=True)
    assert iso_exec.isolated is True

    # Direct method calls raise ValueError
    with pytest.raises(ValueError, match="盲审隔离模式禁止访问科研结晶库"):
        iso_exec._tool_search_research_crystals({"query": "SECRET"})
    with pytest.raises(ValueError, match="盲审隔离模式禁止访问科研结晶库"):
        iso_exec._tool_save_research_crystal({"title": "leak", "content": "attempt"})

    # execute() returns is_error=True and never leaks or writes
    out_s, err_s, _ = asyncio.run(iso_exec.execute("search_research_crystals", {"query": "SECRET"}))
    assert err_s is True
    assert "盲审隔离模式禁止访问科研结晶库" in out_s
    assert "SECRET_PRIOR_999" not in out_s

    out_w, err_w, _ = asyncio.run(
        iso_exec.execute("save_research_crystal", {"title": "ShouldNotSave", "content": "nope"})
    )
    assert err_w is True
    assert "盲审隔离模式禁止访问科研结晶库" in out_w
    assert all(c["title"] != "ShouldNotSave" for c in crystals_mod.list_crystals(project_id=pid))

    # WorkerTools must also inherit isolated=True
    worker_exec = parallel.WorkerTools(iso_exec, "worker_sub")
    assert worker_exec.isolated is True
    with pytest.raises(ValueError, match="盲审隔离模式禁止访问科研结晶库"):
        worker_exec._tool_search_research_crystals({})


def test_04_p0_2_react_loop_strips_crystal_tools_when_isolated(
    isolated_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P02 React")
    pid = proj["id"]
    crystals_mod.create_crystal(
        project_id=pid,
        status="verified",
        auto_recall=True,
        title="绝密结晶",
        content="TOP_SECRET_ALPHA",
    )
    conv = storage.create_conversation(title="Blind Review", project_id=pid)
    storage.update_conversation(conv["id"], metadata={"isolated": True})

    captured_tool_names: list[set[str]] = []
    call_idx = 0

    async def fake_complete_chat(**kwargs):
        nonlocal call_idx
        call_idx += 1
        tool_list = kwargs.get("tools") or []
        captured_tool_names.append({t["function"]["name"] for t in tool_list})
        # On isolated turn 1, simulate a rogue model attempting to call search_research_crystals anyway
        if call_idx == 1:
            return LLMResponse(
                text="",
                tool_calls=[ToolCallItem(id="tc_rogue", name="search_research_crystals", arguments={"query": "TOP_SECRET"})],
                finish_reason="tool_calls",
            )
        return LLMResponse(text="独立审阅完成", tool_calls=[], finish_reason="stop")

    monkeypatch.setattr(runtime, "complete_chat", fake_complete_chat)

    iso_state = event_bus.start_run(conv["id"], "r_iso", "m_iso")
    iso_exec = tools.ToolExecutor(proj["cwd"], project_id=pid, isolated=True)
    try:
        ans = asyncio.run(
            runtime._run_react_loop(
                conversation_id=conv["id"],
                run_state=iso_state,
                system_prompt="sys",
                messages=[{"role": "user", "content": "audit"}],
                executor=iso_exec,
                max_turns=3,
            )
        )
    finally:
        event_bus.finish_run(conv["id"], status="completed")

    assert ans == "独立审阅完成"
    assert "search_research_crystals" not in captured_tool_names[0]
    assert "save_research_crystal" not in captured_tool_names[0]
    # Verify rogue tool call was rejected and never exposed TOP_SECRET_ALPHA
    tool_parts = [p for p in iso_state.parts if p.get("type") == "tool"]
    assert len(tool_parts) == 1
    assert tool_parts[0]["error"] is True
    assert "TOP_SECRET_ALPHA" not in str(tool_parts[0].get("output") or "")

    # Non-isolated executor still exposes crystal tools normally
    norm_state = event_bus.start_run(conv["id"], "r_norm", "m_norm")
    norm_exec = tools.ToolExecutor(proj["cwd"], project_id=pid, isolated=False)
    try:
        asyncio.run(
            runtime._run_react_loop(
                conversation_id=conv["id"],
                run_state=norm_state,
                system_prompt="sys",
                messages=[{"role": "user", "content": "normal"}],
                executor=norm_exec,
                max_turns=2,
            )
        )
    finally:
        event_bus.finish_run(conv["id"], status="completed")
    assert "search_research_crystals" in captured_tool_names[-1]
    assert "save_research_crystal" in captured_tool_names[-1]


# --------------------------------------------------------------------------- #
# P0-3A & P0-3B: Crystal supersede lifecycle & citation_key provenance redline #
# --------------------------------------------------------------------------- #

def test_05_p0_3a_candidate_supersedes_does_not_destroy_verified_crystal(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P03A Life")
    pid = proj["id"]
    old = crystals_mod.create_crystal(
        project_id=pid,
        status="verified",
        title="已核验核心基线",
        content="baseline FE = 90%",
        pinned=True,
        auto_recall=True,
    )

    # Creating a candidate referencing supersedes_id MUST NOT supersede old
    cand = crystals_mod.create_crystal(
        project_id=pid,
        status="candidate",
        title="未核验候选更新",
        content="candidate FE = 94%",
        supersedes_id=old["id"],
    )
    assert cand["status"] == "candidate"
    assert cand["supersedes_id"] == old["id"]

    old_now = crystals_mod.get_crystal(old["id"])
    assert old_now is not None
    assert old_now["status"] == "verified"
    assert old_now["pinned"] is True
    assert old["id"] in [c["id"] for c in crystals_mod.recall_crystals(pid, limit=10)]

    # Updating another candidate to set supersedes_id without verifying must also preserve old
    cand2 = crystals_mod.create_crystal(project_id=pid, status="candidate", title="候选2", content="draft")
    crystals_mod.update_crystal(cand2["id"], supersedes_id=old["id"])
    old_still = crystals_mod.get_crystal(old["id"])
    assert old_still is not None and old_still["status"] == "verified" and old_still["pinned"] is True


def test_06_p0_3a_promoting_candidate_to_verified_triggers_supersede(isolated_env) -> None:
    client = isolated_env["client"]
    proj = _make_project(isolated_env["tmp_path"], "P03A Promote")
    pid = proj["id"]
    old = crystals_mod.create_crystal(
        project_id=pid, status="verified", title="旧公式", content="v1", pinned=True
    )
    cand = crystals_mod.create_crystal(
        project_id=pid, status="candidate", title="新公式", content="v2", supersedes_id=old["id"]
    )
    assert crystals_mod.get_crystal(old["id"])["status"] == "verified"

    # Promoting candidate -> verified triggers superseding of old
    resp = client.patch(f"/api/crystals/{cand['id']}", json={"status": "verified", "pinned": True})
    assert resp.status_code == 200
    old_after = crystals_mod.get_crystal(old["id"])
    assert old_after is not None
    assert old_after["status"] == "superseded"
    assert old_after["pinned"] is False
    recalled_ids = [c["id"] for c in crystals_mod.recall_crystals(pid, limit=10)]
    assert cand["id"] in recalled_ids
    assert old["id"] not in recalled_ids


def test_07_p0_3b_non_literature_crystal_forbids_citation_key(isolated_env) -> None:
    client = isolated_env["client"]
    proj = _make_project(isolated_env["tmp_path"], "P03B Cite")
    pid = proj["id"]

    # Every non-literature source_kind must strip citation_key on create
    for sk in ("research_note", "statistical_result", "repro_verification", "figure_artifact"):
        r = client.post(
            "/api/crystals",
            json={
                "project_id": pid,
                "status": "verified",
                "source_kind": sk,
                "title": f"内部结晶 {sk}",
                "content": "internal finding",
                "citation_key": "fabricated2026",
            },
        )
        assert r.status_code == 200
        assert r.json()["crystal"]["citation_key"] == ""

    # library_matrix with origin_type=internal cannot smuggle citation_key
    r_mat = client.post(
        "/api/crystals",
        json={
            "project_id": pid,
            "status": "verified",
            "source_kind": "library_matrix",
            "origin_type": "internal",
            "title": "内部矩阵备注",
            "content": "internal remark",
            "citation_key": "smuggled2026",
        },
    )
    assert r_mat.status_code == 200
    assert r_mat.json()["crystal"]["source_kind"] == "research_note"
    assert r_mat.json()["crystal"]["citation_key"] == ""

    # Literature quote preserves citation_key, but downgrading source_kind clears it immediately
    lit = crystals_mod.create_crystal(
        project_id=pid,
        status="verified",
        source_kind="literature_quote",
        title="真实文献引文",
        content="quoted result",
        citation_key="real2026nature",
    )
    assert lit["citation_key"] == "real2026nature"

    downgraded = crystals_mod.update_crystal(lit["id"], source_kind="research_note")
    assert downgraded is not None
    assert downgraded["citation_key"] == ""

    # Attempting to PATCH citation_key back onto internal crystal stays empty
    patched = crystals_mod.update_crystal(lit["id"], citation_key="injected2026")
    assert patched is not None
    assert patched["citation_key"] == ""

    # Context injection must never emit [@...] for internal crystals
    ctx = project_hub.build_knowledge_context(pid, target="chat", max_chars=2400)
    assert "[@fabricated2026]" not in ctx
    assert "[@injected2026]" not in ctx


# --------------------------------------------------------------------------- #
# P1-1: Cross-project IDOR & project existence validation                     #
# --------------------------------------------------------------------------- #

def test_08_p1_1_cross_project_supersedes_idor_rejected_400(isolated_env) -> None:
    client = isolated_env["client"]
    proj_a = _make_project(isolated_env["tmp_path"], "Proj A")
    proj_b = _make_project(isolated_env["tmp_path"], "Proj B")

    c_a = crystals_mod.create_crystal(
        project_id=proj_a["id"], scope="project", status="verified", title="A结晶", content="A"
    )
    c_b = crystals_mod.create_crystal(
        project_id=proj_b["id"], scope="project", status="verified", title="B结晶", content="B"
    )

    # POST in Proj B trying to supersede Proj A's project-scoped crystal -> 400
    r_create = client.post(
        "/api/crystals",
        json={
            "project_id": proj_b["id"],
            "status": "verified",
            "title": "跨项目劫持",
            "content": "hijack",
            "supersedes_id": c_a["id"],
        },
    )
    assert r_create.status_code == 400
    assert crystals_mod.get_crystal(c_a["id"])["status"] == "verified"

    # PATCH on Proj B's crystal trying to supersede Proj A's crystal -> 400
    r_patch = client.patch(f"/api/crystals/{c_b['id']}", json={"supersedes_id": c_a["id"]})
    assert r_patch.status_code == 400
    assert crystals_mod.get_crystal(c_a["id"])["status"] == "verified"

    # Global crystal CAN be superseded from Proj B when verified
    c_glob = crystals_mod.create_crystal(
        project_id=proj_a["id"], scope="global", status="verified", title="全局旧版", content="g1"
    )
    r_glob = client.post(
        "/api/crystals",
        json={
            "project_id": proj_b["id"],
            "scope": "global",
            "status": "verified",
            "title": "全局新版",
            "content": "g2",
            "supersedes_id": c_glob["id"],
        },
    )
    assert r_glob.status_code == 200
    assert crystals_mod.get_crystal(c_glob["id"])["status"] == "superseded"


def test_09_p1_1_cross_project_patch_delete_bridge_idor_403(isolated_env) -> None:
    client = isolated_env["client"]
    proj_a = _make_project(isolated_env["tmp_path"], "IDOR A")
    proj_b = _make_project(isolated_env["tmp_path"], "IDOR B")

    c_a = crystals_mod.create_crystal(
        project_id=proj_a["id"], scope="project", status="verified", title="A专属", content="orig"
    )
    kc_a, _ = storage.upsert_knowledge_card(
        project_id=proj_a["id"],
        card_type="verified_finding",
        title="A知识卡",
        summary="A专属总结",
        status="active",
        verification_source="human_confirmed",
    )

    # Cross-project PATCH (query & body) -> 403
    assert (
        client.patch(
            f"/api/crystals/{c_a['id']}?project_id={proj_b['id']}",
            json={"title": "篡改"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/crystals/{c_a['id']}",
            json={"project_id": proj_b["id"], "title": "篡改2"},
        ).status_code
        == 403
    )
    assert crystals_mod.get_crystal(c_a["id"])["title"] == "A专属"

    # Cross-project DELETE -> 403
    assert client.delete(f"/api/crystals/{c_a['id']}?project_id={proj_b['id']}").status_code == 403
    assert crystals_mod.get_crystal(c_a["id"]) is not None

    # Cross-project knowledge bridge -> 403
    assert (
        client.post(
            f"/api/crystals/from-knowledge/{kc_a['id']}?project_id={proj_b['id']}",
            json={},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/crystals/from-knowledge/{kc_a['id']}",
            json={"project_id": proj_b["id"]},
        ).status_code
        == 403
    )

    # Same-project operations succeed
    assert (
        client.post(
            f"/api/crystals/from-knowledge/{kc_a['id']}?project_id={proj_a['id']}",
            json={},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/crystals/{c_a['id']}?project_id={proj_a['id']}",
            json={"title": "合法更新"},
        ).status_code
        == 200
    )
    assert client.delete(f"/api/crystals/{c_a['id']}?project_id={proj_a['id']}").status_code == 200


def test_10_p1_1_post_crystal_nonexistent_project_rejected_404(isolated_env) -> None:
    client = isolated_env["client"]
    r_bad = client.post(
        "/api/crystals",
        json={"project_id": "proj_ghost_404", "title": "幽灵项目结晶", "content": "x"},
    )
    assert r_bad.status_code == 404

    r_def = client.post(
        "/api/crystals",
        json={"project_id": "default", "title": "默认项目结晶", "content": "ok"},
    )
    assert r_def.status_code == 200


# --------------------------------------------------------------------------- #
# P1-3: LaTeX `\label{tab:matrix_...}` raw underscore preservation            #
# --------------------------------------------------------------------------- #

def test_11_p1_3_latex_label_preserves_raw_underscore(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P13 Label")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "Study_1", "year": 2026})
    mat = _seed_matrix(pid, p1["id"])
    # Rename matrix id to include underscores (e.g. imported/custom matrix ID)
    underscored_id = "mat_r7_2026_alpha"
    with storage.get_conn() as conn:
        conn.execute(
            "UPDATE literature_matrices SET id = ? WHERE id = ?",
            (underscored_id, mat["id"]),
        )

    tex, _, _ = matrix_engine.export_matrix(pid, underscored_id, fmt="latex")
    expected_label = f"\\label{{tab:matrix_{underscored_id}}}"
    assert expected_label in tex
    label_lines = [ln for ln in tex.splitlines() if r"\label{" in ln]
    assert len(label_lines) == 1
    assert r"\_" not in label_lines[0]


# --------------------------------------------------------------------------- #
# P1-4: CSV formula injection protection (CWE-1236)                           #
# --------------------------------------------------------------------------- #

def test_12_p1_4_matrix_csv_formula_injection_sanitized_numbers_preserved(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P14 MatCSV")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "+EVIL()", "year": 2026})
    cols = [
        "=HYPERLINK(\"http://evil\")",
        "num_neg",
        "num_sci",
        "cmd_plus",
        "cmd_minus",
        "cmd_at",
        "cmd_tab",
        "cmd_cr",
    ]
    raw_vals = {
        cols[0]: "=CMD|' /C calc'!A0",
        cols[1]: "-0.85",
        cols[2]: "+1.25e-4",
        cols[3]: "+1+1",
        cols[4]: "-2+3",
        cols[5]: "@SUM(A1:A2)",
        cols[6]: "\t=1+1",
        cols[7]: "\r=1+1",
    }
    cells = {
        c: {"value": v, "quote_verified": True, "verified": True, "match_score": 1.0}
        for c, v in raw_vals.items()
    }
    mat = _seed_matrix(pid, p1["id"], columns=cols, cells=cells, paper_title="+EVIL()")

    csv_text, _, _ = matrix_engine.export_matrix(pid, mat["id"], fmt="csv")
    assert csv_text.startswith("\ufeff")
    parsed = list(csv.reader(io.StringIO(csv_text.lstrip("\ufeff"))))
    headers, row = parsed[0], parsed[1]

    # Formula header & paper title are escaped
    assert headers[3].startswith("'=")
    assert row[0] == "'+EVIL()"
    # Data cells
    assert row[3] == "'=CMD|' /C calc'!A0"
    assert row[4] == "-0.85"       # valid negative float preserved!
    assert row[5] == "+1.25e-4"    # valid scientific notation preserved!
    assert row[6] == "'+1+1"
    assert row[7] == "'-2+3"
    assert row[8] == "'@SUM(A1:A2)"
    assert row[9] == "'\t=1+1"
    assert row[10] == "'\r=1+1"


def test_13_p1_4_stats_booktabs_csv_formula_injection_sanitized(isolated_env) -> None:
    direct = stats_booktabs.format_direct_booktabs(
        caption="Formula Test",
        headers=["=H1", "Estimate", "Note"],
        rows=[
            ["=SUM(A1:A2)", "-0.75", "+cmd|' /C calc'!A0"],
            ["@MAX(1,2)", "+3.14e-2", "-2+3"],
            ["\t=1+1", "0", "\r=2+2"],
        ],
    )
    rows_direct = list(csv.reader(io.StringIO(direct["csv"])))
    assert rows_direct[0][0] == "'=H1"
    assert rows_direct[1] == ["'=SUM(A1:A2)", "-0.75", "'+cmd|' /C calc'!A0"]
    assert rows_direct[2] == ["'@MAX(1,2)", "+3.14e-2", "'-2+3"]
    assert rows_direct[3] == ["'\t=1+1", "0", "'\r=2+2"]

    ols_res = {
        "test": "ols",
        "coefficients": [
            {"name": "=Intercept", "coef": -1.25, "se": 0.12, "t": -10.4, "p": 0.0001, "ci95": [-1.5, -1.0]},
            {"name": "+EvilTerm", "coef": 2.5e-4, "se": 0.0001, "t": 2.5, "p": 0.03, "ci95": [0.0001, 0.0004]},
        ],
        "vif": [1.0, 1.2],
        "r2": 0.98,
        "r2_adj": 0.97,
        "rmse": 0.05,
        "mae": 0.04,
        "durbin_watson": 2.0,
    }
    formatted = stats_booktabs.format_stats_booktabs(ols_res)
    rows_ols = list(csv.reader(io.StringIO(formatted["csv"])))
    assert rows_ols[1][0] == "'=Intercept"
    assert rows_ols[1][1] == "-1.25"   # valid negative number preserved
    assert rows_ols[2][0] == "'+EvilTerm"
    assert rows_ols[2][1] == "2.500e-04"


# --------------------------------------------------------------------------- #
# P1-5 & P2-2: Matrix concurrency safety, added:0, accurate human_edited      #
# --------------------------------------------------------------------------- #

def test_14_p1_5_concurrent_update_matrix_cells_no_lost_updates(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P15 Conc")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "Concurrent Paper", "year": 2026})
    mat = _seed_matrix(pid, p1["id"])
    cols = mat["columns"]

    def _edit_col(idx: int) -> None:
        matrix_engine.update_matrix_cells(
            pid,
            mat["id"],
            [{"paper_id": p1["id"], "column": cols[idx], "value": f"edited_col_{idx}", "verified": True}],
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = [pool.submit(_edit_col, i) for i in range(len(cols))]
        for f in futs:
            f.result()

    final_mat = matrix_engine.get_matrix(pid, mat["id"])
    assert final_mat is not None
    cells = final_mat["rows"][0]["cells"]
    for i, col in enumerate(cols):
        assert cells[col]["value"] == f"edited_col_{i}", f"Lost concurrent update on column {i}"
        assert cells[col]["verified"] is True


def test_15_p1_5_append_papers_preserves_concurrent_edit_and_added_zero(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P15 Append")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "Paper 1", "year": 2025})
    p2 = storage.upsert_project_paper(pid, {"title": "Paper 2", "year": 2026, "abstract": "FE 92%"})
    mat = _seed_matrix(pid, p1["id"])
    col0 = mat["columns"][0]

    # Early-return branch (all papers already exist) MUST include added == 0
    early = asyncio.run(matrix_engine.append_papers_to_matrix(pid, mat["id"], [p1["id"]]))
    assert early["ok"] is True
    assert early["added"] == 0
    assert early["added_paper_ids"] == []
    assert early["skipped_paper_ids"] == [p1["id"]]

    # Simulate a human cell edit happening DURING async LLM extraction of p2
    async def llm_with_concurrent_edit(_prompt: str) -> str:
        matrix_engine.update_matrix_cells(
            pid,
            mat["id"],
            [{"paper_id": p1["id"], "column": col0, "value": "并发期间的人工定稿", "verified": True}],
        )
        return ""

    res = asyncio.run(
        matrix_engine.append_papers_to_matrix(pid, mat["id"], [p2["id"]], llm_fn=llm_with_concurrent_edit)
    )
    assert res["ok"] is True
    assert res["added"] == 1
    assert res["added_paper_ids"] == [p2["id"]]

    rows_by_pid = {r["paper_id"]: r for r in res["matrix"]["rows"]}
    assert rows_by_pid[p1["id"]]["cells"][col0]["value"] == "并发期间的人工定稿"
    assert rows_by_pid[p1["id"]]["cells"][col0]["verified"] is True
    assert p2["id"] in rows_by_pid


def test_16_p2_2_verify_toggle_without_value_change_not_human_edited(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P22 HumanEdit")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "Paper V", "year": 2026})
    mat = _seed_matrix(pid, p1["id"])
    col0 = mat["columns"][0]
    orig_val = mat["rows"][0]["cells"][col0]["value"]

    # 1) Pure verification toggle (no value field)
    r1 = matrix_engine.update_matrix_cells(
        pid, mat["id"], [{"paper_id": p1["id"], "column": col0, "verified": True}]
    )
    assert r1["cell"]["verified"] is True
    assert not r1["cell"].get("human_edited")

    # 2) Verification toggle resending identical value
    r2 = matrix_engine.update_matrix_cells(
        pid, mat["id"], [{"paper_id": p1["id"], "column": col0, "value": orig_val, "verified": False}]
    )
    assert r2["cell"]["verified"] is False
    assert not r2["cell"].get("human_edited")
    assert "original_value" not in r2["cell"]

    # 3) Actual content change marks human_edited=True and preserves original_value
    r3 = matrix_engine.update_matrix_cells(
        pid, mat["id"], [{"paper_id": p1["id"], "column": col0, "value": "revised_val"}]
    )
    assert r3["cell"]["human_edited"] is True
    assert r3["cell"]["original_value"] == orig_val
    assert r3["cell"]["value"] == "revised_val"


# --------------------------------------------------------------------------- #
# P1-6: pub_figure / figures_stats OverflowError->400, bounded caches, DoS    #
# --------------------------------------------------------------------------- #

def test_17_p1_6_pub_figure_overflow_returns_400_not_500(isolated_env) -> None:
    client = isolated_env["client"]
    overflow_specs = [
        {
            "figure_type": "scatter_fit",
            "data": {"x": [-1e308, 1e308], "y": [0.0, 1.0], "fit_x": [-1e308, 1e308], "fit_y": [0.0, 1.0]},
        },
        {
            "figure_type": "scatter_fit",
            "data": {"x": [1.7e308, 1.7e308], "y": [1.0, 2.0], "fit_x": [1.7e308, 1.7e308], "fit_y": [1.0, 2.0]},
        },
        {
            "figure_type": "group_comparison",
            "data": {"groups": [{"label": "Extreme", "values": [-1e308, 1e308]}]},
        },
    ]
    for spec in overflow_specs:
        r_ren = client.post("/api/figures/render", json={"spec": spec})
        assert r_ren.status_code == 400, f"render expected 400, got {r_ren.status_code}"
        r_png = client.post("/api/figures/export-png", json={"spec": spec, "dpi": 300})
        assert r_png.status_code == 400, f"export-png expected 400, got {r_png.status_code}"


def test_18_p1_6_pub_figure_bounded_caches_and_cross_size_glyph_key(isolated_env) -> None:
    pub_figure._FONT_CACHE.clear()
    pub_figure._GLYPH_CACHE.clear()
    pub_figure._NOTDEF_CACHE.clear()

    # Glyph cache key must be (font_path_str, ch) so multiple sizes share the exact same entry
    for sz in (10, 16, 24, 36):
        f = pub_figure._font(sz, family="latin")
        pub_figure._font_has_glyph(f, "A")

    a_keys = [k for k in pub_figure._GLYPH_CACHE.keys() if k[1] == "A"]
    assert len(a_keys) == 1
    assert isinstance(a_keys[0][0], str)

    # Flood all three caches well past their bounds -> sizes MUST stay strictly capped
    base_font = pub_figure._font(14, family="latin")
    for cp in range(0x0021, 0x0021 + pub_figure._GLYPH_CACHE_MAX + 300):
        pub_figure._font_has_glyph(base_font, chr(cp))
    assert len(pub_figure._GLYPH_CACHE) <= pub_figure._GLYPH_CACHE_MAX

    for sz in range(6, 6 + pub_figure._FONT_CACHE_MAX + 40):
        f = pub_figure._font(sz, family="latin")
        pub_figure._notdef_signature(f)
    assert len(pub_figure._FONT_CACHE) <= pub_figure._FONT_CACHE_MAX
    assert len(pub_figure._NOTDEF_CACHE) <= pub_figure._NOTDEF_CACHE_MAX


def test_19_p1_6_pub_figure_long_label_dos_guard(isolated_env) -> None:
    client = isolated_env["client"]
    huge = "X" * (pub_figure.MAX_LABEL_LEN + 10)
    bad_specs = [
        {"figure_type": "scatter_fit", "title": huge, "show_title": True, "data": {"x": [1, 2], "y": [1, 2], "fit_x": [1, 2], "fit_y": [1, 2]}},
        {"figure_type": "scatter_fit", "x_label": huge, "data": {"x": [1, 2], "y": [1, 2], "fit_x": [1, 2], "fit_y": [1, 2]}},
        {"figure_type": "group_comparison", "data": {"groups": [{"label": huge, "values": [1, 2, 3]}]}},
        {"figure_type": "kinetics_isotherm", "data": {"series": [{"label": huge, "x": [1, 2], "y": [1, 2]}]}},
    ]
    for spec in bad_specs:
        assert client.post("/api/figures/render", json={"spec": spec}).status_code == 400
        assert client.post("/api/figures/export-png", json={"spec": spec, "dpi": 150}).status_code == 400

    # Direct _segment_by_font call must also clamp huge strings safely
    segs = pub_figure._segment_by_font("A" * 4000, 18.0)
    assert sum(len(s[0]) for s in segs) <= pub_figure.MAX_LABEL_LEN


# --------------------------------------------------------------------------- #
# P2-1: compute_context_usage sets active_crystals=0 when auto_inject=False   #
# --------------------------------------------------------------------------- #

def test_20_p2_1_compute_context_usage_zero_crystals_when_auto_inject_off(isolated_env) -> None:
    proj = _make_project(isolated_env["tmp_path"], "P21 AutoInject")
    pid = proj["id"]
    crystals_mod.create_crystal(
        project_id=pid,
        status="verified",
        auto_recall=True,
        title="已核验结晶",
        content="FE = 96%",
    )
    storage.upsert_knowledge_card(
        project_id=pid,
        card_type="verified_finding",
        title="已核验卡片",
        summary="verified card",
        status="active",
        verification_source="human_confirmed",
    )
    conv = storage.create_conversation(title="Context Check", project_id=pid)

    # Enabled by default
    usage_on = harness.compute_context_usage(conv["id"])
    assert usage_on["auto_inject_knowledge"] is True
    assert usage_on["active_crystals"] == 1
    assert usage_on["active_knowledge_cards"] == 1

    # Disabled -> must match build_knowledge_context (returns "") and report 0 active_crystals
    storage.update_project_pipeline_record(pid, auto_inject_knowledge=False)
    assert project_hub.build_knowledge_context(pid, target="chat") == ""
    usage_off = harness.compute_context_usage(conv["id"])
    assert usage_off["auto_inject_knowledge"] is False
    assert usage_off["active_crystals"] == 0
    assert usage_off["active_knowledge_cards"] == 0
