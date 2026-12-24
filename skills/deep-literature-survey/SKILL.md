---
name: deep-literature-survey
description: Conduct systematic multi-source literature surveys across arXiv, OpenAlex, and PubMed with verified DOIs, taxonomies, comparison tables, and research gap analysis.
---

# Deep Literature Survey Workflow

1. Run broad and targeted searches across `search_arxiv`, `search_openalex`, and `search_pubmed`.
2. Deduplicate key works, verify citation counts and publication years, and resolve DOIs with `resolve_doi` when needed.
3. Organize findings into:
   - Problem landscape & taxonomy (include a Mermaid hierarchy diagram)
   - Structured method comparison table (Method, Year, Core Mechanism, Dataset/Metric, Strengths, Limitations)
   - Quantitative trend analysis and open research bottlenecks
4. Save the complete survey as `survey_report.md` (and `references.bib` if citations were resolved) in the workspace.
