#!/usr/bin/env python3
"""
bind_data.py - Bind external CSV/TSV/JSON source tables to Schematic IR nodes,
update values/units/categories deterministically, record provenance refs,
and auto-synchronize legend entries with actual diagram categories & relations.
"""

import argparse
import csv
import json
import sys
from pathlib import Path


def load_table(table_path: Path):
    ext = table_path.suffix.lower()
    if ext == ".json":
        data = json.loads(table_path.read_text(encoding="utf-8-sig"))
        if isinstance(data, list):
            return [(idx + 1, row) for idx, row in enumerate(data) if isinstance(row, dict)]
        if isinstance(data, dict) and isinstance(data.get("rows"), list):
            return [(idx + 1, row) for idx, row in enumerate(data["rows"]) if isinstance(row, dict)]
        raise ValueError(f"Unsupported JSON table shape in {table_path}")

    delimiter = "\t" if ext == ".tsv" else ","
    with table_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        return [(idx, row) for idx, row in enumerate(reader, start=1)]


def resolve_table_path(raw_path: str, base_dir: Path) -> Path:
    p = Path(raw_path)
    if p.is_absolute() and p.is_file():
        return p
    candidate = base_dir / raw_path
    if candidate.is_file():
        return candidate
    return p


def sync_legend(ir: dict, palette_data: dict, grammar_data: dict):
    """Synchronize legend.items from actual nodes & edges so legend never drifts from data."""
    legend = ir.setdefault("legend", {"enabled": True, "title": "Legend", "position": "bottom"})
    if not legend.get("enabled", True):
        return {"synced": False, "reason": "legend disabled"}

    palette_name = ir.get("palette", "okabe_ito")
    palette = palette_data.get("palettes", {}).get(palette_name) or next(iter(palette_data["palettes"].values()))
    colors = palette["colors"]
    semantic_edges = palette.get("semantic_edges", {})
    grammar_rels = grammar_data.get("relations", {})

    new_items = []
    seen_keys = set()

    if legend.get("auto_sync_from_nodes", True):
        cat_order = []
        cat_meta = {}
        for node in ir.get("nodes", []):
            cat = node.get("category", "Default")
            if cat not in cat_meta:
                cat_order.append(cat)
                cat_meta[cat] = {
                    "fill": node.get("fill"),
                    "stroke": node.get("stroke"),
                    "shape": node.get("shape", "rounded_rect"),
                }
        for idx, cat in enumerate(cat_order):
            swatch = colors[idx % len(colors)]
            meta = cat_meta[cat]
            key = f"cat:{cat}"
            if key not in seen_keys:
                seen_keys.add(key)
                new_items.append(
                    {
                        "key": key,
                        "label": cat,
                        "kind": "node_category",
                        "color": meta["fill"] or swatch["fill"],
                        "stroke": meta["stroke"] or swatch["stroke"],
                        "shape": meta["shape"],
                    }
                )

    if legend.get("auto_sync_from_edges", True):
        rel_order = []
        for edge in ir.get("edges", []):
            rel = edge.get("relation", "sequence")
            if rel not in rel_order:
                rel_order.append(rel)
        for rel in rel_order:
            key = f"rel:{rel}"
            if key not in seen_keys:
                seen_keys.add(key)
                g_info = grammar_rels.get(rel, {})
                new_items.append(
                    {
                        "key": key,
                        "label": g_info.get("label", rel.replace("_", " ").title()),
                        "kind": "edge_relation",
                        "relation": rel,
                        "color": semantic_edges.get(rel, "#2E3440"),
                        "stroke": semantic_edges.get(rel, "#2E3440"),
                    }
                )

    # Preserve explicit custom/scale items if any
    for existing in legend.get("items", []):
        if existing.get("kind") in {"scale", "compartment"} and existing.get("key") not in seen_keys:
            new_items.append(existing)

    legend["items"] = new_items
    return {"synced": True, "item_count": len(new_items)}


