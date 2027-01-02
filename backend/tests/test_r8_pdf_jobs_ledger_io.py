"""Round 8 Track 8B offline regression & contract tests.

Covers:
1. PDF normalized top-left block coordinates in `pdf_struct` & `lit_library` (`paper_chunks.bbox_json`),
   plus honest `coordinate_mode="text_only"` fallback and `/page-layout?page=N`.
2. `/pdf-safe` & `/api/files/pdf-preview` strict `.pdf` suffix + `%PDF-` magic + path traversal guards
   (streaming inline without `CSP: sandbox; default-src 'none'`).
3. `verify_cell_provenance` trust-escalation fix (`exact_substring` vs `token_overlap` `fuzzy_match=True`).
4. Lossless BibTeX / RIS / DOI-arXiv roundtrip, explicit degradation warnings, >500 export,
   and concurrent atomic dedup via `BEGIN IMMEDIATE`.
5. Zotero read-only paginated import (`start`/`limit`, skipped attachment/note counts, warnings).
6. PRISMA 2020 screening updates and 4-stage summary aggregation.
7. LLM `stream_options: {"include_usage": True}` auto-downgrade on 400/422 + per-base_url cache,
   cached & reasoning token capture (OpenAI + Anthropic), non-silent usage ledger errors,
   honest `provider_reported_calls` vs `estimated_calls` and `cost_status`, plus soft/hard budgets.
8. Persistent SQLite background jobs, orphan recovery (`running -> interrupted`, NO auto-replay),
   cooperative job cancellation, `event_bus.cancel_all_runs()`, and `/api/jobs/kill-all`.
9. R8H-BE backend hardening regression coverage (25+ usage logs non-truncation, today_global cross-session
   aggregation, 4KB polyglot blocking, SSRF redirect blocking, deduplicate=False, active_only=True,
   OpenAI sk-key detection, MAX_THINK_DEPTH, batched lineage staleness).
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import datetime
import inspect
import io
import json
import logging
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config as app_config  # noqa: E402
from app import storage  # noqa: E402
from app.agents import (  # noqa: E402
    citation_io,
    infra,
    job_runner,
    lit_library,
    llm_client,
    paper_audit,
    pdf_struct,
    quality_gate,
)
from app.config import ChatModelConfig, PrivacyConfig  # noqa: E402
from app.db import analysis_lineage, pdf_citations_jobs  # noqa: E402
from app.routers import r8_platform  # noqa: E402
from app.sse.bus import event_bus  # noqa: E402


def _build_r8_test_app() -> FastAPI:
    test_app = FastAPI(title="ProbeLab R8 Test App")
    test_app.include_router(r8_platform.router)
    return test_app


@pytest.fixture()
def r8_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    data_dir = (tmp_path / "r8_data").resolve()
    ws_dir = (data_dir / "workspaces").resolve()
    default_ws = (ws_dir / "default").resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    default_ws.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("PROBELAB_DATA_DIR", str(data_dir))
    monkeypatch.setattr(app_config, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(app_config, "CONFIG_PATH", data_dir / "config.json")
    monkeypatch.setattr(app_config, "WORKSPACES_DIR", ws_dir)
    monkeypatch.setattr(storage, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(storage, "DB_PATH", data_dir / "r8_test.sqlite3")
    monkeypatch.setattr(storage, "WORKSPACES_DIR", ws_dir)
    app_config.save_config(app_config.AppConfig(default_workspace=str(default_ws)))
    storage.init_db()
    pdf_citations_jobs.ensure_r8_schema()

    llm_client._NO_STREAM_OPTIONS_URLS.clear()
    job_runner._LIVE_TASKS.clear()
    job_runner._CANCEL_EVENTS.clear()
    event_bus._runs.clear()

    client = TestClient(_build_r8_test_app())
    return {
        "client": client,
        "data_dir": data_dir,
        "ws_dir": ws_dir,
        "default_ws": default_ws,
        "tmp_path": tmp_path,
    }


def _pdf_escape(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return escaped.encode("latin-1", errors="replace")


def _build_positioned_pdf(
    pages_items: list[list[tuple[float, float, float, str]]],
    *,
    width: float = 612.0,
    height: float = 792.0,
) -> bytes:
    writer = PdfWriter()
    font_obj = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    for items in pages_items:
        page = writer.add_blank_page(width=width, height=height)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_obj})}
        )
        ops = []
        for x, y, fs, txt in items:
            ops.append(
                b"BT /F1 "
                + f"{fs:.1f} Tf 1 0 0 1 {x:.1f} {y:.1f} Tm (".encode("ascii")
                + _pdf_escape(txt)
                + b") Tj ET\n"
            )
        stream = DecodedStreamObject()
        stream.set_data(b"".join(ops))
        page[NameObject("/Contents")] = stream
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _create_project(tmp_path: Path, name: str = "R8 Project") -> dict[str, Any]:
    cwd = (tmp_path / f"proj_{name.replace(' ', '_').lower()}").resolve()
    cwd.mkdir(parents=True, exist_ok=True)
    return storage.create_project(name=name, cwd=str(cwd))


# ---------------------------------------------------------------------------
# 1. PDF Normalized Block Coordinates & Page Layout API
# ---------------------------------------------------------------------------

def test_01_pdf_struct_blocks_clamped_top_left_and_two_column_order() -> None:
    items = [
        (80, 700, 14, "Catalytic Peroxymonosulfate Activation Overview"),
        (50, 620, 10, "LEFT_L1 Fe-N-C achieved high turnover."),
        (330, 620, 10, "RIGHT_R1 Operando XAS verified Fe-N4."),
        (50, 600, 10, "LEFT_L2 Rate constant was 0.45 min^-1."),
        (330, 600, 10, "RIGHT_R2 Five reuse cycles stayed stable."),
        (50, 580, 10, "LEFT_L3 EPR confirmed singlet oxygen."),
        (330, 580, 10, "RIGHT_R3 Iron leaching stayed < 0.08 mg/L."),
    ]
    pdf_bytes = _build_positioned_pdf([items])
    parsed = pdf_struct.parse_pdf_structured(pdf_bytes, include_blocks=True)
    pg = parsed["pages"][0]
    assert pg["page_width"] == 612.0
    assert pg["page_height"] == 792.0
    assert pg["is_two_column"] is True
    blocks = pg["blocks"]
    assert len(blocks) >= 3

    for blk in blocks:
        assert set(blk.keys()) == {"block_id", "page_number", "column", "section", "text", "bbox"}
        assert blk["page_number"] == 1
        x0, y0, x1, y1 = blk["bbox"]
        assert 0.0 <= x0 <= x1 <= 1.0
        assert 0.0 <= y0 <= y1 <= 1.0

    title_blk = next(b for b in blocks if "Catalytic Peroxymonosulfate" in b["text"])
    left_blk = next(b for b in blocks if "LEFT_L1" in b["text"])
    right_blk = next(b for b in blocks if "RIGHT_R1" in b["text"])
    # Top-left coordinates: title is above left/right columns, and left column is left of right column
    assert title_blk["bbox"][1] < left_blk["bbox"][1]
    assert left_blk["bbox"][2] < right_blk["bbox"][0]

    no_blocks = pdf_struct.parse_pdf_structured(pdf_bytes, include_blocks=False)
    assert "blocks" not in no_blocks["pages"][0]
    assert no_blocks["pages"][0]["page_width"] == 612.0


def test_02_ingest_persists_chunk_bbox_json_and_page_layout_endpoint(r8_env) -> None:
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "PDF Blocks")
    pdf_bytes = _build_positioned_pdf(
        [
            [
                (60, 680, 12, "1. Introduction"),
                (60, 650, 10, "Fe-N-C catalyst delivered 96.4% bisphenol A degradation in 30 min."),
            ],
            [
                (60, 680, 12, "2. Limitations"),
                (60, 650, 10, "Mild cobalt leaching occurred under strong acidic conditions."),
            ],
        ]
    )
    res = asyncio.run(
        lit_library.ingest_local_pdf(
            proj["id"],
            pdf_bytes,
            "blocks_demo.pdf",
            {"title": "Blocks Demo", "year": 2026},
        )
    )
    paper_id = res["paper"]["id"]
    assert res["coordinate_mode"] == "pdf_blocks"

    chunks = storage.list_paper_chunks(proj["id"], paper_id)
    fulltext_chunks = [c for c in chunks if c["source_scope"] == "fulltext"]
    assert fulltext_chunks
    for c in fulltext_chunks:
        bboxes = json.loads(c["bbox_json"])
        assert isinstance(bboxes, list) and len(bboxes) >= 1
        assert all(len(b["bbox"]) == 4 for b in bboxes)

    r_layout = client.get(f"/api/projects/{proj['id']}/library/papers/{paper_id}/page-layout?page=2")
    assert r_layout.status_code == 200
    body = r_layout.json()
    assert body["paper_id"] == paper_id
    assert body["page_number"] == 2
    assert body["page_count"] == 2
    assert body["page_width"] == 612.0
    assert body["page_height"] == 792.0
    assert body["coordinate_mode"] == "pdf_blocks"
    assert any("cobalt leaching" in b["text"] for b in body["blocks"])

    assert client.get(f"/api/projects/{proj['id']}/library/papers/{paper_id}/page-layout?page=99").status_code == 404


def test_03_text_only_fallback_never_fabricates_bboxes(r8_env, monkeypatch: pytest.MonkeyPatch) -> None:
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "Text Only Honest")

    # Simulate pdf_struct failure so _extract_pdf_pages falls back to text-only pypdf
    def _fail_struct(*_a, **_kw):
        raise RuntimeError("simulated structured failure")

    monkeypatch.setattr(pdf_struct, "parse_pdf_structured", _fail_struct)
    pdf_bytes = _build_positioned_pdf([[(72, 700, 11, "Plain pypdf fallback text line.")]])
    res = asyncio.run(
        lit_library.ingest_local_pdf(proj["id"], pdf_bytes, "fallback.pdf", {"title": "Fallback Paper"})
    )
    paper_id = res["paper"]["id"]
    assert res["coordinate_mode"] == "text_only"

    chunks = storage.list_paper_chunks(proj["id"], paper_id)
    assert all(json.loads(c["bbox_json"]) == [] for c in chunks)

    # Also drop local PDF so lazy re-parse cannot populate fake blocks
    Path(res["paper"]["local_pdf_path"]).unlink()
    r_layout = client.get(f"/api/projects/{proj['id']}/library/papers/{paper_id}/page-layout?page=1")
    assert r_layout.status_code == 200
    payload = r_layout.json()
    assert payload["coordinate_mode"] == "text_only"
    assert payload["blocks"] == []


# ---------------------------------------------------------------------------
# 2. Safe Inline PDF Streaming (`/pdf-safe` & `/api/files/pdf-preview`)
# ---------------------------------------------------------------------------

def test_04_pdf_safe_and_preview_enforce_magic_suffix_traversal_and_inline_headers(r8_env) -> None:
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "Safe PDF")
    proj_b = _create_project(r8_env["tmp_path"], "Other Project")
    pdf_bytes = _build_positioned_pdf([[(72, 700, 12, "Verified PDF Stream")]])

    ing = asyncio.run(
        lit_library.ingest_local_pdf(proj["id"], pdf_bytes, "clean_paper.pdf", {"title": "Safe PDF"})
    )
    paper_id = ing["paper"]["id"]

    # 1. Legitimate /pdf-safe inline response without sandbox CSP
    r_ok = client.get(f"/api/projects/{proj['id']}/library/papers/{paper_id}/pdf-safe")
    assert r_ok.status_code == 200
    assert r_ok.headers["content-type"].startswith("application/pdf")
    assert r_ok.headers["content-disposition"].startswith("inline;")
    assert r_ok.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" not in (r_ok.headers.get("content-security-policy") or "").lower()
    assert r_ok.content.startswith(b"%PDF-")

    # 2. Legitimate /api/files/pdf-preview inside default_workspace and project workspace
    ws_pdf = r8_env["default_ws"] / "sub" / "preview_ok.pdf"
    ws_pdf.parent.mkdir(parents=True, exist_ok=True)
    ws_pdf.write_bytes(pdf_bytes)
    r_prev = client.get("/api/files/pdf-preview?path=sub/preview_ok.pdf")
    assert r_prev.status_code == 200
    assert r_prev.headers["content-type"].startswith("application/pdf")
    assert r_prev.headers["content-disposition"].startswith("inline;")
    assert r_prev.headers["x-content-type-options"] == "nosniff"

    # 3. Non-.pdf extension rejected
    html_file = r8_env["default_ws"] / "evil.html"
    html_file.write_text("<script>alert(1)</script>", encoding="utf-8")
    assert client.get("/api/files/pdf-preview?path=evil.html").status_code == 400

    # 4. Fake .pdf (HTML/JS content & polyglot) rejected by %PDF- magic header check
    fake_pdf = r8_env["default_ws"] / "fake.pdf"
    fake_pdf.write_text("<script>alert(1)</script>", encoding="utf-8")
    assert client.get("/api/files/pdf-preview?path=fake.pdf").status_code == 400

    poly_pdf = r8_env["default_ws"] / "poly.pdf"
    poly_pdf.write_bytes(b"<html><body>%PDF-1.4</body></html>")
    assert client.get("/api/files/pdf-preview?path=poly.pdf").status_code == 400

    # 5. Directory traversal, UNC, outside path & tampered DB path blocked
    outside_pdf = r8_env["tmp_path"] / "outside_secret.pdf"
    outside_pdf.write_bytes(pdf_bytes)
    for bad_path in (
        "../../outside_secret.pdf",
        str(outside_pdf),
        r"\\attacker\share\evil.pdf",
        "C:drive_rel.pdf",
    ):
        r_bad = client.get("/api/files/pdf-preview", params={"path": bad_path})
        assert r_bad.status_code == 403, f"Expected 403 for {bad_path!r}, got {r_bad.status_code}"

    # Tamper local_pdf_path on paper to point outside project cwd -> 403
    storage.update_project_paper(proj["id"], paper_id, local_pdf_path=str(outside_pdf))
    assert client.get(f"/api/projects/{proj['id']}/library/papers/{paper_id}/pdf-safe").status_code == 403

    # Cross-project IDOR -> 404
    assert client.get(f"/api/projects/{proj_b['id']}/library/papers/{paper_id}/pdf-safe").status_code == 404


# ---------------------------------------------------------------------------
# 3. verify_cell_provenance Trust-Escalation Fix
# ---------------------------------------------------------------------------

def test_05_verify_cell_provenance_separates_exact_substring_from_token_overlap(r8_env) -> None:
    proj = _create_project(r8_env["tmp_path"], "Provenance Honesty")
    pdf_bytes = _build_positioned_pdf(
        [
            [
                (
                    60,
                    680,
                    10,
                    "Operando XPS confirmed Fe-N4 active sites delivered k_obs=0.46 min-1 with 99.1 percent bisphenol A removal.",
                )
            ]
        ]
    )
    ing = asyncio.run(lit_library.ingest_local_pdf(proj["id"], pdf_bytes, "prov.pdf", {"title": "Prov Paper"}))
    paper_id = ing["paper"]["id"]

    # 1. Exact normalized substring -> quote_verified=True & match_kind='exact_substring'
    exact = lit_library.verify_cell_provenance(
        proj["id"],
        paper_id,
        {
            "value": "99.1% removal",
            "exact_quote": "Fe-N4 active sites delivered k_obs=0.46 min-1 with 99.1 percent bisphenol A removal",
        },
    )
    assert exact["quote_verified"] is True
    assert exact["fuzzy_match"] is False
    assert exact["match_kind"] == "exact_substring"
    assert exact["match_score"] == 1.0
    assert exact["source_scope"] == "fulltext"
    assert exact["page_number"] == 1
    assert exact["coordinate_mode"] == "pdf_blocks"
    assert exact["matched_blocks"]

    # 2. High bag-of-words overlap (>= 0.72) but altered polarity/tokens -> MUST NOT set quote_verified=True!
    fuzzy = lit_library.verify_cell_provenance(
        proj["id"],
        paper_id,
        {
            "value": "fabricated negation",
            "exact_quote": "XPS confirmed Fe-N4 active sites never delivered bisphenol A removal percent",
        },
    )
    assert fuzzy["match_score"] >= 0.72
    assert fuzzy["quote_verified"] is False
    assert fuzzy["fuzzy_match"] is True
    assert fuzzy["match_kind"] == "token_overlap"
    assert fuzzy["source_scope"] == "unverified"
    assert "词袋" in fuzzy["verification_note"]

    # 3. Same words reversed/scrambled (100% token overlap, NOT a substring) -> STILL fuzzy, NOT verified!
    scrambled = lit_library.verify_cell_provenance(
        proj["id"],
        paper_id,
        {
            "value": "scrambled",
            "exact_quote": "removal A bisphenol percent 99.1 with sites active Fe-N4 confirmed XPS Operando",
        },
    )
    assert scrambled["quote_verified"] is False
    assert scrambled["fuzzy_match"] is True
    assert scrambled["match_kind"] == "token_overlap"

    # 4. Completely ungrounded -> none
    missing = lit_library.verify_cell_provenance(
        proj["id"],
        paper_id,
        {"value": "fake", "exact_quote": "Quantum superconductors achieved zero resistance at room temperature."},
    )
    assert missing["quote_verified"] is False
    assert missing["fuzzy_match"] is False
    assert missing["match_kind"] == "none"
    assert missing["match_score"] == 0.0
    assert missing["page_number"] is None


# ---------------------------------------------------------------------------
# 4. Lossless BibTeX / RIS / DOI-arXiv Roundtrip, Warnings & Concurrency
# ---------------------------------------------------------------------------

def test_06_bibtex_ris_doi_roundtrip_warnings_and_no_500_cap(r8_env) -> None:
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "Citation IO")
    pid = proj["id"]

    # Verify paper_audit delegates cleanly to citation_io
    bib_input = """
