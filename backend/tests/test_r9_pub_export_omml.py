"""Round 9 Track 9C offline verification suite:
1. Pure-Python LaTeX math -> native Word OMML (`omml_math.py`) + DOCX ZIP/XML roundtrip,
   XML-injection escaping (`<`, `>`, `&`), 200-level nesting DoS guard, and
   `extract_math_segments` accuracy across `$...$`, `\\(...\\)`, `$$...$$`, `\\[...\\]`,
   escaped `\\$`, currencies, and Markdown/LaTeX code blocks.
2. Publication pre-export gate (`pub_export_gate.py`): 300-DPI real image header physics
   (85 mm single-column / 170 mm double-column), 72-DPI & missing figure detection,
   upstream `analysis_run` / `crystal` stale lineage blocking & acknowledgement recovery,
   IDOR protection, and sanitized `export_audit_manifest.json` generation.
3. Large 520-paper `.probelab.zip` archive roundtrip consistency & performance stress test,
   explicitly exposing legacy `limit=500` truncation points for Track 9D remediation.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
from pathlib import Path
import re
import sys
import time
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

from docx import Document
from PIL import Image
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config as app_config  # noqa: E402
from app import crystals as crystals_mod  # noqa: E402
from app import storage  # noqa: E402
from app.agents import omml_math, project_archive, pub_export_gate, quality_gate  # noqa: E402
from app.db import analysis_lineage, pdf_citations_jobs  # noqa: E402

M_NS = omml_math.MATH_NS


@pytest.fixture()
def r9_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolated temporary PROBELAB_DATA_DIR & SQLite database."""
    data_dir = (tmp_path / "r9_data").resolve()
    ws_dir = (data_dir / "workspaces").resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    ws_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("PROBELAB_DATA_DIR", str(data_dir))
    monkeypatch.setattr(app_config, "DATA_ROOT", data_dir)
    monkeypatch.setattr(app_config, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(app_config, "WORKSPACES_DIR", ws_dir)
    monkeypatch.setattr(app_config, "CONFIG_PATH", data_dir / "config.json")
    monkeypatch.setattr(storage, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(storage, "DB_PATH", data_dir / "deeplab.sqlite3")
    monkeypatch.setattr(storage, "WORKSPACES_DIR", ws_dir)

    storage.init_db()
    analysis_lineage.init_analysis_lineage_tables()
    return {"data_dir": data_dir, "ws_dir": ws_dir, "tmp_path": tmp_path}


def _make_project(tmp_path: Path, name: str) -> dict[str, Any]:
    cwd = (tmp_path / f"ws_{re.sub(r'[^a-z0-9]+', '_', name.lower())}").resolve()
    cwd.mkdir(parents=True, exist_ok=True)
    return storage.create_project(name=name, cwd=str(cwd), description=name)


def _save_raster_figure(
    path: Path,
    *,
    width_px: int,
    height_px: int,
    fmt: str = "PNG",
    dpi: tuple[int, int] | None = (300, 300),
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (width_px, height_px), color=(240, 245, 250))
    kwargs: dict[str, Any] = {"format": fmt}
    if dpi is not None:
        kwargs["dpi"] = dpi
    im.save(path, **kwargs)


def _collect_omml_text(el: ET.Element) -> str:
    return "".join((t.text or "") for t in el.findall(f".//{{{M_NS}}}t"))


# ---------------------------------------------------------------------------
# 1. Native Word OMML Math Engine Tests
# ---------------------------------------------------------------------------

def test_01_omml_docx_roundtrip_core_constructs_and_scientific_notation() -> None:
    expressions: list[tuple[str, bool]] = [
        (r"\frac{-b \pm \sqrt{b^2 - 4ac}}{2a}", True),
        (r"\sqrt[3]{x_i^2 + y_j}", False),
        (r"\sum_{i=1}^{n} x_i + \int_0^\infty e^{-x}\,dx", True),
        (r"\left( \frac{\alpha + \beta}{\Gamma} \right) \leq \Omega \approx \infty \rightarrow \partial", False),
        (r"\text{Fe-N}_4:\ k_1 = 0.45\ \mathrm{min}^{-1},\ R^2 = 0.998,\ \mathbf{H}_2\mathbf{O}", False),
        (r"\vec{v} + \hat{x} + \bar{y} + \lim_{x \to 0} \frac{\sin x}{x}", False),
    ]

    doc = Document()
    for expr, is_display in expressions:
        standalone_xml = omml_math.latex_to_omml_xml(expr, display=is_display)
        parsed = ET.fromstring(standalone_xml)
        expected_root = f"{{{M_NS}}}oMathPara" if is_display else f"{{{M_NS}}}oMath"
        assert parsed.tag == expected_root

        para = doc.add_paragraph()
        ok = omml_math.append_omml_to_paragraph(para, expr, display=is_display)
        assert ok is True

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    with zipfile.ZipFile(buf, "r") as zf:
        assert "word/document.xml" in zf.namelist()
        doc_xml_str = zf.read("word/document.xml").decode("utf-8")

    root = ET.fromstring(doc_xml_str)
    assert len(root.findall(f".//{{{M_NS}}}oMath")) >= len(expressions)
    assert len(root.findall(f".//{{{M_NS}}}oMathPara")) == 2
    assert len(root.findall(f".//{{{M_NS}}}f")) >= 3
    assert len(root.findall(f".//{{{M_NS}}}sSup")) >= 4
    assert len(root.findall(f".//{{{M_NS}}}sSub")) >= 3
    assert len(root.findall(f".//{{{M_NS}}}sSubSup")) >= 1
    assert len(root.findall(f".//{{{M_NS}}}rad")) == 2
    assert len(root.findall(f".//{{{M_NS}}}nary")) == 2
    assert len(root.findall(f".//{{{M_NS}}}d")) >= 1
    assert len(root.findall(f".//{{{M_NS}}}acc")) >= 3
    assert len(root.findall(f".//{{{M_NS}}}limLow")) >= 1

    full_math_text = _collect_omml_text(root)
    for expected_char in ("α", "β", "Γ", "Ω", "±", "≤", "≈", "∞", "→", "∂", "Fe-N", "min", "0.998"):
        assert expected_char in full_math_text

    nary_chrs = {el.get(f"{{{M_NS}}}val") for el in root.findall(f".//{{{M_NS}}}naryPr/{{{M_NS}}}chr")}
    assert {"∑", "∫"} <= nary_chrs


def test_02_omml_xml_escaping_prevents_xml_injection() -> None:
    malicious_expr = r"a < b & c > d + \text{<script>alert(1)</script> & x=\"1\"}"
    xml_out = omml_math.latex_to_omml_xml(malicious_expr, display=False)
    # Must parse strictly as valid XML with zero injected elements
    root = ET.fromstring(xml_out)
    assert root.find(".//script") is None
    decoded_text = _collect_omml_text(root)
    assert "<" in decoded_text
    assert ">" in decoded_text
    assert "&" in decoded_text
    assert "<script>alert(1)</script>" in decoded_text

    # Also verify control chars are stripped safely and DOCX saves cleanly
    doc = Document()
    para = doc.add_paragraph()
    assert omml_math.append_omml_to_paragraph(para, "x\x00 + y < z & w > 0", display=False) is True
    buf = io.BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf, "r") as zf:
        ET.fromstring(zf.read("word/document.xml"))


def test_03_omml_deep_nesting_200_layers_triggers_guard_and_honest_fallback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    deep_braces = "{" * 200 + "x" + "}" * 200
    deep_fracs = (r"\frac{1}{" * 200) + "x" + ("}" * 200)

    for payload in (deep_braces, deep_fracs):
        with pytest.raises(omml_math.OmmlDepthError):
            omml_math.latex_to_omml_xml(payload, display=False)

    doc = Document()
    with caplog.at_level(logging.WARNING, logger="app.agents.omml_math"):
        p1 = doc.add_paragraph()
        assert omml_math.append_omml_to_paragraph(p1, deep_braces, display=False) is False
        p2 = doc.add_paragraph()
        assert omml_math.append_omml_to_paragraph(p2, deep_fracs, display=True) is False

    assert len(caplog.records) >= 2
    assert "x" in p1.text
    assert "x" in p2.text

    # Resulting DOCX remains valid XML with zero oMath elements injected for rejected formulas
    buf = io.BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    assert len(root.findall(f".//{{{M_NS}}}oMath")) == 0


def test_04_extract_math_segments_handles_delimiters_escapes_currency_and_code() -> None:
    sample = (
        "Price is \\$50 ($5 and $10), code `$x^2$` stays literal.\n"
        "```latex\n"
        "$$\\frac{a}{b}$$\n"
        "```\n"
        "\\begin{verbatim}\n"
        "\\(y = mx + b\\)\n"
        "\\end{verbatim}\n"
        "Real inline $k_1 = 0.45$ and \\(H_2O\\) plus block $$\\frac{1}{2}$$ and \\[E = mc^2\\]."
    )
    segs = omml_math.extract_math_segments(sample)
    math_segs = [(s["kind"], s["content"]) for s in segs if s["kind"] != "text"]
    assert math_segs == [
        ("inline_math", "k_1 = 0.45"),
        ("inline_math", "H_2O"),
        ("display_math", r"\frac{1}{2}"),
        ("display_math", "E = mc^2"),
    ]
    # Reconstructing raw substrings must equal exact original input with zero lost characters
    assert "".join(s["raw"] for s in segs) == sample

    # Mixed rendering into DOCX produces 4 native OMML blocks
    doc = Document()
    para = doc.add_paragraph()
    counts = omml_math.append_mixed_text_and_math(para, sample)
    assert counts["omml_ok"] == 4
    assert counts["omml_fallback"] == 0


# ---------------------------------------------------------------------------
# 2. Publication Pre-Export Gate Tests (DPI, Lineage, Quality Gate, Manifest)
# ---------------------------------------------------------------------------

def test_05_pub_export_gate_passes_300dpi_and_detects_72dpi_and_missing_figures(r9_env) -> None:
    proj = _make_project(r9_env["tmp_path"], "Export DPI Proj")
    pid = proj["id"]
    paper = storage.create_paper_project(project_id=pid, title="300 DPI Submission", two_column=True)
    paper_cwd = Path(paper["cwd"])

    # Create valid 300-DPI single-column PNG (1200x900 @ 300 DPI -> 358.6 effective DPI at 85mm)
    fig_ok_rel = "figures/fig_ok_300.png"
    _save_raster_figure(paper_cwd / fig_ok_rel, width_px=1200, height_px=900, fmt="PNG", dpi=(300, 300))

    # Create valid 300-DPI double-column TIFF (2100x1200 @ 300 DPI -> 313.8 effective DPI at 170mm)
    fig_tiff_rel = "figures/fig_ok_tiff.tif"
    _save_raster_figure(paper_cwd / fig_tiff_rel, width_px=2100, height_px=1200, fmt="TIFF", dpi=(300, 300))

    # Create valid SVG vector figure
    fig_svg_rel = "figures/fig_vec.svg"
    (paper_cwd / fig_svg_rel).parent.mkdir(parents=True, exist_ok=True)
    (paper_cwd / fig_svg_rel).write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300"><rect width="400" height="300"/></svg>',
        encoding="utf-8",
    )

    storage.upsert_project_paper(
        pid,
        {"title": "Reference Catalyst", "authors": ["Lin, Yue"], "year": 2025, "bibtex_key": "lin2025cat"},
    )
    storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:ok_png",
        title="300 DPI PNG",
        file_path=fig_ok_rel,
        layout_span="single",
    )
    storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:ok_tif",
        title="300 DPI TIFF",
        file_path=fig_tiff_rel,
        layout_span="double",
    )
    storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:ok_svg",
        title="Vector SVG",
        file_path=fig_svg_rel,
        layout_span="single",
    )
    storage.update_paper_project(
        paper["id"],
        manuscript_tex=(
            "\\begin{document}\n"
            "See Fig.~\\ref{fig:ok_png}, Fig.~\\ref{fig:ok_tif}, and Fig.~\\ref{fig:ok_svg} "
            "as reported by \\cite{lin2025cat}.\n"
            "\\end{document}\n"
        ),
        references_bib="@article{lin2025cat, title={Reference Catalyst}, author={Lin, Yue}, year={2025}}",
    )

    res_pass = pub_export_gate.evaluate_export_readiness(
        paper["id"],
        pid,
        export_format="docx",
        extra_files={"manuscript.docx": b"fake-docx-bytes"},
    )
    assert res_pass["verdict"] == "pass"
    assert res_pass["ready_for_export"] is True
    assert res_pass["summary"]["blockers"] == 0
    assert res_pass["summary"]["warnings"] == 0

    dpi_by_lbl = {f["label"]: f for f in res_pass["figure_dpi_checks"]}
    assert dpi_by_lbl["fig:ok_png"]["status"] == "pass"
    assert dpi_by_lbl["fig:ok_png"]["metadata_dpi"] == 300.0
    assert dpi_by_lbl["fig:ok_png"]["effective_dpi"] >= 300.0
    assert dpi_by_lbl["fig:ok_png"]["effective_dpi_85mm"] == dpi_by_lbl["fig:ok_png"]["effective_dpi"]
    assert dpi_by_lbl["fig:ok_png"]["effective_dpi_170mm"] < 300.0
    assert dpi_by_lbl["fig:ok_tif"]["status"] == "pass"
    assert dpi_by_lbl["fig:ok_tif"]["effective_dpi"] >= 300.0
    assert dpi_by_lbl["fig:ok_svg"]["status"] == "vector_ok"

    # A 1200 px image marked double-column (170 mm) drops below 300 DPI (~179.3 DPI)
    double_check = pub_export_gate.inspect_figure_physical_dpi(
        paper_cwd,
        fig_ok_rel,
        label="fig:double_check",
        layout_span="double",
    )
    assert double_check["status"] == "low_dpi"
    assert double_check["target_width_mm"] == 170.0
    assert double_check["effective_dpi"] < 300.0

    # Now add a 72-DPI low-resolution JPEG (240x180 @ 72 DPI -> ~71.7 DPI at 85mm)
    fig_low_rel = "figures/fig_low_72.jpg"
    _save_raster_figure(paper_cwd / fig_low_rel, width_px=240, height_px=180, fmt="JPEG", dpi=(72, 72))
    storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:low_72",
        title="72 DPI Low-Res",
        file_path=fig_low_rel,
        layout_span="single",
    )

    res_low = pub_export_gate.evaluate_export_readiness(paper["id"], pid)
    assert res_low["verdict"] == "warn"
    assert res_low["ready_for_export"] is True
    low_rec = next(f for f in res_low["figure_dpi_checks"] if f["label"] == "fig:low_72")
    assert low_rec["status"] == "low_dpi"
    assert low_rec["metadata_dpi"] == 72.0
    assert low_rec["effective_dpi"] < 300.0
    assert len(low_rec["warnings"]) >= 2

    # In strict_dpi mode, low DPI becomes a blocker
    res_low_strict = pub_export_gate.evaluate_export_readiness(paper["id"], pid, strict_dpi=True)
    assert res_low_strict["verdict"] == "block"
    assert res_low_strict["ready_for_export"] is False

    # Add a missing figure -> always blocks export
    storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:missing",
        title="Missing File",
        file_path="figures/does_not_exist.png",
        layout_span="single",
    )
    res_missing = pub_export_gate.evaluate_export_readiness(paper["id"], pid)
    assert res_missing["verdict"] == "block"
    assert res_missing["ready_for_export"] is False
    miss_rec = next(f for f in res_missing["figure_dpi_checks"] if f["label"] == "fig:missing")
    assert miss_rec["status"] == "missing"
    assert miss_rec["sha256"] == ""


