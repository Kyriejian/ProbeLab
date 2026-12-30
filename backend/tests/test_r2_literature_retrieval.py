"""Round 2 Track 2A unit tests: full abstracts, multi-source retrieval,
citation snowballing, general safe OA fulltext downloader, and privacy firewall.
All tests are fully offline and deterministic via mocked httpx transports.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import socket
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app import config
from app.agents import fulltext, literature, privacy
from app.agents.tools import ToolExecutor, tool_definitions


def _make_pdf_bytes(text: str = "Catalyst benchmark result = 92.4%", pages: int = 2) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    for idx in range(pages):
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 12 700 Td (Page {idx + 1}: {text}) Tj ET".encode("latin1", errors="ignore"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _patch_httpx(monkeypatch, module, handler, recorded: list[httpx.Request] | None = None):
    def _dispatch(request: httpx.Request) -> httpx.Response:
        if recorded is not None:
            recorded.append(request)
        return handler(request)

    transport = httpx.MockTransport(_dispatch)

    def _client(**kwargs):
        kwargs.pop("transport", None)
        return httpx.AsyncClient(transport=transport, **kwargs)

    fake_httpx = SimpleNamespace(
        AsyncClient=_client,
        URL=httpx.URL,
        HTTPStatusError=httpx.HTTPStatusError,
        TimeoutException=httpx.TimeoutException,
        RequestError=httpx.RequestError,
        HTTPError=httpx.HTTPError,
    )
    monkeypatch.setattr(module, "httpx", fake_httpx)


def _patch_public_dns(monkeypatch, ip: str = "93.184.216.34"):
    def _fake_getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 443))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)


def _set_privacy_mode(mode: str):
    cfg = config.load_config()
    cfg.privacy.mode = mode
    config.save_config(cfg)


# ---------------------------------------------------------------------------
# 1. OpenAlex inverted index abstract reconstruction & metadata extraction
# ---------------------------------------------------------------------------

def test_reconstruct_openalex_abstract_exact_and_edge_cases():
    idx = {
        "Single-atom": [0],
        "catalysts": [1, 7],
        "activate": [2],
        "peroxymonosulfate": [3],
        "efficiently;": [4],
        "these": [5],
        "novel": [6],
        "achieve": [8],
        "98%": [9],
        "degradation.": [10],
    }
    text = literature.reconstruct_openalex_abstract(idx)
    assert text == "Single-atom catalysts activate peroxymonosulfate efficiently; these novel catalysts achieve 98% degradation."
    assert literature.reconstruct_openalex_abstract(None) == ""
    assert literature.reconstruct_openalex_abstract({}) == ""
    assert literature.reconstruct_openalex_abstract({"bad": "not-a-list"}) == ""
    # Sparse indices & malformed positions ignored safely
    assert literature.reconstruct_openalex_abstract({"alpha": [0, -1, True], "beta": [5]}) == "alpha beta"


def test_openalex_search_extracts_full_abstract_and_provenance(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    refs = [f"https://openalex.org/W{1000 + i}" for i in range(55)]
    work = {
        "id": "https://openalex.org/W2741809807",
        "title": "Single-atom Fe catalysts for PMS activation",
        "publication_year": 2024,
        "cited_by_count": 128,
        "doi": "https://doi.org/10.1000/sac-pms",
        "type": "article",
        "is_retracted": False,
        "cited_by_api_url": "https://api.openalex.org/works?filter=cites:W2741809807",
        "referenced_works": refs,
        "best_oa_location": {"pdf_url": "https://repo.example.org/best.pdf"},
        "primary_location": {
            "pdf_url": "https://repo.example.org/primary.pdf",
            "source": {"display_name": "Applied Catalysis B"},
        },
        "open_access": {"oa_url": "https://repo.example.org/landing"},
        "biblio": {"volume": "340", "issue": "2", "first_page": "123", "last_page": "135"},
        "authorships": [{"author": {"display_name": "Alice Wang"}}],
        "abstract_inverted_index": {
            "We": [0], "demonstrate": [1], "atomically": [2], "dispersed": [3], "Fe-N4": [4], "sites.": [5]
        },
    }
    recorded: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "api.openalex.org"
        return httpx.Response(200, json={"results": [work]})

    from app.agents import tools as tools_mod
    _patch_httpx(monkeypatch, tools_mod, handler, recorded)
    raw = asyncio.run(ToolExecutor(tmp_path)._tool_search_openalex({"query": "single atom catalyst", "max_results": 35}))
    data = json.loads(raw)
    assert data["count"] == 1
    paper = data["papers"][0]
    assert paper["openalex_id"] == "W2741809807"
    assert paper["abstract"] == "We demonstrate atomically dispersed Fe-N4 sites."
    assert paper["cited_by_count"] == 128
    assert len(paper["referenced_works"]) == 40
    assert paper["cited_by_api_url"] == "https://api.openalex.org/works?filter=cites:W2741809807"
    assert paper["oa_pdf_url"] == "https://repo.example.org/best.pdf"
    assert recorded[0].headers["user-agent"] == literature.USER_AGENT
    assert ".local" not in recorded[0].headers["user-agent"]
    assert "per-page=35" in str(recorded[0].url)


# ---------------------------------------------------------------------------
# 2. PubMed efetch XML structured abstract parsing
# ---------------------------------------------------------------------------

SAMPLE_PUBMED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation Status="MEDLINE">
      <PMID Version="1">38123456</PMID>
      <Article>
        <Journal>
          <JournalIssue>
            <Volume>45</Volume>
            <Issue>3</Issue>
            <PubDate><Year>2025</Year><Month>Feb</Month></PubDate>
          </JournalIssue>
          <Title>Journal of Environmental Chemical Engineering</Title>
        </Journal>
        <ArticleTitle>Degradation of <i>bisphenol A</i> using Fe-N-C catalysts</ArticleTitle>
        <Pagination><MedlinePgn>110-122</MedlinePgn></Pagination>
        <Abstract>
          <AbstractText Label="BACKGROUND">Persistent micropollutants require rapid oxidative degradation.</AbstractText>
          <AbstractText Label="METHODS">We synthesized atomically dispersed Fe-N<sub>4</sub> catalysts via pyrolysis.</AbstractText>
          <AbstractText Label="RESULTS">The k<sub>obs</sub> reached 0.42 min<sup>-1</sup> within 15 minutes.</AbstractText>
          <AbstractText Label="CONCLUSIONS">Non-radical singlet oxygen dominated the reaction pathway.</AbstractText>
        </Abstract>
        <AuthorList>
          <Author><ForeName>Wei</ForeName><LastName>Zhang</LastName></Author>
          <Author><ForeName>Mei</ForeName><LastName>Chen</LastName></Author>
        </AuthorList>
      </Article>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="pubmed">38123456</ArticleId>
        <ArticleId IdType="doi">10.1016/j.jece.2025.110</ArticleId>
        <ArticleId IdType="pmc">PMC10987654</ArticleId>
      </ArticleIdList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>
"""