@inproceedings{Zhang2025Conf,
  title = {Single-Atom {Fe-N4} Electrocatalysis},
  author = {Zhang, Wei and Li, Ming},
  booktitle = {Proceedings of ICML Catalysis Workshop},
  volume = {42},
  number = {3},
  pages = {112--128},
  year = {2025},
  doi = {https://doi.org/10.1145/1234567.890123},
  eprint = {2501.09876}
}
@weirdtype{Weird2024,
  title = {Unusual Type Entry},
  author = {Doe, Jane},
  year = {2024}
}
"""
    assert paper_audit.parse_bibtex_entries(bib_input) == citation_io.parse_bibtex_entries(bib_input)

    r_bib = client.post(
        f"/api/projects/{pid}/library/import-citations",
        json={"content": bib_input, "format": "bibtex"},
    )
    assert r_bib.status_code == 200
    b_data = r_bib.json()
    assert b_data["imported_count"] == 2
    assert b_data["duplicate_count"] == 0
    assert any("@weirdtype" in w for w in b_data["warnings"])

    # Re-import duplicate -> duplicate_count=2, imported_count=0
    r_dup = client.post(
        f"/api/projects/{pid}/library/import-citations",
        json={"content": bib_input, "format": "auto"},
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["imported_count"] == 0
    assert r_dup.json()["duplicate_count"] == 2

    # Export BibTeX preserves @inproceedings, booktitle, volume, number, pages, doi, eprint
    r_exp_bib = client.get(f"/api/projects/{pid}/library/export-citations?format=bibtex")
    assert r_exp_bib.status_code == 200
    bib_out = r_exp_bib.text
    assert "@inproceedings{Zhang2025Conf," in bib_out
    assert "booktitle = {Proceedings of ICML Catalysis Workshop}" in bib_out
    assert "volume = {42}" in bib_out
    assert "number = {3}" in bib_out
    assert "pages = {112-128}" in bib_out
    assert "doi = {10.1145/1234567.890123}" in bib_out
    assert "eprint = {2501.09876}" in bib_out

    # Export RIS -> import into second project (lossless roundtrip)
    r_exp_ris = client.get(f"/api/projects/{pid}/library/export-citations?format=ris")
    assert r_exp_ris.status_code == 200
    ris_out = r_exp_ris.text
    assert "TY  - CONF" in ris_out
    assert "SP  - 112" in ris_out and "EP  - 128" in ris_out

    proj2 = _create_project(r8_env["tmp_path"], "RIS Target")
    ris_with_extra = ris_out + "\nTY  - JOUR\nTI  - Extra RIS Study\nZZ  - UnknownTag\nDO  - 10.1000/ris.001\n"
    r_ris_imp = client.post(
        f"/api/projects/{proj2['id']}/library/import-citations",
        json={"content": ris_with_extra, "format": "ris"},
    )
    assert r_ris_imp.status_code == 200
    ris_res = r_ris_imp.json()
    assert ris_res["imported_count"] == 3
    assert any("ZZ" in w for w in ris_res["warnings"])
    assert any("ER  -" in w for w in ris_res["warnings"])

    # Batch DOI/arXiv normalizer with invalid entry
    r_ids = client.post(
        f"/api/projects/{proj2['id']}/library/import-citations",
        json={
            "dois": [
                "https://doi.org/10.1021/acscatal.5c00001.",
                "https://arxiv.org/abs/2502.11111v2",
                "not_a_valid_identifier",
            ],
            "format": "doi_list",
        },
    )
    assert r_ids.status_code == 200
    id_res = r_ids.json()
    assert id_res["imported_count"] == 2
    assert id_res["skipped_count"] == 1

    # Verify RIS tag injection defense on export
    proj_inj = _create_project(r8_env["tmp_path"], "RIS Inj")
    pdf_citations_jobs.atomic_upsert_project_paper(
        proj_inj["id"],
        {
            "title": "Normal Title\nER  - \nTY  - BOOK\nTI  - Injected",
            "entry_type": "article",
            "authors": ["Alice"],
        },
    )
    safe_ris = citation_io.export_papers_to_ris(pdf_citations_jobs.list_all_project_papers(proj_inj["id"]))
    assert safe_ris.count("TY  - ") == 1
    assert safe_ris.count("ER  - ") == 1

    # Verify >500 papers BibTeX export no longer truncates at 500
    proj_bulk = _create_project(r8_env["tmp_path"], "Bulk 510")
    with storage.get_conn() as conn:
        for idx in range(510):
            conn.execute(
                """
                INSERT INTO project_papers
                (id, project_id, title, authors_json, year, journal, doi, arxiv_id, pmid, openalex_id,
                 abstract, oa_pdf_url, local_pdf_path, source_type, fulltext_status, page_count, chunk_count,
                 bibtex_key, tags_json, entry_type, volume, issue, pages, screening_stage, exclude_reason,
                 created_at, updated_at)
                VALUES (?, ?, ?, '["Author A"]', 2025, 'J. Test', ?, '', '', '', '', '', '', 'search', 'none', 0, 0,
                        ?, '[]', 'article', '', '', '', 'included', '', 1.0, 1.0)
                """,
                (f"bulk_{idx:04d}", proj_bulk["id"], f"Bulk Paper {idx}", f"10.1000/bulk.{idx}", f"Bulk{idx}"),
            )
    bulk_bib = lit_library.export_bibtex(proj_bulk["id"])
    assert bulk_bib.count("@article{") == 510


def test_07_concurrent_citation_import_atomic_dedup(r8_env) -> None:
    proj = _create_project(r8_env["tmp_path"], "Concurrent Import")
    bib = "\n".join(
        f"@article{{Key{i}, title={{Concurrent Study {i}}}, doi={{10.1021/conc.{i:03d}}}, year={{2026}}}}"
        for i in range(6)
    )

    def _worker() -> dict[str, Any]:
        return citation_io.import_citations_to_project(proj["id"], content=bib, fmt="bibtex")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = [f.result() for f in [pool.submit(_worker) for _ in range(6)]]

    total_imported = sum(r["imported_count"] for r in results)
    assert total_imported == 6
    papers = pdf_citations_jobs.list_all_project_papers(proj["id"])
    assert len(papers) == 6


# ---------------------------------------------------------------------------
# 5. Zotero Paginated Read-Only Import & PRISMA 2020 Screening
# ---------------------------------------------------------------------------

def test_08_zotero_paginated_import_reports_skipped_items_and_extended_fields(
    r8_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = _create_project(r8_env["tmp_path"], "Zotero Paged")

    page1 = [
        {
            "key": f"ZOT1_{i:03d}",
            "data": {
                "key": f"ZOT1_{i:03d}",
                "itemType": "conferencePaper" if i == 0 else "journalArticle",
                "title": f"Zotero Paper {i}",
                "creators": [{"firstName": "Wei", "lastName": "Zhang"}],
                "date": "2025-04",
                "publicationTitle": "ACS Catalysis" if i != 0 else "",
                "proceedingsTitle": "ICML" if i == 0 else "",
                "volume": "15",
                "issue": "2",
                "pages": "101-110",
                "DOI": f"10.1000/zot.{i:03d}",
                "abstractNote": "Abstract content",
            },
        }
        for i in range(100)
    ]
    page2 = [
        {"key": "ATT_1", "data": {"key": "ATT_1", "itemType": "attachment", "title": "PDF File"}},
        {"key": "NOTE_1", "data": {"key": "NOTE_1", "itemType": "note", "note": "Private note"}},
        *[
            {
                "key": f"ZOT2_{i:03d}",
                "data": {
                    "key": f"ZOT2_{i:03d}",
                    "itemType": "journalArticle",
                    "title": f"Zotero Paper {100 + i}",
                    "DOI": f"10.1000/zot.{100 + i:03d}",
                },
            }
            for i in range(23)
        ],
    ]
    seen_starts: list[int] = []

    class PagedZoteroClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            start = int((params or {}).get("start", 0))
            seen_starts.append(start)
            data = page1 if start == 0 else (page2 if start == 100 else [])
            return httpx.Response(
                200,
                json=data,
                headers={"Total-Results": "125"},
                request=httpx.Request("GET", url),
            )

    monkeypatch.setattr(lit_library.httpx, "AsyncClient", PagedZoteroClient)
    res = asyncio.run(lit_library.import_from_zotero(proj["id"]))
    assert res["ok"] is True
    assert seen_starts == [0, 100]
    assert res["pages_fetched"] == 2
    assert res["imported"] == 123
    assert res["skipped_attachments"] == 1
    assert res["skipped_notes"] == 1
    assert res["skipped_count"] == 2
    assert any("附件" in w and "笔记" in w for w in res["warnings"])
    first_paper = next(p for p in res["papers"] if p["bibtex_key"] == "ZOT1_000")
    assert first_paper["entry_type"] == "inproceedings"
    assert first_paper["volume"] == "15"
    assert first_paper["issue"] == "2"
    assert first_paper["pages"] == "101-110"


def test_09_prisma_screening_update_and_four_stage_summary(r8_env) -> None:
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "PRISMA 2020")
    pid = proj["id"]

    papers = [
        pdf_citations_jobs.atomic_upsert_project_paper(pid, {"title": f"PRISMA Study {i}", "doi": f"10.1000/pr.{i}"})[0]
        for i in range(6)
    ]

    assert client.patch(
        f"/api/projects/{pid}/library/papers/{papers[0]['id']}/screening",
        json={"screening_stage": "invalid_stage"},
    ).status_code == 400

    assert client.patch(
        f"/api/projects/{pid}/library/papers/{papers[0]['id']}/screening",
        json={"screening_stage": "identification"},
    ).status_code == 200
    assert client.patch(
        f"/api/projects/{pid}/library/papers/{papers[1]['id']}/screening",
        json={"screening_stage": "screening"},
    ).status_code == 200
    assert client.patch(
        f"/api/projects/{pid}/library/papers/{papers[2]['id']}/screening",
        json={"screening_stage": "eligibility"},
    ).status_code == 200
    assert client.patch(
        f"/api/projects/{pid}/library/papers/{papers[3]['id']}/screening",
        json={"screening_stage": "excluded", "exclude_reason": "非目标催化体系"},
    ).status_code == 200
    assert client.patch(
        f"/api/projects/{pid}/library/papers/{papers[4]['id']}/screening",
        json={"screening_stage": "excluded", "exclude_reason": "缺少定量数据"},
    ).status_code == 200
    # papers[5] stays default 'included'

    r_sum = client.get(f"/api/projects/{pid}/library/prisma-summary")
    assert r_sum.status_code == 200
    summary = r_sum.json()
    assert summary["total"] == 6
    assert summary["stages"] == {
        "identification": 1,
        "screening": 1,
        "eligibility": 1,
        "included": 1,
        "excluded": 2,
    }
    assert summary["funnel"]["identified"] == 6
    assert summary["funnel"]["included"] == 1
    assert summary["funnel"]["excluded"] == 2
    assert summary["exclude_reasons"] == {"非目标催化体系": 1, "缺少定量数据": 1}


# ---------------------------------------------------------------------------
# 6. LLM Ledger, stream_options 400 Downgrade, Cache/Reasoning Tokens & Budgets
# ---------------------------------------------------------------------------

def test_10_stream_options_400_auto_downgrade_cached_and_reasoning_tokens(
    r8_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "LLM Ledger")
    conv = storage.create_conversation(title="Ledger Conv", project_id=proj["id"])

    sent_payloads: list[dict[str, Any]] = []
    call_seq = 0

    class MockStreamResp:
        def __init__(self, status_code: int, body_bytes: bytes, content_type: str = "text/event-stream"):
            self.status_code = status_code
            self._body = body_bytes
            self.headers = {"content-type": content_type}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aread(self) -> bytes:
            return self._body

        async def aiter_lines(self):
            for ln in self._body.decode("utf-8").splitlines():
                yield ln

    sse_payload = (
        'data: {"choices":[{"delta":{"content":"Hello"},"finish_reason":null}]}\n\n'
        'data: {"choices":[],"usage":{"prompt_tokens":200,"completion_tokens":80,"total_tokens":280,'
        '"prompt_tokens_details":{"cached_tokens":120},"completion_tokens_details":{"reasoning_tokens":35}}}\n\n'
        "data: [DONE]\n\n"
    ).encode("utf-8")

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, headers=None, json=None):
            nonlocal call_seq
            call_seq += 1
            sent_payloads.append(dict(json or {}))
            if call_seq == 1:
                return MockStreamResp(
                    400,
                    b'{"error":{"message":"Unknown field: stream_options"}}',
                    content_type="application/json",
                )
            return MockStreamResp(200, sse_payload)

    monkeypatch.setattr(llm_client.httpx, "AsyncClient", FakeAsyncClient)

    cfg = ChatModelConfig(
        provider_type="openai",
        base_url="https://api.strict-compat.example/v1",
        api_key="sk-test-12345",
        model="gpt-4o",
    )
    priv = PrivacyConfig(mode="off")

    # First call: sends stream_options, gets 400, retries without stream_options, succeeds
    res1 = asyncio.run(
        llm_client.complete_chat(
            cfg,
            [{"role": "user", "content": "hi"}],
            stream=True,
            privacy_override=priv,
            usage_conversation_id=conv["id"],
            usage_project_id=proj["id"],
        )
    )
    assert res1.text == "Hello"
    assert res1.usage["cached_tokens"] == 120
    assert res1.usage["reasoning_tokens"] == 35
    assert "stream_options" in sent_payloads[0]
    assert "stream_options" not in sent_payloads[1]

    # Second call to same base_url: skips stream_options immediately (only 1 HTTP request)
    res2 = asyncio.run(
        llm_client.complete_chat(
            cfg,
            [{"role": "user", "content": "hi again"}],
            stream=True,
            privacy_override=priv,
            usage_conversation_id=conv["id"],
            usage_project_id=proj["id"],
        )
    )
    assert res2.text == "Hello"
    assert len(sent_payloads) == 3
    assert "stream_options" not in sent_payloads[2]

    # Also verify Anthropic cache tokens + non-silent log_model_usage failure visibility
    anthropic_sse = (
        'event: message_start\n'
        'data: {"type":"message_start","message":{"usage":{"input_tokens":150,"cache_read_input_tokens":300,"cache_creation_input_tokens":50}}}\n\n'
        'event: content_block_delta\n'
        'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"OK"}}\n\n'
        'event: message_delta\n'
        'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":45}}\n\n'
        'event: message_stop\n'
        'data: {"type":"message_stop"}\n\n'
    ).encode("utf-8")

    class FakeAnthropicClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, headers=None, json=None):
            return MockStreamResp(200, anthropic_sse)

    monkeypatch.setattr(llm_client.httpx, "AsyncClient", FakeAnthropicClient)
    anth_cfg = ChatModelConfig(
        provider_type="anthropic",
        base_url="https://api.anthropic.com",
        api_key="sk-ant-test",
        model="claude-sonnet-4-20250514",
    )
    res_ant = asyncio.run(
        llm_client.complete_chat(
            anth_cfg,
            [{"role": "user", "content": "test cache"}],
            stream=True,
            privacy_override=priv,
            usage_conversation_id=conv["id"],
            usage_project_id=proj["id"],
        )
    )
    assert res_ant.text == "OK"
    assert res_ant.usage["cached_tokens"] == 350
    assert res_ant.usage["cache_read_input_tokens"] == 300
    assert res_ant.usage["cache_creation_input_tokens"] == 50

    r_sum = client.get(f"/api/conversations/{conv['id']}/usage-summary")
    assert r_sum.status_code == 200
    usg = r_sum.json()
    assert usg["calls"] == 3
    assert usg["provider_reported_calls"] == 3
    assert usg["estimated_calls"] == 0
    assert usg["cached_tokens"] == 120 + 120 + 350
    assert usg["reasoning_tokens"] == 70
    assert usg["cost_status"] == "estimated_from_pricing_table"
    assert usg["cost_is_estimated"] is True

    # Verify HTTP 422 stream_options fallback + non-stream-options 400 does NOT downgrade/cache
    other_payloads: list[dict[str, Any]] = []
    other_seq = 0

    class Strict422Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, headers=None, json=None):
            nonlocal other_seq
            other_seq += 1
            other_payloads.append(dict(json or {}))
            if other_seq == 1:
                return MockStreamResp(
                    422,
                    b'{"detail":[{"msg":"Extra inputs are not permitted","loc":["body","stream_options"]}]}',
                    content_type="application/json",
                )
            return MockStreamResp(200, sse_payload)

    monkeypatch.setattr(llm_client.httpx, "AsyncClient", Strict422Client)
    cfg_422 = ChatModelConfig(
        provider_type="openai",
        base_url="https://api.strict-422.example/v1",
        api_key="sk-422",
        model="gpt-4o",
    )
    res_422 = asyncio.run(
        llm_client.complete_chat(cfg_422, [{"role": "user", "content": "422"}], stream=True, privacy_override=priv)
    )
    assert res_422.text == "Hello"
    assert "stream_options" in other_payloads[0]
    assert "stream_options" not in other_payloads[1]
    assert "https://api.strict-422.example/v1" in llm_client._NO_STREAM_OPTIONS_URLS

    class Context400Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, headers=None, json=None):
            return MockStreamResp(
                400,
                b'{"error":{"message":"context_length_exceeded"}}',
                content_type="application/json",
            )

    monkeypatch.setattr(llm_client.httpx, "AsyncClient", Context400Client)
    cfg_ctx = ChatModelConfig(
        provider_type="openai",
        base_url="https://api.ctx-err.example/v1",
        api_key="sk-ctx",
        model="gpt-4o",
    )
    with pytest.raises(ValueError, match="context_length_exceeded"):
        asyncio.run(llm_client.complete_chat(cfg_ctx, [{"role": "user", "content": "too long"}], stream=True, privacy_override=priv))
    assert "https://api.ctx-err.example/v1" not in llm_client._NO_STREAM_OPTIONS_URLS


def test_11_usage_log_error_visible_unknown_model_pricing_and_budgets(
    r8_env, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "Budget Ledger")
    conv_unknown = storage.create_conversation(title="Unknown Pricing", project_id=proj["id"])
    conv_empty = storage.create_conversation(title="No Usage", project_id=proj["id"])

    # Empty conversation -> no_usage
    r_empty = client.get(f"/api/conversations/{conv_empty['id']}/usage-summary")
    assert r_empty.status_code == 200
    assert r_empty.json()["cost_status"] == "no_usage"
    assert r_empty.json()["estimated_cost_usd"] == 0.0

    # Unknown model + heuristic fallback -> estimated_calls=1, unknown_model_pricing, $0.0 (never fake price!)
    infra.log_model_usage(
        model="custom-proprietary-v99",
        conversation_id=conv_unknown["id"],
        project_id=proj["id"],
        usage=None,
        fallback_prompt_text="Estimate prompt tokens here",
        fallback_output_text="Estimate output tokens here",
    )
    r_unk = client.get(f"/api/conversations/{conv_unknown['id']}/usage-summary")
    assert r_unk.status_code == 200
    unk = r_unk.json()
    assert unk["estimated_calls"] == 1
    assert unk["provider_reported_calls"] == 0
    assert unk["cost_status"] == "unknown_model_pricing"
    assert unk["estimated_cost_usd"] == 0.0

    # Budget validation & soft/hard checks
    assert client.put(
        f"/api/projects/{proj['id']}/budget",
        json={"period": "monthly", "soft_usd": 5.0, "hard_usd": 2.0},
    ).status_code == 400

    r_put = client.put(
        f"/api/projects/{proj['id']}/budget",
        json={"period": "monthly", "soft_usd": 0.01, "hard_usd": 0.02},
    )
    assert r_put.status_code == 200
    assert r_put.json()["allowed"] is True

    # Log $0.015 (1500 out tokens @ $10/1M for gpt-4o) -> soft_exceeded=True, hard_exceeded=False
    infra.log_model_usage(
        model="gpt-4o",
        project_id=proj["id"],
        usage={"prompt_tokens": 0, "completion_tokens": 1500, "total_tokens": 1500},
    )
    b_soft = client.get(f"/api/projects/{proj['id']}/budget").json()
    assert b_soft["soft_exceeded"] is True
    assert b_soft["hard_exceeded"] is False
    assert b_soft["allowed"] is True
    assert b_soft["status"] == "soft_exceeded"

    # Log another $0.01 -> spent >= $0.02 -> hard_exceeded=True, allowed=False
    infra.log_model_usage(
        model="gpt-4o",
        project_id=proj["id"],
        usage={"prompt_tokens": 0, "completion_tokens": 1000, "total_tokens": 1000},
    )
    b_hard = client.get(f"/api/projects/{proj['id']}/budget").json()
    assert b_hard["hard_exceeded"] is True
    assert b_hard["allowed"] is False
    assert b_hard["status"] == "hard_exceeded"

    # Subsequent complete_chat on this project MUST be blocked before network call
    with pytest.raises(infra.BudgetExceededError):
        asyncio.run(
            llm_client.complete_chat(
                ChatModelConfig(api_key="sk-test", model="gpt-4o"),
                [{"role": "user", "content": "blocked?"}],
                usage_project_id=proj["id"],
            )
        )

    # Verify non-silent error handling when log_model_usage fails
    class MockOkResp:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aread(self):
            return json.dumps(
                {
                    "choices": [{"message": {"content": "Reply"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                }
            ).encode("utf-8")

    class OkHttpClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            return MockOkResp()

    monkeypatch.setattr(llm_client.httpx, "AsyncClient", OkHttpClient)
    monkeypatch.setattr(infra, "log_model_usage", lambda **_kw: (_ for _ in ()).throw(RuntimeError("sqlite disk full")))
    proj_clean = _create_project(r8_env["tmp_path"], "Clean Budget")
    with caplog.at_level(logging.WARNING):
        res_err = asyncio.run(
            llm_client.complete_chat(
                ChatModelConfig(api_key="sk-test", model="gpt-4o"),
                [{"role": "user", "content": "hi"}],
                stream=False,
                privacy_override=PrivacyConfig(mode="off"),
                usage_project_id=proj_clean["id"],
            )
        )
    assert "sqlite disk full" in res_err.usage_log_error
    assert any("sqlite disk full" in rec.getMessage() for rec in caplog.records)


# ---------------------------------------------------------------------------
# 7. Background Job Queue, Orphan Recovery (No Replay) & Global Kill Switch
# ---------------------------------------------------------------------------

def test_12_orphan_recovery_never_replays_and_kill_switch_cancels_runs_and_jobs(r8_env) -> None:
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "Jobs & Kill")

    # Seed an orphaned `running` costly LLM job directly in SQLite
    orphan = job_runner.create_job(
        project_id=proj["id"],
        job_type="matrix_generate",
        title="Orphaned LLM Matrix",
        may_incur_llm_cost=True,
    )
    pdf_citations_jobs.update_job_record(orphan["id"], status="running", started_at=100.0)

    rec = job_runner.recover_orphaned_jobs()
    assert rec["recovered_count"] == 1
    assert rec["replayed_count"] == 0
    assert orphan["id"] in rec["recovered_job_ids"]
    after_orphan = job_runner.get_job(orphan["id"])
    assert after_orphan["status"] == "interrupted"
    assert "严禁自动重放" in after_orphan["error"]

    # Seed pending & running jobs + active SSE runs and test single cancel & global kill-all
    async def _exercise_async() -> None:
        started_ev = asyncio.Event()

        async def _long_runner(ctx: job_runner.JobContext) -> dict[str, Any]:
            started_ev.set()
            for idx in range(50):
                ctx.update_progress(idx / 50.0, f"step {idx}")
                await asyncio.sleep(0.05)
            return {"done": True}

        job_run = job_runner.submit_job(
            project_id=proj["id"],
            job_type="fulltext_index",
            title="Running Job To Cancel",
            runner=_long_runner,
        )
        await asyncio.wait_for(started_ev.wait(), timeout=2.0)

        r_cancel = client.post(f"/api/jobs/{job_run['id']}/cancel")
        assert r_cancel.status_code == 200
        assert r_cancel.json()["job"]["status"] == "cancelled"
        assert r_cancel.json()["job"]["cancel_requested"] is True
        await asyncio.sleep(0.05)
        assert job_runner.get_job(job_run["id"])["status"] == "cancelled"

        # Now spawn two active SSE runs + pending job + running job -> invoke kill-all
        s1 = event_bus.start_run("conv_kill_1", "run_1", "msg_1")
        s2 = event_bus.start_run("conv_kill_2", "run_2", "msg_2")
        started_2 = asyncio.Event()

        async def _long_runner_2(ctx: job_runner.JobContext) -> dict[str, Any]:
            started_2.set()
            await asyncio.sleep(5.0)
            return {}

        pending_job = job_runner.create_job(project_id=proj["id"], job_type="batch", title="Queued Job")
        running_job_2 = job_runner.submit_job(
            project_id=proj["id"],
            job_type="batch",
            title="Running Job 2",
            runner=_long_runner_2,
        )
        await asyncio.wait_for(started_2.wait(), timeout=2.0)

        r_kill = client.post("/api/jobs/kill-all")
        assert r_kill.status_code == 200
        kill_data = r_kill.json()
        assert kill_data["ok"] is True
        assert kill_data["cancelled_runs"] == 2
        assert kill_data["cancelled_jobs"] >= 2
        assert pending_job["id"] in kill_data["cancelled_job_ids"]
        assert running_job_2["id"] in kill_data["cancelled_job_ids"]
        assert s1.cancel_event.is_set()
        assert s2.cancel_event.is_set()

        event_bus.finish_run("conv_kill_1", "stopped")
        event_bus.finish_run("conv_kill_2", "stopped")
        await asyncio.sleep(0.05)

    asyncio.run(_exercise_async())

    r_list = client.get(f"/api/jobs?project_id={proj['id']}")
    assert r_list.status_code == 200
    assert r_list.json()["total"] >= 4
    assert client.post("/api/jobs/nonexistent_job/cancel").status_code == 404


# ---------------------------------------------------------------------------
# 9. R8H-BE Backend Hardening Regression Tests (P0/P1)
# ---------------------------------------------------------------------------


def test_13_today_global_full_usage_aggregation_not_truncated(r8_env) -> None:
    """P0: 25+ 条 usage 日志不被 recent[:20] 截断，且 today_global 跨会话聚合精确区分实测/估算/未定价。"""
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "Today Global Proj")
    conv1 = storage.create_conversation(title="Conv1", project_id=proj["id"])
    conv2 = storage.create_conversation(title="Conv2", project_id=proj["id"])
    conv3 = storage.create_conversation(title="Conv3", project_id=proj["id"])

    # conv1: 22 provider calls (exceeds recent[:20]) + 3 estimated calls = 25 calls
    for _ in range(22):
        infra.log_model_usage(
            model="gpt-4o",
            conversation_id=conv1["id"],
            project_id=proj["id"],
            usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        )
    est_total_per_call = 0
    for _ in range(3):
        rec = infra.log_model_usage(
            model="gpt-4o",
            conversation_id=conv1["id"],
            project_id=proj["id"],
            usage=None,
            fallback_prompt_text="a" * 240,
            fallback_output_text="b" * 160,
        )
        est_total_per_call = int(rec["total_tokens"])
    assert est_total_per_call > 0
    # conv2: 4 provider calls
    for _ in range(4):
        infra.log_model_usage(
            model="gpt-4o",
            conversation_id=conv2["id"],
            project_id=proj["id"],
            usage={"prompt_tokens": 200, "completion_tokens": 100, "total_tokens": 300},
        )
    # conv3: 1 unpriced cloud model call
    infra.log_model_usage(
        model="custom-unpriced-research-llm",
        conversation_id=conv3["id"],
        project_id=proj["id"],
        usage={"prompt_tokens": 400, "completion_tokens": 100, "total_tokens": 500},
    )

    r_sum1 = client.get(f"/api/conversations/{conv1['id']}/usage-summary")
    assert r_sum1.status_code == 200
    usg1 = r_sum1.json()

    # Session summary must reflect all 25 calls (NOT truncated to 20)
    assert len(usg1["recent"]) == 20
    assert usg1["calls"] == 25
    assert usg1["provider_reported_calls"] == 22
    assert usg1["estimated_calls"] == 3
    assert usg1["provider_tokens"] == 22 * 150
    assert usg1["estimated_tokens"] == 3 * est_total_per_call
    assert usg1["total_tokens"] == 22 * 150 + 3 * est_total_per_call
    assert usg1["unpriced_calls"] == 0

    # today_global aggregates ALL 3 conversations (30 calls total)
    assert "today_global" in usg1
    assert "today_conversation" in usg1
    tg = usg1["today_global"]
    tc = usg1["today_conversation"]

    assert tg["total_calls"] == 30
    assert tg["provider_tokens"] == 22 * 150 + 4 * 300 + 500  # 5000
    assert tg["estimated_tokens"] == 3 * est_total_per_call
    assert tg["total_tokens"] == 5000 + 3 * est_total_per_call
    assert tg["unpriced_calls"] == 1
    assert tg["cost_status"] == "unknown_model_pricing"

    # today_conversation reflects only conv1 and is strictly less than today_global
    assert tc["total_calls"] == 25
    assert tc["provider_tokens"] == 22 * 150
    assert tc["estimated_tokens"] == 3 * est_total_per_call
    assert tc["unpriced_calls"] == 0
    assert tg["provider_tokens"] > tc["provider_tokens"]


def test_14_polyglot_4kb_bytes_interception(r8_env) -> None:
    """P0: Polyglot 检测扩展至 4096 字节，捕获超过 512 字节偏移处的 <?xml, <!ENTITY, <math 等标签。"""
    client = r8_env["client"]
    pad_over_512 = b"%" + b"x" * 1024 + b"\n"

    cases = [
        ("polyglot_xml.pdf", b"%PDF-1.4\n" + pad_over_512 + b"<?xml version='1.0'?><root/>"),
        ("polyglot_entity.pdf", b"%PDF-1.4\n" + pad_over_512 + b"<!ENTITY xxe SYSTEM 'file:///etc/passwd'>"),
        ("polyglot_math.pdf", b"%PDF-1.4\n" + pad_over_512 + b"<math xmlns='http://www.w3.org/1998/Math/MathML'/>"),
    ]
    for fname, payload in cases:
        ws_pdf = r8_env["default_ws"] / fname
        ws_pdf.write_bytes(payload)
        r = client.get(f"/api/files/pdf-preview?path={fname}")
        assert r.status_code == 400, f"Expected 400 for {fname}, got {r.status_code}: {r.text}"
        assert "未通过 %PDF- 魔数安全校验" in r.json()["detail"]

    # Missing file inside workspace still returns 404 (not 400)
    r_missing = client.get("/api/files/pdf-preview?path=does_not_exist_14.pdf")
    assert r_missing.status_code == 404


def test_15_ssrf_redirect_block_localhost_169_254(r8_env, monkeypatch: pytest.MonkeyPatch) -> None:
    """P0: SSRF 重定向防护 - follow_redirects=False 手动校验跳转，拦截 127.0.0.1 / 169.254.169.254 / 超限跳转。"""
    assert lit_library._is_safe_redirect_url("http://127.0.0.1:8080/redirect") is False
    assert lit_library._is_safe_redirect_url("http://169.254.169.254/latest/meta-data/") is False
    assert lit_library._is_safe_redirect_url("http://localhost:23119/api/") is False
    assert lit_library._is_safe_redirect_url("http://[::1]/secret") is False
    assert lit_library._is_safe_redirect_url("http://user:pass@example.com/a.pdf") is False
    assert lit_library._is_safe_redirect_url("https://example.com/paper.pdf") is True

    # End-to-end redirect test through _download_pdf using httpx.MockTransport
    monkeypatch.setattr(lit_library.fulltext, "download_academic_pdf", None, raising=False)
    monkeypatch.setattr(lit_library, "_validate_resolved_host_ips", lambda _url: None)

    hit_urls: list[str] = []

    def _make_client_factory(target_location: str):
        def _handler(request: httpx.Request) -> httpx.Response:
            hit_urls.append(str(request.url))
            if str(request.url) == "https://public.example.org/start.pdf":
                return httpx.Response(302, headers={"Location": target_location}, request=request)
            return httpx.Response(200, content=b"%PDF-1.4\nINTERNAL_SECRET", request=request)

        transport = httpx.MockTransport(_handler)
        real_async_client = httpx.AsyncClient

        def _factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real_async_client(*args, **kwargs)

        return _factory

    for evil_redirect in (
        "http://127.0.0.1:8080/admin.pdf",
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost:23119/api/users/0/items",
    ):
        hit_urls.clear()
        monkeypatch.setattr(lit_library.httpx, "AsyncClient", _make_client_factory(evil_redirect))
        with pytest.raises(ValueError, match="已拦截重定向"):
            asyncio.run(lit_library._download_pdf("https://public.example.org/start.pdf"))
        assert hit_urls == ["https://public.example.org/start.pdf"], f"Internal URL was fetched: {hit_urls}"


def test_16_deduplicate_false_allows_duplicates(r8_env) -> None:
    """P1: deduplicate=False 参数允许导入重复题录，默认 deduplicate=True 去重。"""
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "Dedup Test")

    bib = "@article{Key2024, title={Duplicate Study}, doi={10.1000/dup.1}, year={2024}}"

    r1 = client.post(
        f"/api/projects/{proj['id']}/library/import-citations",
        json={"content": bib, "format": "bibtex", "deduplicate": True},
    )
    assert r1.status_code == 200
    assert r1.json()["imported_count"] == 1
    assert r1.json()["duplicate_count"] == 0

    r_dup = client.post(
        f"/api/projects/{proj['id']}/library/import-citations",
        json={"content": bib, "format": "bibtex", "deduplicate": True},
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["imported_count"] == 0
    assert r_dup.json()["duplicate_count"] == 1

    r2 = client.post(
        f"/api/projects/{proj['id']}/library/import-citations",
        json={"content": bib, "format": "bibtex", "deduplicate": False},
    )
    assert r2.status_code == 200
    assert r2.json()["imported_count"] == 1
    assert r2.json()["duplicate_count"] == 0


def test_17_active_only_true_filters_jobs(r8_env) -> None:
    """P1: active_only=true 严格仅返回 pending/running 状态的活跃任务，排除 done/cancelled。"""
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "Active Jobs")

    pending = job_runner.create_job(project_id=proj["id"], job_type="test", title="Pending Job")
    running = job_runner.create_job(project_id=proj["id"], job_type="test", title="Running Job")
    pdf_citations_jobs.update_job_record(running["id"], status="running")
    done_job = job_runner.create_job(project_id=proj["id"], job_type="test", title="Done Job")
    pdf_citations_jobs.update_job_record(done_job["id"], status="done")
    cancelled_job = job_runner.create_job(project_id=proj["id"], job_type="test", title="Cancelled Job")
    pdf_citations_jobs.update_job_record(cancelled_job["id"], status="cancelled")

    r_active = client.get(f"/api/jobs?project_id={proj['id']}&active_only=true")
    assert r_active.status_code == 200
    active_ids = {j["id"] for j in r_active.json()["jobs"]}
    assert active_ids == {pending["id"], running["id"]}
    assert r_active.json()["active_count"] == 2

    # queued alias maps to pending cleanly
    r_queued = client.get(f"/api/jobs?project_id={proj['id']}&status=queued")
    assert r_queued.status_code == 200
    assert {j["id"] for j in r_queued.json()["jobs"]} == {pending["id"]}

    # invalid status in comma list rejected
    assert client.get(f"/api/jobs?project_id={proj['id']}&status=pending,bogus").status_code == 400


def test_18_openai_sk_key_detection(r8_env) -> None:
    """P1: OpenAI sk-... / sk-proj-... 密钥正则检出。"""
    pattern = quality_gate._SECRET_PATTERNS[0][1]

    assert pattern.search("sk-proj-abcdefgh") is not None
    assert pattern.search("sk-proj-abcdefghijklmnopqrstuvwx") is not None
    assert pattern.search("sk-abcdefghijklmnopqrst123456") is not None
    assert pattern.search("sk-short") is None
    assert pattern.search("sk-abc") is None


def test_19_streaming_think_parser_depth_limit() -> None:
    """P1: StreamingThinkParser MAX_THINK_DEPTH=10 嵌套保护及 flush 重置。"""
    assert llm_client.StreamingThinkParser.MAX_THINK_DEPTH == 10

    parser = llm_client.StreamingThinkParser()
    nested_ok = "<think>" * 3 + "deep_reasoning" + "</think>" * 3 + "final_answer"
    text_delta, think_delta = parser.feed(nested_ok)
    assert "deep_reasoning" in think_delta
    assert "final_answer" in text_delta
    assert parser._depth == 0
    assert parser.in_think is False

    # Exceed MAX_THINK_DEPTH (11 nested opens) -> safely exits think state without crashing
    parser2 = llm_client.StreamingThinkParser()
    overflow = "<think>" * 11 + "overflow_tail"
    text2, _think2 = parser2.feed(overflow)
    assert "overflow_tail" in text2
    assert parser2._depth == 0
    assert parser2.in_think is False

    parser2.flush()
    assert parser2._depth == 0


def test_20_multipart_deduplicate_parameter(r8_env) -> None:
    """P1: multipart/form-data 上传题录时 deduplicate=false 正确透传至 citation_io。"""
    client = r8_env["client"]
    proj = _create_project(r8_env["tmp_path"], "Multipart Dedup")
    bib_bytes = b"@article{Key2024, title={Multipart Test}, doi={10.1000/multipart.1}, year={2024}}\n"

    r1 = client.post(
        f"/api/projects/{proj['id']}/library/import-citations",
        files={"file": ("refs.bib", bib_bytes, "application/x-bibtex")},
        data={"format": "bibtex", "deduplicate": "true"},
    )
    assert r1.status_code == 200
    assert r1.json()["imported_count"] == 1

    r2 = client.post(
        f"/api/projects/{proj['id']}/library/import-citations",
        files={"file": ("refs.bib", bib_bytes, "application/x-bibtex")},
        data={"format": "bibtex", "deduplicate": "false"},
    )
    assert r2.status_code == 200
    assert r2.json()["imported_count"] == 1
    assert r2.json()["duplicate_count"] == 0


def test_21_infra_aggregate_functions_exist(r8_env) -> None:
    """验证 pdf_citations_jobs 聚合函数存在且对空表返回准确零值结构。"""
    assert hasattr(pdf_citations_jobs, "aggregate_usage_logs_since")
    assert hasattr(pdf_citations_jobs, "aggregate_usage_logs_for_conversation")

    result = pdf_citations_jobs.aggregate_usage_logs_since(0.0)
    assert isinstance(result, dict)
    for key in (
        "provider_tokens",
        "estimated_tokens",
        "total_tokens",
        "total_calls",
        "unpriced_calls",
        "estimated_cost_usd",
    ):
        assert key in result
    assert result["total_calls"] == 0
    assert result["provider_tokens"] == 0
    assert result["estimated_tokens"] == 0


def test_22_analysis_lineage_batch_limit_exist(r8_env) -> None:
    """验证 analysis_lineage.mark_dependents_stale 分批更新参数及实际多批执行正确性。"""
    sig = inspect.signature(analysis_lineage.mark_dependents_stale)
    params = list(sig.parameters.keys())
    assert "batch_size" in params
    assert "max_updates" in params

    proj = _create_project(r8_env["tmp_path"], "Batch Lineage")
    pid = proj["id"]
    for idx in range(5):
        analysis_lineage.record_lineage_edge(
            project_id=pid,
            source_kind="analysis_run",
            source_id="run_batch_src",
            source_label="Dataset Batch",
            target_kind="paper_figure",
            target_id=f"fig_{idx}",
            target_label=f"fig:batch_{idx}",
            recorded_source_sha256="a" * 64,
        )

    # First mark at most 3 edges with batch_size=2
    updated_first = analysis_lineage.mark_dependents_stale(
        source_kind="analysis_run",
        source_id="run_batch_src",
        current_sha256="b" * 64,
        project_id=pid,
        batch_size=2,
        max_updates=3,
    )
    assert updated_first == 3

    # Full pass marks all 5 edges cleanly across 3 batches of size 2
    updated_all = analysis_lineage.mark_dependents_stale(
        source_kind="analysis_run",
        source_id="run_batch_src",
        current_sha256="b" * 64,
        project_id=pid,
        batch_size=2,
        max_updates=100,
    )
    assert updated_all == 5
