# Methodology & Applicability Boundaries

## 1. Core Architectural Innovation: Decoupled Source-Bound IR

Most AI diagram workflows fall into one of two brittle extremes:
1. **Text-to-Image / Raster Generation**: Produces visually stylized PNGs, but routinely hallucinates text, reverses activation/inhibition arrows, breaks spelling, and yields uneditable bitmaps unsuitable for journal revision.
2. **Direct LLM SVG Authoring**: Ask an LLM to emit raw `<svg>` XML in one shot. The LLM frequently miscalculates bounding boxes, causes overlapping labels, forgets `<marker>` orientation for T-bars, omits provenance, or breaks XML syntax when editing.

**Scientific Schematic Studio** introduces a **two-stage decoupled architecture**:

```text
Primary Sources (PDF / Text / CSV / SVG)
        │
        ▼  [extract_sources.py]  (Grounded inspection; zero guessing)
  Source Index (file + page/row/layer locators)
        │
        ▼  [Agent Scientific Reasoning]
  Source-Bound Schematic IR (JSON, schema-validated)
        │  ├─ Mandatory source_refs[] on every compartment, node, edge, annotation
        │  ├─ Strict semantic relation enum (activation vs inhibition vs binding vs translocation)
        │  └─ Optional data_binding -> [bind_data.py] auto-updates values & syncs legend
        ▼  [compile_schematic.py]  (Deterministic pure-Python vector engine)
  Layered Editable SVG + provenance_map.json
        │  (or [patch_svg.py] for source-preserving edits -> edit_changelog.json)
        ▼  [render_export.py]      (Multi-backend PNG / PDF / TIFF + magic-byte check)
  Real Exported Previews
        │
        ▼  [audit_schematic.py]    (Provenance, collision, grammar, legend-parity, print-pt check)
  Verified Deliverables + Contract-Preserving result.json
```

## 2. Method Improvements Over Existing Tools

| Dimension | Baseline LLM (Raw SVG / Image) | Manual Vector Tools (Illustrator / Inkscape) | Scientific Schematic Studio (This Skill) |
| --- | --- | --- | --- |
| **Provenance Traceability** | None; entities/values often hallucinated | Manual notes; disconnected from SVG DOM | Every element cites `source_refs` in JSON + SVG `data-source-refs` + `provenance_map.json` |
| **Semantic Visual Grammar** | Frequently mixes arrows and T-bars; flattens containment | Relies on manual author discipline | Enforced programmatically via `presets/visual_grammar.json` and checked by `audit_schematic.py` |
| **Data-Driven Legend Sync** | Static; must redraw when table values/categories change | Manual recoloring & text edits | `bind_data.py` updates values/units/categories and re-syncs legend in one command |
| **Source-Preserving Edits** | Often rewrites entire diagram, losing layout/layers | High fidelity but slow and non-reproducible | `patch_svg.py` modifies targeted SVG elements in place and logs structured `edit_changelog.json` |
| **Pre-Flight Compliance** | None; overlaps and tiny fonts caught only by reviewers | Manual visual inspection | `audit_schematic.py` checks collisions, canvas bounds, containment spill, legend parity, and print font size |
| **Runtime Portability** | Often requires external image API keys | Requires GUI desktop environment | Pure Python stdlib core + 6-backend auto-fallback renderer; runs offline in headless containers |

## 3. Honest Applicability Boundaries

To ensure reliable use, this Skill explicitly declares where it excels and where other tools are preferable:

- **Best Fit**:
  - Experimental workflows, computational pipelines, and grant technical roadmaps.
  - Biological/chemical/physical mechanism diagrams with compartments, activation/inhibition/catalysis/binding/translocation edges, and feedback loops.
  - Structural/architectural containment hierarchies with quantitative annotations bound to CSV/TSV/JSON tables.
  - Reproducible, source-cited revisions of existing SVG schematics.
- **Outside Scope (Use Specialized Tools Instead)**:
  - **Statistical Data Charts** (boxplots, scatter plots, volcano plots, heatmaps, Kaplan-Meier curves): Use `matplotlib`, `seaborn`, or `ggplot2`.
  - **3D Molecular / Anatomical Illustrations**: Use PyMOL, ChimeraX, or Blender.
  - **Editorial Cover Art / Freeform Vector Illustration**: Use Adobe Illustrator or Inkscape directly.
  - **Automated OCR of Unreadable Low-Res Scans**: Requires verified human transcription before schematic encoding.

## 4. Verification & Reproducibility

This Skill does not ship fabricated benchmark scores. Every run generates objective, machine-checkable quality evidence in `audit_report.json` (provenance coverage ratio, overlap pair count, inhibition marker check, legend-data parity, and print font size estimate) alongside `export_report.json` (actual rendering backend, file sizes, and pixel dimensions).
