# Scientific Schematic Studio (`scientific-schematic-studio`)

A deterministic, source-bound Agent Skill for generating, data-linking, editing, and publication-auditing scientific schematics (experimental workflows, structural hierarchies, and biological/physical mechanism diagrams).

## Why This Skill Exists

Conventional LLM-based diagram generation suffers from four recurring scientific failure modes:

1. **Semantic Hallucination**: Confusing activation (`→`) with inhibition (`⊣`), reversing upstream/downstream order, flattening nested containment into parallel boxes, or inventing gene names/units absent from source material.
2. **Legend–Data Drift**: Legends that fail to match the categories, colors, or values in the backing data table—and require full manual redrawing when source data changes.
3. **Non-Editable Outputs**: Delivering flat raster bitmaps where text cannot be selected and layers cannot be edited in Inkscape or Adobe Illustrator.
4. **Export Non-Compliance**: Missing font fallbacks, tiny print text (<5 pt), broken XML, or unverified PNG/PDF renders.

**Scientific Schematic Studio** solves these by decoupling **scientific reasoning** (LLM constructs a provenance-anchored JSON Intermediate Representation) from **deterministic vector engineering** (pure-Python layered SVG compiler, data binder, source-preserving SVG patcher, multi-backend exporter, and pre-flight auditor).

## Directory Structure

```text
.
├── SKILL.md                          # Agent entrypoint (YAML frontmatter + 3-mode executable SOP)
├── README.md                         # Overview, installation, usage, and architecture
├── schema/
│   └── schematic_ir.schema.json      # Formal JSON Schema for Source-Bound Schematic IR
├── presets/
│   ├── journal_presets.json          # Nature, Science, Cell, PNAS, IEEE, Grant, Slide specs
│   ├── palettes.json                 # Colorblind-safe palettes (Okabe-Ito, Tol Muted, NPG)
│   └── visual_grammar.json           # Standardized arrow/T-bar/catalysis/binding/translocation rules
├── templates/
│   ├── mechanism_template.json       # Biological/physical pathway template
│   ├── workflow_template.json        # Experimental/computational pipeline template
│   └── hierarchy_template.json       # Nested containment/architecture template
├── scripts/
│   ├── discover_env.py               # Probes resources.yaml, installed fonts, and SVG/PDF tools
│   ├── extract_sources.py            # Extracts PDFs, CSV/TSV tables, text, and SVG inventories
│   ├── bind_data.py                  # Binds external data tables to IR & auto-syncs legends
│   ├── compile_schematic.py          # Compiles IR -> layered editable SVG + provenance_map.json
│   ├── patch_svg.py                  # Applies source-preserving edits to existing SVGs + changelog
│   ├── render_export.py              # Multi-backend SVG -> PNG/PDF/TIFF exporter + verification
│   ├── audit_schematic.py            # Pre-flight provenance, geometry, grammar & journal auditor
│   ├── build_result.py               # Contract-preserving result.json assembler
│   └── self_test.py                  # Local end-to-end smoke test on synthetic examples
├── docs/
│   ├── METHODOLOGY.md                # Architecture, design comparison, and applicability boundaries
│   ├── EXPORT_AND_FONTS.md           # Journal presets, font installation & fallback guide
│   └── EXCEPTION_HANDLING.md         # Failure taxonomy, conflict logging, and partial delivery rules
└── examples/                         # SYNTHETIC EXAMPLES ONLY (not formal evaluation cases)
    ├── README.md
    ├── example_mechanism_ir.json
    ├── example_data_table.csv
    ├── example_workflow_ir.json
    └── example_edit_ops.json
```

## Requirements & Dependencies

- **Core Toolchain (Zero External Dependencies)**: Python 3.9+ standard library runs `discover_env.py`, `extract_sources.py`, `bind_data.py`, `compile_schematic.py`, `patch_svg.py`, `audit_schematic.py`, and `build_result.py`.
- **SVG -> PNG/PDF Rendering (Auto-Detected Multi-Backend)**: `render_export.py` automatically uses the highest-fidelity backend installed in the runtime environment:
  - `rsvg-convert` (`librsvg2-bin`) — fast, crisp vector PDF/PNG
  - `cairosvg` (`pip install cairosvg`)
  - `inkscape`
  - `resvg` (PNG)
  - `playwright` (Chromium headless) — highest CSS/font fidelity
  - `libreoffice` / `soffice` (PDF, plus PNG when paired with `pdftoppm`)
  - `PyMuPDF` (`fitz`, `pip install pymupdf`) — final pure-Python fallback
- **Optional TIFF Export**: `Pillow` (`pip install pillow`)
- **Optional PDF Text Extraction**: `pymupdf` (`fitz`), `pdfplumber`, `pypdf`, or `pdftotext` (`poppler-utils`).

## Quick Verification (Synthetic Examples)

Run the built-in self-test (writes temporary outputs to a scratch directory and tests all 3 modes: Mechanism Generation, Data-Bound Workflow & Legend Sync, and Source-Preserving SVG Patching):

```bash
python3 scripts/self_test.py
```

## Boundaries & Maintenance

- **Strict Boundaries**: Not designed for statistical computing (use R/matplotlib/seaborn for statistical plots), 3D molecular rendering (use PyMOL/ChimeraX), or artistic illustrations.
- **Maintenance**: Semantic visual grammar, journal presets, and colorblind-safe palettes are stored in modular JSON files under `presets/` so labs or journals can extend rules without modifying Python code.