def test_06_pub_export_gate_blocks_stale_analysis_and_crystal_lineage_and_idor(r9_env) -> None:
    proj_a = _make_project(r9_env["tmp_path"], "Lineage Export A")
    proj_b = _make_project(r9_env["tmp_path"], "Lineage Export B")
    pid = proj_a["id"]
    paper = storage.create_paper_project(project_id=pid, title="Lineage Gate Paper")
    paper_cwd = Path(paper["cwd"])
    _save_raster_figure(paper_cwd / "figures/f1.png", width_px=1200, height_px=800, fmt="PNG", dpi=(300, 300))

    fig1 = storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:f1",
        title="Kinetic Fit",
        file_path="figures/f1.png",
        layout_span="single",
    )
    run = analysis_lineage.create_analysis_run(
        project_id=pid,
        kind="curve_fit",
        test_type="langmuir",
        dataset_label="Isotherm Run 1",
        input_snapshot={"x": [1.0, 2.0], "y": [0.5, 0.8]},
        result={"R2": 0.998},
    )
    edge_run = analysis_lineage.record_lineage_edge(
        project_id=pid,
        source_kind="analysis_run",
        source_id=run["id"],
        source_label="Isotherm Run 1",
        target_kind="paper_figure",
        target_id=fig1["id"],
        target_label="fig:f1",
    )
    cry = crystals_mod.create_crystal(
        project_id=pid,
        status="verified",
        title="Verified Kinetics",
        content="k1 = 0.45 min^-1",
    )
    edge_cry = analysis_lineage.record_lineage_edge(
        project_id=pid,
        source_kind="crystal",
        source_id=cry["id"],
        source_label=cry["title"],
        target_kind="paper_project",
        target_id=paper["id"],
        target_label=paper["title"],
    )
    storage.update_paper_project(
        paper["id"],
        manuscript_tex=(
            "\\begin{document}\n"
            f"Fig.~\\ref{{fig:f1}} aligns with probelab://crystal/{cry['id']}.\n"
            "\\end{document}\n"
        ),
    )

    # Cross-project IDOR blocked
    with pytest.raises(PermissionError):
        pub_export_gate.evaluate_export_readiness(paper["id"], proj_b["id"])
    with pytest.raises(LookupError):
        pub_export_gate.evaluate_export_readiness("paper_nonexistent", pid)

    # Initially clean
    res0 = pub_export_gate.evaluate_export_readiness(paper["id"], pid)
    assert res0["verdict"] == "pass"
    assert res0["lineage_status"]["status"] == "clean"

    # Mutate upstream analysis_run & crystal
    with storage.get_conn() as conn:
        conn.execute("UPDATE analysis_runs SET data_sha256 = ? WHERE id = ?", ("e" * 64, run["id"]))
    crystals_mod.update_crystal(cry["id"], content="k1 = 0.88 min^-1 (updated)")

    res_stale = pub_export_gate.evaluate_export_readiness(paper["id"], pid)
    assert res_stale["verdict"] == "block"
    assert res_stale["ready_for_export"] is False
    assert res_stale["lineage_status"]["status"] == "stale_blocking"
    assert res_stale["lineage_status"]["paper_stale_count"] == 2
    stale_edge_ids = {e["edge_id"] for e in res_stale["lineage_status"]["stale_edges"]}
    assert stale_edge_ids == {edge_run["id"], edge_cry["id"]}
    for rec in res_stale["lineage_status"]["stale_edges"]:
        assert rec["reason"]
        assert rec["affects_this_paper"] is True

    # Re-verify crystal & acknowledge both lineage edges -> export unblocked
    crystals_mod.update_crystal(cry["id"], status="verified")
    analysis_lineage.ack_lineage_edge(pid, edge_run["id"])
    analysis_lineage.ack_lineage_edge(pid, edge_cry["id"])

    res_acked = pub_export_gate.evaluate_export_readiness(paper["id"], pid)
    assert res_acked["verdict"] == "pass"
    assert res_acked["ready_for_export"] is True
    assert res_acked["lineage_status"]["stale_count"] == 0


