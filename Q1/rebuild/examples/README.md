# Synthetic Minimal Examples (`[EXAMPLE ONLY]`)

> **Notice**: All files in this directory are **synthetic minimal examples** created solely to demonstrate the Skill's interface, schema, and 3 execution modes. They are **NOT** official competition cases, whiteboards, or formal evaluation outputs.

## Included Synthetic Examples

1. **Mode A — Biological Mechanism Schematic**: `example_mechanism_ir.json`
   - Demonstrates nested compartments (`Extracellular`, `Cytoplasm`, `Nucleus`), distinct semantic edges (`binding`, `activation`, `inhibition` with T-bar, `translocation`, `feedback_negative`), and full `source_refs` grounding.
2. **Mode B — Data-Driven Workflow & Auto-Legend Sync**: `example_workflow_ir.json` + `example_data_table.csv`
   - Demonstrates binding external CSV metrics (`mean_yield`, `unit`, `stage_group`) to workflow nodes via `bind_data.py` and automatically synchronizing the legend when table data updates.
3. **Mode C — Source-Preserving SVG Edit**: `example_edit_ops.json`
   - Demonstrates applying targeted, provenance-cited edits (`replace_text`, `set_attribute`, `add_annotation`) to an existing SVG via `patch_svg.py` while preserving all layers and producing `edit_changelog.json`.

## How to Run All 3 Examples Locally

```bash
python3 scripts/self_test.py
```

`self_test.py` runs all three modes inside a temporary directory (so no binary outputs pollute the Skill repository) and validates every output with `audit_schematic.py` and `build_result.py`.
