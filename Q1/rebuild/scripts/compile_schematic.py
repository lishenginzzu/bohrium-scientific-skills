#!/usr/bin/env python3
"""
compile_schematic.py - Deterministic, provenance-preserving layered SVG compiler
for Source-Bound Scientific Schematic IR (JSON).

Features:
- Standard-library only (zero external API or binary dependencies).
- Strict semantic visual grammar rendered as EXPLICIT vector geometry (<polygon>,
  <line>, <path>, <circle>) rather than <marker>, guaranteeing 100% consistent
  arrowheads, T-bars, open arrows, catalysis circles, and binding diamonds across
  ALL renderers (rsvg-convert, cairosvg, Inkscape, Chromium, LibreOffice, PyMuPDF).
- Layered SVG groups compatible with Inkscape and Adobe Illustrator.
- Print-font floor automatically enforced from presets/journal_presets.json.
- CJK + Latin aware multi-line <tspan> text wrapping.
- Machine-readable data-* provenance and compartment attributes + provenance_map.json.
"""

import argparse
import html
import json
import math
import re
from collections import defaultdict
from pathlib import Path


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def approx_char_units(ch: str) -> float:
    """Estimate character width in em units (CJK ~ 1.0, uppercase ~ 0.66, lowercase ~ 0.56)."""
    code = ord(ch)
    if (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0x3000 <= code <= 0x303F
        or 0xFF00 <= code <= 0xFFEF
    ):
        return 1.0
    if ch.isupper():
        return 0.66
    if ch in "ilI1|.,:;'!":
        return 0.30
    if ch in "mwMW@":
        return 0.85
    return 0.56


def text_width_px(text: str, font_size: float) -> float:
    return sum(approx_char_units(c) for c in text) * font_size


def wrap_text(text: str, max_width_px: float, font_size: float):
    """Wrap text into lines that fit within max_width_px, supporting both spaces and CJK."""
    if not text:
        return []
    paragraphs = str(text).split("\n")
    lines = []
    for para in paragraphs:
        if text_width_px(para, font_size) <= max_width_px:
            lines.append(para)
            continue
        tokens = re.findall(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]|[^\s\u4e00-\u9fff]+|\s+", para)
        cur = ""
        for tok in tokens:
            candidate = (cur + tok).strip() if not cur else cur + tok
            if text_width_px(candidate.strip(), font_size) <= max_width_px:
                cur = candidate
            else:
                if cur.strip():
                    lines.append(cur.strip())
                if text_width_px(tok.strip(), font_size) > max_width_px and len(tok.strip()) > 2:
                    chunk = ""
                    for ch in tok.strip():
                        if text_width_px(chunk + ch, font_size) <= max_width_px:
                            chunk += ch
                        else:
                            if chunk:
                                lines.append(chunk)
                            chunk = ch
                    cur = chunk
                else:
                    cur = tok.strip()
        if cur.strip():
            lines.append(cur.strip())
    return lines or [text]


def auto_layout_missing_positions(ir: dict):
    """Compute clean layered coordinates for any nodes/compartments missing explicit x/y."""
    nodes = ir.get("nodes", [])
    edges = ir.get("edges", [])
    canvas = ir.setdefault("canvas", {"width": 1080, "height": 640})
    w_canvas = float(canvas.get("width", 1080))
    h_canvas = float(canvas.get("height", 640))
    pad = float(canvas.get("padding", 28))

    missing_nodes = [n for n in nodes if "x" not in n or "y" not in n]
    if missing_nodes:
        adj = defaultdict(list)
        indeg = {n["id"]: 0 for n in nodes}
        for e in edges:
            s, t = e.get("source"), e.get("target")
            if s in indeg and t in indeg and s != t:
                adj[s].append(t)
                indeg[t] += 1

        ranks = {}
        queue = [nid for nid, d in indeg.items() if d == 0]
        for nid in queue:
            ranks[nid] = 0
        visited = set(queue)
        while queue:
            cur = queue.pop(0)
            for nxt in adj[cur]:
                ranks[nxt] = max(ranks.get(nxt, 0), ranks[cur] + 1)
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        for n in nodes:
            if n.get("rank") is not None:
                ranks[n["id"]] = int(n["rank"])
            elif n["id"] not in ranks:
                ranks[n["id"]] = 0

        by_rank = defaultdict(list)
        for n in missing_nodes:
            by_rank[ranks[n["id"]]].append(n)

        rank_keys = sorted(by_rank.keys())
        n_cols = max(1, len(rank_keys))
        usable_w = w_canvas - 2 * pad - 80
        usable_h = h_canvas - 160 - pad

        for col_idx, rk in enumerate(rank_keys):
            col_nodes = sorted(by_rank[rk], key=lambda item: (item.get("order", 0), item["id"]))
            x_center = pad + 40 + (usable_w * (col_idx + 0.5) / n_cols)
            n_rows = max(1, len(col_nodes))
            for row_idx, node in enumerate(col_nodes):
                node.setdefault("width", 170)
                node.setdefault("height", 54)
                y_center = 90 + (usable_h * (row_idx + 0.5) / n_rows)
                node.setdefault("x", round(x_center, 1))
                node.setdefault("y", round(y_center, 1))

    node_by_comp = defaultdict(list)
    for n in nodes:
        cid = n.get("compartment_id")
        if cid:
            node_by_comp[cid].append(n)

    for comp in ir.get("compartments", []):
        if all(k in comp for k in ("x", "y", "width", "height")):
            continue
        children = node_by_comp.get(comp["id"], [])
        if children:
            min_x = min(float(n["x"]) - float(n.get("width", 160)) / 2 for n in children) - 28
            max_x = max(float(n["x"]) + float(n.get("width", 160)) / 2 for n in children) + 28
            min_y = min(float(n["y"]) - float(n.get("height", 52)) / 2 for n in children) - 42
            max_y = max(float(n["y"]) + float(n.get("height", 52)) / 2 for n in children) + 24
            comp.setdefault("x", round(max(12.0, min_x), 1))
            comp.setdefault("y", round(max(50.0, min_y), 1))
            comp.setdefault("width", round(max(140.0, max_x - min_x), 1))
            comp.setdefault("height", round(max(90.0, max_y - min_y), 1))
        else:
            comp.setdefault("x", 40)
            comp.setdefault("y", 80)
            comp.setdefault("width", 260)
            comp.setdefault("height", 140)