def test_07_export_audit_manifest_has_sha256_and_zero_host_paths(r9_env) -> None:
    proj = _make_project(r9_env["tmp_path"], "Manifest Sanitize")
    pid = proj["id"]
    paper = storage.create_paper_project(
        project_id=pid,
        title=r"Study from C:\Users\researcher\Desktop\secret_project and /Users/researcher/lab",
    )
    paper_cwd = Path(paper["cwd"])
    fig_path = paper_cwd / "figures/fig_clean.png"
    _save_raster_figure(fig_path, width_px=1200, height_px=900, fmt="PNG", dpi=(300, 300))
    storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:clean",
        title="Clean Panel",
        file_path="figures/fig_clean.png",
    )

    raw_secret = "sk-proj-TOPSECRETKEY99887766"
    tex_body = (
        "\\begin{document}\n"
        "Results in Fig.~\\ref{fig:clean}.\n"
        r"Local trace D:\private\exp.csv and /home/scientist/tokens.txt with "
        + raw_secret
        + "\n\\end{document}\n"
    )
    storage.update_paper_project(paper["id"], manuscript_tex=tex_body)

    docx_payload = b"PK\x03\x04dummy-docx-content"
    res = pub_export_gate.evaluate_export_readiness(
        paper["id"],
        pid,
        export_format="docx",
        extra_files={"manuscript.docx": docx_payload},
    )
    manifest = res["export_audit_manifest"]
    manifest_json = res["export_audit_manifest_json"]

    # Quality gate catches leak in manuscript_tex, while manifest itself stays sanitized
    assert res["verdict"] == "block"
    assert manifest["format"] == "probelab-export-audit-manifest"
    assert manifest["generated_at"].endswith("Z")
    assert "figure_dpi_checks" in manifest and len(manifest["figure_dpi_checks"]) == 1
    assert "lineage_status" in manifest
    assert "quality_gate_summary" in manifest
    assert manifest["file_hashes"]["figures/fig_clean.png"] == hashlib.sha256(fig_path.read_bytes()).hexdigest()
    assert manifest["file_hashes"]["manuscript.docx"] == hashlib.sha256(docx_payload).hexdigest()
    assert manifest["file_hashes"]["main.tex"] == hashlib.sha256(tex_body.encode("utf-8")).hexdigest()

    # Zero host absolute paths or raw secrets in serialized export_audit_manifest.json
    assert str(paper_cwd) not in manifest_json
    assert str(r9_env["tmp_path"]) not in manifest_json
    assert r"C:\Users" not in manifest_json
    assert r"D:\private" not in manifest_json
    assert "/Users/researcher" not in manifest_json
    assert "/home/scientist" not in manifest_json
    assert raw_secret not in manifest_json
    parsed = json.loads(manifest_json)
    assert parsed["paper_id"] == paper["id"]


