---
name: scientific-schematic-studio
description: "Source-bound scientific schematic generation and source-preserving editing Skill. Use when creating, updating, or auditing publication-ready scientific diagrams—including experimental/computational workflows, structural containment/hierarchy diagrams, and biological/physical mechanism & pathway schematics—from papers, PDFs, tables, or existing SVGs. Enforces provenance grounding, semantic visual grammar (activation vs inhibition vs containment), data-driven legend synchronization, layered editable SVG output, real PNG/PDF exports, and pre-flight compliance auditing. 适用于科研示意图生成与编辑、机制通路图、实验流程图、结构层级图、数据联动图例重绘与保留来源的 SVG 修改。"
version: "1.0.0"
---

# Scientific Schematic Studio (`scientific-schematic-studio`)

## 1. Purpose, Trigger Conditions & Task Boundary

This Skill turns primary scientific materials (text, PDFs, CSV/TSV/JSON tables, or existing SVG files) into **scientifically accurate, provenance-traceable, editable layered SVG schematics** together with **real rendered PNG/PDF (and optional TIFF) exports**, **provenance/change logs**, and **contract-preserving `result.json`**.

| In Scope (Trigger This Skill) | Out of Scope (Do Not Use This Skill For) |
| --- | --- |
| Scientific workflows, experimental protocols, technical roadmaps | Statistical hypothesis testing or raw numerical data modeling |
| Structural, architectural, and hierarchical containment diagrams | Artistic cover illustrations, decorative posters, or photo retouching |
| Biological/physical mechanism & signaling pathway schematics | Full paper writing or narrative literature reviews |
| Data-table-driven schematic annotation & legend synchronization | Submitting raster-only screenshots without editable vector source |
| Source-preserving editing of existing SVG diagrams with diff logs | Fabricating unverified entities, genes, values, or units |

## 2. Hard Scientific & Runtime Invariants

1. **Zero Hallucination**: Every node, compartment, edge, numeric value, and unit MUST cite at least one verifiable `source_id` in `sources[]` pointing to actual input files (file name + page/section/line/row). Never invent gene names, concentrations, timepoints, or units. Never fill missing facts from a mismatched domain label.
2. **Strict Visual Grammar** (`presets/visual_grammar.json`):
   - `activation` / `causal` / `sequence` / `conversion` -> pointed solid arrow (`arrow_solid`).
   - `inhibition` / `feedback_negative` -> blunt perpendicular T-bar (`tbar`). **Never use a pointed arrow for inhibition.**
   - `catalysis` -> open circle (`circle_open`, dashed).
   - `binding` -> symmetric diamonds (`diamond_solid` on both ends, no directional arrow).
   - `translocation` -> dashed open arrow (`arrow_open`) crossing compartment boundaries.
   - **Containment** -> place child nodes inside their compartment region and tag each node `<g>` with `data-compartment-id`; `audit_schematic.py` flags compartment spill. Never flatten containment into parallel boxes.
3. **Real Editable Deliverables + Real Previews**: Always deliver a layered, text-editable `.svg` (never rasterized `<image>` wrappers) AND real rendered `.png` / `.pdf` exports verified by magic bytes and dimensions.
4. **Contract Preservation**: Always read `/input/case.json` and `task.md`. In `/app/output/result.json`, preserve **all** original `output_contract` fields and `case_id`, alongside honest `status`, `sources`, `uncertainty`, and `change_record`.
5. **Budget Discipline (64 requests / 900s)**: Save a valid first-pass SVG + PNG/PDF + `result.json` early (by step 4), then iterate to fix any audit warnings or layout polish.

## 3. Execution Workflow (3 Modes)

Set `SKILL_DIR` to the directory containing this `SKILL.md` (in Harbor evaluation, `/skills/weekly-skill`). Keep intermediate files in `/app/work` and final deliverables in `/app/output`.

### Step 0: Environment & Source Discovery (Always First)

```bash
SKILL_DIR="/skills/weekly-skill"   # adjust if running outside Harbor
python3 "$SKILL_DIR/scripts/discover_env.py" --out /app/work/env_report.json
python3 "$SKILL_DIR/scripts/extract_sources.py" --input-dir /input --out /app/work/source_index.json
```