def border_point(node: dict, target_x: float, target_y: float, margin: float = 2.0):
    """Compute clean intersection point on node boundary towards (target_x, target_y)."""
    cx = float(node["x"])
    cy = float(node["y"])
    hw = float(node.get("width", 160)) / 2.0 + margin
    hh = float(node.get("height", 52)) / 2.0 + margin
    dx = target_x - cx
    dy = target_y - cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return cx, cy

    shape = node.get("shape", "rounded_rect")
    if shape == "ellipse":
        denom = math.hypot(dx / hw, dy / hh)
        scale = 1.0 / denom if denom > 1e-6 else 0.0
        return cx + dx * scale, cy + dy * scale
    if shape == "diamond":
        denom = abs(dx) / hw + abs(dy) / hh
        scale = 1.0 / denom if denom > 1e-6 else 0.0
        return cx + dx * scale, cy + dy * scale

    sx = hw / abs(dx) if abs(dx) > 1e-6 else float("inf")
    sy = hh / abs(dy) if abs(dy) > 1e-6 else float("inf")
    scale = min(sx, sy)
    return cx + dx * scale, cy + dy * scale


def render_node_shape(node: dict, fill: str, stroke: str, stroke_width: float) -> str:
    cx = float(node["x"])
    cy = float(node["y"])
    w = float(node.get("width", 160))
    h = float(node.get("height", 52))
    x0 = cx - w / 2.0
    y0 = cy - h / 2.0
    shape = node.get("shape", "rounded_rect")

    common = f'fill="{esc(fill)}" stroke="{esc(stroke)}" stroke-width="{stroke_width:.2f}"'
    if shape == "text_only":
        return ""
    if shape == "rect":
        return f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w:.1f}" height="{h:.1f}" {common}/>'
    if shape == "rounded_rect":
        rx = min(10.0, h * 0.22)
        return f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" ry="{rx:.1f}" {common}/>'
    if shape == "pill":
        rx = h / 2.0
        return f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" ry="{rx:.1f}" {common}/>'
    if shape == "ellipse":
        return f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{w/2:.1f}" ry="{h/2:.1f}" {common}/>'
    if shape == "diamond":
        pts = f"{cx:.1f},{y0:.1f} {x0+w:.1f},{cy:.1f} {cx:.1f},{y0+h:.1f} {x0:.1f},{cy:.1f}"
        return f'<polygon points="{pts}" {common}/>'
    if shape == "hexagon":
        inset = min(18.0, w * 0.16)
        pts = (
            f"{x0+inset:.1f},{y0:.1f} {x0+w-inset:.1f},{y0:.1f} {x0+w:.1f},{cy:.1f} "
            f"{x0+w-inset:.1f},{y0+h:.1f} {x0+inset:.1f},{y0+h:.1f} {x0:.1f},{cy:.1f}"
        )
        return f'<polygon points="{pts}" {common}/>'
    if shape == "cylinder":
        ry = min(9.0, h * 0.18)
        body = (
            f'M {x0:.1f},{y0+ry:.1f} '
            f'A {w/2:.1f},{ry:.1f} 0 0,1 {x0+w:.1f},{y0+ry:.1f} '
            f'L {x0+w:.1f},{y0+h-ry:.1f} '
            f'A {w/2:.1f},{ry:.1f} 0 0,1 {x0:.1f},{y0+h-ry:.1f} Z'
        )
        top_arc = f'<ellipse cx="{cx:.1f}" cy="{y0+ry:.1f}" rx="{w/2:.1f}" ry="{ry:.1f}" {common}/>'
        return f'<path d="{body}" {common}/>\n      {top_arc}'

    return f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" ry="8" {common}/>'


def unit_vec(dx: float, dy: float):
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return 1.0, 0.0
    return dx / length, dy / length


def trim_back(pt, ux: float, uy: float, dist: float):
    return pt[0] - ux * dist, pt[1] - uy * dist


def endpoint_trim_distance(mtype: str, scale: float = 1.0) -> float:
    """Shorten line endpoint slightly so stroke cap never pokes past sharp arrowheads or circles."""
    if mtype == "arrow_solid":
        return 8.0 * scale
    if mtype == "circle_open":
        return 9.0 * scale
    if mtype == "diamond_solid":
        return 9.5 * scale
    if mtype == "arrow_open":
        return 1.5 * scale
    return 0.0