def main():
    parser = argparse.ArgumentParser(description="Bind source data tables to Schematic IR and sync legend.")
    parser.add_argument("--ir", required=True, help="Input Schematic IR JSON path")
    parser.add_argument("--out", required=True, help="Output updated Schematic IR JSON path")
    parser.add_argument("--data-dir", default="", help="Base directory for resolving relative table_file paths")
    parser.add_argument("--report", default="", help="Optional path to write data_binding_report.json")
    args = parser.parse_args()

    ir_path = Path(args.ir)
    ir = json.loads(ir_path.read_text(encoding="utf-8-sig"))
    base_dir = Path(args.data_dir) if args.data_dir else ir_path.parent

    skill_root = Path(__file__).resolve().parent.parent
    palette_data = json.loads((skill_root / "presets" / "palettes.json").read_text(encoding="utf-8"))
    grammar_data = json.loads((skill_root / "presets" / "visual_grammar.json").read_text(encoding="utf-8"))

    sources = ir.setdefault("sources", [])
    existing_source_ids = {s["source_id"] for s in sources if "source_id" in s}

    table_cache = {}
    updates = []
    errors = []

    for node in ir.get("nodes", []):
        binding = node.get("data_binding")
        if not binding:
            continue
        raw_table = binding.get("table_file")
        key_col = binding.get("key_column")
        key_val = str(binding.get("key_value", ""))
        if not raw_table or not key_col:
            errors.append({"node_id": node.get("id"), "error": "Missing table_file or key_column in data_binding"})
            continue

        tpath = resolve_table_path(raw_table, base_dir)
        if not tpath.is_file():
            errors.append({"node_id": node.get("id"), "error": f"Table file not found: {tpath}"})
            continue

        if str(tpath) not in table_cache:
            try:
                table_cache[str(tpath)] = load_table(tpath)
            except Exception as exc:
                errors.append({"node_id": node.get("id"), "error": f"Failed to load table {tpath}: {exc}"})
                continue

        matched_row = None
        matched_idx = None
        for row_idx, row in table_cache[str(tpath)]:
            if str(row.get(key_col, "")).strip() == key_val.strip():
                matched_row = row
                matched_idx = row_idx
                break

        if matched_row is None:
            errors.append(
                {
                    "node_id": node.get("id"),
                    "error": f"No row matched {key_col}={key_val!r} in {tpath.name}",
                }
            )
            continue

        old_val = node.get("value")
        old_unit = node.get("unit")
        old_cat = node.get("category")

        val_col = binding.get("value_column")
        unit_col = binding.get("unit_column")
        cat_col = binding.get("category_column")

        if val_col and val_col in matched_row:
            raw_v = matched_row[val_col]
            try:
                num_v = float(raw_v)
                node["value"] = int(num_v) if num_v.is_integer() and "." not in str(raw_v) else num_v
            except Exception:
                node["value"] = raw_v

        if unit_col and unit_col in matched_row:
            node["unit"] = str(matched_row[unit_col]).strip()

        if cat_col and cat_col in matched_row and str(matched_row[cat_col]).strip():
            node["category"] = str(matched_row[cat_col]).strip()

        tpl = binding.get("label_template")
        if tpl:
            ctx = dict(matched_row)
            ctx["value"] = node.get("value", "")
            ctx["unit"] = node.get("unit", "")
            ctx["category"] = node.get("category", "")
            try:
                node["sublabel"] = tpl.format(**ctx)
            except Exception as exc:
                errors.append({"node_id": node.get("id"), "error": f"label_template error: {exc}"})
        elif val_col and node.get("value") is not None:
            unit_str = f" {node['unit']}" if node.get("unit") else ""
            node["sublabel"] = f"{node['value']}{unit_str}"

        src_id = f"DATA_{tpath.stem}_R{matched_idx}"
        if src_id not in existing_source_ids:
            existing_source_ids.add(src_id)
            sources.append(
                {
                    "source_id": src_id,
                    "file": tpath.name,
                    "locator": f"row {matched_idx} ({key_col}={key_val})",
                    "excerpt": json.dumps(matched_row, ensure_ascii=False),
                    "source_type": "table",
                }
            )
        refs = node.setdefault("source_refs", [])
        if src_id not in refs:
            refs.append(src_id)

        updates.append(
            {
                "node_id": node.get("id"),
                "table": tpath.name,
                "row_index": matched_idx,
                "source_id": src_id,
                "changes": {
                    "value": [old_val, node.get("value")],
                    "unit": [old_unit, node.get("unit")],
                    "category": [old_cat, node.get("category")],
                    "sublabel": node.get("sublabel"),
                },
            }
        )

    legend_status = sync_legend(ir, palette_data, grammar_data)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")

    report = {
        "status": "ok" if not errors else "partial_with_errors",
        "bound_nodes": len(updates),
        "error_count": len(errors),
        "updates": updates,
        "errors": errors,
        "legend_sync": legend_status,
    }
    if args.report:
        rpath = Path(args.report)
        rpath.parent.mkdir(parents=True, exist_ok=True)
        rpath.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