Read `/app/work/env_report.json` (available fonts & SVG renderers + `environment/resources.yaml`) and `/app/work/source_index.json` (actual `case.json`, `task.md`, PDF page text, CSV/TSV headers/rows, and any existing SVG layers/IDs).

### Choose Execution Mode

- **Mode A — Generate Schematic From Scratch**: Input is text/PDF/specs describing a workflow, hierarchy, or mechanism.
- **Mode B — Data-Driven Schematic / Legend Sync**: Input includes CSV/TSV/JSON data tables whose values, units, or categories drive diagram labels, colors, and legend items.
- **Mode C — Source-Preserving Edit of Existing SVG**: Input includes an existing `.svg` diagram to revise based on new primary sources or revision instructions.

---

### Mode A: Generate From Scratch

1. **Author Grounded IR (`/app/work/schematic_ir.json`)** conforming to `schema/schematic_ir.schema.json` (optionally start from `templates/mechanism_template.json`, `workflow_template.json`, or `hierarchy_template.json`):
   - Populate `sources[]` with exact file names, page/line/row locators, and short verbatim excerpts.
   - Populate `compartments[]` (with `parent_id` for nesting), `nodes[]` (with `category`, `shape`, `compartment_id`, `value`, `unit`, `source_refs`), `edges[]` (with exact semantic `relation` and `source_refs`), `panels[]` (if multi-panel `A`, `B`, `C`), and `annotations[]`.
   - Record any source contradictions explicitly in `conflicts[]` instead of guessing.
   - Pick `journal_preset` from `presets/journal_presets.json` (`nature_single`, `nature_double`, `science_double`, `cell_full`, `pnas_double`, `ieee_double`, `grant_proposal`, `slide_16_9`) and `palette` from `presets/palettes.json` (`okabe_ito`, `tol_muted`, `npg_clean`).
2. **Compile Editable Layered SVG + Provenance Map**:
   ```bash
   python3 "$SKILL_DIR/scripts/compile_schematic.py" \
     --ir /app/work/schematic_ir.json \
     --out-svg /app/output/schematic.svg \
     --out-provenance /app/output/provenance_map.json
   ```
   *(Pass `--font-family "<recommended_sans or recommended_cjk from env_report.json>"` if CJK text is present or default fonts are absent.)*

---

### Mode B: Data-Driven Schematic & Legend Synchronization

1. In `/app/work/schematic_ir.json`, attach a `data_binding` object to each data-linked node:
   ```json
   "data_binding": {
     "table_file": "source_data.csv",
     "key_column": "entity_id",
     "key_value": "N1",
     "value_column": "mean_value",
     "unit_column": "unit",
     "category_column": "group",
     "label_template": "{mean_value} {unit}"
   }
   ```
2. **Run Data Binding & Auto-Legend Sync** (re-run this single command whenever the source table changes!):
   ```bash
   python3 "$SKILL_DIR/scripts/bind_data.py" \
     --ir /app/work/schematic_ir.json \
     --data-dir /input \
     --out /app/work/schematic_ir_bound.json \
     --report /app/work/data_binding_report.json
   ```
3. **Compile SVG** from `/app/work/schematic_ir_bound.json` using `compile_schematic.py`.

---

### Mode C: Source-Preserving Edit of an Existing SVG

1. Inspect the existing SVG's layers, element IDs, and text strings from `/app/work/source_index.json`.
2. Author `/app/work/edit_ops.json` listing atomic, source-cited operations (`replace_text`, `set_attribute`, `move_element`, `add_annotation`, `remove_element`, `set_font_family`):
   ```json
   {
     "version": "1.1",
     "operations": [
       {
         "op_id": "edit_1",
         "op": "replace_text",
         "target_id": "node-kinase",
         "new_text": "MAPK (p-Thr202/Tyr204)",
         "source_refs": ["S2"],
         "reason": "Corrected phosphorylation site per primary source p.4"
       }
     ]
   }
   ```
3. **Apply Patch Without Flattening Layers**:
   ```bash
   python3 "$SKILL_DIR/scripts/patch_svg.py" \
     --in-svg /input/original.svg \
     --ops /app/work/edit_ops.json \
     --out-svg /app/output/schematic_edited.svg \
     --out-changelog /app/output/edit_changelog.json
   ```

