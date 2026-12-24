---
name: scientific-visualization
description: Create publication-grade statistical charts, schematics, and editable SVG/PNG scientific figures following Nature/Cell/NeurIPS visual design standards.
---

# Publication-Grade Scientific Visualization

1. Use clean typography, generous whitespace, legible axis labels with physical/statistical units, and colorblind-safe Okabe-Ito palettes (`#0072B2`, `#E69F00`, `#009E73`, `#CC79A7`, `#D55E00`, `#56B4E9`).
2. For data plots, execute Python scripts via `run_python` and save both vector (`.svg`) and high-DPI raster (`.png`, 300 DPI) files into `figures/`.
3. For architecture or mechanistic diagrams, write clean standalone `.svg` files directly or pair them with Mermaid diagrams in the report.
4. Annotate statistical significance, sample sizes (`n`), error bars (SD/SEM/95% CI), and source data paths explicitly.