def render_endpoint_glyph(mtype: str, tip_pt, ux: float, uy: float, color: str, sw: float, scale: float = 1.0) -> str:
    """
    Draw an explicit SVG vector glyph at tip_pt pointing along unit vector (ux, uy).
    Renders identically across ALL SVG viewers, browsers, LibreOffice, and PyMuPDF.
    """
    if not mtype or mtype == "none":
        return ""
    x, y = float(tip_pt[0]), float(tip_pt[1])
    px, py = -uy, ux  # perpendicular unit vector
    c = esc(color)

    if mtype == "arrow_solid":
        ln = 10.5 * scale
        hw = 4.6 * scale
        bx, by = x - ux * ln, y - uy * ln
        p1 = (bx + px * hw, by + py * hw)
        p2 = (bx - px * hw, by - py * hw)
        pts = f"{x:.1f},{y:.1f} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}"
        return f'<polygon points="{pts}" fill="{c}" stroke="none" data-marker-type="arrow_solid"/>'

    if mtype == "arrow_open":
        ln = 9.5 * scale
        hw = 4.8 * scale
        bx, by = x - ux * ln, y - uy * ln
        p1 = (bx + px * hw, by + py * hw)
        p2 = (bx - px * hw, by - py * hw)
        d = f"M {p1[0]:.1f},{p1[1]:.1f} L {x:.1f},{y:.1f} L {p2[0]:.1f},{p2[1]:.1f}"
        return (
            f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{max(1.8, sw):.2f}" '
            f'stroke-linecap="round" stroke-linejoin="round" data-marker-type="arrow_open"/>'
        )

    if mtype == "tbar":
        hl = 7.5 * scale
        p1 = (x + px * hl, y + py * hl)
        p2 = (x - px * hl, y - py * hl)
        return (
            f'<line x1="{p1[0]:.1f}" y1="{p1[1]:.1f}" x2="{p2[0]:.1f}" y2="{p2[1]:.1f}" '
            f'stroke="{c}" stroke-width="{max(2.6, sw + 0.8):.2f}" stroke-linecap="round" data-marker-type="tbar"/>'
        )

    if mtype == "circle_open":
        r = 4.5 * scale
        cx, cy = x - ux * r, y - uy * r
        return (
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="#FFFFFF" '
            f'stroke="{c}" stroke-width="{max(1.8, sw):.2f}" data-marker-type="circle_open"/>'
        )

    if mtype == "diamond_solid":
        hl = 5.2 * scale
        hw = 4.0 * scale
        cx, cy = x - ux * hl, y - uy * hl
        p_tip = (x, y)
        p_left = (cx + px * hw, cy + py * hw)
        p_back = (x - ux * (2 * hl), y - uy * (2 * hl))
        p_right = (cx - px * hw, cy - py * hw)
        pts = (
            f"{p_tip[0]:.1f},{p_tip[1]:.1f} {p_left[0]:.1f},{p_left[1]:.1f} "
            f"{p_back[0]:.1f},{p_back[1]:.1f} {p_right[0]:.1f},{p_right[1]:.1f}"
        )
        return f'<polygon points="{pts}" fill="{c}" stroke="none" data-marker-type="diamond_solid"/>'

    return ""