---

### Step 4: Export Real PNG/PDF & Run Pre-Flight Audit (All Modes)

```bash
python3 "$SKILL_DIR/scripts/render_export.py" \
  --svg /app/output/schematic.svg \
  --out-dir /app/output \
  --formats png,pdf \
  --dpi 300 \
  --report /app/work/export_report.json

python3 "$SKILL_DIR/scripts/audit_schematic.py" \
  --ir /app/work/schematic_ir.json \
  --svg /app/output/schematic.svg \
  --png /app/output/schematic.png \
  --pdf /app/output/schematic.pdf \
  --out /app/output/audit_report.json
```
*(In Mode C where no IR exists, omit `--ir` when calling `audit_schematic.py`.)*

If `audit_report.json` reports any `fail` findings (e.g., `NODE_OVERLAP`, `OUT_OF_CANVAS`, `UNGROUNDED_ELEMENT`, `LEGEND_MISSING_CATEGORY`, `INHIBITION_WRONG_MARKER`), fix the IR/ops, recompile, re-export, and re-audit until `fail_count == 0`. Also inspect the rendered PNG (if vision is available) or SVG coordinates to confirm clean readability and zero text collision.

### Step 5: Assemble Contract-Preserving `/app/output/result.json`

```bash
python3 "$SKILL_DIR/scripts/build_result.py" \
  --case-json /input/case.json \
  --status completed \
  --summary "Generated source-bound editable schematic with verified PNG/PDF exports." \
  --svg /app/output/schematic.svg \
  --png /app/output/schematic.png \
  --pdf /app/output/schematic.pdf \
  --provenance /app/output/provenance_map.json \
  --audit /app/output/audit_report.json \
  --out /app/output/result.json
```
*(If `case.json` defines specific `output_contract` fields requiring custom values, write them to `/app/work/contract_overrides.json` and pass `--contract-overrides /app/work/contract_overrides.json`. For Mode C, also pass `--changelog /app/output/edit_changelog.json`.)*

## 4. Exception & Failure Handling

| Failure Condition | Detection | Required Handling |
| --- | --- | --- |
| Missing source file or incomplete data | `extract_sources.py` / `bind_data.py` error | **Never fabricate missing data.** Deliver what is grounded, set `--status partial`, and list missing items via `--uncertainty`. |
| Conflicting descriptions across sources | Evidence review during Step 1 | Record in IR `conflicts[]` with both `source_refs`; reflect conservative/primary view and note in `result.json` `uncertainty[]`. |
| Legend-data mismatch | `audit_schematic.py` (`LEGEND_MISSING_*`) | Re-run `bind_data.py` (auto-syncs legend from nodes/edges) and recompile. |
| Missing target font (e.g., Arial or CJK) | `discover_env.py` `fonts.matched_*` | Substitute with installed sans/CJK font stack from `env_report.json` via `--font-family` and document substitution in `uncertainty[]`. |
| Primary SVG renderer unavailable | `render_export.py` backend chain | Automatically falls back across `rsvg-convert -> cairosvg -> inkscape -> resvg -> playwright -> libreoffice(+pdftoppm for PNG) -> pymupdf`. If all fail, report `status: partial` honestly—never fake PNG/PDF. |

## 5. Bundled Resources Index

- Schema: `schema/schematic_ir.schema.json`
- Presets: `presets/journal_presets.json`, `presets/palettes.json`, `presets/visual_grammar.json`
- Templates: `templates/mechanism_template.json`, `templates/workflow_template.json`, `templates/hierarchy_template.json`
- Scripts: `scripts/discover_env.py`, `scripts/extract_sources.py`, `scripts/bind_data.py`, `scripts/compile_schematic.py`, `scripts/patch_svg.py`, `scripts/render_export.py`, `scripts/audit_schematic.py`, `scripts/build_result.py`, `scripts/self_test.py`
- Docs & Synthetic Examples: `README.md`, `docs/METHODOLOGY.md`, `docs/EXPORT_AND_FONTS.md`, `docs/EXCEPTION_HANDLING.md`, `examples/README.md`