# ---------------------------------------------------------------------------
# 3. 520-Paper Archive Roundtrip Consistency & Limit=500 Boundary Audit
# ---------------------------------------------------------------------------

def test_08_large_520_paper_archive_roundtrip_consistency_and_500_cap_exposure(r9_env) -> None:
    proj = _make_project(r9_env["tmp_path"], "Archive 520 Papers")
    pid = proj["id"]
    total_papers = 520

    now = time.time()
    # Batch insert 520 papers with ascending updated_at so paper_0001 is oldest and paper_0520 is newest
    seeded_meta: list[tuple[str, str, str, str]] = []
    with storage.get_conn() as conn:
        storage._ensure_literature_fts(conn)
        for idx in range(1, total_papers + 1):
            paper_id = f"p520_{idx:04d}"
            slug_tok = hashlib.sha1(paper_id.encode("utf-8")).hexdigest()[:12]
            alpha_tag = "".join(chr(65 + int(d)) for d in f"{idx:04d}")
            title = f"N{idx:04d} {slug_tok} Electrochemical Kinetics Investigation"
            doi = f"10.1000/r9.520.{idx:04d}"
            bibkey = f"author2026k{idx:04d}"
            ts = now + idx * 0.001
            conn.execute(
                """
                INSERT INTO project_papers
                (id, project_id, title, authors_json, year, journal, doi, arxiv_id, pmid,
                 openalex_id, abstract, cited_by_count, oa_pdf_url, local_pdf_path,
                 source_type, fulltext_status, page_count, chunk_count, bibtex_key,
                 tags_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?, '', '', 'search', 'ready', 1, 1, ?, '[]', ?, ?)
                """,
                (
                    paper_id,
                    pid,
                    title,
                    json.dumps([f"Author{alpha_tag}, Given"]),
                    2026,
                    "Journal of Stress Tests",
                    doi,
                    f"Abstract for paper {idx:04d} ({slug_tok}) evaluating Fe-N4 kinetics.",
                    idx,
                    bibkey,
                    ts,
                    ts,
                ),
            )
            chunk_id = f"chk520_{idx:04d}"
            chunk_text = f"Fulltext evidence chunk {idx:04d} measuring k_obs = {0.1 + idx * 0.001:.3f}."
            conn.execute(
                """
                INSERT INTO paper_chunks
                (id, paper_id, project_id, page_number, chunk_index, section, source_scope, text, char_start, char_end, created_at)
                VALUES (?, ?, ?, 1, 0, 'Results', 'fulltext', ?, 0, ?, ?)
                """,
                (chunk_id, paper_id, pid, chunk_text, len(chunk_text), ts),
            )
            conn.execute(
                """
                INSERT INTO paper_chunks_fts
                (text, chunk_id, paper_id, project_id, page_number, section, source_scope)
                VALUES (?, ?, ?, ?, 1, 'Results', 'fulltext')
                """,
                (chunk_text, chunk_id, paper_id, pid),
            )
            seeded_meta.append((title, doi, bibkey, paper_id))

    # Create a paper_project citing the OLDEST entry (index 1, outside top-500 by updated_at DESC)
    oldest_key = seeded_meta[0][2]
    newest_key = seeded_meta[-1][2]
    paper_proj = storage.create_paper_project(project_id=pid, title="520-Lib Manuscript")
    storage.update_paper_project(
        paper_proj["id"],
        manuscript_tex=(
            "\\begin{document}\n"
            f"Earliest work \\cite{{{oldest_key}}} and latest work \\cite{{{newest_key}}}.\n"
            "\\end{document}\n"
        ),
        references_bib=(
            f"@article{{{oldest_key}, title={{{seeded_meta[0][0]}}}, author={{AuthorAAAB, Given}}, year={{2026}}, doi={{{seeded_meta[0][1]}}}}}\n"
            f"@article{{{newest_key}, title={{{seeded_meta[-1][0]}}}, author={{AuthorAFCA, Given}}, year={{2026}}, doi={{{seeded_meta[-1][1]}}}}}\n"
        ),
    )

    # 1) Measure export
    t0 = time.perf_counter()
    zip_bytes, archive_name, manifest = project_archive.export_project_archive_bytes(pid)
    export_secs = time.perf_counter() - t0
    assert archive_name.endswith(".probelab.zip")
    assert manifest["table_counts"]["project_papers"] == total_papers
    assert manifest["table_counts"]["paper_chunks"] == total_papers
    assert manifest["table_counts"]["paper_projects"] == 1

    # 2) Measure import
    t1 = time.perf_counter()
    imp = project_archive.import_project_archive_bytes(zip_bytes)
    import_secs = time.perf_counter() - t1
    assert imp["ok"] is True
    new_pid = imp["project_id"]
    assert new_pid != pid
    assert imp["imported_counts"]["project_papers"] == total_papers
    assert imp["imported_counts"]["paper_chunks"] == total_papers
    assert imp["imported_counts"]["paper_projects"] == 1

    # 3) Verify complete 520-row DB & full-list integrity after roundtrip
    with storage.get_conn() as conn:
        db_count = conn.execute(
            "SELECT COUNT(*) FROM project_papers WHERE project_id = ?", (new_pid,)
        ).fetchone()[0]
    assert db_count == total_papers

    all_imported = pdf_citations_jobs.list_all_project_papers(new_pid)
    assert len(all_imported) == total_papers
    assert {p["doi"] for p in all_imported} == {m[1] for m in seeded_meta}
    assert {p["bibtex_key"] for p in all_imported} == {m[2] for m in seeded_meta}
    assert {p["id"] for p in all_imported}.isdisjoint({m[3] for m in seeded_meta})
    assert len(storage.search_paper_chunks(new_pid, "chunk 0001")) >= 1
    assert len(storage.search_paper_chunks(new_pid, "chunk 0520")) >= 1

    # 4) Verify Track 9D lifted the legacy limit=500 truncation and eliminated quality_gate false warnings
    full_1000 = storage.list_project_papers(new_pid, limit=1000)
    legacy_default = storage.list_project_papers(new_pid)
    assert len(full_1000) == total_papers
    assert len(legacy_default) == 100
    assert storage.count_project_papers(new_pid) == total_papers
    all_keys = {p["bibtex_key"] for p in full_1000}
    assert newest_key in all_keys
    assert oldest_key in all_keys

    new_papers = storage.list_paper_projects(new_pid)
    assert len(new_papers) == 1
    new_paper_id = new_papers[0]["id"]

    # quality_gate loads full project library without 500-row cap -> zero false unmapped warning on oldest_key
    qg = quality_gate.run_paper_quality_gate(new_paper_id, project_id=new_pid)
    dangling_chk = next(c for c in qg["checks"] if c["code"] == "dangling_citations")
    assert dangling_chk["severity"] == "pass"
    assert not any(
        it["bib_key"] == oldest_key and it["reason"] == "unmapped_in_project_papers"
        for it in dangling_chk["items"]
    )

    # pub_export_gate records full 520 count in manifest via list_all_project_papers
    gate_res = pub_export_gate.evaluate_export_readiness(new_paper_id, new_pid)
    assert gate_res["export_audit_manifest"]["library_paper_count"] == total_papers

    print(
        f"[ARCHIVE-520] zip_bytes={len(zip_bytes)} export_s={export_secs:.3f} "
        f"import_s={import_secs:.3f} db_count={db_count} "
        f"storage_listed={len(full_1000)} manifest_lib_count={gate_res['export_audit_manifest']['library_paper_count']}"
    )


