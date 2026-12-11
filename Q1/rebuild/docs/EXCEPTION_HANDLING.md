# Exception Handling & Partial Delivery Protocol

Scientific integrity requires honest handling of incomplete inputs, conflicting evidence, and runtime limitations. Never fabricate missing facts or fake export results.

## 1. Missing Source Materials or Unreadable Files

- **Trigger**: `extract_sources.py` reports a missing file, empty PDF text layer (scanned PDF without OCR), or `bind_data.py` cannot find a referenced table/row.
- **Action**:
  1. Check if `tesseract` (OCR) or `pdftoppm` is available in `env_report.json` to inspect scanned pages.
  2. If data remains unavailable, **do not invent values, gene names, or units**.
  3. Mark affected IR elements with `"uncertainty": "Missing in provided sources"` or omit unverified entities.
  4. Build `result.json` with `--status partial` and list exact missing files/fields via `--uncertainty "..."`.

## 2. Conflicting Source Descriptions

- **Trigger**: Two source documents (or text vs. table) disagree on directionality, numeric value, unit, or relationship type (e.g., Source A states activation while Source B states inhibition).
- **Action**:
  1. Do **not** silently pick one without documentation.
  2. Add an entry to `ir["conflicts"]` citing both `source_refs` and explaining the chosen conservative rendering (prioritizing primary experimental data/tables over secondary summaries).
  3. Add a subtle annotation or note in `result.json` `uncertainty[]` so reviewers can verify the conflict immediately.

## 3. Legend–Data Mismatch

- **Trigger**: `audit_schematic.py` reports `LEGEND_MISSING_CATEGORY`, `LEGEND_EXTRA_CATEGORY`, or `LEGEND_MISSING_RELATION`.
- **Action**:
  1. Enable `"auto_sync_from_nodes": true` and `"auto_sync_from_edges": true` in `ir["legend"]`.
  2. Run `scripts/bind_data.py` (even if no external CSV is bound, it synchronizes the legend deterministically from actual IR nodes and edges).
  3. Recompile with `compile_schematic.py` and re-audit.

## 4. Missing Fonts or CJK Glyph Tofu (`□□□`)

- **Trigger**: `discover_env.py` shows `Arial`/`Helvetica` or CJK fonts are absent.
- **Action**:
  1. Use `fonts.recommended_cjk` (if any Chinese/Japanese/Korean text is present) or `fonts.recommended_sans` from `env_report.json` as `--font-family`.
  2. Record the font substitution honestly in `result.json` `uncertainty[]` (e.g., `"Substituted Arial with DejaVu Sans because Arial is not installed in container"`).

## 5. Renderer Backend Failure

- **Trigger**: A rendering backend crashes or is missing when running `render_export.py`.
- **Action**:
  1. `render_export.py` automatically cascades through:
     - PNG: `rsvg-convert` -> `cairosvg` -> `inkscape` -> `resvg` -> `playwright` -> `libreoffice + pdftoppm` -> `pymupdf`
     - PDF: `rsvg-convert` -> `cairosvg` -> `inkscape` -> `playwright` -> `libreoffice` -> `pymupdf`
  2. Each output is verified by magic bytes (`\x89PNG` / `%PDF-`) and non-zero size.
  3. If **all** backends fail in a constrained environment, preserve the valid `.svg` and `provenance_map.json`, record `export_report.json`, set `result.json` `--status partial`, and report the exact missing renderer without faking binary files.

## 6. Budget Guardrail (64 Requests / 900 Seconds)

- Always complete a working, audited first-pass deliverable (`schematic.svg`, `schematic.png`, `schematic.pdf`, `provenance_map.json`, `audit_report.json`, `result.json`) **early** in the session.
- Only spend subsequent iterations refining layout spacing, edge routing, or label wrapping—so even if time or request limits approach, `/app/output` already holds valid, complete, verified artifacts.
