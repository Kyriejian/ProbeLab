---
name: scientific-slides
description: Design and generate structured academic presentation decks (.pptx) for group meetings, conferences, and thesis defenses using the 9 built-in slide layouts.
---

# Scientific Slides & PPTX Generation

1. Structure the talk clearly: Cover → Motivation & Research Gap → Method / Architecture (`flow` or `comparison`) → Quantitative Results (`metrics`, `table`, `bar`, `figure`) → Limitations & Takeaway.
2. Keep every slide scannable: max 4–6 concise bullets per slide, clear figure captions, and detailed talking points in `notes`.
3. Call `create_presentation` with a validated JSON spec using layouts from `["cover","section","content","flow","comparison","metrics","table","bar","figure"]` and save to `slides/<deck_name>.pptx`.
4. After generating the `.pptx`, inform the user they can click the artifact card to preview every slide directly in the split-pane viewer.
