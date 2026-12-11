#!/usr/bin/env python3
"""
audit_schematic.py - Pre-flight scientific, geometric, provenance, legend-parity,
and publication-compliance auditor for Schematic IR + SVG + exported previews.
"""

import argparse
import json
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def check_ir(ir: dict, preset_data: dict, grammar_data: dict):
    findings = []

    sources = {s["source_id"]: s for s in ir.get("sources", []) if "source_id" in s}
    if not sources:
        findings.append({"severity": "fail", "code": "NO_SOURCES", "message": "IR has no entries in sources[]."})

    # 1. Provenance coverage
    total_elems = 0
    grounded_elems = 0
    for kind, key in [("compartment", "compartments"), ("node", "nodes"), ("edge", "edges"), ("annotation", "annotations")]:
        for item in ir.get(key, []):
            total_elems += 1
            refs = item.get("source_refs") or []
            valid_refs = [r for r in refs if r in sources]
            if not refs:
                findings.append(
                    {
                        "severity": "fail",
                        "code": "UNGROUNDED_ELEMENT",
                        "message": f"{kind} '{item.get('id')}' has no source_refs.",
                    }
                )
            elif len(valid_refs) != len(refs):
                unknown = [r for r in refs if r not in sources]
                findings.append(
                    {
                        "severity": "fail",
                        "code": "DANGLING_SOURCE_REF",
                        "message": f"{kind} '{item.get('id')}' cites unknown source_refs: {unknown}.",
                    }
                )
            else:
                grounded_elems += 1

    # 2. Node-node bounding box collisions & canvas bounds
    canvas = ir.get("canvas", {})
    cw = float(canvas.get("width", 1080))
    ch = float(canvas.get("height", 640))
    nodes = ir.get("nodes", [])
    boxes = []
    for n in nodes:
        if "x" not in n or "y" not in n:
            continue
        cx, cy = float(n["x"]), float(n["y"])
        w, h = float(n.get("width", 160)), float(n.get("height", 52))
        x0, y0, x1, y1 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
        boxes.append((n["id"], x0, y0, x1, y1))
        if x0 < 0 or y0 < 0 or x1 > cw or y1 > ch:
            findings.append(
                {
                    "severity": "fail",
                    "code": "OUT_OF_CANVAS",
                    "message": f"Node '{n['id']}' box ({x0:.1f},{y0:.1f})-({x1:.1f},{y1:.1f}) exceeds canvas {cw}x{ch}.",
                }
            )

    overlap_pairs = []
    for i in range(len(boxes)):
        id1, ax0, ay0, ax1, ay1 = boxes[i]
        for j in range(i + 1, len(boxes)):
            id2, bx0, by0, bx1, by1 = boxes[j]
            ox = min(ax1, bx1) - max(ax0, bx0)
            oy = min(ay1, by1) - max(ay0, by0)
            if ox > 2.0 and oy > 2.0:
                overlap_pairs.append((id1, id2, round(ox, 1), round(oy, 1)))
                findings.append(
                    {
                        "severity": "fail",
                        "code": "NODE_OVERLAP",
                        "message": f"Nodes '{id1}' and '{id2}' overlap by {ox:.1f}x{oy:.1f} px.",
                    }
                )

    # 3. Containment integrity (child node inside declared compartment)
    comps = {c["id"]: c for c in ir.get("compartments", [])}
    for n in nodes:
        cid = n.get("compartment_id")
        if not cid:
            continue
        if cid not in comps:
            findings.append(
                {
                    "severity": "fail",
                    "code": "UNKNOWN_COMPARTMENT",
                    "message": f"Node '{n['id']}' references missing compartment '{cid}'.",
                }
            )
            continue
        c = comps[cid]
        if all(k in c for k in ("x", "y", "width", "height")) and "x" in n and "y" in n:
            cx0, cy0 = float(c["x"]), float(c["y"])
            cx1, cy1 = cx0 + float(c["width"]), cy0 + float(c["height"])
            nx, ny = float(n["x"]), float(n["y"])
            nw, nh = float(n.get("width", 160)) / 2, float(n.get("height", 52)) / 2
            if nx - nw < cx0 - 2 or nx + nw > cx1 + 2 or ny - nh < cy0 - 2 or ny + nh > cy1 + 2:
                findings.append(
                    {
                        "severity": "warn",
                        "code": "COMPARTMENT_SPILL",
                        "message": f"Node '{n['id']}' extends outside declared compartment '{cid}'.",
                    }
                )

    # 4. Edge integrity & grammar check
    node_ids = {n["id"] for n in nodes}
    valid_rels = set(grammar_data.get("relations", {}).keys())
    for e in ir.get("edges", []):
        if e.get("source") not in node_ids or e.get("target") not in node_ids:
            findings.append(
                {
                    "severity": "fail",
                    "code": "DANGLING_EDGE",
                    "message": f"Edge '{e.get('id')}' connects unknown node(s): {e.get('source')} -> {e.get('target')}.",
                }
            )
        if e.get("relation") not in valid_rels:
            findings.append(
                {
                    "severity": "warn",
                    "code": "UNKNOWN_RELATION",
                    "message": f"Edge '{e.get('id')}' uses non-standard relation '{e.get('relation')}'.",
                }
            )

    # 5. Legend-data parity check
    legend = ir.get("legend", {})
    if legend.get("enabled", True) and legend.get("items"):
        leg_cats = {i["label"] for i in legend["items"] if i.get("kind") == "node_category"}
        leg_rels = {i.get("relation") for i in legend["items"] if i.get("kind") == "edge_relation"}
        actual_cats = {n.get("category", "Default") for n in nodes}
        actual_rels = {e.get("relation", "sequence") for e in ir.get("edges", [])}
        missing_cats = actual_cats - leg_cats
        extra_cats = leg_cats - actual_cats
        missing_rels = actual_rels - leg_rels
        if missing_cats:
            findings.append(
                {
                    "severity": "fail",
                    "code": "LEGEND_MISSING_CATEGORY",
                    "message": f"Legend is missing node categories present in diagram: {sorted(missing_cats)}.",
                }
            )
        if extra_cats:
            findings.append(
                {
                    "severity": "warn",
                    "code": "LEGEND_EXTRA_CATEGORY",
                    "message": f"Legend lists categories absent from diagram: {sorted(extra_cats)}.",
                }
            )
        if missing_rels:
            findings.append(
                {
                    "severity": "warn",
                    "code": "LEGEND_MISSING_RELATION",
                    "message": f"Legend is missing edge relations present in diagram: {sorted(missing_rels)}.",
                }
            )

    metrics = {
        "total_elements": total_elems,
        "grounded_elements": grounded_elems,
        "provenance_coverage": round(grounded_elems / total_elems, 4) if total_elems else 0.0,
        "node_count": len(nodes),
        "edge_count": len(ir.get("edges", [])),
        "overlap_pair_count": len(overlap_pairs),
        "conflict_count": len(ir.get("conflicts", [])),
    }
    return findings, metrics


