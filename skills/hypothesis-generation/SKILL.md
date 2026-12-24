---
name: hypothesis-generation
description: Formulate novel, falsifiable scientific hypotheses and experimental roadmaps grounded in verified literature gaps and quantitative baselines.
---

# Scientific Hypothesis Generation

1. Inspect existing literature via `search_arxiv` / `search_openalex` to establish the true state of the art.
2. Identify 2–3 concrete bottlenecks (theoretical assumptions, scaling limits, evaluation blind spots, or biological/physical trade-offs).
3. Propose 3–5 ranked hypotheses, each specifying:
   - **Core Claim & Mechanism**
   - **Why Prior Work Misses It**
   - **Falsifiable Prediction & Ablation Plan**
   - **Failure Modes & Controls**
4. Write `hypotheses.md` to the active workspace.