def test_09_omml_linear_scan_no_redos_on_50k_unclosed_inputs() -> None:
    """Malicious 50k+ char unclosed verbatim/verb/backtick/math inputs must finish in < 0.2s."""
    # Exact 50,000+ character payloads targeting former quadratic backtracking hotspots
    payloads: list[tuple[str, str]] = [
        ("unclosed_verbatim_repeat", (r"\begin{verbatim}" * 3125)),
        ("unclosed_lstlisting_repeat", (r"\begin{lstlisting}" * 2800)),
        ("unclosed_mixed_envs", (r"\begin{verbatim}x" + r"\begin{minted}y") * 1600),
        ("unclosed_verb_inline", "".join(rf"\verb{chr(33 + (i % 15))}" for i in range(8500))),
        ("unclosed_increasing_backticks", "".join(("`" * i) + "a" for i in range(1, 320))),
        ("unclosed_display_bracket", (r"\[" * 25000)),
        ("unclosed_inline_paren", (r"\(" * 25000)),
        ("unclosed_ddollar_and_dollar", "$" + ("$$" * 25000)),
        ("many_closed_inline_code", ("`a` " * 12500)),
    ]

    for label, text in payloads:
        assert len(text) >= 50000, f"{label} length={len(text)}"
        t0 = time.perf_counter()
        segs = omml_math.extract_math_segments(text)
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.2, f"{label} took {elapsed:.3f}s (expected < 0.2s)"
        assert "".join(s["raw"] for s in segs) == text, f"{label} lost characters during scan"

    # Valid verbatim/math spans after earlier unclosed constructs are still handled accurately
    mixed = (
        r"\begin{verbatim}unclosed"
        + "\n\n"
        + r"Real math $x^2 + 1$ and \begin{minted}code $y^2$\end{minted} done."
    )
    segs = omml_math.extract_math_segments(mixed)
    math_contents = [s["content"] for s in segs if s["kind"] != "text"]
    assert math_contents == ["x^2 + 1"]
    assert "".join(s["raw"] for s in segs) == mixed
