"""Round 6B: Zero-friction onboarding status and idempotent synthetic demo project seeding."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from .. import config, storage
from . import privacy

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])

OFFLINE_READY_FEATURES: list[str] = [
    "local_library_bm25_cjk_search",
    "offline_statistical_analysis_and_kinetics",
    "falsifiable_hypothesis_evidence_tracking",
    "latex_and_bibtex_manuscript_drafting",
    "portable_probelab_zip_archive",
    "redacted_diagnostics_bundle",
    "offline_ed25519_license_verification",
]


def _sample_data_dir() -> Path:
    candidates = [
        Path(__file__).resolve().parent.parent / "sample_data",
        Path(config.APP_ROOT) / "app" / "sample_data",
        Path(config.APP_ROOT) / "sample_data",
    ]
    for path in candidates:
        if path.is_dir() and (path / "demo_catalog.json").is_file():
            return path
    raise FileNotFoundError("未找到内置科研示例数据包目录 sample_data。")


def _load_demo_catalog() -> tuple[dict[str, Any], Path]:
    sample_dir = _sample_data_dir()
    catalog = json.loads((sample_dir / "demo_catalog.json").read_text(encoding="utf-8"))
    if not isinstance(catalog, dict) or not catalog.get("demo_key"):
        raise ValueError("内置示例数据包 demo_catalog.json 格式无效。")
    return catalog, sample_dir


def _demo_marker(demo_key: str) -> str:
    return f"[demo_key:{demo_key}]"


def _find_demo_project(demo_key: str) -> dict[str, Any] | None:
    marker = _demo_marker(demo_key)
    for proj in storage.list_projects():
        if marker in str(proj.get("description") or ""):
            return proj
    return None


def _has_configured_model() -> bool:
    cfg = config.load_config()
    if cfg.chat.api_key.strip():
        return True
    if privacy.is_local_url(cfg.chat.base_url) and cfg.chat.model.strip():
        return True
    for mp in cfg.model_pool:
        if mp.enabled and (mp.api_key.strip() or (mp.is_local and mp.model.strip())):
            return True
    return False


def _is_empty_workspace() -> bool:
    projects = storage.list_projects()
    non_default = [p for p in projects if str(p.get("id") or "") != "default"]
    if non_default:
        return False
    with storage.get_conn() as conn:
        for table in (
            "conversations",
            "project_papers",
            "research_hypotheses",
            "knowledge_cards",
            "paper_projects",
        ):
            row = conn.execute(f"SELECT COUNT(*) AS cnt FROM {table}").fetchone()
            if row and int(row["cnt"] or 0) > 0:
                return False
    return True


def _collect_project_counts(project_id: str, project_cwd: Path) -> dict[str, int]:
    with storage.get_conn() as conn:
        papers = int(
            conn.execute(
                "SELECT COUNT(*) FROM project_papers WHERE project_id = ?", (project_id,)
            ).fetchone()[0]
        )
        chunks = int(
            conn.execute(
                "SELECT COUNT(*) FROM paper_chunks WHERE project_id = ?", (project_id,)
            ).fetchone()[0]
        )
        hypotheses = int(
            conn.execute(
                "SELECT COUNT(*) FROM research_hypotheses WHERE project_id = ?", (project_id,)
            ).fetchone()[0]
        )
        cards = int(
            conn.execute(
                "SELECT COUNT(*) FROM knowledge_cards WHERE project_id = ?", (project_id,)
            ).fetchone()[0]
        )
        papers_draft = int(
            conn.execute(
                "SELECT COUNT(*) FROM paper_projects WHERE project_id = ?", (project_id,)
            ).fetchone()[0]
        )
    data_dir = project_cwd / "data"
    data_files = sum(1 for p in data_dir.rglob("*") if p.is_file()) if data_dir.is_dir() else 0
    return {
        "papers": papers,
        "chunks": chunks,
        "hypotheses": hypotheses,
        "cards": cards,
        "papers_draft": papers_draft,
        "data_files": data_files,
    }


def get_onboarding_status() -> dict[str, Any]:
    storage.init_db()
    catalog, _ = _load_demo_catalog()
    demo_key = str(catalog["demo_key"])
    demo_proj = _find_demo_project(demo_key)
    return {
        "is_empty_workspace": _is_empty_workspace(),
        "has_configured_model": _has_configured_model(),
        "has_demo_project": demo_proj is not None,
        "demo_project_id": demo_proj["id"] if demo_proj else None,
        "demo_key": demo_key,
        "offline_ready_features": list(OFFLINE_READY_FEATURES),
    }


def seed_demo_project() -> dict[str, Any]:
    """Idempotently seed the built-in synthetic catalysis research demo project."""
    storage.init_db()
    catalog, sample_dir = _load_demo_catalog()
    demo_key = str(catalog["demo_key"])
    data_file_name = str(catalog.get("data_file_name") or "fe_sac_pms_kinetics.csv")
    manuscript_name = str(catalog.get("manuscript_file_name") or "sample_manuscript.tex")
    references_name = str(catalog.get("references_file_name") or "sample_references.bib")

    existing = _find_demo_project(demo_key)
    if existing is not None:
        proj_cwd = Path(existing["cwd"])
        target_csv = proj_cwd / "data" / data_file_name
        if not target_csv.is_file() and (sample_dir / data_file_name).is_file():
            target_csv.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sample_dir / data_file_name, target_csv)
        counts = _collect_project_counts(existing["id"], proj_cwd)
        return {
            "ok": True,
            "created": False,
            "demo_key": demo_key,
            "project_id": existing["id"],
            "project_name": existing["name"],
            "counts": counts,
        }

    description = str(catalog.get("project_description") or "").strip()
    marker = _demo_marker(demo_key)
    if marker not in description:
        description = f"{marker} {description}".strip()

    project = storage.create_project(
        name=str(catalog.get("project_name") or "示例项目 · 单原子铁 Fe-N4/C 活化 PMS 催化降解"),
        description=description,
    )
    pid = project["id"]
    proj_cwd = Path(project["cwd"]).resolve()

    # 1. Copy experimental CSV dataset to workspace/data/
    data_dir = proj_cwd / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    src_csv = sample_dir / data_file_name
    if src_csv.is_file():
        shutil.copy2(src_csv, data_dir / data_file_name)

    # 2. Seed structured papers and page-aware chunks (populating FTS index)
    for paper_spec in catalog.get("papers") or []:
        if not isinstance(paper_spec, dict):
            continue
        paper_meta = {k: v for k, v in paper_spec.items() if k != "chunks"}
        paper_row = storage.upsert_project_paper(pid, paper_meta)
        chunks = paper_spec.get("chunks") or []
        if chunks:
            storage.replace_paper_chunks(pid, paper_row["id"], chunks)

    # 3. Seed falsifiable hypotheses (including empirical evidence history)
    for hyp_spec in catalog.get("hypotheses") or []:
        if isinstance(hyp_spec, dict):
            storage.create_research_hypothesis(pid, hyp_spec)

    # 4. Seed knowledge / evidence cards
    for card_spec in catalog.get("knowledge_cards") or []:
        if not isinstance(card_spec, dict):
            continue
        storage.upsert_knowledge_card(
            project_id=pid,
            card_type=str(card_spec.get("card_type") or "verified_finding"),
            title=str(card_spec.get("title") or ""),
            summary=str(card_spec.get("summary") or ""),
            evidence=str(card_spec.get("evidence") or ""),
            avoid_rule=str(card_spec.get("avoid_rule") or ""),
            doi_or_ref=str(card_spec.get("doi_or_ref") or ""),
            source_type=str(card_spec.get("source_type") or "manual"),
            source_label=str(card_spec.get("source_label") or "Demo Seed"),
            confidence=float(card_spec.get("confidence") or 0.9),
            status=str(card_spec.get("status") or "active"),
            pinned=bool(card_spec.get("pinned", False)),
            tags=list(card_spec.get("tags") or []),
            metrics=[float(m) for m in (card_spec.get("metrics") or [])],
            fingerprint=str(card_spec.get("fingerprint") or ""),
            verification_source=str(card_spec.get("verification_source") or "manual_create"),
            review_state=str(card_spec.get("review_state") or ""),
            reviewed_by=str(card_spec.get("reviewed_by") or ""),
        )

    # 5. Seed LaTeX manuscript & BibTeX paper draft
    draft_spec = catalog.get("paper_draft") or {}
    manuscript_tex = (sample_dir / manuscript_name).read_text(encoding="utf-8") if (sample_dir / manuscript_name).is_file() else ""
    references_bib = (sample_dir / references_name).read_text(encoding="utf-8") if (sample_dir / references_name).is_file() else ""
    paper_proj = storage.create_paper_project(
        project_id=pid,
        title=str(draft_spec.get("title") or "Fe-N4/C PMS Activation Draft"),
        venue_id=str(draft_spec.get("venue_id") or "nature-communications"),
        authors=str(draft_spec.get("authors") or "ProbeLab Demo Research Team"),
        abstract_notes=str(draft_spec.get("abstract_notes") or ""),
        two_column=True,
        manuscript_tex=manuscript_tex,
        references_bib=references_bib,
    )
    paper_cwd = Path(paper_proj["cwd"])
    paper_cwd.mkdir(parents=True, exist_ok=True)
    if manuscript_tex:
        (paper_cwd / "manuscript.tex").write_text(manuscript_tex, encoding="utf-8")
    if references_bib:
        (paper_cwd / "references.bib").write_text(references_bib, encoding="utf-8")

    counts = _collect_project_counts(pid, proj_cwd)
    return {
        "ok": True,
        "created": True,
        "demo_key": demo_key,
        "project_id": pid,
        "project_name": project["name"],
        "counts": counts,
    }


@router.get("/status")
def api_onboarding_status() -> dict[str, Any]:
    try:
        return get_onboarding_status()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"获取初始化状态失败：{exc}") from exc


@router.post("/seed-demo")
def api_seed_demo() -> dict[str, Any]:
    try:
        return seed_demo_project()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"创建示例项目失败：{exc}") from exc