def compile_svg(ir: dict, palette_data: dict, grammar_data: dict, preset_data: dict, font_override: str = ""):
    auto_layout_missing_positions(ir)

    canvas = ir.get("canvas", {})
    preset_key = ir.get("journal_preset", "nature_double")
    preset = preset_data.get("presets", {}).get(preset_key, {})

    width = float(canvas.get("width", preset.get("default_width_px", 1080)))
    height = float(canvas.get("height", preset.get("default_height_px", 640)))
    bg = canvas.get("background", "#FFFFFF")
    font_family = font_override or canvas.get("font_family", "DejaVu Sans, Arial, Helvetica, sans-serif")

    # Print-font floor derived from the selected journal preset:
    # f_print_pt = f_svg_px * (width_mm / canvas_width_px) * 2.83465
    min_text_px = 0.0
    if preset.get("min_font_pt") and preset.get("width_mm") and width > 0:
        min_text_px = float(preset["min_font_pt"]) * width / (float(preset["width_mm"]) * 2.83465)

    def fs(base_size):
        try:
            v = float(base_size)
        except (TypeError, ValueError):
            v = 12.0
        return v if min_text_px <= 0 else max(v, min_text_px)

    palette_name = ir.get("palette", "okabe_ito")
    palette = palette_data.get("palettes", {}).get(palette_name) or next(iter(palette_data["palettes"].values()))
    colors = palette["colors"]
    comp_pal = palette.get("compartments", [{"fill": "#F7FAFC", "stroke": "#94A3B8"}])
    sem_edges = palette.get("semantic_edges", {})
    grammar_rels = grammar_data.get("relations", {})

    cat_styles = {}
    for node in ir.get("nodes", []):
        cat = node.get("category", "Default")
        if cat not in cat_styles:
            swatch = colors[len(cat_styles) % len(colors)]
            cat_styles[cat] = swatch

    provenance_map = {
        "case_id": ir.get("case_id"),
        "diagram_type": ir.get("diagram_type"),
        "journal_preset": preset_key,
        "palette": palette_name,
        "sources": ir.get("sources", []),
        "elements": [],
    }

    # --- LAYER: PANELS ---
    panel_lines = ['  <g id="layer-panels" inkscape:groupmode="layer" inkscape:label="Panels">']
    for panel in ir.get("panels", []):
        px, py = float(panel["x"]), float(panel["y"])
        pw, ph = float(panel["width"]), float(panel["height"])
        pfill = panel.get("fill", "none")
        pstroke = panel.get("stroke", "#E2E8F0")
        plabel = panel.get("label", "")
        ptitle = panel.get("title", "")
        panel_lines.append(f'    <g id="panel-{esc(panel["id"])}" data-panel-id="{esc(panel["id"])}">')
        if pfill != "none" or pstroke != "none":
            panel_lines.append(
                f'      <rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="{ph:.1f}" '
                f'rx="8" fill="{esc(pfill)}" stroke="{esc(pstroke)}" stroke-width="1.2"/>'
            )
        if plabel:
            panel_lines.append(
                f'      <text x="{px+12:.1f}" y="{py+22:.1f}" font-size="{fs(16):.1f}" font-weight="700" '
                f'fill="#0F172A">{esc(plabel)}</text>'
            )
        if ptitle:
            panel_lines.append(
                f'      <text x="{px+34:.1f}" y="{py+22:.1f}" font-size="{fs(13.5):.1f}" font-weight="600" '
                f'fill="#334155">{esc(ptitle)}</text>'
            )
        panel_lines.append("    </g>")
    panel_lines.append("  </g>")

    # --- LAYER: COMPARTMENTS (ordered parent before child) ---
    compartments = ir.get("compartments", [])
    comp_by_id = {c["id"]: c for c in compartments}

    def comp_depth(cid):
        d = 0
        cur = comp_by_id.get(cid)
        seen = set()
        while cur and cur.get("parent_id") and cur["parent_id"] not in seen:
            seen.add(cur["parent_id"])
            d += 1
            cur = comp_by_id.get(cur["parent_id"])
        return d

    sorted_comps = sorted(compartments, key=lambda c: comp_depth(c["id"]))
    comp_lines = ['  <g id="layer-compartments" inkscape:groupmode="layer" inkscape:label="Compartments">']
    for idx, comp in enumerate(sorted_comps):
        cx, cy = float(comp["x"]), float(comp["y"])
        cw, ch = float(comp["width"]), float(comp["height"])
        style = comp.get("style", "region")
        cswatch = comp_pal[idx % len(comp_pal)]
        fill = comp.get("fill") or cswatch["fill"]
        stroke = comp.get("stroke") or cswatch["stroke"]
        dash = ""
        sw = 1.6
        rx = 12.0
        if style == "dashed_group":
            dash = ' stroke-dasharray="6,4"'
            sw = 1.5
        elif style == "membrane":
            sw = 2.4
            rx = 18.0
        elif style == "shaded_band":
            sw = 1.0
            rx = 6.0

        refs = ",".join(comp.get("source_refs", []))
        comp_lines.append(
            f'    <g id="comp-{esc(comp["id"])}" data-entity-id="{esc(comp["id"])}" '
            f'data-kind="compartment" data-source-refs="{esc(refs)}">'
        )
        comp_lines.append(
            f'      <rect x="{cx:.1f}" y="{cy:.1f}" width="{cw:.1f}" height="{ch:.1f}" '
            f'rx="{rx:.1f}" ry="{rx:.1f}" fill="{esc(fill)}" stroke="{esc(stroke)}" '
            f'stroke-width="{sw:.2f}"{dash}/>'
        )
        if style == "membrane":
            comp_lines.append(
                f'      <rect x="{cx+4:.1f}" y="{cy+4:.1f}" width="{max(0.0, cw-8):.1f}" height="{max(0.0, ch-8):.1f}" '
                f'rx="{max(4.0, rx-3):.1f}" ry="{max(4.0, rx-3):.1f}" fill="none" stroke="{esc(stroke)}" '
                f'stroke-width="1.0" stroke-opacity="0.55"/>'
            )
        comp_lines.append(
            f'      <text x="{cx+14:.1f}" y="{cy+22:.1f}" font-size="{fs(12.5):.1f}" font-weight="700" '
            f'fill="#334155">{esc(comp["label"])}</text>'
        )
        comp_lines.append("    </g>")
        provenance_map["elements"].append(
            {
                "id": comp["id"],
                "svg_id": f'comp-{comp["id"]}',
                "kind": "compartment",
                "label": comp["label"],
                "parent_id": comp.get("parent_id"),
                "source_refs": comp.get("source_refs", []),
            }
        )
    comp_lines.append("  </g>")

    # --- LAYER: EDGES ---
    node_map = {n["id"]: n for n in ir.get("nodes", [])}
    pair_counts = defaultdict(int)
    for e in ir.get("edges", []):
        pair_key = tuple(sorted([e["source"], e["target"]]))
        pair_counts[pair_key] += 1
    pair_seen = defaultdict(int)

    edge_lines = ['  <g id="layer-edges" inkscape:groupmode="layer" inkscape:label="Edges">']
    for edge in ir.get("edges", []):
        src = node_map.get(edge["source"])
        tgt = node_map.get(edge["target"])
        if not src or not tgt:
            continue
        rel = edge.get("relation", "sequence")
        g_spec = grammar_rels.get(rel, grammar_rels.get("sequence", {}))
        stroke = edge.get("stroke") or sem_edges.get(rel, "#2E3440")
        sw = float(edge.get("stroke_width") or g_spec.get("stroke_width", 1.8))
        dash_val = g_spec.get("dash", "")
        if edge.get("dashed") is True and not dash_val:
            dash_val = "5,3"
        elif edge.get("dashed") is False:
            dash_val = ""

        m_start_type = g_spec.get("marker_start", "none")
        m_end_type = g_spec.get("marker_end", "none")
        t_start = endpoint_trim_distance(m_start_type)
        t_end = endpoint_trim_distance(m_end_type)

        routing = edge.get("routing", "auto")
        waypoints = edge.get("waypoints") or []
        pair_key = tuple(sorted([edge["source"], edge["target"]]))
        pair_idx = pair_seen[pair_key]
        pair_seen[pair_key] += 1

        curve_offset = float(edge.get("curve_offset", 0))
        if routing == "auto":
            if waypoints:
                routing = "waypoints"
            elif rel in {"feedback_positive", "feedback_negative"}:
                routing = "curved"
                if curve_offset == 0:
                    curve_offset = -52.0
            elif pair_counts[pair_key] > 1:
                routing = "curved"
                if curve_offset == 0:
                    curve_offset = 28.0 if pair_idx % 2 == 0 else -28.0
            else:
                routing = "straight"

        sx_c, sy_c = float(src["x"]), float(src["y"])
        tx_c, ty_c = float(tgt["x"]), float(tgt["y"])

        if routing == "waypoints" and waypoints:
            p_start = border_point(src, waypoints[0][0], waypoints[0][1], margin=2.0)
            p_end = border_point(tgt, waypoints[-1][0], waypoints[-1][1], margin=3.5)
            pts = [p_start] + [(float(wx), float(wy)) for wx, wy in waypoints] + [p_end]
            su_x, su_y = unit_vec(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1])
            eu_x, eu_y = unit_vec(pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1])
            pts_trim = [trim_back(pts[0], su_x, su_y, t_start)] + pts[1:-1] + [trim_back(pts[-1], eu_x, eu_y, t_end)]
            d_attr = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in pts_trim)
            mid_idx = len(pts) // 2
            lx = (pts[mid_idx - 1][0] + pts[mid_idx][0]) / 2.0
            ly = (pts[mid_idx - 1][1] + pts[mid_idx][1]) / 2.0 - 8.0
        elif routing == "curved":
            mx, my = (sx_c + tx_c) / 2.0, (sy_c + ty_c) / 2.0
            dx, dy = tx_c - sx_c, ty_c - sy_c
            length = max(1.0, math.hypot(dx, dy))
            nx, ny = -dy / length, dx / length
            offset = curve_offset if curve_offset != 0 else 36.0
            cpx, cpy = mx + nx * offset, my + ny * offset
            p_start = border_point(src, cpx, cpy, margin=2.0)
            p_end = border_point(tgt, cpx, cpy, margin=3.5)
            su_x, su_y = unit_vec(p_start[0] - cpx, p_start[1] - cpy)
            eu_x, eu_y = unit_vec(p_end[0] - cpx, p_end[1] - cpy)
            ps_t = trim_back(p_start, su_x, su_y, t_start)
            pe_t = trim_back(p_end, eu_x, eu_y, t_end)
            d_attr = f"M {ps_t[0]:.1f},{ps_t[1]:.1f} Q {cpx:.1f},{cpy:.1f} {pe_t[0]:.1f},{pe_t[1]:.1f}"
            lx = 0.25 * p_start[0] + 0.5 * cpx + 0.25 * p_end[0]
            ly = 0.25 * p_start[1] + 0.5 * cpy + 0.25 * p_end[1] - 6.0
        elif routing in {"orthogonal", "elbow_h"}:
            mid_x = (sx_c + tx_c) / 2.0
            p_start = border_point(src, mid_x, sy_c, margin=2.0)
            p_end = border_point(tgt, mid_x, ty_c, margin=3.5)
            su_x, su_y = unit_vec(p_start[0] - mid_x, 0.0)
            eu_x, eu_y = unit_vec(p_end[0] - mid_x, 0.0)
            ps_t = trim_back(p_start, su_x, su_y, t_start)
            pe_t = trim_back(p_end, eu_x, eu_y, t_end)
            d_attr = f"M {ps_t[0]:.1f},{ps_t[1]:.1f} L {mid_x:.1f},{p_start[1]:.1f} L {mid_x:.1f},{p_end[1]:.1f} L {pe_t[0]:.1f},{pe_t[1]:.1f}"
            lx, ly = mid_x + 6.0, (p_start[1] + p_end[1]) / 2.0
        elif routing == "elbow_v":
            mid_y = (sy_c + ty_c) / 2.0
            p_start = border_point(src, sx_c, mid_y, margin=2.0)
            p_end = border_point(tgt, tx_c, mid_y, margin=3.5)
            su_x, su_y = unit_vec(0.0, p_start[1] - mid_y)
            eu_x, eu_y = unit_vec(0.0, p_end[1] - mid_y)
            ps_t = trim_back(p_start, su_x, su_y, t_start)
            pe_t = trim_back(p_end, eu_x, eu_y, t_end)
            d_attr = f"M {ps_t[0]:.1f},{ps_t[1]:.1f} L {p_start[0]:.1f},{mid_y:.1f} L {p_end[0]:.1f},{mid_y:.1f} L {pe_t[0]:.1f},{pe_t[1]:.1f}"
            lx, ly = (p_start[0] + p_end[0]) / 2.0, mid_y - 8.0
        else:
            p_start = border_point(src, tx_c, ty_c, margin=2.0)
            p_end = border_point(tgt, sx_c, sy_c, margin=3.5)
            su_x, su_y = unit_vec(p_start[0] - p_end[0], p_start[1] - p_end[1])
            eu_x, eu_y = unit_vec(p_end[0] - p_start[0], p_end[1] - p_start[1])
            ps_t = trim_back(p_start, su_x, su_y, t_start)
            pe_t = trim_back(p_end, eu_x, eu_y, t_end)
            d_attr = f"M {ps_t[0]:.1f},{ps_t[1]:.1f} L {pe_t[0]:.1f},{pe_t[1]:.1f}"
            lx = (p_start[0] + p_end[0]) / 2.0
            ly = (p_start[1] + p_end[1]) / 2.0 - 8.0

        attrs = [
            f'd="{d_attr}"',
            'fill="none"',
            f'stroke="{esc(stroke)}"',
            f'stroke-width="{sw:.2f}"',
            'stroke-linecap="round"',
            'stroke-linejoin="round"',
        ]
        if dash_val:
            attrs.append(f'stroke-dasharray="{esc(dash_val)}"')

        refs = ",".join(edge.get("source_refs", []))
        edge_lines.append(
            f'    <g id="edge-{esc(edge["id"])}" data-entity-id="{esc(edge["id"])}" '
            f'data-kind="edge" data-relation="{esc(rel)}" data-source="{esc(edge["source"])}" '
            f'data-target="{esc(edge["target"])}" data-source-refs="{esc(refs)}">'
        )
        edge_lines.append(f'      <path {" ".join(attrs)}/>')

        glyph_start = render_endpoint_glyph(m_start_type, p_start, su_x, su_y, stroke, sw)
        if glyph_start:
            edge_lines.append(f"      {glyph_start}")
        glyph_end = render_endpoint_glyph(m_end_type, p_end, eu_x, eu_y, stroke, sw)
        if glyph_end:
            edge_lines.append(f"      {glyph_end}")

        elabel = edge.get("label", "")
        if edge.get("value") is not None and str(edge.get("value")) != "":
            val_str = f'{edge["value"]}' + (f' {edge["unit"]}' if edge.get("unit") else "")
            elabel = f"{elabel} ({val_str})".strip() if elabel else val_str
        if elabel:
            edge_fs = fs(10.5)
            lbl_w = text_width_px(elabel, edge_fs) + 10.0
            pill_h = edge_fs * 1.45
            pill_y = ly - edge_fs * 1.05
            edge_lines.append(
                f'      <rect x="{lx - lbl_w/2:.1f}" y="{pill_y:.1f}" width="{lbl_w:.1f}" height="{pill_h:.1f}" '
                f'rx="3" fill="#FFFFFF" fill-opacity="0.92" stroke="none"/>'
            )
            edge_lines.append(
                f'      <text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-size="{edge_fs:.1f}" '
                f'font-weight="500" fill="{esc(stroke)}">{esc(elabel)}</text>'
            )
        edge_lines.append("    </g>")
        provenance_map["elements"].append(
            {
                "id": edge["id"],
                "svg_id": f'edge-{edge["id"]}',
                "kind": "edge",
                "source": edge["source"],
                "target": edge["target"],
                "relation": rel,
                "label": elabel,
                "source_refs": edge.get("source_refs", []),
                "uncertainty": edge.get("uncertainty"),
            }
        )
    edge_lines.append("  </g>")

    # --- LAYER: NODES ---
    node_lines = ['  <g id="layer-nodes" inkscape:groupmode="layer" inkscape:label="Nodes">']
    for node in ir.get("nodes", []):
        cat = node.get("category", "Default")
        swatch = cat_styles[cat]
        fill = node.get("fill") or swatch["fill"]
        stroke = node.get("stroke") or swatch["stroke"]
        text_color = node.get("text_color") or swatch["text"]
        sw = float(preset.get("recommended_stroke_px", 1.8))

        cx, cy = float(node["x"]), float(node["y"])
        w = float(node.get("width", 160))
        h = float(node.get("height", 52))
        refs = ",".join(node.get("source_refs", []))
        comp_attr = f' data-compartment-id="{esc(node["compartment_id"])}"' if node.get("compartment_id") else ""

        node_lines.append(
            f'    <g id="node-{esc(node["id"])}" data-entity-id="{esc(node["id"])}" '
            f'data-kind="node" data-category="{esc(cat)}" data-source-refs="{esc(refs)}"{comp_attr}>'
        )
        shape_svg = render_node_shape(node, fill, stroke, sw)
        if shape_svg:
            node_lines.append(f"      {shape_svg}")

        label_fs = fs(12.5)
        sub_fs = fs(10.5)
        max_tw = max(40.0, w - 18.0)
        main_lines = wrap_text(node.get("label", ""), max_tw, label_fs)
        sub_text = node.get("sublabel") or ""
        if not sub_text and node.get("value") is not None and str(node.get("value")) != "":
            sub_text = f'{node["value"]}' + (f' {node["unit"]}' if node.get("unit") else "")
        sub_lines = wrap_text(sub_text, max_tw, sub_fs) if sub_text else []

        line_h_main = label_fs * 1.22
        line_h_sub = sub_fs * 1.22
        total_h = len(main_lines) * line_h_main + len(sub_lines) * line_h_sub
        y_cursor = cy - total_h / 2.0 + label_fs * 0.85

        if main_lines:
            tspans = []
            for idx_l, line_txt in enumerate(main_lines):
                if idx_l == 0:
                    tspans.append(f'<tspan x="{cx:.1f}" y="{y_cursor:.1f}">{esc(line_txt)}</tspan>')
                else:
                    tspans.append(f'<tspan x="{cx:.1f}" dy="{line_h_main:.1f}">{esc(line_txt)}</tspan>')
            node_lines.append(
                f'      <text text-anchor="middle" font-size="{label_fs:.1f}" font-weight="600" '
                f'fill="{esc(text_color)}">{"".join(tspans)}</text>'
            )
            y_cursor += len(main_lines) * line_h_main

        if sub_lines:
            tspans = []
            for idx_l, line_txt in enumerate(sub_lines):
                if idx_l == 0:
                    tspans.append(f'<tspan x="{cx:.1f}" y="{y_cursor:.1f}">{esc(line_txt)}</tspan>')
                else:
                    tspans.append(f'<tspan x="{cx:.1f}" dy="{line_h_sub:.1f}">{esc(line_txt)}</tspan>')
            node_lines.append(
                f'      <text text-anchor="middle" font-size="{sub_fs:.1f}" font-weight="400" '
                f'fill="#334155">{"".join(tspans)}</text>'
            )

        node_lines.append("    </g>")
        provenance_map["elements"].append(
            {
                "id": node["id"],
                "svg_id": f'node-{node["id"]}',
                "kind": "node",
                "label": node.get("label"),
                "sublabel": sub_text or None,
                "category": cat,
                "value": node.get("value"),
                "unit": node.get("unit"),
                "compartment_id": node.get("compartment_id"),
                "source_refs": node.get("source_refs", []),
                "uncertainty": node.get("uncertainty"),
            }
        )
    node_lines.append("  </g>")

    # --- LAYER: ANNOTATIONS & TITLE ---
    ann_lines = ['  <g id="layer-annotations" inkscape:groupmode="layer" inkscape:label="Annotations">']
    if ir.get("title"):
        ann_lines.append(
            f'    <text id="figure-title" x="{width/2:.1f}" y="32" text-anchor="middle" '
            f'font-size="{fs(16.5):.1f}" font-weight="700" fill="#0F172A">{esc(ir["title"])}</text>'
        )
    if ir.get("subtitle"):
        ann_lines.append(
            f'    <text id="figure-subtitle" x="{width/2:.1f}" y="52" text-anchor="middle" '
            f'font-size="{fs(12):.1f}" font-weight="400" fill="#475569">{esc(ir["subtitle"])}</text>'
        )
    for ann in ir.get("annotations", []):
        ax, ay = float(ann["x"]), float(ann["y"])
        anchor = ann.get("anchor", "start")
        afs = fs(float(ann.get("font_size", 11.0)))
        afw = "700" if ann.get("font_weight") == "bold" else "400"
        acol = ann.get("color", "#334155")
        refs = ",".join(ann.get("source_refs", []))
        ann_lines.append(
            f'    <text id="ann-{esc(ann["id"])}" x="{ax:.1f}" y="{ay:.1f}" text-anchor="{esc(anchor)}" '
            f'font-size="{afs:.1f}" font-weight="{afw}" fill="{esc(acol)}" '
            f'data-entity-id="{esc(ann["id"])}" data-source-refs="{esc(refs)}">{esc(ann["text"])}</text>'
        )
        provenance_map["elements"].append(
            {
                "id": ann["id"],
                "svg_id": f'ann-{ann["id"]}',
                "kind": "annotation",
                "text": ann["text"],
                "source_refs": ann.get("source_refs", []),
            }
        )
    ann_lines.append("  </g>")

    # --- LAYER: LEGEND ---
    legend = ir.get("legend", {"enabled": True})
    leg_lines = ['  <g id="layer-legend" inkscape:groupmode="layer" inkscape:label="Legend">']
    if legend.get("enabled", True):
        items = list(legend.get("items") or [])
        if not items:
            for cat, sw_obj in cat_styles.items():
                items.append(
                    {
                        "key": f"cat:{cat}",
                        "label": cat,
                        "kind": "node_category",
                        "color": sw_obj["fill"],
                        "stroke": sw_obj["stroke"],
                    }
                )
            seen_rels = []
            for e in ir.get("edges", []):
                r = e.get("relation", "sequence")
                if r not in seen_rels:
                    seen_rels.append(r)
            for r in seen_rels:
                g_info = grammar_rels.get(r, {})
                items.append(
                    {
                        "key": f"rel:{r}",
                        "label": g_info.get("label", r.replace("_", " ").title()),
                        "kind": "edge_relation",
                        "relation": r,
                        "color": sem_edges.get(r, "#2E3440"),
                        "stroke": sem_edges.get(r, "#2E3440"),
                    }
                )

        if items:
            pos = legend.get("position", "bottom")
            leg_title = legend.get("title", "Legend")

            def render_legend_edge(ix: float, iy: float, line_len: float, item: dict):
                rel = item.get("relation", "sequence")
                g_spec = grammar_rels.get(rel, {})
                col = item.get("stroke") or item.get("color") or "#2E3440"
                dash_v = g_spec.get("dash", "")
                ms_t = g_spec.get("marker_start", "none")
                me_t = g_spec.get("marker_end", "none")
                y_mid = iy - 4.0
                p0 = (ix, y_mid)
                p1 = (ix + line_len, y_mid)
                t0 = endpoint_trim_distance(ms_t, scale=0.78)
                t1 = endpoint_trim_distance(me_t, scale=0.78)
                p_attrs = [
                    f'd="M {p0[0] + t0:.1f},{y_mid:.1f} L {p1[0] - t1:.1f},{y_mid:.1f}"',
                    'fill="none"',
                    f'stroke="{esc(col)}"',
                    'stroke-width="2.0"',
                ]
                if dash_v:
                    p_attrs.append(f'stroke-dasharray="{esc(dash_v)}"')
                out_parts = [f'    <path {" ".join(p_attrs)}/>']
                gs = render_endpoint_glyph(ms_t, p0, -1.0, 0.0, col, 1.8, scale=0.78)
                if gs:
                    out_parts.append(f"    {gs}")
                ge = render_endpoint_glyph(me_t, p1, 1.0, 0.0, col, 1.8, scale=0.78)
                if ge:
                    out_parts.append(f"    {ge}")
                return out_parts

            if pos == "bottom":
                lx = 32.0
                lw = width - 64.0
                col_w = 185.0
                cols = max(1, int((lw - 24) // col_w))
                rows = math.ceil(len(items) / cols)
                lh = 30.0 + rows * 24.0
                ly = float(legend.get("y", height - lh - 16.0))
                leg_lines.append(
                    f'    <rect x="{lx:.1f}" y="{ly:.1f}" width="{lw:.1f}" height="{lh:.1f}" '
                    f'rx="8" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.2"/>'
                )
                leg_lines.append(
                    f'    <text x="{lx+14:.1f}" y="{ly+19:.1f}" font-size="{fs(11.5):.1f}" font-weight="700" '
                    f'fill="#1E293B">{esc(leg_title)}</text>'
                )
                for idx_i, item in enumerate(items):
                    r_i = idx_i // cols
                    c_i = idx_i % cols
                    ix = lx + 16.0 + c_i * ((lw - 32.0) / cols)
                    iy = ly + 38.0 + r_i * 24.0
                    if item.get("kind", "node_category") == "edge_relation":
                        leg_lines.extend(render_legend_edge(ix, iy, 28.0, item))
                        leg_lines.append(
                            f'    <text x="{ix+36:.1f}" y="{iy:.1f}" font-size="{fs(10.8):.1f}" fill="#334155">{esc(item["label"])}</text>'
                        )
                    else:
                        fill_c = item.get("color", "#E2E8F0")
                        stroke_c = item.get("stroke", "#475569")
                        leg_lines.append(
                            f'    <rect x="{ix:.1f}" y="{iy-11:.1f}" width="18" height="12" rx="3" '
                            f'fill="{esc(fill_c)}" stroke="{esc(stroke_c)}" stroke-width="1.5"/>'
                        )
                        leg_lines.append(
                            f'    <text x="{ix+25:.1f}" y="{iy:.1f}" font-size="{fs(10.8):.1f}" fill="#334155">{esc(item["label"])}</text>'
                        )
            else:
                lw = 210.0
                lh = 32.0 + len(items) * 24.0
                lx = float(legend.get("x", width - lw - 18.0))
                ly = float(legend.get("y", 72.0))
                leg_lines.append(
                    f'    <rect x="{lx:.1f}" y="{ly:.1f}" width="{lw:.1f}" height="{lh:.1f}" '
                    f'rx="8" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.2"/>'
                )
                leg_lines.append(
                    f'    <text x="{lx+12:.1f}" y="{ly+20:.1f}" font-size="{fs(11.5):.1f}" font-weight="700" '
                    f'fill="#1E293B">{esc(leg_title)}</text>'
                )
                for idx_i, item in enumerate(items):
                    ix = lx + 12.0
                    iy = ly + 40.0 + idx_i * 24.0
                    if item.get("kind") == "edge_relation":
                        leg_lines.extend(render_legend_edge(ix, iy, 26.0, item))
                        leg_lines.append(
                            f'    <text x="{ix+34:.1f}" y="{iy:.1f}" font-size="{fs(10.5):.1f}" fill="#334155">{esc(item["label"])}</text>'
                        )
                    else:
                        leg_lines.append(
                            f'    <rect x="{ix:.1f}" y="{iy-11:.1f}" width="16" height="12" rx="3" '
                            f'fill="{esc(item.get("color", "#E2E8F0"))}" stroke="{esc(item.get("stroke", "#475569"))}" stroke-width="1.5"/>'
                        )
                        leg_lines.append(
                            f'    <text x="{ix+24:.1f}" y="{iy:.1f}" font-size="{fs(10.5):.1f}" fill="#334155">{esc(item["label"])}</text>'
                        )
    leg_lines.append("  </g>")

    svg_parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
            f'width="{width:.0f}" height="{height:.0f}" viewBox="0 0 {width:.0f} {height:.0f}" '
            f'font-family="{esc(font_family)}">'
        ),
        '  <g id="layer-background" inkscape:groupmode="layer" inkscape:label="Background">',
        f'    <rect x="0" y="0" width="{width:.0f}" height="{height:.0f}" fill="{esc(bg)}"/>',
        "  </g>",
        "\n".join(panel_lines),
        "\n".join(comp_lines),
        "\n".join(edge_lines),
        "\n".join(node_lines),
        "\n".join(ann_lines),
        "\n".join(leg_lines),
        "</svg>",
    ]
    return "\n".join(svg_parts) + "\n", provenance_map