def check_svg(svg_path: Path, preset: dict):
    findings = []
    if not svg_path.is_file():
        return [{"severity": "fail", "code": "SVG_MISSING", "message": f"SVG not found: {svg_path}"}], {}

    try:
        root = ET.parse(str(svg_path)).getroot()
    except Exception as exc:
        return [{"severity": "fail", "code": "SVG_PARSE_ERROR", "message": str(exc)}], {}

    vb = root.attrib.get("viewBox")
    if not vb:
        findings.append({"severity": "fail", "code": "NO_VIEWBOX", "message": "SVG root lacks viewBox attribute."})

    layers = []
    text_count = 0
    image_count = 0
    min_fs = float("inf")
    inhibit_marker_errors = 0

    for elem in root.iter():
        tag = local_tag(elem.tag)
        eid = elem.attrib.get("id", "")
        if tag == "g" and eid.startswith("layer-"):
            layers.append(eid)
        elif tag == "text":
            text_count += 1
            fs_raw = elem.attrib.get("font-size", "")
            try:
                fs = float(str(fs_raw).replace("px", "").replace("pt", "").strip())
                if fs < min_fs:
                    min_fs = fs
            except Exception:
                pass
        elif tag == "image":
            image_count += 1
        elif tag == "g" and elem.attrib.get("data-relation") in {"inhibition", "feedback_negative"}:
            # Verify either explicit vector tbar glyph (data-marker-type="tbar") or SVG marker-end="...tbar..."
            has_explicit_tbar = any(c.attrib.get("data-marker-type") == "tbar" for c in elem)
            paths = [c for c in elem if local_tag(c.tag) == "path"]
            has_marker_tbar = bool(paths and "tbar" in paths[0].attrib.get("marker-end", ""))
            if not (has_explicit_tbar or has_marker_tbar):
                inhibit_marker_errors += 1
                findings.append(
                    {
                        "severity": "fail",
                        "code": "INHIBITION_WRONG_MARKER",
                        "message": f"Inhibition edge '{eid}' does not use a blunt tbar glyph or marker.",
                    }
                )

    if text_count == 0:
        findings.append({"severity": "fail", "code": "NO_EDITABLE_TEXT", "message": "SVG contains zero <text> elements."})
    if image_count > 0:
        findings.append(
            {
                "severity": "warn",
                "code": "EMBEDDED_RASTER",
                "message": f"SVG embeds {image_count} raster <image> element(s); ensure core schematic remains editable vector.",
            }
        )
    if len(layers) < 3:
        findings.append(
            {
                "severity": "warn",
                "code": "FEW_LAYERS",
                "message": f"SVG has only {len(layers)} semantic layers ({layers}); expected layered structure.",
            }
        )

    # Estimate print font size in pt at preset width_mm
    min_print_pt = None
    if min_fs < float("inf") and vb and preset.get("width_mm"):
        try:
            vb_w = float(vb.replace(",", " ").split()[2])
            mm_per_px = float(preset["width_mm"]) / vb_w
            min_print_pt = round(min_fs * mm_per_px * 2.83465, 2)
            req_pt = float(preset.get("min_font_pt", 5.0))
            if min_print_pt < req_pt - 0.2:
                findings.append(
                    {
                        "severity": "warn",
                        "code": "FONT_TOO_SMALL_AT_PRINT",
                        "message": f"Smallest SVG text ({min_fs}px) prints at ~{min_print_pt}pt (< {req_pt}pt for {preset.get('name')}).",
                    }
                )
        except Exception:
            pass

    metrics = {
        "svg_bytes": svg_path.stat().st_size,
        "layer_count": len(layers),
        "layers": layers,
        "editable_text_count": text_count,
        "embedded_image_count": image_count,
        "min_svg_font_px": None if min_fs == float("inf") else min_fs,
        "estimated_min_print_pt": min_print_pt,
        "inhibition_marker_errors": inhibit_marker_errors,
    }
    return findings, metrics