def test_pubmed_efetch_xml_preserves_structured_abstract(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    recorded: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if "esearch.fcgi" in str(req.url):
            return httpx.Response(200, json={"esearchresult": {"idlist": ["38123456"]}})
        if "efetch.fcgi" in str(req.url):
            assert req.url.params.get("retmode") == "xml"
            return httpx.Response(200, text=SAMPLE_PUBMED_XML, headers={"content-type": "application/xml"})
        raise AssertionError(f"Unexpected URL: {req.url}")

    from app.agents import tools as tools_mod
    _patch_httpx(monkeypatch, tools_mod, handler, recorded)
    out = asyncio.run(ToolExecutor(tmp_path)._tool_search_pubmed({"query": "Fe-N-C peroxymonosulfate", "max_results": 5}))
    data = json.loads(out)
    assert data["count"] == 1
    paper = data["papers"][0]
    assert paper["pmid"] == "38123456"
    assert paper["pmcid"] == "PMC10987654"
    assert paper["doi"] == "10.1016/j.jece.2025.110"
    assert paper["oa_pdf_url"] == "https://europepmc.org/articles/PMC10987654?pdf=render"
    assert paper["title"] == "Degradation of bisphenol A using Fe-N-C catalysts"
    assert paper["authors"] == ["Wei Zhang", "Mei Chen"]
    for label in ("BACKGROUND:", "METHODS:", "RESULTS:", "CONCLUSIONS:"):
        assert label in paper["abstract"]
    assert "Fe-N4 catalysts" in paper["abstract"]
    assert "0.42 min-1" in paper["abstract"]
    assert any("efetch.fcgi" in str(r.url) for r in recorded)
    assert all(r.headers["user-agent"] == literature.USER_AGENT for r in recorded)


# ---------------------------------------------------------------------------
# 3. arXiv long abstract (>1500 chars) zero truncation + Crossref JATS cleaning
# ---------------------------------------------------------------------------

def test_arxiv_long_abstract_no_truncation(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    long_abstract = ("Electrocatalyst overpotential prediction via graph neural networks " * 30).strip()
    assert len(long_abstract) > 1800
    atom_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2501.01234v2</id>
        <published>2025-01-05T00:00:00Z</published>
        <title>Graph Neural Networks for Electrocatalyst Overpotential</title>
        <summary>{long_abstract}</summary>
        <author><name>Lin Zhao</name></author>
      </entry>
    </feed>"""

    from app.agents import tools as tools_mod
    recorded: list[httpx.Request] = []
    _patch_httpx(monkeypatch, tools_mod, lambda req: httpx.Response(200, text=atom_xml), recorded)
    out = asyncio.run(ToolExecutor(tmp_path)._tool_search_arxiv({"query": "electrocatalyst overpotential", "max_results": 5}))
    paper = json.loads(out)["papers"][0]
    assert paper["arxiv_id"] == "2501.01234v2"
    assert paper["oa_pdf_url"] == "https://arxiv.org/pdf/2501.01234v2.pdf"
    assert len(paper["abstract"]) == len(long_abstract)
    assert paper["abstract"] == long_abstract
    assert recorded[0].headers["user-agent"] == literature.USER_AGENT


def test_crossref_jats_cleaning_and_normalize_limit():
    long_body = ("Machine learning accelerates catalyst screening across alloy surfaces. " * 45).strip()
    assert len(long_body) > 2500
    jats = f"<jats:title>Abstract</jats:title><jats:p>{long_body} &amp; R<sup>2</sup> &gt; 0.95.</jats:p>"
    fields = literature.crossref_fields({"abstract": jats, "type": "journal-article"})
    assert "<jats:" not in fields["abstract"]
    assert "&amp;" not in fields["abstract"]
    assert "R 2 > 0.95" in fields["abstract"] or "R2 > 0.95" in fields["abstract"]
    assert len(fields["abstract"]) > 2500

    norm = literature.normalize({"title": "Long Abstract Paper", "abstract": "x" * 4500}, "Crossref")
    assert len(norm["abstract"]) >= 4000
    assert norm["abstract_available"] is True


# ---------------------------------------------------------------------------
# 4. EuropePMC & Semantic Scholar (with graceful 429 degradation)
# ---------------------------------------------------------------------------

def test_europepmc_search_parses_core_results(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    epmc_json = {
        "resultList": {
            "result": [
                {
                    "title": "Metal-organic framework derived <i>Co-N-C</i> catalysts",
                    "abstractText": "<p>High efficiency oxygen reduction reaction catalysts were synthesized and tested.</p>",
                    "pubYear": "2024",
                    "doi": "10.1038/s41586-024-00001-1",
                    "pmid": "39000111",
                    "pmcid": "PMC11223344",
                    "isOpenAccess": "Y",
                    "hasPDF": "Y",
                    "citedByCount": 42,
                    "pageInfo": "1-12",
                    "journalInfo": {"volume": "625", "issue": "1", "journal": {"title": "Nature"}},
                    "authorList": {"author": [{"fullName": "Jane Doe"}]},
                    "fullTextUrlList": {
                        "fullTextUrl": [
                            {"documentStyle": "pdf", "availabilityCode": "OA", "url": "https://europepmc.org/articles/PMC11223344?pdf=render"}
                        ]
                    },
                }
            ]
        }
    }
    from app.agents import tools as tools_mod
    recorded: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.params.get("resultType") == "core"
        assert req.url.params.get("format") == "json"
        return httpx.Response(200, json=epmc_json)

    _patch_httpx(monkeypatch, tools_mod, handler, recorded)
    out = asyncio.run(ToolExecutor(tmp_path)._tool_search_europepmc({"query": "Co-N-C catalyst", "max_results": 5}))
    data = json.loads(out)
    assert data["count"] == 1
    paper = data["papers"][0]
    assert paper["pmcid"] == "PMC11223344"
    assert paper["cited_by_count"] == 42
    assert paper["oa_pdf_url"] == "https://europepmc.org/articles/PMC11223344?pdf=render"
    assert "<p>" not in paper["abstract"]
    assert "High efficiency oxygen reduction reaction catalysts" in paper["abstract"]
    assert recorded[0].headers["user-agent"] == literature.USER_AGENT


def test_semantic_scholar_429_degrades_into_warnings(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    monkeypatch.setenv("S2_API_KEY", "dummy-key-for-test")
    s2_headers: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        s2_headers.append(req.headers.get("x-api-key", ""))
        return httpx.Response(429, json={"message": "Too Many Requests"})

    from app.agents import tools as tools_mod
    _patch_httpx(monkeypatch, tools_mod, handler)

    async def fake_openalex(self, args):
        return json.dumps({"papers": [{"title": "Reliable OpenAlex Paper", "year": 2024, "abstract": "Full abstract text."}]})

    monkeypatch.setattr(ToolExecutor, "_tool_search_openalex", fake_openalex)
    res = asyncio.run(literature.search(ToolExecutor(tmp_path), {
        "query": "catalyst",
        "sources": ["OpenAlex", "Semantic Scholar"],
        "limit": 30,
    }))
    assert s2_headers == ["dummy-key-for-test"]
    assert res["counts"] == {"OpenAlex": 1}
    assert "Semantic Scholar" in res["errors"]
    assert any("Semantic Scholar" in w and "429" in w for w in res["warnings"])
    assert len(res["papers"]) == 1


# ---------------------------------------------------------------------------
# 5. Smart deduplication merge preference
# ---------------------------------------------------------------------------

def test_merge_papers_prefers_longest_abstract_oa_pdf_and_citations():
    short = literature.normalize({
        "title": "AI Electrocatalyst Discovery",
        "doi": "10.1000/ELEC-1",
        "year": 2025,
        "abstract": "Short.",
        "cited_by_count": 5,
        "authors": ["A. Smith"],
        "oa_pdf_url": "https://example.org/landing",
    }, "Crossref")
    rich = literature.normalize({
        "title": "AI Electrocatalyst Discovery!",
        "doi": "https://doi.org/10.1000/elec-1",
        "year": 2025,
        "abstract": "A much longer and complete abstract describing DFT descriptors and overpotential predictions.",
        "cited_by_count": 47,
        "authors": ["A. Smith", "B. Lee", "C. Wu"],
        "oa_pdf_url": "https://arxiv.org/pdf/2501.00001v1.pdf",
    }, "OpenAlex")
    arxiv_v2 = literature.normalize({
        "title": "AI Electrocatalyst Discovery (v2)",
        "arxiv_id": "2501.00001v2",
        "year": 2025,
        "abstract": "A much longer and complete abstract describing DFT descriptors and overpotential predictions with extra results.",
    }, "arXiv")
    merged = literature.merge_papers([short, rich, arxiv_v2])
    assert len(merged) == 1
    p = merged[0]
    assert "extra results." in p["abstract"]
    assert p["oa_pdf_url"] == "https://arxiv.org/pdf/2501.00001v1.pdf"
    assert p["citations"] == 47
    assert len(p["authors"]) == 3
    assert p["sources"] == ["Crossref", "OpenAlex", "arXiv"]

    # Check tool schema exposes limit up to 50 and new tools
    defs = {t["function"]["name"]: t["function"] for t in tool_definitions()}
    assert defs["search_literature"]["parameters"]["properties"]["limit"]["maximum"] == 50
    assert "expand_citations" in defs
    assert "fetch_paper_fulltext" in defs


# ---------------------------------------------------------------------------
# 6. Bidirectional citation snowballing
# ---------------------------------------------------------------------------

def test_expand_citations_bidirectional_and_tool(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    seed_work = {
        "id": "https://openalex.org/W100",
        "title": "Seed Paper on Electrocatalysis",
        "publication_year": 2022,
        "doi": "https://doi.org/10.1000/seed",
        "cited_by_count": 200,
        "referenced_works": ["https://openalex.org/W1", "https://openalex.org/W2"],
        "abstract_inverted_index": {"Seed": [0], "abstract.": [1]},
    }
    ref_works = [
        {
            "id": "https://openalex.org/W1",
            "title": "Backward Reference One",
            "publication_year": 2019,
            "cited_by_count": 300,
            "abstract_inverted_index": {"Backward": [0], "full": [1], "abstract.": [2]},
        },
        {
            "id": "https://openalex.org/W2",
            "title": "Backward Reference Two",
            "publication_year": 2020,
            "cited_by_count": 150,
            "abstract_inverted_index": {"Second": [0], "ref.": [1]},
        },
    ]
    citing_works = [
        {
            "id": "https://openalex.org/W201",
            "title": "Forward Citing Paper High Impact",
            "publication_year": 2024,
            "cited_by_count": 90,
            "abstract_inverted_index": {"Forward": [0], "citing": [1], "abstract.": [2]},
        }
    ]
    recorded: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        filt = req.url.params.get("filter") or ""
        if "/works/https://doi.org/" in url:
            return httpx.Response(200, json=seed_work)
        if filt.startswith("openalex:"):
            return httpx.Response(200, json={"results": ref_works})
        if filt == "cites:W100":
            assert req.url.params.get("sort") == "cited_by_count:desc"
            return httpx.Response(200, json={"results": citing_works})
        return httpx.Response(404)

    _patch_httpx(monkeypatch, literature, handler, recorded)
    out, failed, _ = asyncio.run(
        ToolExecutor(tmp_path).execute("expand_citations", {"identifier": "10.1000/seed", "direction": "both", "limit": 10})
    )
    assert not failed
    res = json.loads(out)
    assert res["ok"] is True
    assert res["seed"]["openalex_id"] == "W100"
    assert len(res["references"]) == 2
    assert res["references"][0]["abstract"] == "Backward full abstract."
    assert len(res["cited_by"]) == 1
    assert res["cited_by"][0]["abstract"] == "Forward citing abstract."
    assert len(res["items"]) == 3
    assert all(r.headers["user-agent"] == literature.USER_AGENT for r in recorded)


def test_expand_citations_missing_seed_reports_warning(monkeypatch):
    _set_privacy_mode("shield")
    _patch_httpx(monkeypatch, literature, lambda req: httpx.Response(404))
    res = asyncio.run(literature.expand_citations("10.1000/does-not-exist"))
    assert res["ok"] is False
    assert res["seed"] is None
    assert res["items"] == []
    assert res["warnings"]


# ---------------------------------------------------------------------------
# 7. Safe general OA fulltext downloader (SSRF, magic bytes, XML, privacy)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.org/paper.pdf",
        "http://127.0.0.1/secret.pdf",
        "http://localhost/secret.pdf",
        "http://[::1]/secret.pdf",
        "http://10.0.0.5/internal.pdf",
        "http://172.16.8.9/internal.pdf",
        "http://192.168.1.10/router.pdf",
        "http://169.254.169.254/latest/meta-data",
        "https://user:pass@example.org/paper.pdf",
    ],
)
def test_download_academic_pdf_blocks_ssrf(tmp_path, bad_url):
    _set_privacy_mode("shield")
    res = asyncio.run(fulltext.download_academic_pdf(bad_url, tmp_path))
    assert res["ok"] is False
    assert res["source_kind"] == "none"
    assert res["path"] is None
    assert "SSRF" in res["error"]


def test_download_academic_pdf_blocks_redirect_to_loopback(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    _patch_public_dns(monkeypatch, "93.184.216.34")

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "example.org":
            return httpx.Response(302, headers={"location": "http://127.0.0.1:8080/internal.pdf"})
        raise AssertionError("Must not follow redirect to loopback!")

    _patch_httpx(monkeypatch, fulltext, handler)
    res = asyncio.run(fulltext.download_academic_pdf("https://example.org/paper.pdf", tmp_path))
    assert res["ok"] is False
    assert "SSRF" in res["error"]


def test_download_academic_pdf_rejects_html_paywall_fake_pdf(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    _patch_public_dns(monkeypatch, "93.184.216.34")
    html_page = b"<!DOCTYPE html><html><body>Please sign in to purchase this PDF.</body></html>"

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=html_page, headers={"content-type": "application/pdf"})

    _patch_httpx(monkeypatch, fulltext, handler)
    dest = tmp_path / "downloads"
    res = asyncio.run(fulltext.download_academic_pdf("https://publisher.example.org/paper.pdf", dest))
    assert res["ok"] is False
    assert res["source_kind"] == "none"
    assert res["path"] is None
    assert "HTML" in res["error"] or "付费墙" in res["error"] or "%PDF-" in res["error"]
    assert list(dest.iterdir()) == []


def test_download_academic_pdf_valid_pdf_and_tool_artifact(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    _patch_public_dns(monkeypatch, "93.184.216.34")
    pdf_bytes = _make_pdf_bytes("HER overpotential = 28 mV", pages=2)
    recorded: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=pdf_bytes, headers={"content-type": "application/pdf"})

    _patch_httpx(monkeypatch, fulltext, handler, recorded)
    executor = ToolExecutor(tmp_path)
    out, failed, artifacts = asyncio.run(
        executor.execute("fetch_paper_fulltext", {"url_or_doi": "https://repo.example.org/her.pdf", "filename": "her_paper"})
    )
    assert not failed
    res = json.loads(out)
    assert res["ok"] is True
    assert res["source_kind"] == "pdf"
    assert res["pages"] == 2
    assert res["sha256"] == hashlib.sha256(pdf_bytes).hexdigest()
    saved = tmp_path / res["path"]
    assert saved.is_file() and saved.read_bytes() == pdf_bytes
    assert any(a["path"] == res["path"] for a in artifacts)
    assert recorded[0].headers["user-agent"] == literature.USER_AGENT


def test_download_academic_pdf_doi_xml_fallback(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    _patch_public_dns(monkeypatch, "193.62.193.80")
    oa_xml = """<article>
      <front><article-meta>
        <title-group><article-title>Open Access Catalysis Study</article-title></title-group>
        <abstract><p>Detailed open access abstract covering synthesis and kinetics of single-atom catalysts.</p></abstract>
      </article-meta></front>
      <body>
        <sec><title>Introduction</title><p>Single-atom catalysts exhibit maximum atom utilization efficiency in advanced oxidation processes.</p></sec>
        <sec><title>Results</title><p>Complete degradation was achieved within twenty minutes under neutral pH conditions.</p></sec>
      </body>
    </article>"""

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "api.openalex.org" in url:
            return httpx.Response(404)
        if "europepmc/webservices/rest/search" in url:
            return httpx.Response(200, json={
                "resultList": {"result": [{"doi": "10.1000/oa-xml", "pmcid": "PMC9999999", "isOpenAccess": "Y", "hasPDF": "Y"}]}
            })
        if "pdf=render" in url:
            return httpx.Response(200, content=b"<html>no pdf</html>", headers={"content-type": "text/html"})
        if "fullTextXML" in url:
            return httpx.Response(200, text=oa_xml, headers={"content-type": "application/xml"})
        return httpx.Response(404)

    _patch_httpx(monkeypatch, fulltext, handler)
    res = asyncio.run(fulltext.download_academic_pdf("10.1000/oa-xml", tmp_path))
    assert res["ok"] is True
    assert res["source_kind"] == "xml"
    assert res["pages"] == 0
    saved = Path(res["path"])
    assert saved.is_file() and saved.suffix == ".md"
    content = saved.read_text(encoding="utf-8")
    assert "# Open Access Catalysis Study" in content
    assert "## Introduction" in content
    assert "maximum atom utilization" in content


def test_local_only_privacy_firewall_blocks_zero_outbound(monkeypatch, tmp_path):
    _set_privacy_mode("local_only")
    calls: list[str] = []

    def boom(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        raise AssertionError(f"Outbound request leaked in local_only mode: {req.url}")

    from app.agents import tools as tools_mod
    _patch_httpx(monkeypatch, literature, boom)
    _patch_httpx(monkeypatch, fulltext, boom)
    _patch_httpx(monkeypatch, tools_mod, boom)

    with pytest.raises(privacy.PrivacyBlockedError):
        asyncio.run(literature.search(ToolExecutor(tmp_path), {"query": "secret compound", "sources": ["OpenAlex"]}))

    with pytest.raises(privacy.PrivacyBlockedError):
        asyncio.run(literature.expand_citations("10.1000/secret"))

    dl = asyncio.run(fulltext.download_academic_pdf("10.1000/secret", tmp_path))
    assert dl["ok"] is False
    assert dl["source_kind"] == "none"
    assert "本地" in dl["error"] or "Local-Only" in dl["error"]
    assert calls == []

    # Restore shield mode for any subsequent tests
    _set_privacy_mode("shield")


def test_legacy_fulltext_download_still_enforces_whitelist():
    with pytest.raises(ValueError, match="未支持"):
        asyncio.run(fulltext.download("https://evil.example.org/paper.pdf"))
