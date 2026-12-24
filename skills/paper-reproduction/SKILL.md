---
name: paper-reproduction
description: Systematically reproduce algorithms, experiments, and ablation tables from academic papers using local Python execution and strict discrepancy auditing.
---

# Paper Reproduction Protocol

1. Retrieve paper metadata via `resolve_doi` or `search_arxiv` (or read uploaded PDF with `read_file`).
2. Extract exact equations, architecture dimensions, preprocessing steps, hyperparameters, and evaluation metrics.
3. Implement clean modular code in `reproduction/` and run deterministic seeded verification with `run_python`.
4. Produce `reproduction_report.md` comparing claimed vs. observed results, highlighting any missing implementation details or compute discrepancies.
