---
name: peer-review
description: Perform rigorous academic peer review of manuscripts, drafts, and experimental designs covering novelty, soundness, statistics, reproducibility, and ethics.
---

# Rigorous Academic Peer Review

1. Read the manuscript or workspace draft thoroughly with `read_file`.
2. Verify key cited claims against live databases (`search_openalex`, `resolve_doi`) when references are provided.
3. Deliver a structured review report (`peer_review.md`):
   - **Summary & Contributions**
   - **Strengths**
   - **Major Weaknesses** (methodological flaws, missing baselines, statistical validity, unsupported claims)
   - **Minor Comments & Clarity**
   - **Actionable Revision Checklist**