def main():
    parser = argparse.ArgumentParser(description="Compile Source-Bound Schematic IR JSON into editable layered SVG.")
    parser.add_argument("--ir", required=True, help="Input Schematic IR JSON file")
    parser.add_argument("--out-svg", required=True, help="Output SVG file path")
    parser.add_argument("--out-provenance", default="", help="Optional provenance_map.json output path")
    parser.add_argument("--font-family", default="", help="Optional font-family override (e.g. from discover_env.py)")
    args = parser.parse_args()

    ir_path = Path(args.ir)
    ir = json.loads(ir_path.read_text(encoding="utf-8-sig"))

    skill_root = Path(__file__).resolve().parent.parent
    palette_data = json.loads((skill_root / "presets" / "palettes.json").read_text(encoding="utf-8"))
    grammar_data = json.loads((skill_root / "presets" / "visual_grammar.json").read_text(encoding="utf-8"))
    preset_data = json.loads((skill_root / "presets" / "journal_presets.json").read_text(encoding="utf-8"))

    svg_text, prov_map = compile_svg(ir, palette_data, grammar_data, preset_data, font_override=args.font_family)

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_text, encoding="utf-8")

    prov_path = Path(args.out_provenance) if args.out_provenance else out_svg.with_suffix(".provenance.json")
    prov_path.parent.mkdir(parents=True, exist_ok=True)
    prov_path.write_text(json.dumps(prov_map, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "svg_path": str(out_svg),
                "provenance_path": str(prov_path),
                "nodes_compiled": len(ir.get("nodes", [])),
                "edges_compiled": len(ir.get("edges", [])),
                "compartments_compiled": len(ir.get("compartments", [])),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