def check_exports(png_path: str, pdf_path: str):
    findings = []
    metrics = {}
    if png_path:
        p = Path(png_path)
        if not p.is_file() or p.stat().st_size < 24:
            findings.append({"severity": "fail", "code": "INVALID_PNG", "message": f"Invalid or missing PNG: {p}"})
        else:
            head = p.read_bytes()[:32]
            if head[:8] != b"\x89PNG\r\n\x1a\n":
                findings.append({"severity": "fail", "code": "INVALID_PNG", "message": f"Invalid PNG magic bytes: {p}"})
            else:
                try:
                    png_w, png_h = struct.unpack(">II", head[16:24])
                    if png_w <= 0 or png_h <= 0:
                        raise ValueError("zero PNG dimension")
                    metrics["png_width_px"] = png_w
                    metrics["png_height_px"] = png_h
                    metrics["png_bytes"] = p.stat().st_size
                except Exception as exc:
                    findings.append(
                        {
                            "severity": "fail",
                            "code": "INVALID_PNG",
                            "message": f"Cannot read PNG dimensions for {p}: {exc}",
                        }
                    )
    if pdf_path:
        p = Path(pdf_path)
        if not p.is_file() or p.stat().st_size < 32 or not p.read_bytes()[:5].startswith(b"%PDF-"):
            findings.append({"severity": "fail", "code": "INVALID_PDF", "message": f"Invalid or missing PDF: {p}"})
        else:
            metrics["pdf_bytes"] = p.stat().st_size
    return findings, metrics


def main():
    parser = argparse.ArgumentParser(description="Audit Scientific Schematic IR, SVG, and exported previews.")
    parser.add_argument("--ir", default="", help="Optional Schematic IR JSON path")
    parser.add_argument("--svg", required=True, help="Compiled or edited SVG path")
    parser.add_argument("--png", default="", help="Optional exported PNG preview path")
    parser.add_argument("--pdf", default="", help="Optional exported PDF path")
    parser.add_argument("--preset", default="", help="Optional journal preset key override")
    parser.add_argument("--out", default="", help="Optional audit_report.json output path")
    args = parser.parse_args()

    skill_root = Path(__file__).resolve().parent.parent
    preset_data = json.loads((skill_root / "presets" / "journal_presets.json").read_text(encoding="utf-8"))
    grammar_data = json.loads((skill_root / "presets" / "visual_grammar.json").read_text(encoding="utf-8"))

    all_findings = []
    ir_metrics = {}
    preset_key = args.preset or "nature_double"

    if args.ir:
        ir = json.loads(Path(args.ir).read_text(encoding="utf-8-sig"))
        if not args.preset and ir.get("journal_preset"):
            preset_key = ir["journal_preset"]
        f_ir, ir_metrics = check_ir(ir, preset_data, grammar_data)
        all_findings.extend(f_ir)

    preset = preset_data.get("presets", {}).get(preset_key, {})
    f_svg, svg_metrics = check_svg(Path(args.svg), preset)
    all_findings.extend(f_svg)

    f_exp, exp_metrics = check_exports(args.png, args.pdf)
    all_findings.extend(f_exp)

    fail_count = sum(1 for f in all_findings if f["severity"] == "fail")
    warn_count = sum(1 for f in all_findings if f["severity"] == "warn")

    report = {
        "status": "pass" if fail_count == 0 else "fail",
        "journal_preset": preset_key,
        "fail_count": fail_count,
        "warn_count": warn_count,
        "metrics": {
            "ir": ir_metrics,
            "svg": svg_metrics,
            "exports": exp_metrics,
        },
        "findings": all_findings,
    }

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
    print(payload)
    if fail_count > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
