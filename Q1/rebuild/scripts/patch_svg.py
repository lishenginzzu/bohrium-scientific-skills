#!/usr/bin/env python3
"""
patch_svg.py - Source-preserving SVG editor.
Applies targeted, provenance-tracked edits to an existing SVG without flattening layers
or discarding untouched vector elements, and emits a structured edit_changelog.json.
"""

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", SVG_NS)
ET.register_namespace("inkscape", INKSCAPE_NS)


def local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def find_by_id(root: ET.Element, target_id: str):
    for elem in root.iter():
        if elem.attrib.get("id") == target_id:
            return elem
    return None


def find_parent(root: ET.Element, child: ET.Element):
    for parent in root.iter():
        for c in list(parent):
            if c is child:
                return parent
    return None


def append_source_refs(elem: ET.Element, source_refs):
    if not source_refs:
        return
    existing = [s.strip() for s in elem.attrib.get("data-source-refs", "").split(",") if s.strip()]
    for ref in source_refs:
        if ref not in existing:
            existing.append(ref)
    elem.attrib["data-source-refs"] = ",".join(existing)


def apply_ops(root: ET.Element, ops_spec: dict):
    version = str(ops_spec.get("version", "1.1"))
    changelog = {
        "status": "ok",
        "version": version,
        "applied_count": 0,
        "failed_count": 0,
        "changes": [],
        "errors": [],
    }

    for idx, op in enumerate(ops_spec.get("operations", []), start=1):
        op_type = op.get("op")
        op_id = op.get("op_id", f"op_{idx}")
        source_refs = op.get("source_refs", [])
        reason = op.get("reason", "")

        if op_type == "replace_text":
            target_id = op.get("target_id")
            match_text = op.get("match_text")
            new_text = op.get("new_text", "")
            matched = None

            if target_id:
                elem = find_by_id(root, target_id)
                if elem is not None:
                    if local_tag(elem.tag) == "text":
                        matched = elem
                    else:
                        # Find first <text> child inside group
                        for sub in elem.iter():
                            if local_tag(sub.tag) == "text":
                                matched = sub
                                break
            elif match_text is not None:
                for elem in root.iter():
                    if local_tag(elem.tag) == "text" and "".join(elem.itertext()).strip() == match_text.strip():
                        matched = elem
                        break

            if matched is None:
                changelog["failed_count"] += 1
                changelog["errors"].append({"op_id": op_id, "op": op_type, "error": "Target text element not found"})
                continue

            old_text = "".join(matched.itertext()).strip()
            tspans = [c for c in list(matched) if local_tag(c.tag) == "tspan"]
            if tspans:
                tspans[0].text = new_text
                for extra in tspans[1:]:
                    matched.remove(extra)
            else:
                matched.text = new_text
            matched.attrib["data-edit-version"] = version
            append_source_refs(matched, source_refs)
            changelog["applied_count"] += 1
            changelog["changes"].append(
                {
                    "op_id": op_id,
                    "op": op_type,
                    "target_id": matched.attrib.get("id") or target_id,
                    "before": old_text,
                    "after": new_text,
                    "source_refs": source_refs,
                    "reason": reason,
                }
            )

        elif op_type == "set_attribute":
            target_id = op.get("target_id")
            attr = op.get("attribute")
            value = str(op.get("value", ""))
            elem = find_by_id(root, target_id) if target_id else None
            if elem is None or not attr:
                changelog["failed_count"] += 1
                changelog["errors"].append({"op_id": op_id, "op": op_type, "error": f"Element {target_id!r} or attribute missing"})
                continue
            # If target is a <g> and attribute is fill/stroke, apply to first shape child when requested
            apply_elem = elem
            if local_tag(elem.tag) == "g" and op.get("apply_to_shape_child", True) and attr in {"fill", "stroke", "stroke-width"}:
                for sub in elem:
                    if local_tag(sub.tag) in {"rect", "ellipse", "polygon", "path", "circle", "line"}:
                        apply_elem = sub
                        break
            old_val = apply_elem.attrib.get(attr)
            apply_elem.attrib[attr] = value
            elem.attrib["data-edit-version"] = version
            append_source_refs(elem, source_refs)
            changelog["applied_count"] += 1
            changelog["changes"].append(
                {
                    "op_id": op_id,
                    "op": op_type,
                    "target_id": target_id,
                    "attribute": attr,
                    "before": old_val,
                    "after": value,
                    "source_refs": source_refs,
                    "reason": reason,
                }
            )

        elif op_type == "move_element":
            target_id = op.get("target_id")
            dx = float(op.get("dx", 0))
            dy = float(op.get("dy", 0))
            elem = find_by_id(root, target_id) if target_id else None
            if elem is None:
                changelog["failed_count"] += 1
                changelog["errors"].append({"op_id": op_id, "op": op_type, "error": f"Element {target_id!r} not found"})
                continue
            old_tf = elem.attrib.get("transform", "")
            new_tf = f"{old_tf} translate({dx:.1f},{dy:.1f})".strip()
            elem.attrib["transform"] = new_tf
            elem.attrib["data-edit-version"] = version
            append_source_refs(elem, source_refs)
            changelog["applied_count"] += 1
            changelog["changes"].append(
                {
                    "op_id": op_id,
                    "op": op_type,
                    "target_id": target_id,
                    "before": old_tf,
                    "after": new_tf,
                    "source_refs": source_refs,
                    "reason": reason,
                }
            )

        elif op_type == "add_annotation":
            parent_id = op.get("layer_id", "layer-annotations")
            parent = find_by_id(root, parent_id)
            if parent is None:
                parent = root
            ann_id = op.get("id", f"ann-edit-{idx}")
            text_el = ET.SubElement(
                parent,
                f"{{{SVG_NS}}}text",
                {
                    "id": ann_id,
                    "x": str(op.get("x", 40)),
                    "y": str(op.get("y", 40)),
                    "font-size": str(op.get("font_size", 11.5)),
                    "font-weight": str(op.get("font_weight", "500")),
                    "fill": str(op.get("color", "#1E293B")),
                    "text-anchor": str(op.get("anchor", "start")),
                    "data-edit-version": version,
                },
            )
            text_el.text = str(op.get("text", ""))
            append_source_refs(text_el, source_refs)
            changelog["applied_count"] += 1
            changelog["changes"].append(
                {
                    "op_id": op_id,
                    "op": op_type,
                    "target_id": ann_id,
                    "after": text_el.text,
                    "source_refs": source_refs,
                    "reason": reason,
                }
            )

        elif op_type == "remove_element":
            target_id = op.get("target_id")
            elem = find_by_id(root, target_id) if target_id else None
            parent = find_parent(root, elem) if elem is not None else None
            if elem is None or parent is None:
                changelog["failed_count"] += 1
                changelog["errors"].append({"op_id": op_id, "op": op_type, "error": f"Element {target_id!r} not found"})
                continue
            parent.remove(elem)
            changelog["applied_count"] += 1
            changelog["changes"].append(
                {
                    "op_id": op_id,
                    "op": op_type,
                    "target_id": target_id,
                    "source_refs": source_refs,
                    "reason": reason,
                }
            )

        elif op_type == "set_font_family":
            new_font = str(op.get("font_family", "DejaVu Sans, Arial, sans-serif"))
            old_root_font = root.attrib.get("font-family")
            root.attrib["font-family"] = new_font
            touched = 0
            for elem in root.iter():
                if local_tag(elem.tag) == "text" and "font-family" in elem.attrib:
                    elem.attrib["font-family"] = new_font
                    touched += 1
            changelog["applied_count"] += 1
            changelog["changes"].append(
                {
                    "op_id": op_id,
                    "op": op_type,
                    "before": old_root_font,
                    "after": new_font,
                    "text_elements_updated": touched,
                    "source_refs": source_refs,
                    "reason": reason,
                }
            )
        else:
            changelog["failed_count"] += 1
            changelog["errors"].append({"op_id": op_id, "op": op_type, "error": f"Unsupported op: {op_type}"})

    if changelog["failed_count"] > 0:
        changelog["status"] = "partial_with_errors"
    return changelog


def main():
    parser = argparse.ArgumentParser(description="Apply source-preserving edits to an existing SVG.")
    parser.add_argument("--in-svg", required=True, help="Input SVG file path")
    parser.add_argument("--ops", required=True, help="JSON file describing edit operations")
    parser.add_argument("--out-svg", required=True, help="Output edited SVG file path")
    parser.add_argument("--out-changelog", default="", help="Output edit_changelog.json path")
    args = parser.parse_args()

    in_svg = Path(args.in_svg)
    ops_spec = json.loads(Path(args.ops).read_text(encoding="utf-8-sig"))

    tree = ET.parse(str(in_svg))
    root = tree.getroot()
    changelog = apply_ops(root, ops_spec)
    changelog["input_svg"] = str(in_svg)
    changelog["output_svg"] = str(args.out_svg)

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(out_svg), encoding="utf-8", xml_declaration=True)

    log_path = Path(args.out_changelog) if args.out_changelog else out_svg.with_suffix(".changelog.json")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(changelog, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(changelog, ensure_ascii=False, indent=2))
    if changelog["failed_count"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
